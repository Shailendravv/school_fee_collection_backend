"""Posting a counter payment: everything in one transaction, or nothing.

Lock order, which every writer of a student's ledger must follow: idempotency key, then the
student row, then the receipt counter.
"""

import hashlib
import json
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.invoice import InvoiceStatus, StudentInvoice, StudentInvoiceLine
from app.models.ledger import (
    ChequeEvent,
    ChequeStatus,
    FeeTransaction,
    FeeTransactionAllocation,
    PaymentMode,
)
from app.models.student import Student
from app.models.user import User
from app.schemas.collections import CollectionCreate, CollectionRead
from app.services import audit, idempotency, receipts
from app.services.store import not_found

ZERO = Decimal("0.00")
PAYABLE = ("fee", "late_fee")
CHEQUE_WINDOW = timedelta(days=90)

Chosen = tuple[StudentInvoiceLine, Decimal]


def _fingerprint(data: CollectionCreate) -> str:
    """The same payment gives the same hash, whatever order its lines were listed in."""
    body = data.model_dump(mode="json")
    body["lines"].sort(key=lambda line: line["invoice_line_id"])
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


async def post_collection(
    session: AsyncSession, actor: User, key: UUID, data: CollectionCreate, today: date
) -> CollectionRead:
    async with session.begin():
        replay = await idempotency.claim(session, key, actor.id, _fingerprint(data))
        if replay is not None:
            return CollectionRead.model_validate(replay)
        if data.cheque and abs(data.cheque.date - today) > CHEQUE_WINDOW:
            raise AppError(
                "CHEQUE_DATE_OUT_OF_RANGE",
                "The cheque date must be within 90 days of today.",
                422,
            )
        # One payment at a time per student. What is outstanding is read only after this lock.
        if await session.get(Student, data.student_id, with_for_update={"key_share": True}) is None:
            raise not_found()
        invoices, chosen = await _chosen_lines(session, data)
        paid = await _paid_by_line(session, list(invoices))
        _check_amounts(chosen, paid)
        result = await _write(session, actor, key, data, today, chosen)
        await _update_statuses(session, invoices)
        await idempotency.complete(session, key, result.model_dump(mode="json"))
    return result


async def _chosen_lines(
    session: AsyncSession, data: CollectionCreate
) -> tuple[dict[int, StudentInvoice], list[Chosen]]:
    """The requested lines, oldest due first, and the invoices they belong to."""
    amounts = {line.invoice_line_id: line.amount for line in data.lines}
    rows = (
        await session.execute(
            select(StudentInvoiceLine, StudentInvoice)
            .join(StudentInvoice, StudentInvoice.id == StudentInvoiceLine.invoice_id)
            .where(StudentInvoiceLine.id.in_(amounts))
            .order_by(StudentInvoice.due_date, StudentInvoice.id, StudentInvoiceLine.id)
            .execution_options(populate_existing=True)
        )
    ).all()
    if len(rows) != len(amounts) or any(line.line_type not in PAYABLE for line, _ in rows):
        raise AppError("INVOICE_LINE_NOT_FOUND", "That fee line does not exist.", 404)
    for _, invoice in rows:
        if invoice.student_id != data.student_id:
            raise AppError("LINE_NOT_FOR_STUDENT", "That fee belongs to another student.", 422)
        if invoice.status == InvoiceStatus.PAID:
            raise AppError("INVOICE_ALREADY_PAID", "That invoice is already paid.", 422)
        if invoice.status == InvoiceStatus.CANCELLED:
            raise AppError("INVOICE_CANCELLED", "That invoice was cancelled.", 422)
    return (
        {invoice.id: invoice for _, invoice in rows},
        [(line, amounts[line.id]) for line, _ in rows],
    )


async def _paid_by_line(session: AsyncSession, invoice_ids: list[int]) -> dict[int, Decimal]:
    rows = await session.execute(
        select(FeeTransactionAllocation.invoice_line_id, func.sum(FeeTransactionAllocation.amount))
        .join(
            StudentInvoiceLine,
            StudentInvoiceLine.id == FeeTransactionAllocation.invoice_line_id,
        )
        .where(StudentInvoiceLine.invoice_id.in_(invoice_ids))
        .group_by(FeeTransactionAllocation.invoice_line_id)
    )
    return {line_id: total for line_id, total in rows}


def _check_amounts(chosen: list[Chosen], paid: dict[int, Decimal]) -> None:
    for line, amount in chosen:
        outstanding = line.amount - paid.get(line.id, ZERO)
        if amount > outstanding:
            raise AppError(
                "LINE_AMOUNT_EXCEEDS_OUTSTANDING",
                f"Only {outstanding} is outstanding for {line.description}.",
                422,
                details={"invoice_line_id": line.id, "outstanding": f"{outstanding:.2f}"},
            )


async def _write(
    session: AsyncSession,
    actor: User,
    key: UUID,
    data: CollectionCreate,
    today: date,
    chosen: list[Chosen],
) -> CollectionRead:
    by_invoice: dict[int, list[Chosen]] = defaultdict(list)
    for line, amount in chosen:
        by_invoice[line.invoice_id].append((line, amount))
    total = sum((amount for _, amount in chosen), ZERO)
    cheque = data.cheque
    receipt_no = await receipts.allocate_receipt_no(session, today)

    payments = [
        FeeTransaction(
            invoice_id=invoice_id,
            receipt_no=receipt_no,
            amount_paid=sum((amount for _, amount in lines), ZERO),
            payment_mode=PaymentMode(data.payment_mode),
            reference=data.reference,
            cheque_no=cheque.number if cheque else None,
            cheque_bank=cheque.bank if cheque else None,
            cheque_date=cheque.date if cheque else None,
            cheque_status=ChequeStatus.PENDING if cheque else None,
            idempotency_key=key,
            collected_by=actor.id,
        )
        for invoice_id, lines in by_invoice.items()
    ]
    for payment in payments:
        # One at a time, so the rows get their ids in the order the invoices fall due.
        session.add(payment)
        await session.flush()
        session.add_all(
            FeeTransactionAllocation(
                transaction_id=payment.id, invoice_line_id=line.id, amount=amount
            )
            for line, amount in by_invoice[payment.invoice_id]
        )
        if cheque:
            session.add(
                ChequeEvent(
                    transaction_id=payment.id, status=ChequeStatus.PENDING, noted_by=actor.id
                )
            )

    audit.record(
        session,
        user_id=actor.id,
        action="collection.posted",
        entity_type="receipt",
        entity_id=payments[0].id,
        new={
            "receipt_no": receipt_no,
            "student_id": data.student_id,
            "total": f"{total:.2f}",
            "payment_mode": data.payment_mode,
            "lines": [
                {"invoice_line_id": line.id, "amount": f"{amount:.2f}"} for line, amount in chosen
            ],
        },
    )
    await session.flush()
    return CollectionRead(
        receipt_no=receipt_no, total=total, transaction_ids=[payment.id for payment in payments]
    )


async def _update_statuses(session: AsyncSession, invoices: dict[int, StudentInvoice]) -> None:
    owed_rows = await session.execute(
        select(StudentInvoiceLine.invoice_id, func.sum(StudentInvoiceLine.amount))
        .where(
            StudentInvoiceLine.invoice_id.in_(invoices),
            StudentInvoiceLine.line_type.in_(PAYABLE),
        )
        .group_by(StudentInvoiceLine.invoice_id)
    )
    received_rows = await session.execute(
        select(StudentInvoiceLine.invoice_id, func.sum(FeeTransactionAllocation.amount))
        .join(
            FeeTransactionAllocation,
            FeeTransactionAllocation.invoice_line_id == StudentInvoiceLine.id,
        )
        .where(StudentInvoiceLine.invoice_id.in_(invoices))
        .group_by(StudentInvoiceLine.invoice_id)
    )
    owed = {invoice_id: total for invoice_id, total in owed_rows}
    received = {invoice_id: total for invoice_id, total in received_rows}
    for invoice_id, invoice in invoices.items():
        settled = received.get(invoice_id, ZERO) >= owed[invoice_id]
        invoice.status = InvoiceStatus.PAID if settled else InvoiceStatus.PARTIAL
