"""Taking a payment at the counter."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any
from uuid import uuid4

import pytest
from httpx import AsyncClient, Response

from app.models.fees import AcademicYear
from app.models.invoice import StudentInvoiceLine
from app.models.student import Student
from app.models.user import Role, User
from app.services.billing import today_in_india
from tests.api.conftest import MakeUser, Query
from tests.api.school import School

Bearer = Callable[[User], dict[str, str]]
Pay = Callable[..., Awaitable[Response]]
URL = "/api/v1/collections"


async def year_covering_today(school: School) -> AcademicYear:
    today = today_in_india()
    return await school.year(
        starts_on=today - timedelta(days=180), ends_on=today + timedelta(days=180)
    )


@dataclass
class Counter:
    cashier: User
    student: Student
    april: list[StudentInvoiceLine]
    may: list[StudentInvoiceLine]


@pytest.fixture
async def counter(school: School, make_user: MakeUser) -> Counter:
    year = await year_covering_today(school)
    student = await school.student(await school.school_class())
    _, april = await school.invoice(student, year, "1000.00", "500.00", period_key="2026-04")
    _, may = await school.invoice(student, year, "1000.00", period_key="2026-05")
    return Counter(await make_user(Role.CASHIER), student, april, may)


def payment(
    counter: Counter, *lines: tuple[StudentInvoiceLine, Any], **fields: Any
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "student_id": counter.student.id,
        "payment_mode": "cash",
        "lines": [{"invoice_line_id": line.id, "amount": amount} for line, amount in lines],
    }
    return body | fields


def cheque(dated: date) -> dict[str, str]:
    return {"number": "004512", "bank": "Sample Bank", "date": dated.isoformat()}


@pytest.fixture
def pay(api: AsyncClient, bearer: Bearer, counter: Counter) -> Pay:
    async def send(
        body: dict[str, Any], key: str | None = None, user: User | None = None
    ) -> Response:
        headers = bearer(user or counter.cashier) | {"Idempotency-Key": key or str(uuid4())}
        return await api.post(URL, json=body, headers=headers)

    return send


def code(response: Response) -> str:
    return str(response.json()["error"]["code"])


def number_of(response: Response) -> int:
    return int(response.json()["data"]["receipt_no"].rsplit("-", 1)[1])


async def statuses(query: Query, counter: Counter) -> list[str]:
    rows = await query(
        "SELECT status::text FROM student_invoices WHERE student_id = :id ORDER BY period_key",
        id=counter.student.id,
    )
    return [row[0] for row in rows]


async def ledger(query: Query, counter: Counter) -> list[Any]:
    return await query(
        "SELECT t.* FROM fee_transactions t JOIN student_invoices i ON i.id = t.invoice_id "
        "WHERE i.student_id = :id ORDER BY t.id",
        id=counter.student.id,
    )


async def test_a_payment_writes_one_transaction_per_invoice_under_one_receipt(
    pay: Pay, counter: Counter, query: Query
) -> None:
    response = await pay(
        payment(
            counter,
            (counter.april[0], "1000.00"),
            (counter.april[1], "200.00"),
            (counter.may[0], "1000.00"),
        )
    )

    assert response.status_code == 201
    data = response.json()["data"]
    assert data["total"] == "2200.00"
    assert data["receipt_no"].startswith("REC-")
    assert data["pdf_url"] is None
    rows = await ledger(query, counter)
    assert [(str(row.amount_paid), row.kind, row.payment_mode) for row in rows] == [
        ("1200.00", "payment", "cash"),
        ("1000.00", "payment", "cash"),
    ]
    assert {row.receipt_no for row in rows} == {data["receipt_no"]}
    assert [row.id for row in rows] == data["transaction_ids"]
    assert {row.collected_by for row in rows} == {counter.cashier.id}
    assert await statuses(query, counter) == ["partial", "paid"]


async def test_receipt_numbers_count_up_and_carry_the_academic_year(
    pay: Pay, counter: Counter
) -> None:
    first = await pay(payment(counter, (counter.april[0], "100.00")))
    second = await pay(payment(counter, (counter.april[0], "100.00")))

    year = (today_in_india() - timedelta(days=180)).year
    assert first.json()["data"]["receipt_no"] == f"REC-{year}-{number_of(first):04d}"
    assert number_of(second) == number_of(first) + 1


async def test_a_refused_payment_uses_no_receipt_number(pay: Pay, counter: Counter) -> None:
    first = await pay(payment(counter, (counter.april[0], "100.00")))
    refused = await pay(payment(counter, (counter.april[0], "5000.00")))
    second = await pay(payment(counter, (counter.april[0], "100.00")))

    assert refused.status_code == 422
    assert number_of(second) == number_of(first) + 1


async def test_paying_the_rest_marks_the_invoice_paid_and_clears_the_dues(
    pay: Pay, counter: Counter, api: AsyncClient, bearer: Bearer, query: Query
) -> None:
    await pay(payment(counter, (counter.april[0], "400.00")))
    await pay(payment(counter, (counter.april[0], "600.00"), (counter.april[1], "500.00")))

    dues = await api.get(
        f"/api/v1/students/{counter.student.id}/dues", headers=bearer(counter.cashier)
    )
    assert dues.json()["data"]["total_outstanding"] == "1000.00"
    assert await statuses(query, counter) == ["paid", "open"]


async def test_the_payment_is_audited(pay: Pay, counter: Counter, query: Query) -> None:
    data = (await pay(payment(counter, (counter.april[0], "100.00")))).json()["data"]

    rows = await query(
        "SELECT user_id, new_value FROM audit_logs WHERE action = 'collection.posted' "
        "AND entity_id = :id",
        id=data["transaction_ids"][0],
    )
    assert rows[0].user_id == counter.cashier.id
    assert rows[0].new_value["receipt_no"] == data["receipt_no"]
    assert rows[0].new_value["total"] == "100.00"


async def test_a_upi_reference_covers_every_invoice_it_pays(
    pay: Pay, counter: Counter, query: Query
) -> None:
    response = await pay(
        payment(
            counter,
            (counter.april[0], "100.00"),
            (counter.may[0], "100.00"),
            payment_mode="upi",
            reference="  UPI123456  ",
        )
    )

    assert response.status_code == 201
    assert [row.reference for row in await ledger(query, counter)] == ["UPI123456"] * 2


@pytest.mark.parametrize("mode", ["cheque", "dd"])
async def test_a_cheque_is_recorded_as_pending(
    pay: Pay, counter: Counter, query: Query, mode: str
) -> None:
    today = today_in_india()
    response = await pay(
        payment(counter, (counter.april[0], "100.00"), payment_mode=mode, cheque=cheque(today))
    )

    assert response.status_code == 201
    row = (await ledger(query, counter))[0]
    assert (row.cheque_no, row.cheque_bank, row.cheque_date, row.cheque_status) == (
        "004512",
        "Sample Bank",
        today,
        "pending",
    )
    events = await query(
        "SELECT status::text, noted_by FROM cheque_events WHERE transaction_id = :id", id=row.id
    )
    assert [tuple(event) for event in events] == [("pending", counter.cashier.id)]


@pytest.mark.parametrize("offset", [-91, 91])
async def test_a_cheque_dated_far_from_today_is_refused(
    pay: Pay, counter: Counter, offset: int
) -> None:
    dated = today_in_india() + timedelta(days=offset)
    response = await pay(
        payment(counter, (counter.april[0], "100.00"), payment_mode="cheque", cheque=cheque(dated))
    )

    assert (response.status_code, code(response)) == (422, "CHEQUE_DATE_OUT_OF_RANGE")


@pytest.mark.parametrize(
    "fields",
    [
        {"payment_mode": "online"},
        {"payment_mode": "upi"},
        {"payment_mode": "card", "reference": "   "},
        {"payment_mode": "cheque"},
        {"payment_mode": "cash", "reference": "X1"},
        {
            "payment_mode": "cheque",
            "cheque": {"number": "45", "bank": "Sample Bank", "date": "2026-12-08"},
        },
        {"lines": []},
    ],
)
async def test_missing_or_wrong_details_are_refused(
    pay: Pay, counter: Counter, fields: dict[str, Any]
) -> None:
    response = await pay(payment(counter, (counter.april[0], "100.00")) | fields)

    assert (response.status_code, code(response)) == (400, "VALIDATION_ERROR")


@pytest.mark.parametrize("amount", ["0.00", "-5.00", "1.005", 100])
async def test_an_amount_must_be_positive_money_sent_as_text(
    pay: Pay, counter: Counter, amount: Any
) -> None:
    response = await pay(payment(counter, (counter.april[0], amount)))

    assert response.status_code == 400


async def test_one_line_cannot_be_listed_twice(pay: Pay, counter: Counter) -> None:
    line = counter.april[0]
    response = await pay(payment(counter, (line, "600.00"), (line, "600.00")))

    assert response.status_code == 400


async def test_more_than_the_outstanding_is_refused_and_writes_nothing(
    pay: Pay, counter: Counter, query: Query
) -> None:
    await pay(payment(counter, (counter.april[0], "900.00")))
    response = await pay(
        payment(counter, (counter.may[0], "1000.00"), (counter.april[0], "100.01"))
    )

    assert (response.status_code, code(response)) == (422, "LINE_AMOUNT_EXCEEDS_OUTSTANDING")
    assert len(await ledger(query, counter)) == 1


async def test_a_paid_invoice_takes_no_more(pay: Pay, counter: Counter) -> None:
    await pay(payment(counter, (counter.may[0], "1000.00")))
    response = await pay(payment(counter, (counter.may[0], "1.00")))

    assert (response.status_code, code(response)) == (422, "INVOICE_ALREADY_PAID")


async def test_another_students_line_is_refused(pay: Pay, counter: Counter, school: School) -> None:
    other = await school.student(await school.school_class())
    _, lines = await school.invoice(other, await school.year(), "100.00")

    response = await pay(payment(counter, (lines[0], "100.00")))

    assert (response.status_code, code(response)) == (422, "LINE_NOT_FOR_STUDENT")


async def test_an_unknown_line_or_student_is_not_found(pay: Pay, counter: Counter) -> None:
    body = payment(counter, (counter.april[0], "100.00"))

    unknown_line = await pay(body | {"lines": [{"invoice_line_id": 999999999, "amount": "1.00"}]})
    unknown_student = await pay(body | {"student_id": 999999999})

    assert (unknown_line.status_code, code(unknown_line)) == (404, "INVOICE_LINE_NOT_FOUND")
    assert unknown_student.status_code == 404


async def test_without_an_academic_year_for_today_nothing_is_taken(
    api: AsyncClient, bearer: Bearer, school: School, make_user: MakeUser
) -> None:
    past = await school.year(starts_on=date(2001, 4, 1), ends_on=date(2002, 3, 31))
    student = await school.student(await school.school_class())
    _, lines = await school.invoice(student, past, "100.00")
    cashier = await make_user(Role.CASHIER)

    response = await api.post(
        URL,
        json={
            "student_id": student.id,
            "payment_mode": "cash",
            "lines": [{"invoice_line_id": lines[0].id, "amount": "100.00"}],
        },
        headers=bearer(cashier) | {"Idempotency-Key": str(uuid4())},
    )

    assert (response.status_code, code(response)) == (422, "NO_ACADEMIC_YEAR")


@pytest.mark.parametrize(
    ("headers", "expected"),
    [({}, "MISSING_IDEMPOTENCY_KEY"), ({"Idempotency-Key": "abc"}, "INVALID_IDEMPOTENCY_KEY")],
)
async def test_a_payment_needs_an_idempotency_key(
    api: AsyncClient,
    bearer: Bearer,
    counter: Counter,
    headers: dict[str, str],
    expected: str,
) -> None:
    response = await api.post(
        URL,
        json=payment(counter, (counter.april[0], "100.00")),
        headers=bearer(counter.cashier) | headers,
    )

    assert (response.status_code, code(response)) == (400, expected)


async def test_sending_the_same_payment_again_returns_the_same_receipt(
    pay: Pay, counter: Counter, query: Query
) -> None:
    key = str(uuid4())
    body = payment(counter, (counter.april[0], "1000.00"), (counter.april[1], "500.00"))

    first = await pay(body, key)
    again = await pay(body | {"lines": body["lines"][::-1]}, key)

    assert (first.status_code, again.status_code) == (201, 201)
    assert again.json() == first.json()
    assert len(await ledger(query, counter)) == 1


async def test_a_key_cannot_be_reused_for_a_different_payment_or_person(
    pay: Pay, counter: Counter, make_user: MakeUser
) -> None:
    key = str(uuid4())
    body = payment(counter, (counter.april[0], "100.00"))
    first = (await pay(body, key)).json()["data"]

    changed = await pay(payment(counter, (counter.april[0], "200.00")), key)
    other = await pay(body, key, await make_user(Role.CASHIER))

    assert (changed.status_code, code(changed)) == (409, "IDEMPOTENCY_KEY_REUSED")
    assert changed.json()["error"]["details"] == {"receipt_no": first["receipt_no"]}
    assert (other.status_code, other.json()["error"]["details"]) == (409, {})


async def test_a_refused_payment_can_be_corrected_with_the_same_key(
    pay: Pay, counter: Counter
) -> None:
    key = str(uuid4())
    await pay(payment(counter, (counter.april[0], "5000.00")), key)

    response = await pay(payment(counter, (counter.april[0], "100.00")), key)

    assert response.status_code == 201


@pytest.mark.parametrize("role", [Role.CASHIER, Role.ACCOUNTANT, Role.ADMIN])
async def test_every_staff_role_may_take_a_payment(
    pay: Pay, counter: Counter, make_user: MakeUser, role: Role
) -> None:
    response = await pay(payment(counter, (counter.april[0], "100.00")), user=await make_user(role))

    assert response.status_code == 201
