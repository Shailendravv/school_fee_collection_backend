"""Monthly invoice generation, invoice reading and outstanding dues.

Generation copies amounts into invoice lines and never touches an existing invoice. The unique
key on (student, year, month) makes a second or simultaneous run add nothing.

Concessions and late fees are not built yet. When they are, an invoice must keep
total_amount = subtotal - discount_amount + late_fee = the sum of its lines, and dues must
net a concession against the fee line it reduces.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import Numeric, Select, column, func, select, table
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.fees import AcademicYear, FeeHead, FeeStructure, SchoolClass
from app.models.invoice import (
    INVOICE_PERIOD_UNIQUE,
    InvoiceStatus,
    StudentInvoice,
    StudentInvoiceLine,
)
from app.models.student import Student
from app.models.user import User
from app.schemas.invoices import (
    DueLine,
    DuesRead,
    GenerateResult,
    InvoiceDetail,
    InvoiceGenerate,
    InvoiceLineRead,
    InvoiceRead,
)
from app.services import audit, billing
from app.services.store import not_found, unknown_reference
from app.services.students import visible_student

ZERO = Decimal("0.00")
# Read-only here; the collection slice adds the model and writes to it.
allocations = table(
    "fee_transaction_allocations",
    column("invoice_line_id"),
    column("amount", Numeric(12, 2)),
)

Due = tuple[FeeStructure, FeeHead]


async def _fees_by_group(
    session: AsyncSession, year_id: int, class_id: int | None
) -> dict[tuple[int, str], list[Due]]:
    """The latest version of every structure, grouped by (class, category)."""
    statement = (
        select(FeeStructure, FeeHead)
        .join(FeeHead, FeeHead.id == FeeStructure.fee_head_id)
        .where(FeeStructure.academic_year_id == year_id)
        .order_by(FeeStructure.version)
        # A shared lock: an edit to one of these fees waits for the run, and the run for an edit.
        # Without it a fee could be changed in place while it is being billed.
        .with_for_update(read=True, of=FeeStructure)
    )
    if class_id is not None:
        statement = statement.where(FeeStructure.class_id == class_id)
    latest: dict[tuple[int, str, int], Due] = {}
    for structure, head in (await session.execute(statement)).all():
        latest[(structure.class_id, structure.category, head.id)] = (structure, head)
    grouped: dict[tuple[int, str], list[Due]] = defaultdict(list)
    for (group_class, category, _), due in latest.items():
        grouped[(group_class, category)].append(due)
    return grouped


async def generate(
    session: AsyncSession, actor_id: int | None, data: InvoiceGenerate
) -> GenerateResult:
    async with session.begin():
        year = await session.get(AcademicYear, data.academic_year_id)
        if year is None:
            raise unknown_reference("academic year")
        if data.class_id is not None and await session.get(SchoolClass, data.class_id) is None:
            raise unknown_reference("class")
        month = billing.month_of_year(data.period_key, year.starts_on, year.ends_on)
        fees = await _fees_by_group(session, year.id, data.class_id)

        students = select(Student).where(Student.status == "active").order_by(Student.id)
        if data.class_id is not None:
            students = students.where(Student.class_id == data.class_id)

        lines_for: dict[int, list[Due]] = {}
        no_structure = nothing_due = 0
        for student in await session.scalars(students):
            group = fees.get((student.class_id, student.category))
            if not group:
                no_structure += 1
                continue
            due = [
                (structure, head)
                for structure, head in group
                if head.is_active and structure.amount > 0 and billing.is_due(head.frequency, month)
            ]
            if not due:
                nothing_due += 1
                continue
            lines_for[student.id] = due

        created = 0
        if lines_for:
            values = []
            for student_id, due in lines_for.items():
                total = sum((structure.amount for structure, _ in due), ZERO)
                first_due = min(structure.due_day for structure, _ in due)
                values.append(
                    {
                        "student_id": student_id,
                        "academic_year_id": year.id,
                        "period_key": data.period_key,
                        "due_date": billing.due_date(data.period_key, first_due),
                        "subtotal": total,
                        "total_amount": total,
                    }
                )
            inserted = await session.execute(
                insert(StudentInvoice)
                .on_conflict_do_nothing(constraint=INVOICE_PERIOD_UNIQUE)
                .returning(StudentInvoice.id, StudentInvoice.student_id),
                values,
            )
            for invoice_id, student_id in inserted.all():
                created += 1
                session.add_all(
                    StudentInvoiceLine(
                        invoice_id=invoice_id,
                        fee_head_id=head.id,
                        fee_structure_id=structure.id,
                        description=head.name,
                        amount=structure.amount,
                        line_type="fee",
                    )
                    for structure, head in sorted(
                        lines_for[student_id], key=lambda item: item[1].name
                    )
                )

        result = GenerateResult(
            created=created,
            skipped_existing=len(lines_for) - created,
            skipped_no_structure=no_structure,
            skipped_nothing_due=nothing_due,
        )
        audit.record(
            session,
            user_id=actor_id,
            action="invoices.generated",
            entity_type="academic_year",
            entity_id=year.id,
            new={"period_key": data.period_key, "class_id": data.class_id} | result.model_dump(),
        )
    return result


def _invoices() -> Select[StudentInvoice, str, str]:
    return select(StudentInvoice, Student.name, Student.admission_no).join(
        Student, Student.id == StudentInvoice.student_id
    )


def _read(invoice: StudentInvoice, name: str, admission_no: str) -> dict[str, Any]:
    fields = {
        field: getattr(invoice, field)
        for field in InvoiceRead.model_fields
        if field not in {"student_name", "admission_no"}
    }
    return fields | {"student_name": name, "admission_no": admission_no}


async def list_invoices(
    session: AsyncSession,
    *,
    student_id: int | None,
    status: InvoiceStatus | None,
    period_key: str | None,
    class_id: int | None,
    page: int,
    page_size: int,
) -> tuple[list[InvoiceRead], int]:
    statement = _invoices()
    if student_id is not None:
        statement = statement.where(StudentInvoice.student_id == student_id)
    if status is not None:
        statement = statement.where(StudentInvoice.status == status)
    if period_key is not None:
        statement = statement.where(StudentInvoice.period_key == period_key)
    if class_id is not None:
        statement = statement.where(Student.class_id == class_id)
    async with session.begin():
        total = await session.scalar(select(func.count()).select_from(statement.subquery()))
        rows = await session.execute(
            statement.order_by(StudentInvoice.due_date.desc(), StudentInvoice.id.desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        items = [
            InvoiceRead(**_read(invoice, name, admission_no))
            for invoice, name, admission_no in rows
        ]
        return items, total or 0


async def get_invoice(session: AsyncSession, actor: User, invoice_id: int) -> InvoiceDetail:
    async with session.begin():
        row = (
            await session.execute(_invoices().where(StudentInvoice.id == invoice_id))
        ).one_or_none()
        if row is None:
            raise not_found()
        invoice, name, admission_no = row
        await visible_student(session, actor, invoice.student_id)
        lines = await session.scalars(
            select(StudentInvoiceLine)
            .where(StudentInvoiceLine.invoice_id == invoice_id)
            .order_by(StudentInvoiceLine.id)
        )
        return InvoiceDetail(
            **_read(invoice, name, admission_no),
            lines=[InvoiceLineRead.model_validate(line) for line in lines],
        )


async def dues(session: AsyncSession, actor: User, student_id: int, today: date) -> DuesRead:
    """Unpaid fee and late-fee lines, oldest due first."""
    paid = (
        select(allocations.c.invoice_line_id, func.sum(allocations.c.amount).label("amount"))
        .group_by(allocations.c.invoice_line_id)
        .subquery()
    )
    outstanding = StudentInvoiceLine.amount - func.coalesce(paid.c.amount, 0)
    statement = (
        select(StudentInvoiceLine, StudentInvoice, FeeHead.name, outstanding)
        .join(StudentInvoice, StudentInvoice.id == StudentInvoiceLine.invoice_id)
        .outerjoin(FeeHead, FeeHead.id == StudentInvoiceLine.fee_head_id)
        .outerjoin(paid, paid.c.invoice_line_id == StudentInvoiceLine.id)
        .where(
            StudentInvoice.student_id == student_id,
            StudentInvoice.status.in_([InvoiceStatus.OPEN, InvoiceStatus.PARTIAL]),
            StudentInvoiceLine.line_type.in_(["fee", "late_fee"]),
            outstanding > 0,
        )
        .order_by(StudentInvoice.due_date, StudentInvoice.id, StudentInvoiceLine.id)
    )
    async with session.begin():
        await visible_student(session, actor, student_id)
        rows = (await session.execute(statement)).all()
    lines = [
        DueLine(
            invoice_line_id=line.id,
            invoice_id=invoice.id,
            fee_head=head_name,
            description=line.description,
            period_key=invoice.period_key,
            due_date=invoice.due_date,
            amount=line.amount,
            outstanding=Decimal(owed).quantize(ZERO),
            line_type=line.line_type,
            overdue_days=max((today - invoice.due_date).days, 0),
        )
        for line, invoice, head_name, owed in rows
    ]
    return DuesRead(
        student_id=student_id,
        total_outstanding=sum((line.outstanding for line in lines), ZERO),
        lines=lines,
    )
