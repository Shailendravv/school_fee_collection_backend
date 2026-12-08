from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response

from app.core.deps import SessionDep, client_ip, require_roles
from app.models.user import Role, User
from app.schemas.common import Envelope, PagedEnvelope, PageMeta
from app.schemas.users import StaffRead, StaffWithPassword, UserCreate, UserUpdate
from app.services import users

router = APIRouter(prefix="/users", tags=["users"])

Admin = Annotated[User, Depends(require_roles(Role.ADMIN))]


def _with_password(
    response: Response, user: User, password: str | None
) -> Envelope[StaffWithPassword]:
    response.headers["Cache-Control"] = "no-store"
    return Envelope(
        data=StaffWithPassword(user=StaffRead.model_validate(user), temporary_password=password)
    )


@router.get("")
async def list_users(
    session: SessionDep,
    _: Admin,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> PagedEnvelope[StaffRead]:
    rows, total = await users.list_staff(session, page, page_size)
    return PagedEnvelope(
        data=[StaffRead.model_validate(row) for row in rows],
        meta=PageMeta(page=page, page_size=page_size, total=total),
    )


@router.post("", status_code=201)
async def create_user(
    body: UserCreate, request: Request, response: Response, session: SessionDep, actor: Admin
) -> Envelope[StaffWithPassword]:
    user, password = await users.create_user(session, actor.id, body, client_ip(request))
    return _with_password(response, user, password)


@router.patch("/{user_id}")
async def update_user(
    user_id: int,
    body: UserUpdate,
    request: Request,
    response: Response,
    session: SessionDep,
    actor: Admin,
) -> Envelope[StaffWithPassword]:
    user, password = await users.update_user(session, actor.id, user_id, body, client_ip(request))
    return _with_password(response, user, password)
