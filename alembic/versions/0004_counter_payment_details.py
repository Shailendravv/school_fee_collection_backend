"""Store what a counter payment is identified by.

`gateway_ref` is unique per payment row, and one receipt writes a row per invoice, so a UPI or
card reference needs its own column. The cheque's bank and date had no column at all.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-08
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE fee_transactions "
        "ADD COLUMN reference VARCHAR(100), "
        "ADD COLUMN cheque_bank VARCHAR(100), "
        "ADD COLUMN cheque_date DATE"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE fee_transactions "
        "DROP COLUMN reference, DROP COLUMN cheque_bank, DROP COLUMN cheque_date"
    )
