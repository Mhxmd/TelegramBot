import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from core.models import AmlFlag, Order, OrderStatus, User


class AmlBlockedError(ValueError):
    """Raised when a transaction is blocked by AML or velocity rules."""


async def check_velocity_and_aml(
    session: AsyncSession,
    *,
    user_id: str,
    amount_minor: int,
) -> None:
    user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None:
        raise ValueError(f"User {user_id} not found")
    if user.is_flagged:
        raise AmlBlockedError("Account is flagged for compliance review.")

    now = dt.datetime.now(dt.timezone.utc)
    day_ago = now - dt.timedelta(hours=24)
    hour_ago = now - dt.timedelta(hours=1)

    # 1. 24h volume check (non-cancelled/non-failed orders)
    vol_stmt = select(func.coalesce(func.sum(Order.total_minor), 0)).where(
        Order.buyer_id == user_id,
        Order.created_at >= day_ago,
        Order.status.notin_([OrderStatus.CANCELLED, OrderStatus.FAILED, OrderStatus.EXPIRED]),
    )
    daily_vol = int((await session.execute(vol_stmt)).scalar_one() or 0)
    if daily_vol + amount_minor > settings.aml_daily_limit_minor:
        session.add(
            AmlFlag(
                user_id=user_id,
                rule_code="DAILY_VOLUME_EXCEEDED",
                severity="high",
                details_json={"daily_vol": daily_vol, "attempted": amount_minor},
            )
        )
        await session.flush()
        raise AmlBlockedError("24h transaction volume limit exceeded.")

    # 2. 1h order velocity check
    cnt_stmt = select(func.count(Order.id)).where(
        Order.buyer_id == user_id,
        Order.created_at >= hour_ago,
    )
    hourly_orders = int((await session.execute(cnt_stmt)).scalar_one() or 0)
    if hourly_orders >= settings.aml_max_orders_per_hour:
        session.add(
            AmlFlag(
                user_id=user_id,
                rule_code="HOURLY_ORDER_VELOCITY",
                severity="medium",
                details_json={"hourly_orders": hourly_orders},
            )
        )
        await session.flush()
        raise AmlBlockedError("Too many orders in the last hour. Please wait.")

    # 3. 1h failed payment velocity check
    fail_stmt = select(func.count(Order.id)).where(
        Order.buyer_id == user_id,
        Order.created_at >= hour_ago,
        Order.status == OrderStatus.FAILED,
    )
    hourly_failed = int((await session.execute(fail_stmt)).scalar_one() or 0)
    if hourly_failed >= settings.aml_max_failed_per_hour:
        session.add(
            AmlFlag(
                user_id=user_id,
                rule_code="EXCESSIVE_FAILED_PAYMENTS",
                severity="high",
                details_json={"hourly_failed": hourly_failed},
            )
        )
        await session.flush()
        raise AmlBlockedError("Too many failed payment attempts.")
