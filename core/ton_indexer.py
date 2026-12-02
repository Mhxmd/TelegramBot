import logging
from sqlalchemy import select

from core.chain_adapter import TONEscrowProvider, sgd_minor_to_nanoton
from core.checkout import confirm_order_payment
from core.config import settings
from core.db import AsyncSessionLocal
from core.models import Order, OrderStatus

log = logging.getLogger("core.ton_indexer")


async def sync_pending_ton_orders() -> int:
    """
    Poll TON Center v3 for pending TON escrow orders and lock escrow once confirmed on-chain.
    """
    if not settings.ton_escrow_contract:
        return 0

    provider = TONEscrowProvider(settings.ton_escrow_contract)
    confirmed = 0

    async with AsyncSessionLocal() as session:
        async with session.begin():
            stmt = select(Order).where(
                Order.payment_rail == "ton",
                Order.status == OrderStatus.PENDING_PAYMENT,
            )
            pending_orders = (await session.execute(stmt)).scalars().all()
            for order in pending_orders:
                expected_nanotons = sgd_minor_to_nanoton(order.total_minor)
                ok = await provider.verify_deposit_tx(
                    tx_hash=order.tx_hash or "",
                    expected_order_code=order.order_code,
                    expected_minor=expected_nanotons,
                )
                if ok:
                    await confirm_order_payment(session, order_id=order.id, tx_hash=order.tx_hash)
                    confirmed += 1
                    log.info("TON deposit confirmed on-chain for %s", order.order_code)
    return confirmed
