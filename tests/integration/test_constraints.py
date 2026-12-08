"""Money and workflow rules the database enforces on its own."""

from typing import Any

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from tests.integration.factories import insert, make_ledger, make_user

EXPECTED_TABLES = {
    # PRD §6
    "users", "academic_years", "classes", "students", "fee_heads", "fee_structures",
    "student_invoices", "student_invoice_lines", "receipt_sequences", "fee_transactions",
    "cheque_events", "idempotency_keys", "approvals", "expense_categories", "expenses",
    "expense_approvals", "audit_logs",
    # DATABASE.md §3
    "refresh_tokens", "otp_challenges", "school_settings", "concessions", "late_fee_rules",
    "fee_transaction_allocations", "payment_orders", "budgets", "reconciliation_imports",
    "reconciliation_lines", "notification_log", "job_runs",
}  # fmt: skip


def assert_violates(db: Connection, constraint: str, sql: str, **params: Any) -> None:
    with pytest.raises(IntegrityError, match=constraint), db.begin_nested():
        db.execute(text(sql), params)


def test_baseline_creates_exactly_the_approved_tables(db: Connection) -> None:
    rows = db.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'"))

    assert set(rows.scalars()) - {"alembic_version"} == EXPECTED_TABLES


def test_money_columns_are_never_floating_point(db: Connection) -> None:
    rows = db.execute(
        text(
            "SELECT table_name || '.' || column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND data_type IN ('real', 'double precision', 'money')"
        )
    )

    assert list(rows.scalars()) == []


def test_new_users_are_not_forced_to_change_password(db: Connection) -> None:
    user_id = make_user(db)

    flag = db.execute(
        text("SELECT must_change_password FROM users WHERE id = :id"), {"id": user_id}
    ).scalar_one()

    assert flag is False


def test_nobody_can_approve_their_own_request(db: Connection) -> None:
    user_id = make_user(db)

    assert_violates(
        db,
        "approvals_check",
        "INSERT INTO approvals (kind, entity_type, entity_id, requested_by, decided_by) "
        "VALUES ('reversal', 'fee_transaction', 1, :user, :user)",
        user=user_id,
    )


def test_nobody_can_approve_their_own_expense(db: Connection) -> None:
    user_id = make_user(db)
    category_id = insert(db, "INSERT INTO expense_categories (name) VALUES ('Sample category')")

    assert_violates(
        db,
        "expenses_check",
        "INSERT INTO expenses (voucher_no, category_id, vendor_name, amount, submitted_by, "
        "approved_by) VALUES ('VCH-1', :category, 'Sample Vendor', 10, :user, :user)",
        category=category_id,
        user=user_id,
    )


def test_a_period_is_invoiced_only_once_per_student(db: Connection) -> None:
    ledger = make_ledger(db)

    assert_violates(
        db,
        "student_invoices_student_id_academic_year_id_period_key_key",
        "INSERT INTO student_invoices (student_id, academic_year_id, period_key, due_date, "
        "subtotal, total_amount) VALUES (:student, :year, '2026-04', '2026-04-10', 1, 1)",
        student=ledger.student_id,
        year=ledger.year_id,
    )


def test_invoice_total_must_add_up(db: Connection) -> None:
    ledger = make_ledger(db)

    assert_violates(
        db,
        "student_invoices_check",
        "INSERT INTO student_invoices (student_id, academic_year_id, period_key, due_date, "
        "subtotal, total_amount) VALUES (:student, :year, '2026-05', '2026-05-10', 100, 99)",
        student=ledger.student_id,
        year=ledger.year_id,
    )


def test_a_gateway_payment_is_recorded_only_once(db: Connection) -> None:
    ledger = make_ledger(db)
    sql = (
        "INSERT INTO fee_transactions (invoice_id, receipt_no, amount_paid, payment_mode, "
        "gateway_ref, collected_by) VALUES (:invoice, 'REC-2026-0002', 5, 'online', 'pay_1', :user)"
    )
    params = {"invoice": ledger.invoice_id, "user": ledger.user_id}
    db.execute(text(sql), params)

    assert_violates(db, "fee_txn_gateway_ref", sql, **params)


def test_a_reversal_must_point_at_what_it_reverses(db: Connection) -> None:
    ledger = make_ledger(db)

    assert_violates(
        db,
        "fee_transactions_check",
        "INSERT INTO fee_transactions (invoice_id, receipt_no, kind, amount_paid, payment_mode, "
        "collected_by) VALUES (:invoice, 'REC-2026-0003', 'reversal', -5, 'cash', :user)",
        invoice=ledger.invoice_id,
        user=ledger.user_id,
    )


def test_only_one_academic_year_is_current(db: Connection) -> None:
    sql = (
        "INSERT INTO academic_years (label, starts_on, ends_on, is_current) "
        "VALUES (:label, '2026-04-01', '2027-03-31', TRUE)"
    )
    db.execute(text(sql), {"label": "C1"})

    assert_violates(db, "one_current_year", sql, label="C2")
