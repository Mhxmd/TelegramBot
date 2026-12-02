from contextlib import asynccontextmanager
import logging
import os
import pathlib
from time import time

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
import httpx
from pydantic import BaseModel, Field
import requests
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import stripe

from core.aml import AmlBlockedError
from core.auth import AuthVerificationError, verify_telegram_init_data
from core.chain_adapter import TONEscrowProvider
from core.checkout import CheckoutItem, InsufficientStockError, confirm_order_payment, create_order_with_lock
from core.config import settings
from core.db import AsyncSessionLocal, get_db
from core.escrow_machine import (
    InvalidTransitionError,
    mark_shipped,
    open_dispute,
    release_escrow_funds,
    resolve_dispute,
)
from core.idempotency import IdempotencyConflictError, claim_webhook_event
from core.models import Order, Product, User, UserIdentity
from core.payouts import disburse_seller_fiat_payout
from core.services import (
    enqueue_notification,
    get_or_create_user_by_identity,
    get_user_orders,
    list_active_products,
)

# ============================================================
# LOAD ENV
# ============================================================
BASE_DIR = pathlib.Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000").strip()
TMA_URL = os.getenv("TMA_URL", "").strip()
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
SEED_DEMO = os.getenv("SEED_DEMO", "true").lower() in ("1", "true", "yes")
STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "").strip()
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "").strip()
HITPAY_API_KEY = os.getenv("HITPAY_API_KEY", "").strip()
HITPAY_API_BASE = os.getenv("HITPAY_API_BASE", "https://api.sandbox.hit-pay.com/v1").strip()

if STRIPE_SECRET_KEY:
    stripe.api_key = STRIPE_SECRET_KEY

CORS_ORIGINS = [
    o.strip()
    for o in os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")
    if o.strip()
]

async def _seed_demo_products_if_empty() -> None:
    try:
        async with AsyncSessionLocal() as session:
            async with session.begin():
                existing = (await session.execute(select(Product).limit(1))).scalar_one_or_none()
                if existing is not None:
                    return
                seller = User(role="seller")
                session.add(seller)
                await session.flush()
                session.add_all([
                    Product(
                        sku="XCH-KEY-01",
                        seller_id=seller.id,
                        title="Keychron Q1 Mechanical Keyboard",
                        description="Custom aluminum 75% mechanical keyboard, hot-swappable.",
                        price_minor=18900,
                        currency="SGD",
                        stock=5,
                        reserved_stock=0,
                    ),
                    Product(
                        sku="XCH-AUD-02",
                        seller_id=seller.id,
                        title="Sony WH-1000XM5 Headphones",
                        description="Wireless noise-canceling over-ear headphones.",
                        price_minor=42900,
                        currency="SGD",
                        stock=3,
                        reserved_stock=0,
                    ),
                    Product(
                        sku="XCH-TON-03",
                        seller_id=seller.id,
                        title="Ledger Nano X Hardware Wallet",
                        description="Bluetooth hardware wallet for TON & EVM self-custody.",
                        price_minor=21500,
                        currency="SGD",
                        stock=8,
                        reserved_stock=0,
                    ),
                ])
                log.info("Auto-seeded 3 starter products into database.")
    except Exception as exc:
        log.warning("Auto-seed skipped: %s", exc)


async def _register_telegram_webhook() -> None:
    if not BOT_TOKEN or not PUBLIC_BASE_URL.startswith("https://"):
        return
    webhook_url = f"{PUBLIC_BASE_URL.rstrip('/')}/telegram/webhook"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(
                f"https://api.telegram.org/bot{BOT_TOKEN}/setWebhook",
                json={"url": webhook_url},
            )
            log.info("Telegram setWebhook (%s): %s", webhook_url, r.text)
    except Exception as exc:
        log.warning("Telegram setWebhook failed: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if SEED_DEMO:
        await _seed_demo_products_if_empty()
    await _register_telegram_webhook()
    yield


app = FastAPI(title="Xchange Marketplace API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_origin_regex=r"https://.*\.(onrender\.com|vercel\.app)",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("server")


# ============================================================
# SCHEMAS
# ============================================================
class CheckoutItemIn(BaseModel):
    sku: str
    qty: int = Field(gt=0)


class CheckoutRequest(BaseModel):
    buyer_telegram_id: str | None = None
    items: list[CheckoutItemIn] = Field(min_length=1)
    payment_rail: str = Field(pattern="^(stripe|hitpay|ton|evm)$")
    currency: str = "SGD"


class ShipRequest(BaseModel):
    tracking_number: str | None = None


class DisputeRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class ResolveDisputeRequest(BaseModel):
    refund_minor: int = Field(ge=0)


# ============================================================
# AUTH HELPER
# ============================================================
async def resolve_buyer_id(
    session: AsyncSession,
    *,
    buyer_telegram_id: str | None,
    authorization: str | None,
) -> str:
    if authorization and authorization.startswith("tma "):
        init_data = authorization[4:].strip()
        try:
            parsed = verify_telegram_init_data(init_data, BOT_TOKEN)
        except AuthVerificationError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        tg_user = parsed.get("user") or {}
        tg_id = tg_user.get("id")
        if not tg_id:
            raise HTTPException(status_code=401, detail="Missing Telegram user id in initData")
        user = await get_or_create_user_by_identity(
            session, provider="telegram", identifier=str(tg_id)
        )
        return user.id

    if buyer_telegram_id:
        user = await get_or_create_user_by_identity(
            session, provider="telegram", identifier=str(buyer_telegram_id)
        )
        return user.id

    raise HTTPException(status_code=401, detail="Missing Telegram authentication or buyer_telegram_id")


async def _notify_order_participants(session: AsyncSession, order: Order, message: str) -> None:
    stmt = select(UserIdentity).where(
        UserIdentity.user_id.in_([order.buyer_id, order.seller_id]),
        UserIdentity.provider == "telegram",
    )
    identities = (await session.execute(stmt)).scalars().all()
    for ident in identities:
        await enqueue_notification(ident.identifier, message)


# ============================================================
# HEALTH & MARKETPLACE API
# ============================================================
@app.get("/health")
def health():
    return {"status": "ok", "ts": time()}


@app.get("/tonconnect-manifest.json")
def tonconnect_manifest():
    return {
        "url": PUBLIC_BASE_URL,
        "name": "Xchange Marketplace",
        "iconUrl": f"{PUBLIC_BASE_URL}/icon.png",
    }


@app.get("/api/v1/orders")
async def api_list_orders(
    buyer_telegram_id: str | None = None,
    authorization: str | None = Header(default=None, alias="Authorization"),
    db: AsyncSession = Depends(get_db),
):
    async with db.begin():
        user_id = await resolve_buyer_id(
            db,
            buyer_telegram_id=buyer_telegram_id,
            authorization=authorization,
        )
        orders = await get_user_orders(db, user_id=user_id)
    return [
        {
            "order_id": o.id,
            "order_code": o.order_code,
            "status": o.status.value,
            "payment_rail": o.payment_rail,
            "total_minor": o.total_minor,
            "currency": o.currency,
            "tx_hash": o.tx_hash,
            "tracking_number": o.tracking_number,
            "created_at": o.created_at.isoformat() if o.created_at else None,
        }
        for o in orders
    ]


@app.get("/api/v1/products")
async def api_list_products(db: AsyncSession = Depends(get_db)):
    products = await list_active_products(db)
    return [
        {
            "id": p.id,
            "sku": p.sku,
            "title": p.title,
            "description": p.description,
            "price_minor": p.price_minor,
            "currency": p.currency,
            "available_stock": max(0, p.stock - p.reserved_stock),
        }
        for p in products
    ]


def _create_checkout_url(order: Order) -> str | None:
    if order.payment_rail == "stripe" and STRIPE_SECRET_KEY:
        try:
            session = stripe.checkout.Session.create(
                payment_method_types=["card"],
                mode="payment",
                line_items=[{
                    "price_data": {
                        "currency": order.currency.lower(),
                        "product_data": {"name": f"Xchange Order {order.order_code}"},
                        "unit_amount": int(order.total_minor),
                    },
                    "quantity": 1,
                }],
                success_url=f"{PUBLIC_BASE_URL}/payment/success?order_id={order.id}",
                cancel_url=f"{PUBLIC_BASE_URL}/payment/cancel?order_id={order.id}",
                metadata={"order_id": order.id, "order_code": order.order_code},
            )
            return session.url
        except Exception as exc:
            log.warning("Stripe checkout session creation skipped: %s", exc)
    elif order.payment_rail == "hitpay" and HITPAY_API_KEY:
        try:
            r = requests.post(
                f"{HITPAY_API_BASE}/payment-requests",
                json={
                    "amount": round(order.total_minor / 100.0, 2),
                    "currency": order.currency,
                    "reference_number": order.id,
                    "redirect_url": f"{PUBLIC_BASE_URL}/payment/success?order_id={order.id}",
                    "webhook_url": f"{PUBLIC_BASE_URL}/hitpay/webhook",
                    "purpose": f"Order {order.order_code}",
                },
                headers={"X-BUSINESS-API-KEY": HITPAY_API_KEY, "Content-Type": "application/json"},
                timeout=15,
            )
            r.raise_for_status()
            return r.json().get("url")
        except Exception as exc:
            log.warning("HitPay payment request creation skipped: %s", exc)
    return None


def _build_ton_intent(order: Order) -> dict | None:
    if order.payment_rail != "ton" or not settings.ton_escrow_contract:
        return None
    instr = TONEscrowProvider(settings.ton_escrow_contract).build_deposit_instruction(
        order_code=order.order_code,
        seller_address=settings.ton_escrow_contract,
        amount_minor=order.total_minor,
        currency=order.currency,
    )
    return {
        "chain": instr.chain,
        "contract_address": instr.contract_address,
        "amount_nanoton": str(instr.amount_minor),
        "comment": instr.payload_comment,
    }


@app.post("/api/v1/orders/checkout")
async def api_checkout(
    payload: CheckoutRequest,
    db: AsyncSession = Depends(get_db),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    authorization: str | None = Header(default=None, alias="Authorization"),
):
    try:
        async with db.begin():
            buyer_id = await resolve_buyer_id(
                db,
                buyer_telegram_id=payload.buyer_telegram_id,
                authorization=authorization,
            )
            order = await create_order_with_lock(
                db,
                buyer_id=buyer_id,
                items=[CheckoutItem(sku=i.sku, qty=i.qty) for i in payload.items],
                payment_rail=payload.payment_rail,
                currency=payload.currency,
                idempotency_key=idempotency_key,
            )
        return {
            "order_id": order.id,
            "order_code": order.order_code,
            "status": order.status.value,
            "total_minor": order.total_minor,
            "currency": order.currency,
            "payment_rail": order.payment_rail,
            "checkout_url": _create_checkout_url(order),
            "ton_intent": _build_ton_intent(order),
        }
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except InsufficientStockError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except AmlBlockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/orders/{order_id}/ship")
async def api_ship_order(
    order_id: str,
    payload: ShipRequest,
    db: AsyncSession = Depends(get_db),
):
    try:
        async with db.begin():
            order = (
                await db.execute(select(Order).where(Order.id == order_id).with_for_update())
            ).scalar_one_or_none()
            if order is None:
                raise HTTPException(status_code=404, detail="Order not found")
            await mark_shipped(db, order, tracking_number=payload.tracking_number)
            await _notify_order_participants(
                db, order, f"Order {order.order_code} marked as shipped."
            )
        return {"order_id": order.id, "status": order.status.value}
    except InvalidTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/v1/orders/{order_id}/verify-ton")
async def api_verify_ton_payment(
    order_id: str,
    tx_hash: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    if not settings.ton_escrow_contract:
        raise HTTPException(status_code=503, detail="TON_ESCROW_CONTRACT not configured")
    async with db.begin():
        order = (
            await db.execute(select(Order).where(Order.id == order_id).with_for_update())
        ).scalar_one_or_none()
        if order is None:
            raise HTTPException(status_code=404, detail="Order not found")
        if order.payment_rail != "ton":
            raise HTTPException(status_code=400, detail="Order is not a TON payment")
        from core.chain_adapter import sgd_minor_to_nanoton

        expected_nanotons = sgd_minor_to_nanoton(order.total_minor)
        ok = await TONEscrowProvider(settings.ton_escrow_contract).verify_deposit_tx(
            tx_hash=tx_hash or "",
            expected_order_code=order.order_code,
            expected_minor=expected_nanotons,
        )
        if not ok:
            raise HTTPException(status_code=402, detail="TON deposit not yet confirmed on-chain")
        await confirm_order_payment(db, order_id=order.id, tx_hash=tx_hash)
    return {"order_id": order.id, "status": order.status.value}


@app.post("/api/v1/orders/{order_id}/confirm-delivery")
async def api_confirm_delivery(order_id: str, db: AsyncSession = Depends(get_db)):
    try:
        async with db.begin():
            order = (
                await db.execute(select(Order).where(Order.id == order_id).with_for_update())
            ).scalar_one_or_none()
            if order is None:
                raise HTTPException(status_code=404, detail="Order not found")
            await release_escrow_funds(db, order)
            payout_transfer_id = await disburse_seller_fiat_payout(db, order)
            await _notify_order_participants(
                db, order, f"Order {order.order_code} completed. Escrow released."
            )
        return {
            "order_id": order.id,
            "status": order.status.value,
            "payout_transfer_id": payout_transfer_id,
        }
    except InvalidTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/v1/orders/{order_id}/dispute")
async def api_open_dispute(
    order_id: str,
    payload: DisputeRequest,
    db: AsyncSession = Depends(get_db),
):
    try:
        async with db.begin():
            order = (
                await db.execute(select(Order).where(Order.id == order_id).with_for_update())
            ).scalar_one_or_none()
            if order is None:
                raise HTTPException(status_code=404, detail="Order not found")
            await open_dispute(db, order, reason=payload.reason)
            await _notify_order_participants(
                db, order, f"Dispute opened for order {order.order_code}."
            )
        return {"order_id": order.id, "status": order.status.value}
    except InvalidTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/v1/orders/{order_id}/resolve")
async def api_resolve_dispute(
    order_id: str,
    payload: ResolveDisputeRequest,
    db: AsyncSession = Depends(get_db),
):
    try:
        async with db.begin():
            order = (
                await db.execute(select(Order).where(Order.id == order_id).with_for_update())
            ).scalar_one_or_none()
            if order is None:
                raise HTTPException(status_code=404, detail="Order not found")
            await resolve_dispute(db, order, refund_minor=payload.refund_minor)
        return {"order_id": order.id, "status": order.status.value}
    except (InvalidTransitionError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ============================================================
# PAYMENT PAGES
# ============================================================
@app.get("/payment/success", response_class=HTMLResponse)
async def payment_success(order_id: str):
    bot_link = f"https://t.me/Xchange_ShopBot?start=success_{order_id}"
    return f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Payment Successful | Xchange</title>
        <meta http-equiv="refresh" content="5;url={bot_link}">
    </head>
    <body style="background:#020617;color:#f8fafc;font-family:system-ui;display:flex;justify-content:center;align-items:center;height:100vh;margin:0">
        <div style="text-align:center">
            <h1>Payment Received</h1>
            <p>Your order <b>{order_id}</b> is secured in escrow.</p>
            <a href="{bot_link}" style="color:#38bdf8">Return to Telegram</a>
        </div>
    </body>
    </html>
    """


@app.get("/payment/cancel", response_class=HTMLResponse)
async def payment_cancel(order_id: str):
    return f"""
    <html>
      <body style="background:#020617;color:white;text-align:center;padding-top:20vh">
        <h1>Payment Cancelled</h1>
        <p>Order <b>{order_id}</b> was not completed.</p>
      </body>
    </html>
    """


# ============================================================
# HITPAY & STRIPE CHECKOUT CREATION
# ============================================================
@app.post("/hitpay/create_payment")
async def hitpay_create_payment(request: Request):
    if not HITPAY_API_KEY:
        raise HTTPException(status_code=503, detail="HITPAY_API_KEY not configured")
    body = await request.json()
    order_id = body.get("order_id")
    amount = body.get("amount")
    if not order_id or amount is None:
        raise HTTPException(status_code=400, detail="Missing order_id or amount")

    payload = {
        "amount": round(float(amount), 2),
        "currency": "SGD",
        "reference_number": order_id,
        "redirect_url": f"{PUBLIC_BASE_URL}/payment/success?order_id={order_id}",
        "webhook_url": f"{PUBLIC_BASE_URL}/hitpay/webhook",
        "purpose": f"Order {order_id}",
    }
    headers = {"X-BUSINESS-API-KEY": HITPAY_API_KEY, "Content-Type": "application/json"}
    try:
        r = requests.post(
            f"{HITPAY_API_BASE}/payment-requests",
            json=payload,
            headers=headers,
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()
        return {"checkout_url": data["url"], "hitpay_id": data["id"]}
    except Exception as exc:
        log.error("HitPay error: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/create_checkout_session")
async def create_checkout_session(request: Request):
    if not STRIPE_SECRET_KEY:
        raise HTTPException(status_code=503, detail="STRIPE_SECRET_KEY not configured")
    body = await request.json()
    order_id = body.get("order_id")
    user_id = body.get("user_id")
    amount = body.get("amount")
    if not order_id or not user_id or amount is None:
        raise HTTPException(status_code=400, detail="Missing order_id, user_id, or amount")

    try:
        amount_cents = int(round(float(amount) * 100))
        session = stripe.checkout.Session.create(
            payment_method_types=["card"],
            mode="payment",
            line_items=[{
                "price_data": {
                    "currency": "sgd",
                    "product_data": {"name": f"Xchange Order #{order_id}"},
                    "unit_amount": amount_cents,
                },
                "quantity": 1,
            }],
            success_url=f"{PUBLIC_BASE_URL}/payment/success?order_id={order_id}",
            cancel_url=f"{PUBLIC_BASE_URL}/payment/cancel?order_id={order_id}",
            metadata={"order_id": str(order_id), "user_id": str(user_id)},
        )
        return {"checkout_url": session.url}
    except Exception as exc:
        log.error("Stripe Session Error: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


# ============================================================
# IDEMPOTENT PAYMENT WEBHOOKS
# ============================================================
@app.post("/webhook")
async def stripe_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    if not STRIPE_WEBHOOK_SECRET:
        raise HTTPException(status_code=503, detail="STRIPE_WEBHOOK_SECRET not configured")
    payload = await request.body()
    sig = request.headers.get("stripe-signature")
    if not sig:
        raise HTTPException(status_code=400, detail="Missing stripe-signature header")

    try:
        event = stripe.Webhook.construct_event(payload, sig, STRIPE_WEBHOOK_SECRET)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid Stripe signature: {exc}") from exc

    event_id = str(event.get("id") or "")
    if not event_id:
        raise HTTPException(status_code=400, detail="Missing Stripe event id")

    async with db.begin():
        is_new = await claim_webhook_event(
            db, provider="stripe", event_id=event_id, payload=dict(event)
        )
        if not is_new:
            return {"status": "duplicate"}

        if event.get("type") == "checkout.session.completed":
            session_obj = event["data"]["object"]
            order_id = (session_obj.get("metadata") or {}).get("order_id")
            if not order_id:
                raise HTTPException(status_code=400, detail="Missing order_id metadata")
            order = await confirm_order_payment(
                db, order_id=order_id, tx_hash=session_obj.get("payment_intent")
            )
            await _notify_order_participants(
                db, order, f"Payment confirmed for {order.order_code}. Funds locked in escrow."
            )

    return {"status": "ok"}


@app.post("/hitpay/webhook")
async def hitpay_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc

    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Payload must be a JSON object")

    status = payload.get("status")
    order_id = payload.get("reference_number")
    event_id = str(payload.get("payment_id") or payload.get("payment_request_id") or "")

    if not status or not order_id or not event_id:
        raise HTTPException(status_code=400, detail="Missing status, reference_number, or payment_id")

    if status != "completed":
        return {"status": "ignored"}

    async with db.begin():
        is_new = await claim_webhook_event(
            db, provider="hitpay", event_id=event_id, payload=payload
        )
        if not is_new:
            return {"status": "duplicate"}

        order = await confirm_order_payment(db, order_id=order_id, tx_hash=event_id)
        await _notify_order_participants(
            db, order, f"HitPay payment confirmed for {order.order_code}. Funds locked in escrow."
        )

    return {"status": "ok"}


# ============================================================
# TELEGRAM WEBHOOK ENDPOINT
# ============================================================
@app.post("/telegram/webhook")
async def telegram_webhook(request: Request):
    """
    Receives Telegram Bot API updates in webhook mode and replies to /start & /shop
    with the Mini App Store launcher button.
    """
    try:
        update_payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid Telegram update JSON") from exc

    if not isinstance(update_payload, dict) or "update_id" not in update_payload:
        raise HTTPException(status_code=400, detail="Missing update_id")

    message = update_payload.get("message") or {}
    text = (message.get("text") or "").strip()
    chat_id = (message.get("chat") or {}).get("id")

    if BOT_TOKEN and chat_id and (text.startswith("/start") or text.startswith("/shop")):
        tma = os.getenv("TMA_URL", "").strip() or TMA_URL
        body: dict = {
            "chat_id": chat_id,
            "text": "Welcome to Xchange Marketplace!\nTap below to browse the catalog and pay safely via escrow.",
        }
        if tma.startswith("https://"):
            body["reply_markup"] = {
                "inline_keyboard": [
                    [{"text": "🚀 Open Mini App Store", "web_app": {"url": tma}}]
                ]
            }
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                await client.post(
                    f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                    json=body,
                )
        except Exception as exc:
            log.warning("Failed to send Telegram reply: %s", exc)

    return {"status": "accepted", "update_id": update_payload["update_id"]}
