from fastapi import APIRouter, Response

from app.api.v1.params import Accounts, AdminOnly, Paging, Staff, paged
from app.core.deps import SessionDep
from app.schemas.common import Envelope, PagedEnvelope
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
)
from app.services import fees

router = APIRouter(tags=["fee setup"])


@router.get("/academic-years")
async def list_years(
    session: SessionDep, _: Staff, page: Paging
) -> PagedEnvelope[AcademicYearRead]:
    rows, total = await fees.list_years(session, page.number, page.size)
    return paged(AcademicYearRead, rows, total, page)


@router.post("/academic-years", status_code=201)
async def create_year(
    body: AcademicYearCreate, session: SessionDep, actor: Accounts
) -> Envelope[AcademicYearRead]:
    year = await fees.create_year(session, actor.id, body)
    return Envelope(data=AcademicYearRead.model_validate(year))


@router.patch("/academic-years/{year_id}")
async def update_year(
    year_id: int, body: AcademicYearUpdate, session: SessionDep, actor: AdminOnly
) -> Envelope[AcademicYearRead]:
    year = await fees.update_year(session, actor.id, year_id, body)
    return Envelope(data=AcademicYearRead.model_validate(year))


@router.get("/classes")
async def list_classes(session: SessionDep, _: Accounts, page: Paging) -> PagedEnvelope[ClassRead]:
    rows, total = await fees.list_classes(session, page.number, page.size)
    return paged(ClassRead, rows, total, page)


@router.post("/classes", status_code=201)
async def create_class(
    body: ClassCreate, session: SessionDep, actor: Accounts
) -> Envelope[ClassRead]:
    school_class = await fees.create_class(session, actor.id, body)
    return Envelope(data=ClassRead.model_validate(school_class))


@router.patch("/classes/{class_id}")
async def update_class(
    class_id: int, body: ClassUpdate, session: SessionDep, actor: Accounts
) -> Envelope[ClassRead]:
    school_class = await fees.update_class(session, actor.id, class_id, body)
    return Envelope(data=ClassRead.model_validate(school_class))


@router.get("/fee-heads")
async def list_heads(session: SessionDep, _: Accounts, page: Paging) -> PagedEnvelope[FeeHeadRead]:
    rows, total = await fees.list_heads(session, page.number, page.size)
    return paged(FeeHeadRead, rows, total, page)


@router.post("/fee-heads", status_code=201)
async def create_head(
    body: FeeHeadCreate, session: SessionDep, actor: Accounts
) -> Envelope[FeeHeadRead]:
    head = await fees.create_head(session, actor.id, body)
    return Envelope(data=FeeHeadRead.model_validate(head))


@router.patch("/fee-heads/{head_id}")
async def update_head(
    head_id: int, body: FeeHeadUpdate, session: SessionDep, actor: Accounts
) -> Envelope[FeeHeadRead]:
    head = await fees.update_head(session, actor.id, head_id, body)
    return Envelope(data=FeeHeadRead.model_validate(head))


@router.get("/fee-structures")
async def list_structures(
    session: SessionDep,
    _: Accounts,
    page: Paging,
    academic_year_id: int | None = None,
    class_id: int | None = None,
) -> PagedEnvelope[FeeStructureRead]:
    rows, total = await fees.list_structures(
        session, academic_year_id, class_id, page.number, page.size
    )
    return paged(FeeStructureRead, rows, total, page)


@router.post("/fee-structures", status_code=201)
async def create_structure(
    body: FeeStructureCreate, session: SessionDep, actor: Accounts
) -> Envelope[FeeStructureRead]:
    structure = await fees.create_structure(session, actor.id, body)
    return Envelope(data=FeeStructureRead.model_validate(structure))


@router.patch("/fee-structures/{structure_id}")
async def update_structure(
    structure_id: int,
    body: FeeStructureUpdate,
    response: Response,
    session: SessionDep,
    actor: Accounts,
) -> Envelope[FeeStructureRead]:
    """200 when edited in place; 201 with the new row when it had already been billed."""
    structure, new_version = await fees.update_structure(session, actor.id, structure_id, body)
    if new_version:
        response.status_code = 201
    return Envelope(data=FeeStructureRead.model_validate(structure))
