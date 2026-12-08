from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.schemas.common import Envelope
from app.schemas.health import HealthRead
from app.services.health import check_database

router = APIRouter(tags=["health"])


@router.get("/health")
async def health(
    request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> Envelope[HealthRead]:
    """Public: liveness plus a database round trip."""
    await check_database(session)
    version = request.app.state.settings.app_version
    return Envelope(data=HealthRead(status="ok", db="ok", version=version))
