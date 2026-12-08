from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.deps import require_roles
from app.models.user import Role, User
from app.schemas.auth import UserRead
from app.schemas.common import Envelope

router = APIRouter(tags=["me"])


@router.get("/me")
async def me(
    user: Annotated[User, Depends(require_roles(*Role, during_password_change=True))],
) -> Envelope[UserRead]:
    return Envelope(data=UserRead.model_validate(user))
