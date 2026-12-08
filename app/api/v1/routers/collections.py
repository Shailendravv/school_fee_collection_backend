from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header

from app.api.v1.params import Staff
from app.core.deps import SessionDep
from app.core.errors import AppError
from app.schemas.collections import CollectionCreate, CollectionRead
from app.schemas.common import Envelope
from app.services import billing, collections

router = APIRouter(prefix="/collections", tags=["collections"])


def _key(value: str | None) -> UUID:
    if value is None:
        raise AppError("MISSING_IDEMPOTENCY_KEY", "Send an Idempotency-Key header.", 400)
    try:
        return UUID(value)
    except ValueError as error:
        raise AppError("INVALID_IDEMPOTENCY_KEY", "The key must be a UUID.", 400) from error


@router.post("", status_code=201)
async def post_collection(
    body: CollectionCreate,
    session: SessionDep,
    actor: Staff,
    idempotency_key: Annotated[str | None, Header()] = None,
) -> Envelope[CollectionRead]:
    result = await collections.post_collection(
        session, actor, _key(idempotency_key), body, billing.today_in_india()
    )
    return Envelope(data=result)
