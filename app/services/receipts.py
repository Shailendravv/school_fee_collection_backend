"""Receipt numbers, and reading receipts back.

A receipt is not stored on its own: it is the ledger rows that share a receipt number.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.fees import AcademicYear, SchoolClass
from app.models.invoice import StudentInvoice, StudentInvoiceLine
from app.models.ledger import (
    ChequeEvent,
    ChequeStatus,
    FeeTransaction,
    FeeTransactionAllocation,
    ReceiptSequence,
    TransactionKind,
)
from app.models.user import User
from app.schemas.collections import ChequeRead, ReceiptLine, ReceiptRead, ReceiptSummary
from app.services.store import not_found
from app.services.students import visible_student

PREFIX = "REC"


async def allocate_receipt_no(session: AsyncSession, today: date) -> str:
    """The next number of the academic year that contains today.

    The counter row stays locked until the payment commits, so a payment that fails gives its
    number back and no gap appears. Call this as late as possible: every counter waits on it.
    """
    starts_on = await session.scalar(
        select(AcademicYear.starts_on)
        .where(AcademicYear.starts_on <= today, AcademicYear.ends_on >= today)
        .order_by(AcademicYear.starts_on.desc())
        .limit(1)
    )
    if starts_on is None:
        raise AppError(
            "NO_ACADEMIC_YEAR",
            "Add the academic year that includes today before taking payments.",
            422,
        )
    year = starts_on.year
    await session.execute(
        insert(ReceiptSequence).values(year=year, last_no=0).on_conflict_do_nothing()
    )
    number = await session.scalar(
        update(ReceiptSequence)
        .where(ReceiptSequence.year == year)
        .values(last_no=ReceiptSequence.last_no + 1)
        .returning(ReceiptSequence.last_no)
    )
    return f"{PREFIX}-{year}-{number:04d}"


async def get(session: AsyncSession, actor: User, receipt_no: str) -> ReceiptRead:
    async with session.begin():
        payments = (
            await session.execute(
                select(FeeTransaction, StudentInvoice.student_id)
                .join(StudentInvoice, StudentInvoice.id == FeeTransaction.invoice_id)
                .where(
                    FeeTransaction.receipt_no == receipt_no,
                    FeeTransaction.kind == TransactionKind.PAYMENT,
                )
                .order_by(FeeTransaction.id)
            )
        ).all()
        if not payments:
            raise not_found()
        first, student_id = payments[0]
        student = await visible_student(session, actor, student_id)
        school_class = await session.get_one(SchoolClass, student.class_id)
        cashier = await session.get_one(User, first.collected_by)
        lines = [
            ReceiptLine(description=description, period_key=period_key, amount=amount)
            for description, period_key, amount in await session.execute(
                select(
                    StudentInvoiceLine.description,
                    StudentInvoice.period_key,
                    FeeTransactionAllocation.amount,
                )
                .join(
                    StudentInvoiceLine,
                    StudentInvoiceLine.id == FeeTransactionAllocation.invoice_line_id,
                )
                .join(StudentInvoice, StudentInvoice.id == StudentInvoiceLine.invoice_id)
                .where(
                    FeeTransactionAllocation.transaction_id.in_(
                        [payment.id for payment, _ in payments]
                    )
                )
                .order_by(StudentInvoice.due_date, StudentInvoiceLine.id)
            )
        ]
        cheque = await _cheque(session, first)
        school_name = await session.scalar(
            text("SELECT school_name FROM school_settings WHERE id = 1")
        )
    return ReceiptRead(
        receipt_no=receipt_no,
        issued_at=first.created_at,
        school_name=school_name,
        student_id=student.id,
        student_name=student.name,
        admission_no=student.admission_no,
        class_name=school_class.name,
        section=student.section,
        payment_mode=first.payment_mode,
        reference=first.reference,
        cheque=cheque,
        collected_by=cashier.full_name,
        lines=lines,
        total=sum((payment.amount_paid for payment, _ in payments), Decimal("0.00")),
    )


async def _cheque(session: AsyncSession, payment: FeeTransaction) -> ChequeRead | None:
    if payment.cheque_no is None:
        return None
    latest = await session.scalar(
        select(ChequeEvent.status)
        .where(ChequeEvent.transaction_id == payment.id)
        .order_by(ChequeEvent.id.desc())
        .limit(1)
    )
    return ChequeRead(
        number=payment.cheque_no,
        bank=payment.cheque_bank,
        date=payment.cheque_date,
        status=latest or ChequeStatus.PENDING,
    )


async def list_for_student(
    session: AsyncSession, actor: User, student_id: int, page: int, page_size: int
) -> tuple[list[ReceiptSummary], int]:
    """Newest first."""
    statement = (
        select(
            FeeTransaction.receipt_no,
            func.min(FeeTransaction.created_at).label("issued_at"),
            FeeTransaction.payment_mode,
            func.sum(FeeTransaction.amount_paid).label("total"),
        )
        .join(StudentInvoice, StudentInvoice.id == FeeTransaction.invoice_id)
        .where(
            StudentInvoice.student_id == student_id,
            FeeTransaction.kind == TransactionKind.PAYMENT,
        )
        .group_by(FeeTransaction.receipt_no, FeeTransaction.payment_mode)
    )
    async with session.begin():
        await visible_student(session, actor, student_id)
        total = await session.scalar(select(func.count()).select_from(statement.subquery()))
        rows = await session.execute(
            statement.order_by(func.min(FeeTransaction.id).desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        items = [ReceiptSummary.model_validate(row, from_attributes=True) for row in rows]
    return items, total or 0
