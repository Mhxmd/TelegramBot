from dataclasses import dataclass
import uuid

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.models import Account, LedgerDirection, LedgerEntry


class LedgerBalanceError(ValueError):
    """Raised when a ledger transaction is unbalanced or invalid."""


@dataclass(frozen=True)
class Posting:
    account_code: str
    direction: LedgerDirection
    amount_minor: int
    account_type: str = "liability"
    owner_user_id: str | None = None


async def get_or_create_account(
    session: AsyncSession,
    *,
    code: str,
    currency: str,
    account_type: str = "liability",
    owner_user_id: str | None = None,
) -> Account:
    stmt = select(Account).where(Account.code == code)
    account = (await session.execute(stmt)).scalar_one_or_none()
    if account is not None:
        return account

    account = Account(
        code=code,
        owner_user_id=owner_user_id,
        account_type=account_type,
        currency=currency,
    )
    session.add(account)
    await session.flush()
    return account


async def post_transaction(
    session: AsyncSession,
    *,
    currency: str,
    reference_type: str,
    reference_id: str,
    postings: list[Posting],
    metadata: dict | None = None,
) -> str:
    """
    Append an atomic, balanced double-entry transaction.
    Enforces SUM(DEBIT) == SUM(CREDIT) and positive minor-unit amounts.
    """
    if len(postings) < 2:
        raise LedgerBalanceError("A double-entry transaction requires at least 2 postings.")

    total_debit = 0
    total_credit = 0
    for p in postings:
        if p.amount_minor <= 0:
            raise LedgerBalanceError("Posting amount_minor must be > 0.")
        if p.direction == LedgerDirection.DEBIT:
            total_debit += p.amount_minor
        else:
            total_credit += p.amount_minor

    if total_debit != total_credit:
        raise LedgerBalanceError(
            f"Unbalanced transaction: debits={total_debit} != credits={total_credit}"
        )

    tx_group_id = str(uuid.uuid4())
    for p in postings:
        account = await get_or_create_account(
            session,
            code=p.account_code,
            currency=currency,
            account_type=p.account_type,
            owner_user_id=p.owner_user_id,
        )
        session.add(
            LedgerEntry(
                tx_group_id=tx_group_id,
                account_id=account.id,
                direction=p.direction,
                amount_minor=p.amount_minor,
                currency=currency,
                reference_type=reference_type,
                reference_id=reference_id,
                metadata_json=metadata,
            )
        )
    await session.flush()
    return tx_group_id


async def get_account_balance(session: AsyncSession, account_code: str) -> int:
    """
    Compute net balance (CREDITS - DEBITS) in minor units from append-only entries.
    """
    stmt = (
        select(
            func.coalesce(
                func.sum(
                    case(
                        (LedgerEntry.direction == LedgerDirection.CREDIT, LedgerEntry.amount_minor),
                        else_=-LedgerEntry.amount_minor,
                    )
                ),
                0,
            )
        )
        .select_from(LedgerEntry)
        .join(Account, Account.id == LedgerEntry.account_id)
        .where(Account.code == account_code)
    )
    result = (await session.execute(stmt)).scalar_one()
    return int(result or 0)
