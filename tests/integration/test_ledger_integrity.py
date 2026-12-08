"""Append-only ledger: enforced by triggers and, separately, by the application role's grants."""

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from tests.integration.factories import make_ledger

# table -> a column that an UPDATE could try to change
LEDGER_TABLES = {
    "fee_transactions": "receipt_no",
    "fee_transaction_allocations": "amount",
    "cheque_events": "status",
    "audit_logs": "action",
}


def assert_refused(db: Connection, sql: str, reason: str) -> None:
    with pytest.raises(DBAPIError, match=reason), db.begin_nested():
        db.execute(text(sql))


@pytest.mark.parametrize("table", LEDGER_TABLES)
def test_update_is_refused_even_for_the_owner(db: Connection, table: str) -> None:
    make_ledger(db)
    column = LEDGER_TABLES[table]

    assert_refused(db, f"UPDATE {table} SET {column} = {column}", "append-only")


@pytest.mark.parametrize("table", LEDGER_TABLES)
def test_delete_is_refused_even_for_the_owner(db: Connection, table: str) -> None:
    make_ledger(db)

    assert_refused(db, f"DELETE FROM {table}", "append-only")


@pytest.mark.parametrize("table", LEDGER_TABLES)
def test_app_role_may_read_the_ledger_but_not_change_it(db: Connection, table: str) -> None:
    make_ledger(db)
    column = LEDGER_TABLES[table]
    db.execute(text("SET LOCAL ROLE eduledger_app"))

    assert db.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() >= 1
    assert_refused(db, f"UPDATE {table} SET {column} = {column}", "permission denied")
    assert_refused(db, f"DELETE FROM {table}", "permission denied")
    assert_refused(db, f"TRUNCATE {table} CASCADE", "permission denied")


def test_app_role_can_append_to_the_ledger(db: Connection) -> None:
    db.execute(text("SET LOCAL ROLE eduledger_app"))

    ledger = make_ledger(db)

    assert ledger.transaction_id > 0


def test_app_role_cannot_hard_delete_a_student(db: Connection) -> None:
    make_ledger(db)
    db.execute(text("SET LOCAL ROLE eduledger_app"))

    assert_refused(db, "DELETE FROM students", "permission denied")


def test_app_role_cannot_rewrite_the_migration_history(db: Connection) -> None:
    db.execute(text("SET LOCAL ROLE eduledger_app"))

    assert_refused(db, "UPDATE alembic_version SET version_num = 'x'", "permission denied")
