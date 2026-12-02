import datetime as dt
import logging
import os

import httpx
from arq import cron
from arq.connections import RedisSettings
from sqlalchemy import select

from core.checkout import release_unpaid_order
from core.config import settings
from core.db import AsyncSessionLocal
from core.escrow_machine import release_escrow_funds
from core.models import Order, OrderStatus
from core.ton_indexer import sync_pending_ton_orders

log = logging.getLogger("core.worker")


async def expire_pending_orders_job(ctx: dict) -> int:
    now = dt.datetime.now(dt.timezone.utc)
    expired_count = 0
    async with AsyncSessionLocal() as session:
        async with session.begin():
            stmt = select(Order.id).where(
                Order.status == OrderStatus.PENDING_PAYMENT,
                Order.expires_at.is_not(None),
                Order.expires_at <= now,
            )
            order_ids = (await session.execute(stmt)).scalars().all()
            for oid in order_ids:
                await release_unpaid_order(session, order_id=oid, target_status=OrderStatus.EXPIRED)
                expired_count += 1
    if expired_count:
        log.info("Expired %d unpaid pending orders", expired_count)
    return expired_count


async def auto_release_shipped_orders_job(ctx: dict) -> int:
    now = dt.datetime.now(dt.timezone.utc)
    released_count = 0
    async with AsyncSessionLocal() as session:
        async with session.begin():
            stmt = (
                select(Order)
                .where(
                    Order.status == OrderStatus.SHIPPED,
                    Order.auto_release_at.is_not(None),
                    Order.auto_release_at <= now,
                )
                .with_for_update()
            )
            orders = (await session.execute(stmt)).scalars().all()
            for order in orders:
                await release_escrow_funds(session, order)
                released_count += 1
    if released_count:
        log.info("Auto-released %d shipped orders", released_count)
    return released_count


async def send_telegram_notification_job(ctx: dict, telegram_id: str, text: str) -> bool:
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    if not bot_token or not telegram_id:
        return False
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(url, json={"chat_id": telegram_id, "text": text})
        return resp.is_success


async def sync_pending_ton_orders_job(ctx: dict) -> int:
    return await sync_pending_ton_orders()


class WorkerSettings:
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    functions = [
        expire_pending_orders_job,
        auto_release_shipped_orders_job,
        send_telegram_notification_job,
        sync_pending_ton_orders_job,
    ]
    cron_jobs = [
        cron(expire_pending_orders_job, minute={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55}),
        cron(auto_release_shipped_orders_job, hour={0, 6, 12, 18}, minute=0),
        cron(sync_pending_ton_orders_job, second=0),
    ]
