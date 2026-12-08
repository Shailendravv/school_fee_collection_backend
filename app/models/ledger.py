"""The money ledger. Transactions, allocations and cheque events are append-only."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, Date, ForeignKey, Numeric, SmallInteger, String, Text, func, text
from sqlalchemy.dialects.postgresql import ENUM, JSONB, TIMESTAMP
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class PaymentMode(StrEnum):
    CASH = "cash"
    UPI = "upi"
    CHEQUE = "cheque"
    DD = "dd"
    CARD = "card"
    ONLINE = "online"


class ChequeStatus(StrEnum):
    PENDING = "pending"
    CLEARED = "cleared"
    BOUNCED = "bounced"


class TransactionKind(StrEnum):
    PAYMENT = "payment"
    REVERSAL = "reversal"
    ADJUSTMENT = "adjustment"
    REFUND = "refund"


def _pg_enum(enum: type[StrEnum], name: str) -> ENUM:
    return ENUM(
        enum,
        name=name,
        create_type=False,
        values_callable=lambda items: [item.value for item in items],
    )


class FeeTransaction(Base):
    """One per invoice paid. Several rows share a receipt number."""

    __tablename__ = "fee_transactions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("student_invoices.id", name="fee_transactions_invoice_id_fkey"),
    )
    receipt_no: Mapped[str] = mapped_column(String(20))
    kind: Mapped[TransactionKind] = mapped_column(
        _pg_enum(TransactionKind, "txn_kind"),
        server_default=text("'payment'"),
        default=TransactionKind.PAYMENT,
    )
    amount_paid: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    payment_mode: Mapped[PaymentMode] = mapped_column(_pg_enum(PaymentMode, "payment_mode"))
    # Reserved for the online gateway: unique, so a repeated webhook cannot post twice.
    gateway_ref: Mapped[str | None] = mapped_column(String(100))
    reference: Mapped[str | None] = mapped_column(String(100))
    cheque_no: Mapped[str | None] = mapped_column(String(20))
    cheque_bank: Mapped[str | None] = mapped_column(String(100))
    cheque_date: Mapped[date | None] = mapped_column(Date)
    # The status when posted; later changes are rows in cheque_events.
    cheque_status: Mapped[ChequeStatus | None] = mapped_column(
        _pg_enum(ChequeStatus, "cheque_status")
    )
    reverses_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("fee_transactions.id", name="fee_transactions_reverses_id_fkey"),
    )
    idempotency_key: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    collected_by: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", name="fee_transactions_collected_by_fkey")
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )


class FeeTransactionAllocation(Base):
    """How much of a transaction went to each invoice line."""

    __tablename__ = "fee_transaction_allocations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    transaction_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("fee_transactions.id", name="fee_transaction_allocations_transaction_id_fkey"),
    )
    invoice_line_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey(
            "student_invoice_lines.id",
            name="fee_transaction_allocations_invoice_line_id_fkey",
        ),
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))


class ChequeEvent(Base):
    __tablename__ = "cheque_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    transaction_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("fee_transactions.id", name="cheque_events_transaction_id_fkey"),
    )
    status: Mapped[ChequeStatus] = mapped_column(_pg_enum(ChequeStatus, "cheque_status"))
    noted_by: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", name="cheque_events_noted_by_fkey")
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )


class ReceiptSequence(Base):
    """The locked counter that keeps receipt numbers gapless."""

    __tablename__ = "receipt_sequences"

    year: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    last_no: Mapped[int] = mapped_column(server_default=text("0"))


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"

    key: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", name="idempotency_keys_user_id_fkey")
    )
    request_hash: Mapped[str] = mapped_column(Text)
    # Any: a stored JSON response of whichever endpoint claimed the key.
    response_body: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )
