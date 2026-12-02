import datetime as dt

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from core.ledger import Posting, get_account_balance, post_transaction
from core.models import LedgerDirection, Order, OrderStatus


class InvalidTransitionError(ValueError):
    """Raised when an order state transition is not permitted."""


ALLOWED_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.CREATED: {
        OrderStatus.PENDING_PAYMENT,
        OrderStatus.CANCELLED,
        OrderStatus.FAILED,
    },
    OrderStatus.PENDING_PAYMENT: {
        OrderStatus.ESCROW_LOCKED,
        OrderStatus.CANCELLED,
        OrderStatus.EXPIRED,
        OrderStatus.FAILED,
    },
    OrderStatus.ESCROW_LOCKED: {
        OrderStatus.SHIPPED,
        OrderStatus.COMPLETED,
        OrderStatus.DISPUTED,
        OrderStatus.REFUNDED,
    },
    OrderStatus.SHIPPED: {
        OrderStatus.COMPLETED,
        OrderStatus.DISPUTED,
    },
    OrderStatus.DISPUTED: {
        OrderStatus.COMPLETED,
        OrderStatus.REFUNDED,
        OrderStatus.PARTIAL_REFUND,
    },
    OrderStatus.COMPLETED: set(),
    OrderStatus.REFUNDED: set(),
    OrderStatus.PARTIAL_REFUND: set(),
    OrderStatus.CANCELLED: set(),
    OrderStatus.EXPIRED: set(),
    OrderStatus.FAILED: set(),
}


def assert_transition(current: OrderStatus, target: OrderStatus) -> None:
    if target not in ALLOWED_TRANSITIONS.get(current, set()):
        raise InvalidTransitionError(f"Cannot transition order from {current.value} to {target.value}")


def escrow_account_code(order_id: str, currency: str) -> str:
    return f"escrow:order:{order_id}:{currency}"


def user_available_account_code(user_id: str, currency: str) -> str:
    return f"user:{user_id}:available:{currency}"


def external_rail_account_code(rail: str, currency: str) -> str:
    return f"external:{rail}:{currency}"


async def lock_escrow_funds(
    session: AsyncSession,
    order: Order,
    *,
    tx_hash: str | None = None,
) -> str:
    assert_transition(order.status, OrderStatus.ESCROW_LOCKED)
    order.status = OrderStatus.ESCROW_LOCKED
    if tx_hash:
        order.tx_hash = tx_hash

    tx_group_id = await post_transaction(
        session,
        currency=order.currency,
        reference_type="escrow_lock",
        reference_id=order.id,
        postings=[
            Posting(
                account_code=external_rail_account_code(order.payment_rail, order.currency),
                direction=LedgerDirection.DEBIT,
                amount_minor=order.total_minor,
                account_type="asset",
            ),
            Posting(
                account_code=escrow_account_code(order.id, order.currency),
                direction=LedgerDirection.CREDIT,
                amount_minor=order.total_minor,
                account_type="escrow",
            ),
        ],
        metadata={"order_code": order.order_code, "tx_hash": tx_hash},
    )
    await session.flush()
    return tx_group_id


async def mark_shipped(
    session: AsyncSession,
    order: Order,
    *,
    tracking_number: str | None = None,
) -> None:
    assert_transition(order.status, OrderStatus.SHIPPED)
    now = dt.datetime.now(dt.timezone.utc)
    order.status = OrderStatus.SHIPPED
    order.tracking_number = tracking_number
    order.shipped_at = now
    order.auto_release_at = now + dt.timedelta(days=settings.escrow_auto_release_days)
    await session.flush()


async def release_escrow_funds(session: AsyncSession, order: Order) -> str:
    assert_transition(order.status, OrderStatus.COMPLETED)
    escrow_code = escrow_account_code(order.id, order.currency)
    locked = await get_account_balance(session, escrow_code)
    if locked < order.total_minor:
        raise ValueError(f"Insufficient escrow balance ({locked}) for order {order.id}")

    order.status = OrderStatus.COMPLETED
    tx_group_id = await post_transaction(
        session,
        currency=order.currency,
        reference_type="escrow_release",
        reference_id=order.id,
        postings=[
            Posting(
                account_code=escrow_code,
                direction=LedgerDirection.DEBIT,
                amount_minor=order.total_minor,
                account_type="escrow",
            ),
            Posting(
                account_code=user_available_account_code(order.seller_id, order.currency),
                direction=LedgerDirection.CREDIT,
                amount_minor=order.total_minor,
                account_type="liability",
                owner_user_id=order.seller_id,
            ),
        ],
        metadata={"order_code": order.order_code},
    )
    await session.flush()
    return tx_group_id


async def open_dispute(session: AsyncSession, order: Order, *, reason: str) -> None:
    assert_transition(order.status, OrderStatus.DISPUTED)
    order.status = OrderStatus.DISPUTED
    order.dispute_reason = reason
    await session.flush()


async def resolve_dispute(
    session: AsyncSession,
    order: Order,
    *,
    refund_minor: int,
) -> str:
    """
    Resolve a DISPUTED order with full refund, full release, or partial refund split.
    """
    if refund_minor < 0 or refund_minor > order.total_minor:
        raise ValueError("refund_minor must be between 0 and order.total_minor")

    escrow_code = escrow_account_code(order.id, order.currency)
    locked = await get_account_balance(session, escrow_code)
    if locked < order.total_minor:
        raise ValueError(f"Insufficient escrow balance ({locked}) for dispute resolution")

    seller_minor = order.total_minor - refund_minor
    if refund_minor == order.total_minor:
        target = OrderStatus.REFUNDED
    elif refund_minor == 0:
        target = OrderStatus.COMPLETED
    else:
        target = OrderStatus.PARTIAL_REFUND

    assert_transition(order.status, target)
    order.status = target

    postings = [
        Posting(
            account_code=escrow_code,
            direction=LedgerDirection.DEBIT,
            amount_minor=order.total_minor,
            account_type="escrow",
        )
    ]
    if refund_minor > 0:
        postings.append(
            Posting(
                account_code=user_available_account_code(order.buyer_id, order.currency),
                direction=LedgerDirection.CREDIT,
                amount_minor=refund_minor,
                account_type="liability",
                owner_user_id=order.buyer_id,
            )
        )
    if seller_minor > 0:
        postings.append(
            Posting(
                account_code=user_available_account_code(order.seller_id, order.currency),
                direction=LedgerDirection.CREDIT,
                amount_minor=seller_minor,
                account_type="liability",
                owner_user_id=order.seller_id,
            )
        )

    tx_group_id = await post_transaction(
        session,
        currency=order.currency,
        reference_type="dispute_resolution",
        reference_id=order.id,
        postings=postings,
        metadata={"refund_minor": refund_minor, "seller_minor": seller_minor},
    )
    await session.flush()
    return tx_group_id
