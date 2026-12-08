"""Baseline schema.

Revision ID: 0001
Revises:
Create Date: 2026-12-08

The DDL is in 0001_baseline.sql next to this file.
"""

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "job_runs, notification_log, reconciliation_lines, reconciliation_imports, budgets, "
    "payment_orders, fee_transaction_allocations, late_fee_rules, concessions, school_settings, "
    "otp_challenges, refresh_tokens, audit_logs, expense_approvals, expenses, expense_categories, "
    "approvals, idempotency_keys, cheque_events, fee_transactions, receipt_sequences, "
    "student_invoice_lines, student_invoices, fee_structures, fee_heads, students, classes, "
    "academic_years, users"
)
TYPES = (
    "user_role, payment_mode, cheque_status, invoice_status, fee_frequency, "
    "expense_status, txn_kind"
)


def run_script(sql: str) -> None:
    # no_parameters: send the script as is, so '%' inside the SQL is not read as a placeholder.
    op.get_bind().exec_driver_sql(sql, execution_options={"no_parameters": True})


def upgrade() -> None:
    run_script(Path(__file__).with_name("0001_baseline.sql").read_text(encoding="utf-8"))


def downgrade() -> None:
    """Local use only. Destroys all data; never run against a shared database."""
    run_script(f"DROP TABLE {TABLES}; DROP FUNCTION forbid_mutation(); DROP TYPE {TYPES};")
