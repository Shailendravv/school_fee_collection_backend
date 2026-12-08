from fastapi import APIRouter

from app.api.v1.params import Accounts, Paging, Staff, StaffOrParent
from app.core.deps import SessionDep
from app.schemas.collections import ReceiptSummary
from app.schemas.common import Envelope, PagedEnvelope, PageMeta
from app.schemas.invoices import DuesRead
from app.schemas.students import (
    StudentCreate,
    StudentListItem,
    StudentRead,
    StudentStatus,
    StudentUpdate,
)
from app.services import billing, invoicing, receipts, students

router = APIRouter(prefix="/students", tags=["students"])


@router.get("")
async def search_students(
    session: SessionDep,
    _: Staff,
    page: Paging,
    q: str | None = None,
    class_id: int | None = None,
    section: str | None = None,
    status: StudentStatus | None = None,
    sort: str | None = None,
) -> PagedEnvelope[StudentListItem]:
    items, total = await students.search(
        session,
        q=q,
        class_id=class_id,
        section=section,
        status=status,
        sort=sort,
        page=page.number,
        page_size=page.size,
    )
    return PagedEnvelope(
        data=items, meta=PageMeta(page=page.number, page_size=page.size, total=total)
    )


@router.post("", status_code=201)
async def create_student(
    body: StudentCreate, session: SessionDep, actor: Accounts
) -> Envelope[StudentRead]:
    return Envelope(data=await students.create(session, actor.id, body))


@router.get("/{student_id}")
async def get_student(
    student_id: int, session: SessionDep, actor: StaffOrParent
) -> Envelope[StudentRead]:
    return Envelope(data=await students.get(session, actor, student_id))


@router.patch("/{student_id}")
async def update_student(
    student_id: int, body: StudentUpdate, session: SessionDep, actor: Accounts
) -> Envelope[StudentRead]:
    return Envelope(data=await students.update(session, actor.id, student_id, body))


@router.get("/{student_id}/dues")
async def get_dues(
    student_id: int, session: SessionDep, actor: StaffOrParent
) -> Envelope[DuesRead]:
    dues = await invoicing.dues(session, actor, student_id, billing.today_in_india())
    return Envelope(data=dues)


@router.get("/{student_id}/receipts")
async def list_receipts(
    student_id: int, session: SessionDep, actor: StaffOrParent, page: Paging
) -> PagedEnvelope[ReceiptSummary]:
    items, total = await receipts.list_for_student(
        session, actor, student_id, page.number, page.size
    )
    return PagedEnvelope(
        data=items, meta=PageMeta(page=page.number, page_size=page.size, total=total)
    )
