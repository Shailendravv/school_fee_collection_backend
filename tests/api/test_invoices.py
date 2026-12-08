from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest
from httpx import AsyncClient

from app.models.fees import AcademicYear, Frequency, SchoolClass
from app.models.student import Student
from app.models.user import Role, User
from tests.api.conftest import MakeUser, Query
from tests.api.school import School

Bearer = Callable[[User], dict[str, str]]


@pytest.fixture
async def accountant(make_user: MakeUser, bearer: Bearer) -> dict[str, str]:
    return bearer(await make_user(Role.ACCOUNTANT))


@dataclass
class Billing:
    year: AcademicYear
    school_class: SchoolClass
    student: Student


@pytest.fixture
async def billing(school: School) -> Billing:
    """One class with monthly 1000, quarterly 300, annual 500, and heads that never bulk-bill."""
    year, school_class = await school.year(), await school.school_class()
    for frequency, amount, due_day, name in (
        (Frequency.MONTHLY, "1000.00", 10, "Test Tuition A"),
        (Frequency.QUARTERLY, "300.00", 5, "Test Lab A"),
        (Frequency.ANNUAL, "500.00", 20, "Test Annual A"),
        (Frequency.ONE_TIME, "9000.00", 1, "Test Admission A"),
    ):
        await school.structure(
            year,
            school_class,
            await school.head(frequency, name=name),
            amount,
            due_day=due_day,
        )
    return Billing(year, school_class, await school.student(school_class))


async def generate(
    api: AsyncClient, headers: dict[str, str], year: AcademicYear, period: str, **extra: Any
) -> dict[str, Any]:
    response = await api.post(
        "/api/v1/invoices/generate",
        json={"academic_year_id": year.id, "period_key": period} | extra,
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return dict(response.json()["data"])


async def invoices(api: AsyncClient, headers: dict[str, str], student: Student) -> list[Any]:
    response = await api.get(f"/api/v1/invoices?student_id={student.id}", headers=headers)
    return list(response.json()["data"])


async def test_the_first_month_bills_every_frequency_but_one_time(
    api: AsyncClient, accountant: dict[str, str], billing: Billing, query: Query
) -> None:
    result = await generate(api, accountant, billing.year, "2026-04")

    assert result == {
        "created": 1,
        "skipped_existing": 0,
        "skipped_no_structure": 0,
        "skipped_nothing_due": 0,
    }
    [invoice] = await invoices(api, accountant, billing.student)
    assert (invoice["total_amount"], invoice["due_date"]) == ("1800.00", "2026-04-05")
    assert invoice["status"] == "open"
    detail = await api.get(f"/api/v1/invoices/{invoice['id']}", headers=accountant)
    assert sorted(
        (line["description"], line["amount"]) for line in detail.json()["data"]["lines"]
    ) == [("Test Annual A", "500.00"), ("Test Lab A", "300.00"), ("Test Tuition A", "1000.00")]
    audit = await query(
        "SELECT new_value FROM audit_logs WHERE action = 'invoices.generated' "
        "ORDER BY id DESC LIMIT 1"
    )
    assert audit[0].new_value["created"] == 1


@pytest.mark.parametrize(
    ("period", "total"), [("2026-05", "1000.00"), ("2026-07", "1300.00"), ("2027-03", "1000.00")]
)
async def test_later_months_bill_only_what_falls_due(
    api: AsyncClient, accountant: dict[str, str], billing: Billing, period: str, total: str
) -> None:
    await generate(api, accountant, billing.year, period)

    [invoice] = await invoices(api, accountant, billing.student)

    assert invoice["total_amount"] == total


async def test_running_twice_creates_nothing_and_changes_nothing(
    api: AsyncClient, accountant: dict[str, str], billing: Billing, query: Query
) -> None:
    await generate(api, accountant, billing.year, "2026-05")
    lines_before = await query("SELECT count(*) AS n FROM student_invoice_lines")

    second = await generate(api, accountant, billing.year, "2026-05")

    assert (second["created"], second["skipped_existing"]) == (0, 1)
    assert await query("SELECT count(*) AS n FROM student_invoice_lines") == lines_before


async def test_students_without_fees_or_not_active_are_not_billed(
    api: AsyncClient, accountant: dict[str, str], billing: Billing, school: School
) -> None:
    no_structure = await school.student(billing.school_class, category="staff_ward")
    gone = await school.student(billing.school_class, status="inactive")

    result = await generate(api, accountant, billing.year, "2026-05")

    assert (result["created"], result["skipped_no_structure"]) == (1, 1)
    assert await invoices(api, accountant, no_structure) == []
    assert await invoices(api, accountant, gone) == []


async def test_a_month_with_nothing_due_makes_no_empty_invoice(
    api: AsyncClient, accountant: dict[str, str], school: School
) -> None:
    year, school_class = await school.year(), await school.school_class()
    await school.structure(year, school_class, await school.head(Frequency.ANNUAL))
    await school.structure(year, school_class, await school.head(Frequency.MONTHLY), "0.00")
    student = await school.student(school_class)

    result = await generate(api, accountant, year, "2026-06")

    assert (result["created"], result["skipped_nothing_due"]) == (0, 1)
    assert await invoices(api, accountant, student) == []


async def test_an_inactive_fee_head_is_not_billed(
    api: AsyncClient, accountant: dict[str, str], school: School
) -> None:
    year, school_class = await school.year(), await school.school_class()
    await school.structure(year, school_class, await school.head(is_active=False))
    await school.student(school_class)

    result = await generate(api, accountant, year, "2026-06")

    assert (result["created"], result["skipped_nothing_due"]) == (0, 1)


async def test_a_run_can_be_limited_to_one_class(
    api: AsyncClient, accountant: dict[str, str], billing: Billing, school: School
) -> None:
    other_class = await school.school_class()
    await school.structure(billing.year, other_class, await school.head())
    other = await school.student(other_class)

    result = await generate(
        api, accountant, billing.year, "2026-05", class_id=billing.school_class.id
    )

    assert result["created"] == 1
    assert await invoices(api, accountant, other) == []


async def test_a_new_fee_version_applies_to_new_invoices_only(
    api: AsyncClient, accountant: dict[str, str], school: School
) -> None:
    year, school_class = await school.year(), await school.school_class()
    structure = await school.structure(year, school_class, await school.head())
    student = await school.student(school_class)
    await generate(api, accountant, year, "2026-05")

    await api.patch(
        f"/api/v1/fee-structures/{structure.id}", json={"amount": "1200.00"}, headers=accountant
    )
    await generate(api, accountant, year, "2026-06")

    amounts = {i["period_key"]: i["total_amount"] for i in await invoices(api, accountant, student)}
    assert amounts == {"2026-05": "1000.00", "2026-06": "1200.00"}


async def test_totals_always_equal_the_lines(
    api: AsyncClient, accountant: dict[str, str], billing: Billing, query: Query
) -> None:
    await generate(api, accountant, billing.year, "2026-04")

    wrong = await query(
        "SELECT i.id FROM student_invoices i JOIN student_invoice_lines l ON l.invoice_id = i.id "
        "WHERE i.academic_year_id = :y GROUP BY i.id "
        "HAVING i.total_amount <> sum(l.amount) OR i.subtotal <> "
        "sum(l.amount) FILTER (WHERE l.line_type = 'fee')",
        y=billing.year.id,
    )

    assert wrong == []


@pytest.mark.parametrize(
    ("change", "status", "error"),
    [
        ({"period_key": "2027-04"}, 422, "INVALID_PERIOD"),
        ({"period_key": "2026-Q1"}, 422, "INVALID_PERIOD"),
        ({"academic_year_id": 999_999}, 422, "UNKNOWN_REFERENCE"),
        ({"class_id": 999_999}, 422, "UNKNOWN_REFERENCE"),
    ],
)
async def test_bad_generate_requests_are_refused(
    api: AsyncClient,
    accountant: dict[str, str],
    billing: Billing,
    change: dict[str, Any],
    status: int,
    error: str,
) -> None:
    body = {"academic_year_id": billing.year.id, "period_key": "2026-05"} | change

    response = await api.post("/api/v1/invoices/generate", json=body, headers=accountant)

    assert (response.status_code, response.json()["error"]["code"]) == (status, error)


async def test_dues_are_oldest_first_and_reduced_by_what_was_paid(
    api: AsyncClient,
    accountant: dict[str, str],
    billing: Billing,
    make_user: MakeUser,
    query: Query,
) -> None:
    await generate(api, accountant, billing.year, "2026-05")
    await generate(api, accountant, billing.year, "2026-04")
    cashier = await make_user(Role.CASHIER)
    url = f"/api/v1/students/{billing.student.id}/dues"
    before = (await api.get(url, headers=accountant)).json()["data"]
    assert [line["period_key"] for line in before["lines"]] == ["2026-04"] * 3 + ["2026-05"]
    assert before["total_outstanding"] == "2800.00"

    tuition = next(x for x in before["lines"] if x["description"] == "Test Tuition A")
    paid = await query(
        "INSERT INTO fee_transactions (invoice_id, receipt_no, amount_paid, payment_mode, "
        "collected_by) VALUES (:i, 'TEST-1', 400, 'cash', :u) RETURNING id",
        i=tuition["invoice_id"],
        u=cashier.id,
    )
    await query(
        "INSERT INTO fee_transaction_allocations (transaction_id, invoice_line_id, amount) "
        "VALUES (:t, :l, 400) RETURNING id",
        t=paid[0].id,
        l=tuition["invoice_line_id"],
    )
    after = (await api.get(url, headers=accountant)).json()["data"]

    line = next(x for x in after["lines"] if x["invoice_line_id"] == tuition["invoice_line_id"])
    assert (line["amount"], line["outstanding"]) == ("1000.00", "600.00")
    assert after["total_outstanding"] == "2400.00"
    assert line["overdue_days"] > 0


async def test_a_parent_can_open_their_childs_invoice_only(
    api: AsyncClient,
    accountant: dict[str, str],
    billing: Billing,
    make_user: MakeUser,
    bearer: Bearer,
    school: School,
) -> None:
    parent = await make_user(Role.PARENT)
    child = await school.student(billing.school_class, parent_user_id=parent.id)
    await generate(api, accountant, billing.year, "2026-05")
    [mine] = await invoices(api, accountant, child)
    [theirs] = await invoices(api, accountant, billing.student)

    own = await api.get(f"/api/v1/invoices/{mine['id']}", headers=bearer(parent))
    other = await api.get(f"/api/v1/invoices/{theirs['id']}", headers=bearer(parent))

    assert own.status_code == 200
    assert other.status_code == 404


async def test_invoices_can_be_filtered(
    api: AsyncClient, accountant: dict[str, str], billing: Billing
) -> None:
    await generate(api, accountant, billing.year, "2026-04")
    await generate(api, accountant, billing.year, "2026-05")
    base = f"/api/v1/invoices?class_id={billing.school_class.id}"

    by_period = await api.get(f"{base}&period_key=2026-05", headers=accountant)
    paid = await api.get(f"{base}&status=paid", headers=accountant)

    assert [row["period_key"] for row in by_period.json()["data"]] == ["2026-05"]
    assert paid.json()["meta"]["total"] == 0
