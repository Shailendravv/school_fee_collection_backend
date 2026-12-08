from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient

from app.models.fees import Frequency
from app.models.user import Role, User
from tests.api.conftest import MakeUser, Query
from tests.api.school import School

Bearer = Callable[[User], dict[str, str]]


@pytest.fixture
async def accountant(make_user: MakeUser, bearer: Bearer) -> dict[str, str]:
    return bearer(await make_user(Role.ACCOUNTANT))


@pytest.fixture
async def admin(make_user: MakeUser, bearer: Bearer) -> dict[str, str]:
    return bearer(await make_user(Role.ADMIN))


def code(response: Any) -> str:
    return str(response.json()["error"]["code"])


async def audit_actions(query: Query, entity: str, entity_id: int) -> list[str]:
    rows = await query(
        "SELECT action FROM audit_logs WHERE entity_type = :e AND entity_id = :i ORDER BY id",
        e=entity,
        i=entity_id,
    )
    return [row.action for row in rows]


async def test_create_and_list_academic_years(
    api: AsyncClient, accountant: dict[str, str], query: Query
) -> None:
    body = {"label": "2091-92", "starts_on": "2091-04-01", "ends_on": "2092-03-31"}

    created = await api.post("/api/v1/academic-years", json=body, headers=accountant)
    listed = await api.get("/api/v1/academic-years", headers=accountant)

    assert created.status_code == 201
    year = created.json()["data"]
    assert year == body | {"id": year["id"], "is_current": False}
    assert year["id"] in [row["id"] for row in listed.json()["data"]]
    assert await audit_actions(query, "academic_year", year["id"]) == ["academic_year.created"]
    again = await api.post("/api/v1/academic-years", json=body, headers=accountant)
    assert (again.status_code, code(again)) == (409, "ACADEMIC_YEAR_EXISTS")


@pytest.mark.parametrize(
    "body",
    [
        {"label": "2091", "starts_on": "2091-04-01", "ends_on": "2092-03-31"},
        {"label": "2091-92", "starts_on": "2092-04-01", "ends_on": "2092-03-31"},
    ],
    ids=["bad-label", "ends-before-it-starts"],
)
async def test_bad_academic_years_are_refused(
    api: AsyncClient, accountant: dict[str, str], body: dict[str, str]
) -> None:
    response = await api.post("/api/v1/academic-years", json=body, headers=accountant)

    assert response.status_code == 400


async def test_only_one_year_is_current(
    api: AsyncClient, admin: dict[str, str], school: School, query: Query
) -> None:
    first, second = await school.year(), await school.year()

    await api.patch(f"/api/v1/academic-years/{first.id}", json={"is_current": True}, headers=admin)
    response = await api.patch(
        f"/api/v1/academic-years/{second.id}", json={"is_current": True}, headers=admin
    )

    assert response.json()["data"]["is_current"] is True
    current = await query("SELECT id FROM academic_years WHERE is_current")
    assert [row.id for row in current] == [second.id]


async def test_dates_of_a_billed_year_cannot_move(
    api: AsyncClient, admin: dict[str, str], school: School, query: Query
) -> None:
    year, school_class = await school.year(), await school.school_class()
    student = await school.student(school_class)
    await query(
        "INSERT INTO student_invoices (student_id, academic_year_id, period_key, due_date, "
        "subtotal, total_amount) VALUES (:s, :y, '2026-04', '2026-04-10', 1, 1) RETURNING id",
        s=student.id,
        y=year.id,
    )

    response = await api.patch(
        f"/api/v1/academic-years/{year.id}", json={"starts_on": "2026-05-01"}, headers=admin
    )

    assert (response.status_code, code(response)) == (409, "ACADEMIC_YEAR_IN_USE")


async def test_classes_are_listed_in_their_sort_order(
    api: AsyncClient, accountant: dict[str, str]
) -> None:
    later = await api.post(
        "/api/v1/classes", json={"name": "Zeta Test", "sort": 902}, headers=accountant
    )
    earlier = await api.post(
        "/api/v1/classes", json={"name": "Yota Test", "sort": 901}, headers=accountant
    )
    listed = await api.get("/api/v1/classes", headers=accountant)

    assert later.status_code == earlier.status_code == 201
    names = [row["name"] for row in listed.json()["data"]]
    assert names.index("Yota Test") < names.index("Zeta Test")
    again = await api.post(
        "/api/v1/classes", json={"name": "Zeta Test", "sort": 1}, headers=accountant
    )
    assert (again.status_code, code(again)) == (409, "CLASS_EXISTS")


async def test_a_class_can_be_renamed(
    api: AsyncClient, accountant: dict[str, str], school: School, query: Query
) -> None:
    school_class = await school.school_class()

    response = await api.patch(
        f"/api/v1/classes/{school_class.id}", json={"name": "Renamed Test"}, headers=accountant
    )

    assert response.json()["data"] == {"id": school_class.id, "name": "Renamed Test", "sort": 1}
    assert await audit_actions(query, "class", school_class.id) == ["class.updated"]


async def test_fee_heads_are_created_and_deactivated_never_deleted(
    api: AsyncClient, accountant: dict[str, str]
) -> None:
    created = await api.post(
        "/api/v1/fee-heads",
        json={"name": "Test Tuition", "frequency": "monthly"},
        headers=accountant,
    )
    head = created.json()["data"]
    updated = await api.patch(
        f"/api/v1/fee-heads/{head['id']}", json={"is_active": False}, headers=accountant
    )
    deleted = await api.delete(f"/api/v1/fee-heads/{head['id']}", headers=accountant)

    assert created.status_code == 201
    assert head["is_active"] is True
    assert updated.json()["data"]["is_active"] is False
    assert deleted.status_code == 405
    duplicate = await api.post(
        "/api/v1/fee-heads",
        json={"name": "Test Tuition", "frequency": "annual"},
        headers=accountant,
    )
    assert (duplicate.status_code, code(duplicate)) == (409, "FEE_HEAD_EXISTS")


async def test_term_fees_are_refused_until_the_terms_are_defined(
    api: AsyncClient, accountant: dict[str, str]
) -> None:
    response = await api.post(
        "/api/v1/fee-heads", json={"name": "Test Term", "frequency": "term"}, headers=accountant
    )

    assert (response.status_code, code(response)) == (422, "TERM_FEES_NOT_SUPPORTED")


async def structure_body(school: School, **changes: Any) -> dict[str, Any]:
    year, school_class, head = (
        await school.year(),
        await school.school_class(),
        await school.head(),
    )
    return {
        "academic_year_id": year.id,
        "class_id": school_class.id,
        "category": "general",
        "fee_head_id": head.id,
        "amount": "1000.00",
        "due_day": 10,
    } | changes


async def test_create_a_fee_structure_with_money_as_a_string(
    api: AsyncClient, accountant: dict[str, str], school: School
) -> None:
    body = await structure_body(school, amount="1250.5")

    response = await api.post("/api/v1/fee-structures", json=body, headers=accountant)

    assert response.status_code == 201
    data = response.json()["data"]
    assert (data["amount"], data["version"]) == ("1250.50", 1)
    listed = await api.get(
        f"/api/v1/fee-structures?academic_year_id={body['academic_year_id']}", headers=accountant
    )
    assert [row["id"] for row in listed.json()["data"]] == [data["id"]]
    again = await api.post("/api/v1/fee-structures", json=body, headers=accountant)
    assert (again.status_code, code(again)) == (409, "FEE_STRUCTURE_EXISTS")


@pytest.mark.parametrize(
    "change",
    [
        {"amount": 1000.5},
        {"amount": "-1.00"},
        {"amount": "1.005"},
        {"amount": "10000000000.00"},
        {"due_day": 29},
        {"due_day": 0},
        {"category": "General"},
    ],
    ids=["float", "negative", "three-decimals", "too-big", "day-29", "day-0", "category-case"],
)
async def test_bad_fee_structures_are_refused(
    api: AsyncClient, accountant: dict[str, str], school: School, change: dict[str, Any]
) -> None:
    body = await structure_body(school, **change)

    response = await api.post("/api/v1/fee-structures", json=body, headers=accountant)

    assert (response.status_code, code(response)) == (400, "VALIDATION_ERROR")


@pytest.mark.parametrize("field", ["academic_year_id", "class_id", "fee_head_id"])
async def test_a_structure_needs_things_that_exist(
    api: AsyncClient, accountant: dict[str, str], school: School, field: str
) -> None:
    body = await structure_body(school, **{field: 999_999})

    response = await api.post("/api/v1/fee-structures", json=body, headers=accountant)

    assert (response.status_code, code(response)) == (422, "UNKNOWN_REFERENCE")


async def test_an_unused_structure_is_edited_in_place(
    api: AsyncClient, accountant: dict[str, str], school: School, query: Query
) -> None:
    structure = await school.structure(
        await school.year(), await school.school_class(), await school.head()
    )

    response = await api.patch(
        f"/api/v1/fee-structures/{structure.id}", json={"amount": "1100.00"}, headers=accountant
    )

    assert response.status_code == 200
    assert (response.json()["data"]["id"], response.json()["data"]["amount"]) == (
        structure.id,
        "1100.00",
    )
    assert await audit_actions(query, "fee_structure", structure.id) == ["fee_structure.updated"]


async def test_editing_a_billed_structure_makes_a_new_version(
    api: AsyncClient, accountant: dict[str, str], school: School, query: Query
) -> None:
    year, school_class = await school.year(), await school.school_class()
    structure = await school.structure(year, school_class, await school.head(Frequency.MONTHLY))
    await school.student(school_class)
    await api.post(
        "/api/v1/invoices/generate",
        json={"academic_year_id": year.id, "period_key": "2026-04"},
        headers=accountant,
    )

    response = await api.patch(
        f"/api/v1/fee-structures/{structure.id}", json={"amount": "1100.00"}, headers=accountant
    )

    assert response.status_code == 201
    newer = response.json()["data"]
    assert (newer["version"], newer["amount"]) == (2, "1100.00")
    assert newer["id"] != structure.id
    old = await query("SELECT amount FROM fee_structures WHERE id = :i", i=structure.id)
    assert str(old[0].amount) == "1000.00"
    stale = await api.patch(
        f"/api/v1/fee-structures/{structure.id}", json={"amount": "900.00"}, headers=accountant
    )
    assert (stale.status_code, code(stale)) == (409, "FEE_STRUCTURE_SUPERSEDED")


@pytest.mark.parametrize("path", ["academic-years", "classes", "fee-heads", "fee-structures"])
async def test_unknown_ids_are_not_found(
    api: AsyncClient, admin: dict[str, str], path: str
) -> None:
    response = await api.patch(f"/api/v1/{path}/999999", json={}, headers=admin)

    assert (response.status_code, code(response)) == (404, "NOT_FOUND")
