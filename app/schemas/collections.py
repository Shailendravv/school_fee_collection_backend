import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.models.ledger import ChequeStatus, PaymentMode
from app.schemas.money import Money

Reference = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
BankName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
ChequeNumber = Annotated[str, StringConstraints(pattern=r"^\d{6}$")]

# Online payments arrive only through the gateway webhook, never through the counter.
CounterMode = Literal["cash", "upi", "cheque", "dd", "card"]


class ChequeDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: ChequeNumber
    bank: BankName
    date: dt.date


class CollectionLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoice_line_id: int
    amount: Annotated[Money, Field(gt=0)]


class CollectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    student_id: int
    payment_mode: CounterMode
    reference: Reference | None = None
    cheque: ChequeDetails | None = None
    lines: list[CollectionLine] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def details_match_the_mode(self) -> Self:
        needs_reference = self.payment_mode in ("upi", "card")
        needs_cheque = self.payment_mode in ("cheque", "dd")
        if needs_reference != (self.reference is not None):
            raise ValueError("UPI and card payments take a reference; other modes do not")
        if needs_cheque != (self.cheque is not None):
            raise ValueError("Cheque and DD payments take cheque details; other modes do not")
        if len({line.invoice_line_id for line in self.lines}) != len(self.lines):
            raise ValueError("Each invoice line may be listed once")
        return self


class CollectionRead(BaseModel):
    receipt_no: str
    total: Decimal
    transaction_ids: list[int]
    # Receipt PDFs are not built yet; the receipt page is printed from the browser.
    pdf_url: str | None = None


class ChequeRead(BaseModel):
    number: str
    bank: str | None
    date: dt.date | None
    status: ChequeStatus


class ReceiptLine(BaseModel):
    description: str
    period_key: str
    amount: Decimal


class ReceiptRead(BaseModel):
    receipt_no: str
    issued_at: dt.datetime
    # Empty until school settings are built.
    school_name: str | None
    student_id: int
    student_name: str
    admission_no: str
    class_name: str = Field(serialization_alias="class")
    section: str | None
    payment_mode: PaymentMode
    reference: str | None
    cheque: ChequeRead | None
    collected_by: str
    lines: list[ReceiptLine]
    total: Decimal


class ReceiptSummary(BaseModel):
    receipt_no: str
    issued_at: dt.datetime
    payment_mode: PaymentMode
    total: Decimal
