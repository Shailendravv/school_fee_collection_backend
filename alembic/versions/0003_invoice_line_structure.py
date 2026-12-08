"""Record which fee structure each invoice line was copied from.

Without the link there is no exact way to tell whether a structure has been billed, and a
billed structure must get a new version instead of being edited.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-08
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE student_invoice_lines ADD COLUMN fee_structure_id INT "
        "CONSTRAINT student_invoice_lines_fee_structure_id_fkey REFERENCES fee_structures(id)"
    )
    op.execute(
        "CREATE INDEX invoice_lines_structure ON student_invoice_lines (fee_structure_id) "
        "WHERE fee_structure_id IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE student_invoice_lines DROP COLUMN fee_structure_id")
