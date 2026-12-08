"""Role shortcuts and query parameters shared by routers."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Query
from pydantic import BaseModel

from app.core.deps import require_roles
from app.models.user import STAFF_ROLES, Role, User
from app.schemas.common import PagedEnvelope, PageMeta

Staff = Annotated[User, Depends(require_roles(*STAFF_ROLES))]
Accounts = Annotated[User, Depends(require_roles(Role.ACCOUNTANT, Role.ADMIN))]
AdminOnly = Annotated[User, Depends(require_roles(Role.ADMIN))]
# Services limit parents to their own children.
StaffOrParent = Annotated[User, Depends(require_roles(*Role))]


@dataclass
class Page:
    number: int
    size: int


def page_params(
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page:
    return Page(page, page_size)


Paging = Annotated[Page, Depends(page_params)]


def paged[T: BaseModel](
    schema: type[T], rows: Sequence[object], total: int, page: Page
) -> PagedEnvelope[T]:
    return PagedEnvelope(
        data=[schema.model_validate(row, from_attributes=True) for row in rows],
        meta=PageMeta(page=page.number, page_size=page.size, total=total),
    )
