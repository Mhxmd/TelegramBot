import logging
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.models import Order, Product, User, UserIdentity

log = logging.getLogger("core.services")


async def get_or_create_user_by_identity(
    session: AsyncSession,
    *,
    provider: str,
    identifier: str,
    role: str = "buyer",
) -> User:
    stmt = (
        select(User)
        .join(UserIdentity, UserIdentity.user_id == User.id)
        .where(
            UserIdentity.provider == provider,
            UserIdentity.identifier == str(identifier),
        )
    )
    user = (await session.execute(stmt)).scalar_one_or_none()
    if user is not None:
        return user

    user = User(role=role)
    session.add(user)
    await session.flush()

    session.add(
        UserIdentity(
            user_id=user.id,
            provider=provider,
            identifier=str(identifier),
            verified=True,
        )
    )
    await session.flush()
    return user


async def list_active_products(session: AsyncSession) -> list[Product]:
    stmt = (
        select(Product)
        .where(Product.is_active.is_(True))
        .order_by(Product.created_at.desc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def get_user_orders(session: AsyncSession, *, user_id: str) -> list[Order]:
    stmt = (
        select(Order)
        .where((Order.buyer_id == user_id) | (Order.seller_id == user_id))
        .order_by(Order.created_at.desc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def enqueue_notification(telegram_id: str, text: str) -> None:
    """
    Enqueue an async Telegram notification via ARQ/Redis.
    Fails gracefully if Redis is unavailable (e.g. during unit tests).
    """
    try:
        from arq import create_pool
        from arq.connections import RedisSettings
        from core.config import settings

        pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
        try:
            await pool.enqueue_job("send_telegram_notification_job", telegram_id, text)
        finally:
            await pool.aclose()
    except Exception as exc:
        log.debug("Notification enqueue skipped (Redis unavailable): %s", exc)
