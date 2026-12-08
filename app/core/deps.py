"""Authentication, role and CSRF dependencies. Every non-public route uses one of these."""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import get_session
from app.core.errors import AppError
from app.core.security import decode_access_token
from app.models.user import Role, User

bearer_scheme = HTTPBearer(auto_error=False)
SessionDep = Annotated[AsyncSession, Depends(get_session)]


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


SettingsDep = Annotated[Settings, Depends(get_app_settings)]


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    settings: SettingsDep,
    session: SessionDep,
) -> User:
    if credentials is None:
        raise AppError("UNAUTHENTICATED", "Please sign in.", 401)
    user_id = decode_access_token(credentials.credentials, settings.jwt_secret.get_secret_value())
    # Its own short transaction, so services can open theirs on the same session.
    async with session.begin():
        user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise AppError("ACCOUNT_INACTIVE", "This account is deactivated.", 403)
    return user


def require_roles(
    *roles: Role, during_password_change: bool = False
) -> Callable[[User], Awaitable[User]]:
    """Allow only these roles. A temporary password blocks everything not marked otherwise."""

    async def dependency(user: Annotated[User, Depends(get_current_user)]) -> User:
        if user.role not in roles:
            raise AppError("FORBIDDEN", "You don't have permission to do this.", 403)
        if user.must_change_password and not during_password_change:
            raise AppError("PASSWORD_CHANGE_REQUIRED", "Change your password to continue.", 403)
        return user

    return dependency


def require_csrf(request: Request, settings: SettingsDep) -> None:
    """For routes that act on the refresh cookie, which the browser sends on its own."""
    if (
        request.headers.get("origin") not in settings.cors_origin_list
        or request.headers.get("x-requested-with") != "eduledger"
    ):
        raise AppError("FORBIDDEN", "This request did not come from the application.", 403)


def client_ip(request: Request) -> str | None:
    """The direct peer. Behind the Next.js proxy this is the proxy, not the user, so it is
    recorded for audit only and no limit is keyed on it (docs/AUTHENTICATION.md)."""
    return request.client.host if request.client else None
