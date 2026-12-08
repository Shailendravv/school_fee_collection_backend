"""Simultaneous payments, committed for real on a database made for this module alone.

Ledger rows cannot be deleted, so the whole database, created here, is removed afterwards.
"""

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from uuid import uuid4

import pytest
from alembic.config import Config
from httpx import AsyncClient, Response
from sqlalchemy import Engine, create_engine, make_url, text

from alembic import command
from app.core import security
from app.core.config import Settings
from app.main import create_app
from app.services.billing import today_in_india
from tests.conftest import BACKEND_DIR, client_for


@pytest.fixture(scope="module")
def database_url(engine: Engine) -> Iterator[str]:
    name = f"eduledger_concurrency_{uuid4().hex[:8]}"
    base = make_url(os.environ["TEST_DATABASE_URL"])
    url = base.set(database=name).render_as_string(hide_password=False)
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        config = Config(str(BACKEND_DIR / "alembic.ini"))
        config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
        config.set_main_option("sqlalchemy.url", url)
        command.upgrade(config, "head")
        yield url
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


class Desk:
    def __init__(self, url: str) -> None:
        self.owner = create_engine(url)

    def insert(self, sql: str, **params: object) -> int:
        with self.owner.begin() as connection:
            return int(connection.execute(text(sql + " RETURNING id"), params).scalar_one())

    def value(self, sql: str, **params: object) -> object:
        with self.owner.connect() as connection:
            return connection.execute(text(sql), params).scalar_one()

    def owing(self) -> tuple[int, int]:
        """A new student who owes 1000.00: (student id, invoice line id)."""
        tag = uuid4().hex[:10]
        class_id = self.insert("INSERT INTO classes (name, sort) VALUES (:n, 1)", n=tag)
        student = self.insert(
            "INSERT INTO students (admission_no, name, class_id) VALUES (:n, 'Sample', :c)",
            n=tag,
            c=class_id,
        )
        invoice = self.insert(
            "INSERT INTO student_invoices (student_id, academic_year_id, period_key, due_date, "
            "subtotal, total_amount) SELECT :s, id, '2026-04', '2026-04-10', 1000, 1000 "
            "FROM academic_years",
            s=student,
        )
        line = self.insert(
            "INSERT INTO student_invoice_lines (invoice_id, description, amount) "
            "VALUES (:i, 'Sample fee', 1000)",
            i=invoice,
        )
        return student, line


@pytest.fixture(scope="module")
def desk(database_url: str) -> Iterator[Desk]:
    counter = Desk(database_url)
    year = today_in_india().year
    counter.insert(
        "INSERT INTO academic_years (label, starts_on, ends_on) VALUES ('C', :a, :b)",
        a=f"{year}-01-01",
        b=f"{year}-12-31",
    )
    yield counter
    counter.owner.dispose()


@pytest.fixture
async def api(database_url: str, desk: Desk) -> AsyncIterator[AsyncClient]:
    # The app's own connections, held to the application role as in production.
    url = make_url(database_url).update_query_dict({"options": "-c role=eduledger_app"})
    settings = Settings(_env_file=None, database_url=url.render_as_string(hide_password=False))
    app = create_app(settings)
    cashier = desk.insert(
        "INSERT INTO users (email, full_name, role) VALUES (:e, 'Sample Cashier', 'cashier')",
        e=f"{uuid4().hex}@example.test",
    )
    token = security.create_access_token(
        cashier, "cashier", settings.jwt_secret.get_secret_value(), ttl_minutes=15
    )
    async with client_for(app) as http:
        http.headers["Authorization"] = f"Bearer {token}"
        yield http
    await app.state.engine.dispose()


async def pay(
    api: AsyncClient, student: int, line: int, amount: str, key: str | None = None
) -> Response:
    return await api.post(
        "/api/v1/collections",
        json={
            "student_id": student,
            "payment_mode": "cash",
            "lines": [{"invoice_line_id": line, "amount": amount}],
        },
        headers={"Idempotency-Key": key or str(uuid4())},
    )


def number_of(response: Response) -> int:
    return int(response.json()["data"]["receipt_no"].rsplit("-", 1)[1])


async def test_twenty_payments_at_once_get_consecutive_receipt_numbers(
    api: AsyncClient, desk: Desk
) -> None:
    students = [desk.owing() for _ in range(20)]
    before = int(str(desk.value("SELECT coalesce(max(last_no), 0) FROM receipt_sequences")))

    responses = await asyncio.gather(*(pay(api, s, line, "10.00") for s, line in students))

    assert [r.status_code for r in responses] == [201] * 20
    assert sorted(map(number_of, responses)) == list(range(before + 1, before + 21))


async def test_the_same_dues_cannot_be_paid_twice_at_once(api: AsyncClient, desk: Desk) -> None:
    student, line = desk.owing()

    responses = await asyncio.gather(*(pay(api, student, line, "1000.00") for _ in range(2)))

    assert sorted(r.status_code for r in responses) == [201, 422]
    total = desk.value(
        "SELECT sum(amount) FROM fee_transaction_allocations WHERE invoice_line_id = :l", l=line
    )
    assert str(total) == "1000.00"


async def test_a_double_click_makes_one_receipt(api: AsyncClient, desk: Desk) -> None:
    student, line = desk.owing()
    key = str(uuid4())

    responses = await asyncio.gather(*(pay(api, student, line, "10.00", key) for _ in range(5)))

    assert [r.status_code for r in responses] == [201] * 5
    assert len({r.json()["data"]["receipt_no"] for r in responses}) == 1
    paid = desk.value(
        "SELECT count(*) FROM fee_transaction_allocations WHERE invoice_line_id = :l", l=line
    )
    assert paid == 1
