from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Request, Response

from app.core.config import Settings
from app.core.deps import (
    SessionDep,
    SettingsDep,
    client_ip,
    require_csrf,
    require_roles,
)
from app.models.user import STAFF_ROLES, Role, User
from app.schemas.auth import LoginRequest, TokenRead, UserRead
from app.schemas.common import Envelope
from app.schemas.users import PasswordChange
from app.services import auth

router = APIRouter(prefix="/auth", tags=["auth"])

COOKIE_NAME = "el_refresh"
COOKIE_PATH = "/api/v1/auth"
RefreshCookie = Annotated[str | None, Cookie(alias=COOKIE_NAME)]
AnyUser = Annotated[User, Depends(require_roles(*Role, during_password_change=True))]
StaffUser = Annotated[User, Depends(require_roles(*STAFF_ROLES, during_password_change=True))]


def _client(request: Request) -> auth.Client:
    return auth.Client(ip=client_ip(request), user_agent=request.headers.get("user-agent"))


def _signed_in(
    response: Response, settings: Settings, issued: auth.IssuedSession
) -> Envelope[TokenRead]:
    response.set_cookie(
        COOKIE_NAME,
        issued.refresh_token,
        max_age=settings.refresh_token_ttl_days * 24 * 60 * 60,
        path=COOKIE_PATH,
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"
    return Envelope(
        data=TokenRead(
            access_token=issued.access_token,
            expires_in=settings.access_token_ttl_min * 60,
            user=UserRead.model_validate(issued.user),
        )
    )


@router.post("/login")
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    settings: SettingsDep,
    session: SessionDep,
) -> Envelope[TokenRead]:
    """Public: staff sign-in with email and password."""
    issued = await auth.login(session, settings, body.email, body.password, _client(request))
    return _signed_in(response, settings, issued)


@router.post("/refresh", dependencies=[Depends(require_csrf)])
async def refresh(
    request: Request,
    response: Response,
    settings: SettingsDep,
    session: SessionDep,
    token: RefreshCookie = None,
) -> Envelope[TokenRead]:
    """Public: the refresh cookie is the credential."""
    issued = await auth.refresh(session, settings, token, _client(request))
    return _signed_in(response, settings, issued)


@router.post("/logout", status_code=204, dependencies=[Depends(require_csrf)])
async def logout(
    request: Request,
    response: Response,
    settings: SettingsDep,
    session: SessionDep,
    user: AnyUser,
    token: RefreshCookie = None,
) -> None:
    await auth.logout(session, user, token, _client(request))
    response.delete_cookie(
        COOKIE_NAME,
        path=COOKIE_PATH,
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )


@router.post("/password", status_code=204)
async def change_password(
    body: PasswordChange,
    request: Request,
    session: SessionDep,
    user: StaffUser,
    token: RefreshCookie = None,
) -> None:
    await auth.change_password(
        session, user, body.current_password, body.new_password, token, _client(request)
    )
