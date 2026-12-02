import hashlib
import json

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.models import IdempotencyKey, WebhookEvent


class IdempotencyConflictError(ValueError):
    """Raised when the same idempotency key is reused with a different payload."""


def hash_request(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def get_idempotent_response(
    session: AsyncSession,
    *,
    scope: str,
    key: str,
    request_hash: str,
) -> dict | None:
    stmt = select(IdempotencyKey).where(
        IdempotencyKey.scope == scope,
        IdempotencyKey.key == key,
    )
    existing = (await session.execute(stmt)).scalar_one_or_none()
    if existing is None:
        return None
    if existing.request_hash != request_hash:
        raise IdempotencyConflictError(
            f"Idempotency key '{key}' already used with a different request payload."
        )
    return existing.response_json


async def store_idempotent_response(
    session: AsyncSession,
    *,
    scope: str,
    key: str,
    request_hash: str,
    response_json: dict,
    status_code: int = 200,
) -> None:
    session.add(
        IdempotencyKey(
            scope=scope,
            key=key,
            request_hash=request_hash,
            status_code=status_code,
            response_json=response_json,
        )
    )
    await session.flush()


async def claim_webhook_event(
    session: AsyncSession,
    *,
    provider: str,
    event_id: str,
    payload: dict,
) -> bool:
    """
    Returns True if this webhook event is new and claimed for processing,
    or False if it was already processed (idempotent duplicate).
    """
    try:
        async with session.begin_nested():
            session.add(
                WebhookEvent(
                    provider=provider,
                    event_id=event_id,
                    payload_json=payload,
                )
            )
            await session.flush()
        return True
    except IntegrityError:
        return False
