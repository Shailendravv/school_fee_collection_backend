from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.models.invoice import InvoiceStatus


class InvoiceGenerate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    academic_year_id: int
    # The month being billed, such as "2026-04".
    period_key: str = Field(max_length=20)
    class_id: int | None = None


class GenerateResult(BaseModel):
    created: int
    skipped_existing: int
    # No fee structure at all for the student's class and category: probably a setup gap.
    skipped_no_structure: int
    skipped_nothing_due: int


class InvoiceRead(BaseModel):
    id: int
    student_id: int
    student_name: str
    admission_no: str
    academic_year_id: int
    period_key: str
    due_date: date
    subtotal: Decimal
    discount_amount: Decimal
    late_fee: Decimal
    total_amount: Decimal
    status: InvoiceStatus


class InvoiceLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    fee_head_id: int | None
    description: str
    amount: Decimal
    line_type: str


class InvoiceDetail(InvoiceRead):
    lines: list[InvoiceLineRead]


class DueLine(BaseModel):
    invoice_line_id: int
    invoice_id: int
    fee_head: str | None
    description: str
    period_key: str
    due_date: date
    amount: Decimal
    outstanding: Decimal
    line_type: str
    overdue_days: int


class DuesRead(BaseModel):
    student_id: int
    total_outstanding: Decimal
    lines: list[DueLine]
