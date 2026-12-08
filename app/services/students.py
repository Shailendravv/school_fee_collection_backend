"""Student records. Deactivated, never deleted."""

from collections.abc import Sequence
from contextlib import suppress
from typing import Any

from sqlalchemy import ColumnElement, Select, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.fees import SchoolClass
from app.models.student import Student
from app.models.user import Role, User
from app.schemas.students import (
    StudentCreate,
    StudentListItem,
    StudentRead,
    StudentUpdate,
    mask_phone,
    normalise_phone,
)
from app.services import audit
from app.services.store import not_found, transaction, unknown_reference

MIN_QUERY = 2
# How alike a typed word and a word of the name must be. Measured per word, so a swapped letter
# in a first name still matches.
FUZZY_THRESHOLD = 0.4
SORTS: dict[str, ColumnElement[Any]] = {
    "name": Student.name.expression,
    "admission_no": Student.admission_no.expression,
}
ADMISSION_NO_TAKEN = {
    "students_admission_no_key": AppError(
        "ADMISSION_NO_TAKEN", "Another student already has this admission number.", 409
    )
}


def _read(student: Student, class_name: str) -> StudentRead:
    return StudentRead(
        id=student.id,
        admission_no=student.admission_no,
        name=student.name,
        class_id=student.class_id,
        class_name=class_name,
        section=student.section,
        parent_name=student.parent_name,
        parent_phone=student.parent_phone,
        category=student.category,
        status=student.status,
    )


def _snapshot(student: Student) -> dict[str, Any]:
    """For the audit log: phone numbers are personal data, so only a masked one is kept."""
    return {
        "admission_no": student.admission_no,
        "name": student.name,
        "class_id": student.class_id,
        "section": student.section,
        "parent_name": student.parent_name,
        "parent_phone": mask_phone(student.parent_phone),
        "category": student.category,
        "status": student.status,
    }


def _matching(q: str) -> tuple[ColumnElement[bool], ColumnElement[int]]:
    """The filter for a search box, and a rank: admission number first, then name."""
    admission = Student.admission_no.istartswith(q, autoescape=True)
    contains = Student.name.icontains(q, autoescape=True)
    conditions = [admission, contains]
    if any(character.isalpha() for character in q):
        conditions.append(func.word_similarity(q, Student.name) >= FUZZY_THRESHOLD)
    with suppress(ValueError):  # not a phone number
        conditions.append(Student.parent_phone == normalise_phone(q))
    return or_(*conditions), case((admission, 0), (contains, 1), else_=2)


async def search(
    session: AsyncSession,
    *,
    q: str | None,
    class_id: int | None,
    section: str | None,
    status: str | None,
    sort: str | None,
    page: int,
    page_size: int,
) -> tuple[list[StudentListItem], int]:
    statement: Select[Student, str] = select(Student, SchoolClass.name).join(
        SchoolClass, SchoolClass.id == Student.class_id
    )
    order: list[ColumnElement[Any]] = []
    if q is not None:
        q = q.strip()
        if len(q) < MIN_QUERY:
            raise AppError("QUERY_TOO_SHORT", f"Type at least {MIN_QUERY} characters.", 400)
        condition, rank = _matching(q)
        statement = statement.where(condition)
        if sort is None:
            order += [rank, func.word_similarity(q, Student.name).desc()]
    if class_id is not None:
        statement = statement.where(Student.class_id == class_id)
    if section is not None:
        statement = statement.where(Student.section == section)
    if status is not None:
        statement = statement.where(Student.status == status)
    if sort is not None:
        column = SORTS.get(sort.removeprefix("-"))
        if column is None:
            raise AppError("INVALID_SORT", "Sorting by this field is not supported.", 400)
        order.append(column.desc() if sort.startswith("-") else column.asc())
    order += [Student.name.expression, Student.id.expression]

    async with session.begin():
        total = await session.scalar(select(func.count()).select_from(statement.subquery()))
        rows: Sequence[Any] = (
            await session.execute(
                statement.order_by(*order).limit(page_size).offset((page - 1) * page_size)
            )
        ).all()
    items = [
        StudentListItem(
            id=student.id,
            admission_no=student.admission_no,
            name=student.name,
            class_name=class_name,
            section=student.section,
            category=student.category,
            status=student.status,
            parent_phone_masked=mask_phone(student.parent_phone),
        )
        for student, class_name in rows
    ]
    return items, total or 0


async def visible_student(session: AsyncSession, actor: User, student_id: int) -> Student:
    """Inside the caller's transaction. A parent gets 404 for anyone else's child."""
    student = await session.get(Student, student_id)
    if student is None or (actor.role is Role.PARENT and student.parent_user_id != actor.id):
        raise not_found()
    return student


async def _class_name(session: AsyncSession, class_id: int) -> str:
    school_class = await session.get(SchoolClass, class_id)
    if school_class is None:
        raise unknown_reference("class")
    return school_class.name


async def get(session: AsyncSession, actor: User, student_id: int) -> StudentRead:
    async with session.begin():
        student = await visible_student(session, actor, student_id)
        return _read(student, await _class_name(session, student.class_id))


async def create(session: AsyncSession, actor_id: int | None, data: StudentCreate) -> StudentRead:
    student = Student(**data.model_dump(), status="active")
    async with transaction(session, ADMISSION_NO_TAKEN):
        class_name = await _class_name(session, data.class_id)
        session.add(student)
        await session.flush()
        audit.record(
            session,
            user_id=actor_id,
            action="student.created",
            entity_type="student",
            entity_id=student.id,
            new=_snapshot(student),
        )
    return _read(student, class_name)


async def update(
    session: AsyncSession, actor_id: int | None, student_id: int, data: StudentUpdate
) -> StudentRead:
    changes = data.model_dump(exclude_unset=True)
    for required in ("name", "class_id", "category", "status"):
        if required in changes and changes[required] is None:
            del changes[required]
    async with transaction(session):
        student = await session.get(Student, student_id, with_for_update=True)
        if student is None:
            raise not_found()
        old = _snapshot(student)
        class_name = await _class_name(session, changes.get("class_id", student.class_id))
        for field, value in changes.items():
            setattr(student, field, value)
        await session.flush()
        audit.record(
            session,
            user_id=actor_id,
            action="student.updated",
            entity_type="student",
            entity_id=student.id,
            old=old,
            new=_snapshot(student),
        )
    return _read(student, class_name)
