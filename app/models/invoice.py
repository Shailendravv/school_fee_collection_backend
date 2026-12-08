from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Date,
    ForeignKey,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ENUM, TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class InvoiceStatus(StrEnum):
    OPEN = "open"
    PARTIAL = "partial"
    PAID = "paid"
    CANCELLED = "cancelled"


INVOICE_PERIOD_UNIQUE = "student_invoices_student_id_academic_year_id_period_key_key"


class StudentInvoice(Base):
    """One per student per month. total_amount = subtotal - discount_amount + late_fee."""

    __tablename__ = "student_invoices"
    __table_args__ = (
        UniqueConstraint(
            "student_id", "academic_year_id", "period_key", name=INVOICE_PERIOD_UNIQUE
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    student_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("students.id", name="student_invoices_student_id_fkey")
    )
    academic_year_id: Mapped[int] = mapped_column(
        ForeignKey("academic_years.id", name="student_invoices_academic_year_id_fkey")
    )
    period_key: Mapped[str] = mapped_column(String(20))
    due_date: Mapped[date] = mapped_column(Date)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), server_default=text("0"), default=Decimal("0.00")
    )
    late_fee: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), server_default=text("0"), default=Decimal("0.00")
    )
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    status: Mapped[InvoiceStatus] = mapped_column(
        ENUM(
            InvoiceStatus,
            name="invoice_status",
            create_type=False,
            values_callable=lambda items: [item.value for item in items],
        ),
        server_default=text("'open'"),
        default=InvoiceStatus.OPEN,
    )
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )


class StudentInvoiceLine(Base):
    __tablename__ = "student_invoice_lines"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("student_invoices.id", name="student_invoice_lines_invoice_id_fkey"),
    )
    fee_head_id: Mapped[int | None] = mapped_column(
        ForeignKey("fee_heads.id", name="student_invoice_lines_fee_head_id_fkey")
    )
    description: Mapped[str] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    line_type: Mapped[str] = mapped_column(String(20), server_default=text("'fee'"), default="fee")
    # Which fee structure the amount was copied from; such a structure is no longer edited.
    fee_structure_id: Mapped[int | None] = mapped_column(
        ForeignKey("fee_structures.id", name="student_invoice_lines_fee_structure_id_fkey")
    )
