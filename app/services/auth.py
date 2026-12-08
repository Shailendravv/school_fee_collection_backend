"""Staff sign-in, refresh rotation, sign-out and password change.

Where a refusal must still leave a trace (a failed login, a replayed token), the error is
raised after the transaction commits.
"""

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.config import Settings
from app.core.errors import AppError
from app.models.audit_log import AuditLog
from app.models.user import STAFF_ROLES, User
from app.services import audit, sessions

MAX_FAILURES = 5
FAILURE_WINDOW = timedelta(minutes=15)


@dataclass
class Client:
    ip: str | None
    user_agent: str | None


@dataclass
class IssuedSession:
    user: User
    access_token: str
    refresh_token: str


def _inactive() -> AppError:
    return AppError("ACCOUNT_INACTIVE", "This account is deactivated.", 403)


def _signed_out() -> AppError:
    return AppError("UNAUTHENTICATED", "Please sign in.", 401)


def _mask(email: str) -> str:
    name, _, domain = email.partition("@")
    return f"{name[:2]}***@{domain}" if domain else f"{name[:2]}***"


def _access_token(user: User, settings: Settings) -> str:
    return security.create_access_token(
        user.id,
        user.role.value,
        settings.jwt_secret.get_secret_value(),
        settings.access_token_ttl_min,
    )


async def _check_rate_limit(session: AsyncSession, login_hash: str) -> None:
    # One attempt at a time per email, so parallel guesses cannot all pass the count.
    await session.execute(select(func.pg_advisory_xact_lock(func.hashtext(login_hash))))
    statement = select(func.count(), func.min(AuditLog.created_at), func.now()).where(
        AuditLog.action == "auth.login_failed",
        AuditLog.new_value["login_hash"].astext == login_hash,
        AuditLog.created_at > func.now() - FAILURE_WINDOW,
    )
    failures, oldest, now = (await session.execute(statement)).one()
    if failures >= MAX_FAILURES:
        retry_after = max(1, math.ceil((oldest + FAILURE_WINDOW - now).total_seconds()))
        raise AppError(
            "TOO_MANY_ATTEMPTS",
            "Too many attempts. Try again later.",
            429,
            headers={"Retry-After": str(retry_after)},
        )


async def login(
    session: AsyncSession, settings: Settings, email: str, password: str, client: Client
) -> IssuedSession:
    email = email.strip().lower()
    login_hash = security.hash_token(email)
    refusal: AppError | None = None
    issued: IssuedSession | None = None

    async with session.begin():
        await _check_rate_limit(session, login_hash)
        user = await session.scalar(
            select(User).where(User.email == email, User.role.in_(STAFF_ROLES))
        )
        stored_hash = user.password_hash if user else None
        if not await security.verify_password(stored_hash, password) or user is None:
            audit.record(
                session,
                user_id=user.id if user else None,
                action="auth.login_failed",
                entity_type="auth",
                new={"login_hash": login_hash, "email": _mask(email)},
                ip=client.ip,
            )
            refusal = AppError("INVALID_CREDENTIALS", "Email or password is incorrect.", 401)
        elif not user.is_active:
            refusal = _inactive()
        else:
            if stored_hash and security.needs_rehash(stored_hash):
                user.password_hash = await security.hash_password(password)
            token, _ = await sessions.issue(
                session,
                user_id=user.id,
                ttl_days=settings.refresh_token_ttl_days,
                ip=client.ip,
                user_agent=client.user_agent,
            )
            audit.record(
                session,
                user_id=user.id,
                action="auth.login",
                entity_type="user",
                entity_id=user.id,
                ip=client.ip,
            )
            issued = IssuedSession(user, _access_token(user, settings), token)

    if issued is None:
        raise refusal or _signed_out()
    return issued


async def refresh(
    session: AsyncSession, settings: Settings, token: str | None, client: Client
) -> IssuedSession:
    if not token:
        raise _signed_out()
    refusal = _signed_out()
    issued: IssuedSession | None = None

    async with session.begin():
        current = await sessions.find_for_update(session, token)
        if current is None:
            pass
        elif current.revoked_at is not None:
            # A used token coming back means a copy exists somewhere: end every rotation of it.
            await sessions.revoke_family(session, current.family_id)
            audit.record(
                session,
                user_id=current.user_id,
                action="auth.refresh_reuse",
                entity_type="user",
                entity_id=current.user_id,
                ip=client.ip,
            )
        elif current.expires_at > datetime.now(UTC):
            user = await session.get(User, current.user_id)
            if user is None or not user.is_active:
                refusal = _inactive()
            else:
                new_token, replacement = await sessions.issue(
                    session,
                    user_id=user.id,
                    ttl_days=settings.refresh_token_ttl_days,
                    ip=client.ip,
                    user_agent=client.user_agent,
                    family_id=current.family_id,
                )
                current.revoked_at = datetime.now(UTC)
                current.replaced_by = replacement.id
                issued = IssuedSession(user, _access_token(user, settings), new_token)

    if issued is None:
        raise refusal
    return issued


async def change_password(
    session: AsyncSession,
    user: User,
    current_password: str,
    new_password: str,
    token: str | None,
    client: Client,
) -> None:
    login_hash = security.hash_token((user.email or "").lower())
    refusal: AppError | None = None

    async with session.begin():
        # Guesses here count towards the same limit as guesses at the login screen.
        await _check_rate_limit(session, login_hash)
        account = await session.get(User, user.id, with_for_update=True, populate_existing=True)
        stored_hash = account.password_hash if account else None
        if not await security.verify_password(stored_hash, current_password) or account is None:
            audit.record(
                session,
                user_id=user.id,
                action="auth.login_failed",
                entity_type="auth",
                new={"login_hash": login_hash, "via": "password_change"},
                ip=client.ip,
            )
            refusal = AppError(
                "INVALID_CURRENT_PASSWORD", "The current password is incorrect.", 422
            )
        else:
            security.check_password_policy(new_password)
            if new_password == current_password:
                raise AppError("PASSWORD_UNCHANGED", "Choose a different password.", 422)
            account.password_hash = await security.hash_password(new_password)
            account.must_change_password = False
            current = await sessions.find_for_update(session, token) if token else None
            keep = current.family_id if current and current.user_id == user.id else None
            await sessions.revoke_all(session, user.id, keep_family=keep)
            audit.record(
                session,
                user_id=user.id,
                action="auth.password_changed",
                entity_type="user",
                entity_id=user.id,
                ip=client.ip,
            )

    if refusal is not None:
        raise refusal


async def logout(session: AsyncSession, user: User, token: str | None, client: Client) -> None:
    async with session.begin():
        current = await sessions.find_for_update(session, token) if token else None
        if current is not None and current.user_id == user.id:
            await sessions.revoke_family(session, current.family_id)
        audit.record(
            session,
            user_id=user.id,
            action="auth.logout",
            entity_type="user",
            entity_id=user.id,
            ip=client.ip,
        )
