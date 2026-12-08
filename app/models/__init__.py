"""Importing this package registers every model on Base.metadata (Alembic relies on it)."""

from app.models.audit_log import AuditLog
from app.models.fees import AcademicYear, FeeHead, FeeStructure, Frequency, SchoolClass
from app.models.invoice import InvoiceStatus, StudentInvoice, StudentInvoiceLine
from app.models.ledger import (
    ChequeEvent,
    ChequeStatus,
    FeeTransaction,
    FeeTransactionAllocation,
    IdempotencyKey,
    PaymentMode,
    ReceiptSequence,
    TransactionKind,
)
from app.models.refresh_token import RefreshToken
from app.models.student import Student
from app.models.user import Role, User

__all__ = [
    "AcademicYear",
    "AuditLog",
    "ChequeEvent",
    "ChequeStatus",
    "FeeHead",
    "FeeStructure",
    "FeeTransaction",
    "FeeTransactionAllocation",
    "Frequency",
    "IdempotencyKey",
    "InvoiceStatus",
    "PaymentMode",
    "ReceiptSequence",
    "RefreshToken",
    "Role",
    "SchoolClass",
    "Student",
    "StudentInvoice",
    "StudentInvoiceLine",
    "TransactionKind",
    "User",
]
