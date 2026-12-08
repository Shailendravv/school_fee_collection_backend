"""Staff accounts. Users are deactivated, never deleted."""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.errors import AppError
from app.models.user import STAFF_ROLES, Role, User
from app.schemas.users import UserCreate, UserUpdate
from app.services import audit, sessions


def _email_taken() -> AppError:
    return AppError("EMAIL_TAKEN", "Another account already uses this email.", 409)


def _snapshot(user: User) -> dict[str, Any]:
    return {
        "full_name": user.full_name,
        "email": user.email,
        "role": user.role.value,
        "is_active": user.is_active,
    }


async def list_staff(session: AsyncSession, page: int, page_size: int) -> tuple[list[User], int]:
    staff = User.role.in_(STAFF_ROLES)
    async with session.begin():
        total = await session.scalar(select(func.count()).select_from(User).where(staff))
        rows = await session.scalars(
            select(User)
            .where(staff)
            .order_by(User.id)
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        return list(rows), total or 0


async def create_user(
    session: AsyncSession, actor_id: int | None, data: UserCreate, ip: str | None = None
) -> tuple[User, str]:
    password = security.generate_temporary_password()
    user = User(
        full_name=data.full_name,
        email=data.email,
        role=Role(data.role),
        password_hash=await security.hash_password(password),
        must_change_password=True,
        is_active=True,
    )
    try:
        async with session.begin():
            session.add(user)
            await session.flush()
            audit.record(
                session,
                user_id=actor_id,
                action="user.created",
                entity_type="user",
                entity_id=user.id,
                new=_snapshot(user),
                ip=ip,
            )
    except IntegrityError as error:
        if "users_email_key" in str(error.orig):
            raise _email_taken() from error
        raise
    return user, password


def _check_admin_remains(
    actor_id: int, target: User, data: UserUpdate, admin_ids: list[int]
) -> None:
    deactivating = data.is_active is False
    if deactivating and target.id == actor_id:
        raise AppError("CANNOT_DEACTIVATE_SELF", "You can't deactivate your own account.", 422)
    losing_admin = deactivating or (data.role is not None and data.role != Role.ADMIN)
    if losing_admin and admin_ids == [target.id]:
        raise AppError("LAST_ADMIN", "At least one active admin is required.", 422)


async def update_user(
    session: AsyncSession, actor_id: int, user_id: int, data: UserUpdate, ip: str | None = None
) -> tuple[User, str | None]:
    password = security.generate_temporary_password() if data.reset_password else None
    password_hash = await security.hash_password(password) if password else None
    try:
        async with session.begin():
            # Lock the admins first, so two admins cannot demote each other at the same moment.
            admin_ids = list(
                await session.scalars(
                    select(User.id)
                    .where(User.role == Role.ADMIN, User.is_active)
                    .order_by(User.id)
                    .with_for_update()
                )
            )
            user = await session.get(User, user_id, with_for_update=True, populate_existing=True)
            if user is None or user.role not in STAFF_ROLES:
                raise AppError("NOT_FOUND", "Not found.", 404)
            _check_admin_remains(actor_id, user, data, admin_ids)

            before = _snapshot(user)
            if data.full_name is not None:
                user.full_name = data.full_name
            if data.email is not None:
                user.email = data.email
            if data.role is not None:
                user.role = Role(data.role)
            if data.is_active is not None:
                user.is_active = data.is_active
            if password_hash is not None:
                user.password_hash = password_hash
                user.must_change_password = True
            after = _snapshot(user)

            actions = []
            if after["role"] != before["role"]:
                actions.append("user.role_changed")
            if after["is_active"] != before["is_active"]:
                actions.append("user.reactivated" if user.is_active else "user.deactivated")
            if password_hash is not None:
                actions.append("user.password_reset")
            if (after["full_name"], after["email"]) != (before["full_name"], before["email"]):
                actions.append("user.updated")
            if {"user.role_changed", "user.deactivated", "user.password_reset"} & set(actions):
                await sessions.revoke_all(session, user.id)
            for action in actions:
                audit.record(
                    session,
                    user_id=actor_id,
                    action=action,
                    entity_type="user",
                    entity_id=user.id,
                    old=before,
                    new=after,
                    ip=ip,
                )
    except IntegrityError as error:
        if "users_email_key" in str(error.orig):
            raise _email_taken() from error
        raise
    return user, password
