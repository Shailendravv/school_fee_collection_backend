from collections.abc import AsyncIterator
from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app import seed_sample
from tests.api.conftest import Query
from tests.api.school import School


@pytest.fixture
async def session(connection: AsyncConnection) -> AsyncIterator[AsyncSession]:
    async with AsyncSession(
        bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
    ) as made:
        yield made


async def counts(query: Query) -> tuple[int, ...]:
    tables = ("students", "classes", "fee_heads", "fee_structures", "student_invoices", "users")
    return tuple([(await query(f"SELECT count(*) AS n FROM {name}"))[0].n for name in tables])


async def test_sample_data_is_labelled_and_billable(session: AsyncSession, query: Query) -> None:
    report = await seed_sample.seed(session, students=20, today=date(2026, 12, 8))

    names = await query("SELECT name, admission_no FROM students")
    assert len(names) == 20
    assert all(r.name.startswith("Sample ") and r.admission_no.startswith("SAMPLE-") for r in names)
    for table in ("classes", "fee_heads"):
        rows = await query(f"SELECT name FROM {table}")
        assert all(row.name.startswith("Sample ") for row in rows)
    periods = await query("SELECT DISTINCT period_key FROM student_invoices ORDER BY 1")
    assert [row.period_key for row in periods] == ["2026-04", "2026-11", "2026-12"]
    invoices = await query("SELECT count(*) AS n FROM student_invoices")
    assert invoices[0].n == 60
    assert [email for email, _ in report.new_staff] == [
        "sample.admin@example.test",
        "sample.accountant@example.test",
        "sample.cashier@example.test",
    ]
    assert len({password for _, password in report.new_staff}) == 3


async def test_running_it_again_adds_nothing(session: AsyncSession, query: Query) -> None:
    await seed_sample.seed(session, students=10, today=date(2026, 12, 8))
    before = await counts(query)

    report = await seed_sample.seed(session, students=10, today=date(2026, 12, 8))

    assert await counts(query) == before
    assert (report.new_students, report.new_invoices, report.new_staff) == (0, 0, [])


async def test_it_refuses_a_database_holding_real_students(
    session: AsyncSession, school: School, query: Query
) -> None:
    await school.student(await school.school_class(), admission_no="ADM-1")
    before = await counts(query)

    with pytest.raises(seed_sample.Refused, match="not sample data"):
        await seed_sample.seed(session, students=5, today=date(2026, 12, 8))

    assert await counts(query) == before


def test_it_refuses_production() -> None:
    with pytest.raises(seed_sample.Refused, match="production"):
        seed_sample.check_environment("production")
    seed_sample.check_environment("local")
    seed_sample.check_environment("preview")
