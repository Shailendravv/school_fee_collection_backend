"""Replay protection for requests that take money.

The key is claimed first, inside the same transaction as the work. A second request with the
same key waits on that row until the first commits, then gets its answer. If the first fails,
the claim is rolled back with it and the key can be used again.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.ledger import IdempotencyKey


async def claim(
    session: AsyncSession, key: UUID, user_id: int, request_hash: str
) -> dict[str, Any] | None:
    """None if the key is new; otherwise the answer already given for this same request."""
    claimed = await session.scalar(
        insert(IdempotencyKey)
        .values(key=key, user_id=user_id, request_hash=request_hash)
        .on_conflict_do_nothing()
        .returning(IdempotencyKey.key)
    )
    if claimed is not None:
        return None
    existing = await session.get_one(IdempotencyKey, key)
    own = existing.user_id == user_id
    if own and existing.request_hash == request_hash and existing.response_body is not None:
        return existing.response_body
    receipt = (existing.response_body or {}).get("receipt_no") if own else None
    raise AppError(
        "IDEMPOTENCY_KEY_REUSED",
        "This checkout was already used for a payment. Check the dues before paying again.",
        409,
        details={"receipt_no": receipt} if receipt else None,
    )


async def complete(session: AsyncSession, key: UUID, response_body: dict[str, Any]) -> None:
    await session.execute(
        update(IdempotencyKey).where(IdempotencyKey.key == key).values(response_body=response_body)
    )
