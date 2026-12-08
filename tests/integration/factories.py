"""Minimal sample rows, inserted with plain SQL because no models exist yet."""

import itertools
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text

_serial = itertools.count(1)


def insert(db: Connection, sql: str, **params: Any) -> int:
    return int(db.execute(text(sql + " RETURNING id"), params).scalar_one())


def make_user(db: Connection, role: str = "admin") -> int:
    return insert(
        db,
        "INSERT INTO users (email, full_name, role) VALUES (:email, 'Sample User', :role)",
        email=f"sample{next(_serial)}@example.test",
        role=role,
    )


@dataclass
class Ledger:
    user_id: int
    year_id: int
    student_id: int
    invoice_id: int
    line_id: int
    transaction_id: int


def make_ledger(db: Connection) -> Ledger:
    """One student with a paid invoice line, plus one row in every append-only table."""
    n = next(_serial)
    user_id = make_user(db, "cashier")
    year_id = insert(
        db,
        "INSERT INTO academic_years (label, starts_on, ends_on) "
        "VALUES (:label, '2026-04-01', '2027-03-31')",
        label=f"S{n}",
    )
    class_id = insert(db, "INSERT INTO classes (name, sort) VALUES (:name, 1)", name=f"Sample {n}")
    student_id = insert(
        db,
        "INSERT INTO students (admission_no, name, class_id) "
        "VALUES (:no, 'Sample Student', :class_id)",
        no=f"SAMPLE-{n}",
        class_id=class_id,
    )
    invoice_id = insert(
        db,
        "INSERT INTO student_invoices (student_id, academic_year_id, period_key, due_date, "
        "subtotal, total_amount) VALUES (:student, :year, '2026-04', '2026-04-10', 1000, 1000)",
        student=student_id,
        year=year_id,
    )
    line_id = insert(
        db,
        "INSERT INTO student_invoice_lines (invoice_id, description, amount) "
        "VALUES (:invoice, 'Sample fee', 1000)",
        invoice=invoice_id,
    )
    transaction_id = insert(
        db,
        "INSERT INTO fee_transactions (invoice_id, receipt_no, amount_paid, payment_mode, "
        "collected_by) VALUES (:invoice, 'REC-2026-0001', 1000, 'cash', :user)",
        invoice=invoice_id,
        user=user_id,
    )
    insert(
        db,
        "INSERT INTO fee_transaction_allocations (transaction_id, invoice_line_id, amount) "
        "VALUES (:txn, :line, 1000)",
        txn=transaction_id,
        line=line_id,
    )
    insert(
        db,
        "INSERT INTO cheque_events (transaction_id, status, noted_by) "
        "VALUES (:txn, 'pending', :user)",
        txn=transaction_id,
        user=user_id,
    )
    insert(
        db,
        "INSERT INTO audit_logs (user_id, action, entity_type) "
        "VALUES (:user, 'sample.action', 'sample')",
        user=user_id,
    )
    return Ledger(user_id, year_id, student_id, invoice_id, line_id, transaction_id)
