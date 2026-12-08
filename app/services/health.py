import logging

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError

logger = logging.getLogger("eduledger")


async def check_database(session: AsyncSession) -> None:
    try:
        await session.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError) as exc:
        logger.warning("health_database_check_failed error=%s", type(exc).__name__)
        raise AppError("DATABASE_UNAVAILABLE", "The database is not reachable.", 503) from exc
