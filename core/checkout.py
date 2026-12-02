from dataclasses import dataclass
import datetime as dt
import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.aml import check_velocity_and_aml
from core.escrow_machine import assert_transition, lock_escrow_funds
from core.idempotency import (
    get_idempotent_response,
    hash_request,
    store_idempotent_response,
)
from core.models import Order, OrderItem, OrderStatus, Product


class InsufficientStockError(ValueError):
    """Raised when requested quantity exceeds available stock."""


@dataclass(frozen=True)
class CheckoutItem:
    sku: str
    qty: int


async def create_order_with_lock(
    session: AsyncSession,
    *,
    buyer_id: str,
    items: list[CheckoutItem],
    payment_rail: str,
    currency: str = "SGD",
    idempotency_key: str | None = None,
    ttl_seconds: int = 900,
) -> Order:
    """
    Atomically reserve inventory using SELECT ... FOR UPDATE, run AML/velocity
    checks, and create a PENDING_PAYMENT order.
    """
    if not items:
        raise ValueError("Checkout requires at least one item.")

    req_payload = {
        "buyer_id": buyer_id,
        "payment_rail": payment_rail,
        "currency": currency,
        "items": [{"sku": i.sku, "qty": i.qty} for i in sorted(items, key=lambda x: x.sku)],
    }
    req_hash = hash_request(req_payload)

    if idempotency_key:
        cached = await get_idempotent_response(
            session, scope="checkout", key=idempotency_key, request_hash=req_hash
        )
        if cached is not None:
            existing_order = (
                await session.execute(select(Order).where(Order.id == cached["order_id"]))
            ).scalar_one()
            return existing_order

    # Lock product rows in deterministic SKU order to prevent deadlocks
    skus = sorted({i.sku for i in items})
    stmt = (
        select(Product)
        .where(Product.sku.in_(skus), Product.is_active.is_(True))
        .order_by(Product.id)
        .with_for_update()
    )
    products = {p.sku: p for p in (await session.execute(stmt)).scalars().all()}

    total_minor = 0
    seller_ids: set[str] = set()
    order_items: list[OrderItem] = []

    for item in items:
        if item.qty <= 0:
            raise ValueError(f"Quantity must be > 0 for {item.sku}")
        product = products.get(item.sku)
        if product is None:
            raise ValueError(f"Product {item.sku} not found or inactive.")
        if product.currency != currency:
            raise ValueError(f"Currency mismatch for {item.sku}: {product.currency} != {currency}")

        upd = await session.execute(
            update(Product)
            .where(
                Product.id == product.id,
                (Product.stock - Product.reserved_stock) >= item.qty,
            )
            .values(reserved_stock=Product.reserved_stock + item.qty)
        )
        if upd.rowcount != 1:
            raise InsufficientStockError(
                f"Insufficient stock for {item.sku}: requested={item.qty}"
            )
        total_minor += product.price_minor * item.qty
        seller_ids.add(product.seller_id)
        order_items.append(
            OrderItem(
                product_id=product.id,
                sku=product.sku,
                qty=item.qty,
                unit_price_minor=product.price_minor,
            )
        )

    await check_velocity_and_aml(session, user_id=buyer_id, amount_minor=total_minor)

    seller_id = next(iter(seller_ids)) if len(seller_ids) == 1 else next(iter(seller_ids))
    now = dt.datetime.now(dt.timezone.utc)
    order = Order(
        order_code=f"ORD-{uuid.uuid4().hex[:10].upper()}",
        buyer_id=buyer_id,
        seller_id=seller_id,
        payment_rail=payment_rail,
        status=OrderStatus.PENDING_PAYMENT,
        total_minor=total_minor,
        currency=currency,
        expires_at=now + dt.timedelta(seconds=ttl_seconds),
        items=order_items,
    )
    session.add(order)
    await session.flush()

    if idempotency_key:
        await store_idempotent_response(
            session,
            scope="checkout",
            key=idempotency_key,
            request_hash=req_hash,
            response_json={"order_id": order.id, "order_code": order.order_code},
        )

    return order


async def confirm_order_payment(
    session: AsyncSession,
    *,
    order_id: str,
    tx_hash: str | None = None,
) -> Order:
    order = (
        await session.execute(select(Order).where(Order.id == order_id).with_for_update())
    ).scalar_one()
    assert_transition(order.status, OrderStatus.ESCROW_LOCKED)

    items = (
        await session.execute(select(OrderItem).where(OrderItem.order_id == order.id))
    ).scalars().all()
    product_ids = sorted({it.product_id for it in items})
    products = {
        p.id: p
        for p in (
            await session.execute(
                select(Product).where(Product.id.in_(product_ids)).order_by(Product.id).with_for_update()
            )
        ).scalars().all()
    }

    for it in items:
        p = products[it.product_id]
        if p.reserved_stock < it.qty or p.stock < it.qty:
            raise InsufficientStockError(f"Stock reservation corrupted for {p.sku}")
        p.reserved_stock -= it.qty
        p.stock -= it.qty

    await lock_escrow_funds(session, order, tx_hash=tx_hash)
    return order


async def release_unpaid_order(
    session: AsyncSession,
    *,
    order_id: str,
    target_status: OrderStatus = OrderStatus.EXPIRED,
) -> Order:
    order = (
        await session.execute(select(Order).where(Order.id == order_id).with_for_update())
    ).scalar_one()
    assert_transition(order.status, target_status)

    items = (
        await session.execute(select(OrderItem).where(OrderItem.order_id == order.id))
    ).scalars().all()
    product_ids = sorted({it.product_id for it in items})
    products = {
        p.id: p
        for p in (
            await session.execute(
                select(Product).where(Product.id.in_(product_ids)).order_by(Product.id).with_for_update()
            )
        ).scalars().all()
    }

    for it in items:
        p = products[it.product_id]
        p.reserved_stock = max(0, p.reserved_stock - it.qty)

    order.status = target_status
    await session.flush()
    return order
