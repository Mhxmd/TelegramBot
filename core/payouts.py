import logging
import os

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import stripe

from core.models import Order, UserIdentity

log = logging.getLogger("core.payouts")


async def disburse_seller_fiat_payout(session: AsyncSession, order: Order) -> str | None:
    """
    When an order completes on a fiat rail (Stripe), transfer funds to the seller's
    connected Stripe Express/Custom account if configured.
    """
    if order.payment_rail != "stripe":
        return None

    secret_key = os.getenv("STRIPE_SECRET_KEY", "").strip()
    if not secret_key:
        return None

    ident = (
        await session.execute(
            select(UserIdentity).where(
                UserIdentity.user_id == order.seller_id,
                UserIdentity.provider == "stripe_connect",
                UserIdentity.verified.is_(True),
            )
        )
    ).scalar_one_or_none()
    if ident is None:
        return None

    stripe.api_key = secret_key
    transfer = stripe.Transfer.create(
        amount=int(order.total_minor),
        currency=order.currency.lower(),
        destination=ident.identifier,
        transfer_group=order.order_code,
    )
    log.info("Disbursed Stripe Connect payout %s for %s", transfer.id, order.order_code)
    return transfer.id
