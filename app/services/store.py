"""Small database helpers shared by services."""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

from sqlalchemy import Select, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError


def not_found() -> AppError:
    return AppError("NOT_FOUND", "Not found.", 404)


def unknown_reference(what: str) -> AppError:
    return AppError("UNKNOWN_REFERENCE", f"That {what} does not exist.", 422)


@asynccontextmanager
async def transaction(
    session: AsyncSession, conflicts: dict[str, AppError] | None = None
) -> AsyncIterator[None]:
    """One transaction; a broken unique constraint becomes the matching 409."""
    try:
        async with session.begin():
            yield
    except IntegrityError as error:
        name = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        if conflicts and name in conflicts:
            raise conflicts[name] from error
        raise


async def paginate[T](
    session: AsyncSession, statement: Select[T], page: int, page_size: int
) -> tuple[Sequence[T], int]:
    counted = select(func.count()).select_from(statement.order_by(None).subquery())
    total = await session.scalar(counted)
    rows = await session.scalars(statement.limit(page_size).offset((page - 1) * page_size))
    return rows.all(), total or 0
