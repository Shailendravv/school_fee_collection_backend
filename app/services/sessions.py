"""Refresh-token storage. Callers own the transaction."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_token, new_refresh_token
from app.models.refresh_token import RefreshToken


async def issue(
    session: AsyncSession,
    *,
    user_id: int,
    ttl_days: int,
    ip: str | None,
    user_agent: str | None,
    family_id: uuid.UUID | None = None,
) -> tuple[str, RefreshToken]:
    token = new_refresh_token()
    row = RefreshToken(
        user_id=user_id,
        family_id=family_id or uuid.uuid4(),
        token_hash=hash_token(token),
        expires_at=datetime.now(UTC) + timedelta(days=ttl_days),
        ip_address=ip,
        user_agent=user_agent,
    )
    session.add(row)
    await session.flush()
    return token, row


async def find_for_update(session: AsyncSession, token: str) -> RefreshToken | None:
    statement = (
        select(RefreshToken).where(RefreshToken.token_hash == hash_token(token)).with_for_update()
    )
    return await session.scalar(statement)


async def revoke_family(session: AsyncSession, family_id: uuid.UUID) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=func.now())
    )


async def revoke_all(
    session: AsyncSession, user_id: int, keep_family: uuid.UUID | None = None
) -> None:
    statement = update(RefreshToken).where(
        RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
    )
    if keep_family is not None:
        statement = statement.where(RefreshToken.family_id != keep_family)
    await session.execute(statement.values(revoked_at=func.now()))
