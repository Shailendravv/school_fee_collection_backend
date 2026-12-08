from fastapi import APIRouter

from app.api.v1.params import Accounts, Paging, Staff, StaffOrParent
from app.core.deps import SessionDep
from app.models.invoice import InvoiceStatus
from app.schemas.common import Envelope, PagedEnvelope, PageMeta
from app.schemas.invoices import GenerateResult, InvoiceDetail, InvoiceGenerate, InvoiceRead
from app.services import invoicing

router = APIRouter(prefix="/invoices", tags=["invoices"])


@router.post("/generate")
async def generate(
    body: InvoiceGenerate, session: SessionDep, actor: Accounts
) -> Envelope[GenerateResult]:
    return Envelope(data=await invoicing.generate(session, actor.id, body))


@router.get("")
async def list_invoices(
    session: SessionDep,
    _: Staff,
    page: Paging,
    student_id: int | None = None,
    status: InvoiceStatus | None = None,
    period_key: str | None = None,
    class_id: int | None = None,
) -> PagedEnvelope[InvoiceRead]:
    items, total = await invoicing.list_invoices(
        session,
        student_id=student_id,
        status=status,
        period_key=period_key,
        class_id=class_id,
        page=page.number,
        page_size=page.size,
    )
    return PagedEnvelope(
        data=items, meta=PageMeta(page=page.number, page_size=page.size, total=total)
    )


@router.get("/{invoice_id}")
async def get_invoice(
    invoice_id: int, session: SessionDep, actor: StaffOrParent
) -> Envelope[InvoiceDetail]:
    return Envelope(data=await invoicing.get_invoice(session, actor, invoice_id))
