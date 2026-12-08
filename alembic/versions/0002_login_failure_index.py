"""Index for the login rate limit, which counts recent failures in audit_logs.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX audit_login_failures ON audit_logs ((new_value ->> 'login_hash'), created_at) "
        "WHERE action = 'auth.login_failed'"
    )


def downgrade() -> None:
    op.execute("DROP INDEX audit_login_failures")
