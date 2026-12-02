import hashlib
import hmac
import json
from urllib.parse import urlencode

import httpx
import pytest
import pytest_asyncio

from core.db import get_db
from core.escrow_machine import escrow_account_code, user_available_account_code
from core.ledger import get_account_balance
from core.models import Product, User
from core.auth import AuthVerificationError, verify_telegram_init_data
import server


@pytest_asyncio.fixture
async def api_client(session_factory):
    async def override_get_db():
        async with session_factory() as session:
            yield session

    server.app.dependency_overrides[get_db] = override_get_db
    transport = httpx.ASGITransport(app=server.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    server.app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_telegram_init_data_verification():
    bot_token = "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"
    user_json = json.dumps({"id": 999888, "username": "alice"})
    fields = {"auth_date": "1700000000", "query_id": "AAEAA", "user": user_json}
    data_check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    sig = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
    init_data = urlencode({**fields, "hash": sig})

    parsed = verify_telegram_init_data(init_data, bot_token)
    assert parsed["user"]["id"] == 999888

    tampered = init_data.replace("999888", "111222")
    with pytest.raises(AuthVerificationError):
        verify_telegram_init_data(tampered, bot_token)


@pytest.mark.asyncio
async def test_api_checkout_hitpay_webhook_and_delivery_flow(api_client, session_factory):
    async with session_factory() as s:
        async with s.begin():
            seller = User(role="seller")
            s.add(seller)
            await s.flush()
            s.add(
                Product(
                    sku="API-SKU-1",
                    seller_id=seller.id,
                    title="API Test Item",
                    price_minor=3500,
                    currency="SGD",
                    stock=2,
                    reserved_stock=0,
                )
            )
        seller_id = seller.id

    # 1. Checkout with Idempotency-Key
    checkout_body = {
        "buyer_telegram_id": "555000111",
        "items": [{"sku": "API-SKU-1", "qty": 1}],
        "payment_rail": "hitpay",
        "currency": "SGD",
    }
    r1 = await api_client.post(
        "/api/v1/orders/checkout",
        json=checkout_body,
        headers={"Idempotency-Key": "api-idem-1"},
    )
    assert r1.status_code == 200
    data1 = r1.json()
    order_id = data1["order_id"]
    assert data1["status"] == "PENDING_PAYMENT"
    assert data1["total_minor"] == 3500

    # Replay same idempotency key -> same order
    r2 = await api_client.post(
        "/api/v1/orders/checkout",
        json=checkout_body,
        headers={"Idempotency-Key": "api-idem-1"},
    )
    assert r2.status_code == 200
    assert r2.json()["order_id"] == order_id

    # 2. Malformed HitPay webhook -> 400
    bad_wh = await api_client.post("/hitpay/webhook", json={"status": "completed"})
    assert bad_wh.status_code == 400

    # 3. Valid HitPay webhook -> ESCROW_LOCKED
    wh1 = await api_client.post(
        "/hitpay/webhook",
        json={"status": "completed", "reference_number": order_id, "payment_id": "hp_evt_1"},
    )
    assert wh1.status_code == 200
    assert wh1.json()["status"] == "ok"

    # Duplicate HitPay webhook -> ignored, no double credit
    wh2 = await api_client.post(
        "/hitpay/webhook",
        json={"status": "completed", "reference_number": order_id, "payment_id": "hp_evt_1"},
    )
    assert wh2.status_code == 200
    assert wh2.json()["status"] == "duplicate"

    async with session_factory() as s:
        assert await get_account_balance(s, escrow_account_code(order_id, "SGD")) == 3500

    # 4. Ship & Confirm Delivery -> Escrow released to seller
    ship_r = await api_client.post(
        f"/api/v1/orders/{order_id}/ship",
        json={"tracking_number": "SG-TRACK-99"},
    )
    assert ship_r.status_code == 200
    assert ship_r.json()["status"] == "SHIPPED"

    conf_r = await api_client.post(f"/api/v1/orders/{order_id}/confirm-delivery")
    assert conf_r.status_code == 200
    assert conf_r.json()["status"] == "COMPLETED"

    async with session_factory() as s:
        assert await get_account_balance(s, escrow_account_code(order_id, "SGD")) == 0
        assert await get_account_balance(s, user_available_account_code(seller_id, "SGD")) == 3500


@pytest.mark.asyncio
async def test_stripe_webhook_rejects_missing_signature(api_client, monkeypatch):
    monkeypatch.setattr(server, "STRIPE_WEBHOOK_SECRET", "whsec_test_123")
    r = await api_client.post("/webhook", json={"id": "evt_1"})
    assert r.status_code == 400
