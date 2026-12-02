import asyncio
import pytest

from core.aml import AmlBlockedError
from core.checkout import (
    CheckoutItem,
    InsufficientStockError,
    confirm_order_payment,
    create_order_with_lock,
    release_unpaid_order,
)
from core.escrow_machine import (
    InvalidTransitionError,
    escrow_account_code,
    mark_shipped,
    open_dispute,
    release_escrow_funds,
    resolve_dispute,
    user_available_account_code,
)
from core.idempotency import IdempotencyConflictError, claim_webhook_event
from core.ledger import LedgerBalanceError, Posting, get_account_balance, post_transaction
from core.models import LedgerDirection, OrderStatus, Product, User


async def _seed_buyer_seller_product(session, *, stock: int = 5, price_minor: int = 2500):
    buyer = User(role="buyer")
    seller = User(role="seller")
    session.add_all([buyer, seller])
    await session.flush()

    product = Product(
        sku="SKU-TEST-1",
        seller_id=seller.id,
        title="Test Mechanical Keyboard",
        price_minor=price_minor,
        currency="SGD",
        stock=stock,
        reserved_stock=0,
    )
    session.add(product)
    await session.flush()
    return buyer, seller, product


@pytest.mark.asyncio
async def test_ledger_rejects_unbalanced_transaction(db_session):
    with pytest.raises(LedgerBalanceError):
        await post_transaction(
            db_session,
            currency="SGD",
            reference_type="test",
            reference_id="1",
            postings=[
                Posting("external:stripe:SGD", LedgerDirection.DEBIT, 1000, "asset"),
                Posting("escrow:order:1:SGD", LedgerDirection.CREDIT, 900, "escrow"),
            ],
        )


@pytest.mark.asyncio
async def test_escrow_full_lifecycle_and_balances(db_session):
    buyer, seller, _ = await _seed_buyer_seller_product(db_session, stock=3, price_minor=2000)

    order = await create_order_with_lock(
        db_session,
        buyer_id=buyer.id,
        items=[CheckoutItem(sku="SKU-TEST-1", qty=2)],
        payment_rail="stripe",
    )
    assert order.status == OrderStatus.PENDING_PAYMENT
    assert order.total_minor == 4000

    await confirm_order_payment(db_session, order_id=order.id, tx_hash="pi_test_123")
    assert order.status == OrderStatus.ESCROW_LOCKED
    assert await get_account_balance(db_session, escrow_account_code(order.id, "SGD")) == 4000

    await mark_shipped(db_session, order, tracking_number="TRACK123")
    assert order.status == OrderStatus.SHIPPED

    await release_escrow_funds(db_session, order)
    assert order.status == OrderStatus.COMPLETED
    assert await get_account_balance(db_session, escrow_account_code(order.id, "SGD")) == 0
    assert await get_account_balance(db_session, user_available_account_code(seller.id, "SGD")) == 4000


@pytest.mark.asyncio
async def test_dispute_partial_refund_split(db_session):
    buyer, seller, _ = await _seed_buyer_seller_product(db_session, stock=2, price_minor=5000)
    order = await create_order_with_lock(
        db_session,
        buyer_id=buyer.id,
        items=[CheckoutItem(sku="SKU-TEST-1", qty=1)],
        payment_rail="ton",
    )
    await confirm_order_payment(db_session, order_id=order.id, tx_hash="ton_tx_abc")
    await open_dispute(db_session, order, reason="Item arrived slightly damaged")

    await resolve_dispute(db_session, order, refund_minor=2000)
    assert order.status == OrderStatus.PARTIAL_REFUND
    assert await get_account_balance(db_session, escrow_account_code(order.id, "SGD")) == 0
    assert await get_account_balance(db_session, user_available_account_code(buyer.id, "SGD")) == 2000
    assert await get_account_balance(db_session, user_available_account_code(seller.id, "SGD")) == 3000


@pytest.mark.asyncio
async def test_invalid_state_transition_rejected(db_session):
    buyer, _, _ = await _seed_buyer_seller_product(db_session, stock=2, price_minor=1000)
    order = await create_order_with_lock(
        db_session,
        buyer_id=buyer.id,
        items=[CheckoutItem(sku="SKU-TEST-1", qty=1)],
        payment_rail="hitpay",
    )
    await release_unpaid_order(db_session, order_id=order.id, target_status=OrderStatus.CANCELLED)

    with pytest.raises(InvalidTransitionError):
        await confirm_order_payment(db_session, order_id=order.id)


@pytest.mark.asyncio
async def test_concurrent_checkout_last_unit(session_factory):
    async with session_factory() as setup_session:
        async with setup_session.begin():
            buyer1 = User(role="buyer")
            buyer2 = User(role="buyer")
            seller = User(role="seller")
            setup_session.add_all([buyer1, buyer2, seller])
            await setup_session.flush()
            setup_session.add(
                Product(
                    sku="SKU-LAST-1",
                    seller_id=seller.id,
                    title="Limited Drop",
                    price_minor=10000,
                    currency="SGD",
                    stock=1,
                    reserved_stock=0,
                )
            )
        b1_id, b2_id = buyer1.id, buyer2.id

    async def attempt_buy(uid: str):
        async with session_factory() as s:
            async with s.begin():
                return await create_order_with_lock(
                    s,
                    buyer_id=uid,
                    items=[CheckoutItem(sku="SKU-LAST-1", qty=1)],
                    payment_rail="stripe",
                )

    results = await asyncio.gather(
        attempt_buy(b1_id),
        attempt_buy(b2_id),
        return_exceptions=True,
    )
    successes = [r for r in results if not isinstance(r, Exception)]
    failures = [r for r in results if isinstance(r, InsufficientStockError)]
    assert len(successes) == 1
    assert len(failures) == 1


@pytest.mark.asyncio
async def test_idempotency_checkout_and_webhook_dedup(db_session):
    buyer, _, _ = await _seed_buyer_seller_product(db_session, stock=5, price_minor=1500)

    o1 = await create_order_with_lock(
        db_session,
        buyer_id=buyer.id,
        items=[CheckoutItem(sku="SKU-TEST-1", qty=1)],
        payment_rail="stripe",
        idempotency_key="idem-key-1",
    )
    o2 = await create_order_with_lock(
        db_session,
        buyer_id=buyer.id,
        items=[CheckoutItem(sku="SKU-TEST-1", qty=1)],
        payment_rail="stripe",
        idempotency_key="idem-key-1",
    )
    assert o1.id == o2.id

    with pytest.raises(IdempotencyConflictError):
        await create_order_with_lock(
            db_session,
            buyer_id=buyer.id,
            items=[CheckoutItem(sku="SKU-TEST-1", qty=2)],
            payment_rail="stripe",
            idempotency_key="idem-key-1",
        )

    assert await claim_webhook_event(
        db_session, provider="stripe", event_id="evt_123", payload={"type": "ok"}
    )
    assert not await claim_webhook_event(
        db_session, provider="stripe", event_id="evt_123", payload={"type": "ok"}
    )


@pytest.mark.asyncio
async def test_aml_daily_volume_blocks_excessive_spend(db_session):
    buyer, _, _ = await _seed_buyer_seller_product(db_session, stock=10, price_minor=300000)

    await create_order_with_lock(
        db_session,
        buyer_id=buyer.id,
        items=[CheckoutItem(sku="SKU-TEST-1", qty=1)],
        payment_rail="hitpay",
    )
    with pytest.raises(AmlBlockedError):
        await create_order_with_lock(
            db_session,
            buyer_id=buyer.id,
            items=[CheckoutItem(sku="SKU-TEST-1", qty=1)],
            payment_rail="hitpay",
        )
