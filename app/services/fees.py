"""Academic years, classes, fee heads and fee structures. Nothing here is ever deleted."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.base import Base
from app.models.fees import (
    FEE_STRUCTURE_UNIQUE,
    AcademicYear,
    FeeHead,
    FeeStructure,
    Frequency,
    SchoolClass,
)
from app.models.invoice import StudentInvoice, StudentInvoiceLine
from app.schemas.fees import (
    AcademicYearCreate,
    AcademicYearRead,
    AcademicYearUpdate,
    ClassCreate,
    ClassRead,
    ClassUpdate,
    FeeHeadCreate,
    FeeHeadRead,
    FeeHeadUpdate,
    FeeStructureCreate,
    FeeStructureRead,
    FeeStructureUpdate,
    Output,
)
from app.services import audit
from app.services.store import not_found, paginate, transaction, unknown_reference

YEAR_EXISTS = {
    "academic_years_label_key": AppError(
        "ACADEMIC_YEAR_EXISTS", "That academic year already exists.", 409
    )
}
CLASS_EXISTS = {
    "classes_name_key": AppError("CLASS_EXISTS", "A class with that name already exists.", 409)
}
HEAD_EXISTS = {
    "fee_heads_name_key": AppError(
        "FEE_HEAD_EXISTS", "A fee head with that name already exists.", 409
    )
}
STRUCTURE_EXISTS = {
    FEE_STRUCTURE_UNIQUE: AppError(
        "FEE_STRUCTURE_EXISTS",
        "A structure for this class, category and fee head already exists.",
        409,
    )
}


def _snapshot(schema: type[Output], row: Base) -> dict[str, Any]:
    return schema.model_validate(row).model_dump(mode="json")


def _record(
    session: AsyncSession,
    actor_id: int | None,
    entity: str,
    verb: str,
    entity_id: int,
    old: dict[str, Any] | None,
    new: dict[str, Any],
) -> None:
    audit.record(
        session,
        user_id=actor_id,
        action=f"{entity}.{verb}",
        entity_type=entity,
        entity_id=entity_id,
        old=old,
        new=new,
    )


async def _locked[T: Base](session: AsyncSession, model: type[T], row_id: int) -> T:
    row = await session.get(model, row_id, with_for_update=True, populate_existing=True)
    if row is None:
        raise not_found()
    return row


async def list_years(
    session: AsyncSession, page: int, page_size: int
) -> tuple[Sequence[AcademicYear], int]:
    async with session.begin():
        statement = select(AcademicYear).order_by(AcademicYear.starts_on.desc())
        return await paginate(session, statement, page, page_size)


async def create_year(
    session: AsyncSession, actor_id: int | None, data: AcademicYearCreate
) -> AcademicYear:
    year = AcademicYear(**data.model_dump(), is_current=False)
    async with transaction(session, YEAR_EXISTS):
        session.add(year)
        await session.flush()
        new = _snapshot(AcademicYearRead, year)
        _record(session, actor_id, "academic_year", "created", year.id, None, new)
    return year


async def update_year(
    session: AsyncSession, actor_id: int | None, year_id: int, data: AcademicYearUpdate
) -> AcademicYear:
    async with transaction(session):
        year = await _locked(session, AcademicYear, year_id)
        old = _snapshot(AcademicYearRead, year)
        starts_on = data.starts_on or year.starts_on
        ends_on = data.ends_on or year.ends_on
        if (starts_on, ends_on) != (year.starts_on, year.ends_on):
            if ends_on <= starts_on:
                raise AppError("INVALID_DATES", "The year must end after it starts.", 422)
            billed = select(exists().where(StudentInvoice.academic_year_id == year.id))
            if await session.scalar(billed):
                # Moving the start would change which months quarterly fees fall in.
                raise AppError("ACADEMIC_YEAR_IN_USE", "Invoices already exist for this year.", 409)
            year.starts_on, year.ends_on = starts_on, ends_on
        if data.is_current and not year.is_current:
            # Two statements: the unique index allows only one current year at any instant.
            await session.execute(
                update(AcademicYear).where(AcademicYear.is_current).values(is_current=False)
            )
            year.is_current = True
        await session.flush()
        new = _snapshot(AcademicYearRead, year)
        _record(session, actor_id, "academic_year", "updated", year.id, old, new)
    return year


async def list_classes(
    session: AsyncSession, page: int, page_size: int
) -> tuple[Sequence[SchoolClass], int]:
    async with session.begin():
        statement = select(SchoolClass).order_by(SchoolClass.sort, SchoolClass.name)
        return await paginate(session, statement, page, page_size)


async def create_class(
    session: AsyncSession, actor_id: int | None, data: ClassCreate
) -> SchoolClass:
    school_class = SchoolClass(**data.model_dump())
    async with transaction(session, CLASS_EXISTS):
        session.add(school_class)
        await session.flush()
        new = _snapshot(ClassRead, school_class)
        _record(session, actor_id, "class", "created", school_class.id, None, new)
    return school_class


async def update_class(
    session: AsyncSession, actor_id: int | None, class_id: int, data: ClassUpdate
) -> SchoolClass:
    async with transaction(session, CLASS_EXISTS):
        school_class = await _locked(session, SchoolClass, class_id)
        old = _snapshot(ClassRead, school_class)
        for field, value in data.model_dump(exclude_none=True).items():
            setattr(school_class, field, value)
        await session.flush()
        new = _snapshot(ClassRead, school_class)
        _record(session, actor_id, "class", "updated", school_class.id, old, new)
    return school_class


async def list_heads(
    session: AsyncSession, page: int, page_size: int
) -> tuple[Sequence[FeeHead], int]:
    async with session.begin():
        return await paginate(session, select(FeeHead).order_by(FeeHead.name), page, page_size)


async def create_head(session: AsyncSession, actor_id: int | None, data: FeeHeadCreate) -> FeeHead:
    if data.frequency is Frequency.TERM:
        raise AppError(
            "TERM_FEES_NOT_SUPPORTED",
            "Term fees can't be billed until the school's terms are set up.",
            422,
        )
    head = FeeHead(name=data.name, frequency=data.frequency, is_active=True)
    async with transaction(session, HEAD_EXISTS):
        session.add(head)
        await session.flush()
        new = _snapshot(FeeHeadRead, head)
        _record(session, actor_id, "fee_head", "created", head.id, None, new)
    return head


async def update_head(
    session: AsyncSession, actor_id: int | None, head_id: int, data: FeeHeadUpdate
) -> FeeHead:
    async with transaction(session, HEAD_EXISTS):
        head = await _locked(session, FeeHead, head_id)
        old = _snapshot(FeeHeadRead, head)
        for field, value in data.model_dump(exclude_none=True).items():
            setattr(head, field, value)
        await session.flush()
        new = _snapshot(FeeHeadRead, head)
        _record(session, actor_id, "fee_head", "updated", head.id, old, new)
    return head


async def list_structures(
    session: AsyncSession,
    academic_year_id: int | None,
    class_id: int | None,
    page: int,
    page_size: int,
) -> tuple[Sequence[FeeStructure], int]:
    statement = select(FeeStructure).order_by(
        FeeStructure.academic_year_id,
        FeeStructure.class_id,
        FeeStructure.category,
        FeeStructure.fee_head_id,
        FeeStructure.version.desc(),
    )
    if academic_year_id is not None:
        statement = statement.where(FeeStructure.academic_year_id == academic_year_id)
    if class_id is not None:
        statement = statement.where(FeeStructure.class_id == class_id)
    async with session.begin():
        return await paginate(session, statement, page, page_size)


async def create_structure(
    session: AsyncSession, actor_id: int | None, data: FeeStructureCreate
) -> FeeStructure:
    structure = FeeStructure(**data.model_dump(), version=1)
    async with transaction(session, STRUCTURE_EXISTS):
        for model, row_id, what in (
            (AcademicYear, data.academic_year_id, "academic year"),
            (SchoolClass, data.class_id, "class"),
            (FeeHead, data.fee_head_id, "fee head"),
        ):
            if await session.get(model, row_id) is None:
                raise unknown_reference(what)
        session.add(structure)
        await session.flush()
        new = _snapshot(FeeStructureRead, structure)
        _record(session, actor_id, "fee_structure", "created", structure.id, None, new)
    return structure


async def update_structure(
    session: AsyncSession, actor_id: int | None, structure_id: int, data: FeeStructureUpdate
) -> tuple[FeeStructure, bool]:
    """Return the structure now in force, and whether it is a new version."""
    async with transaction(session, STRUCTURE_EXISTS):
        target = await _locked(session, FeeStructure, structure_id)
        latest = await session.scalar(
            select(FeeStructure.version)
            .where(
                FeeStructure.academic_year_id == target.academic_year_id,
                FeeStructure.class_id == target.class_id,
                FeeStructure.category == target.category,
                FeeStructure.fee_head_id == target.fee_head_id,
            )
            .order_by(FeeStructure.version.desc())
            .limit(1)
        )
        if latest != target.version:
            raise AppError("FEE_STRUCTURE_SUPERSEDED", "A newer version of this fee exists.", 409)
        old = _snapshot(FeeStructureRead, target)
        changes = data.model_dump(exclude_none=True)
        billed = select(exists().where(StudentInvoiceLine.fee_structure_id == target.id))
        new_version = bool(changes) and bool(await session.scalar(billed))
        current = target
        if new_version:
            current = FeeStructure(
                academic_year_id=target.academic_year_id,
                class_id=target.class_id,
                category=target.category,
                fee_head_id=target.fee_head_id,
                amount=changes.get("amount", target.amount),
                due_day=changes.get("due_day", target.due_day),
                version=target.version + 1,
            )
            session.add(current)
        else:
            for field, value in changes.items():
                setattr(current, field, value)
        await session.flush()
        new = _snapshot(FeeStructureRead, current)
        verb = "versioned" if new_version else "updated"
        _record(session, actor_id, "fee_structure", verb, current.id, old, new)
    return current, new_version
