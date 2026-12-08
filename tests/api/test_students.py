from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient

from app.models.user import Role, User
from tests.api.conftest import MakeUser, Query
from tests.api.school import School

Bearer = Callable[[User], dict[str, str]]


@pytest.fixture
async def accountant(make_user: MakeUser, bearer: Bearer) -> dict[str, str]:
    return bearer(await make_user(Role.ACCOUNTANT))


@pytest.fixture
async def cashier(make_user: MakeUser, bearer: Bearer) -> dict[str, str]:
    return bearer(await make_user(Role.CASHIER))


async def search(api: AsyncClient, headers: dict[str, str], **params: Any) -> list[str]:
    response = await api.get("/api/v1/students", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return [row["name"] for row in response.json()["data"]]


async def test_create_a_student(
    api: AsyncClient, accountant: dict[str, str], school: School, query: Query
) -> None:
    school_class = await school.school_class(name="Test Five")
    body = {
        "admission_no": "TEST-NEW-1",
        "name": "  Test Asha  ",
        "class_id": school_class.id,
        "section": "B",
        "parent_name": "Test Parent",
        "parent_phone": "98123 45621",
    }

    response = await api.post("/api/v1/students", json=body, headers=accountant)

    assert response.status_code == 201
    data = response.json()["data"]
    assert data == {
        "id": data["id"],
        "admission_no": "TEST-NEW-1",
        "name": "Test Asha",
        "class_id": school_class.id,
        "class": "Test Five",
        "section": "B",
        "parent_name": "Test Parent",
        "parent_phone": "+919812345621",
        "category": "general",
        "status": "active",
    }
    audit = await query(
        "SELECT new_value FROM audit_logs WHERE entity_type = 'student' AND entity_id = :i",
        i=data["id"],
    )
    assert "9812345621" not in str(audit[0].new_value)
    again = await api.post("/api/v1/students", json=body, headers=accountant)
    assert (again.status_code, again.json()["error"]["code"]) == (409, "ADMISSION_NO_TAKEN")


async def test_a_student_needs_a_real_class(api: AsyncClient, accountant: dict[str, str]) -> None:
    body = {"admission_no": "TEST-NEW-2", "name": "Test Ravi", "class_id": 999_999}

    response = await api.post("/api/v1/students", json=body, headers=accountant)

    assert (response.status_code, response.json()["error"]["code"]) == (422, "UNKNOWN_REFERENCE")


@pytest.mark.parametrize(
    "change", [{"name": " "}, {"category": "General"}, {"parent_phone": "123"}, {"extra": 1}]
)
async def test_bad_student_details_are_refused(
    api: AsyncClient, accountant: dict[str, str], school: School, change: dict[str, Any]
) -> None:
    school_class = await school.school_class()
    body = {"admission_no": "TEST-NEW-3", "name": "Test Mira", "class_id": school_class.id}

    response = await api.post("/api/v1/students", json=body | change, headers=accountant)

    assert response.status_code == 400


async def test_search_by_name_admission_number_or_parent_phone(
    api: AsyncClient, cashier: dict[str, str], school: School
) -> None:
    school_class = await school.school_class()
    await school.student(
        school_class, name="Qadira Test", admission_no="QX-100", parent_phone="+919000000001"
    )
    await school.student(
        school_class, name="Bhavesh Test", admission_no="QX-200", parent_phone="+919000000002"
    )

    assert await search(api, cashier, q="qadir") == ["Qadira Test"]
    assert await search(api, cashier, q="Qadria") == ["Qadira Test"]  # a typo
    assert await search(api, cashier, q="qx-2") == ["Bhavesh Test"]
    assert await search(api, cashier, q="90000 00001") == ["Qadira Test"]
    # LIKE wildcards are ordinary characters.
    assert await search(api, cashier, q="%%") == []
    assert await search(api, cashier, q="__") == []


async def test_results_mask_the_parent_phone(
    api: AsyncClient, cashier: dict[str, str], school: School
) -> None:
    school_class = await school.school_class()
    await school.student(school_class, name="Wilhelmina Test", parent_phone="+919812345621")

    response = await api.get("/api/v1/students?q=wilhel", headers=cashier)

    assert response.json()["data"][0]["parent_phone_masked"] == "98xxxxxx21"
    assert "9812345621" not in response.text


async def test_one_letter_is_not_a_search(api: AsyncClient, cashier: dict[str, str]) -> None:
    response = await api.get("/api/v1/students?q=a", headers=cashier)

    assert (response.status_code, response.json()["error"]["code"]) == (400, "QUERY_TOO_SHORT")


async def test_list_can_be_filtered_sorted_and_paged(
    api: AsyncClient, cashier: dict[str, str], school: School
) -> None:
    school_class = await school.school_class()
    await school.student(school_class, name="Test Anil", section="A", admission_no="Z-2")
    await school.student(school_class, name="Test Zoya", section="B", admission_no="Z-1")
    await school.student(school_class, name="Test Gone", status="inactive", admission_no="Z-3")
    ours = {"class_id": school_class.id}

    assert await search(api, cashier, **ours) == ["Test Anil", "Test Gone", "Test Zoya"]
    assert await search(api, cashier, **ours, sort="admission_no") == [
        "Test Zoya",
        "Test Anil",
        "Test Gone",
    ]
    assert await search(api, cashier, **ours, sort="-name", page_size=1) == ["Test Zoya"]
    assert await search(api, cashier, **ours, section="B") == ["Test Zoya"]
    assert await search(api, cashier, **ours, status="inactive") == ["Test Gone"]
    bad = await api.get("/api/v1/students?sort=parent_phone", headers=cashier)
    assert (bad.status_code, bad.json()["error"]["code"]) == (400, "INVALID_SORT")


async def test_update_and_deactivate_a_student(
    api: AsyncClient, accountant: dict[str, str], school: School
) -> None:
    student = await school.student(await school.school_class())
    other = await school.school_class()

    response = await api.patch(
        f"/api/v1/students/{student.id}",
        json={"class_id": other.id, "status": "inactive", "section": None},
        headers=accountant,
    )

    data = response.json()["data"]
    assert (data["class_id"], data["status"], data["section"]) == (other.id, "inactive", None)


async def test_a_parent_sees_only_their_own_child(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer, school: School
) -> None:
    parent = await make_user(Role.PARENT)
    school_class = await school.school_class()
    mine = await school.student(school_class, parent_user_id=parent.id)
    theirs = await school.student(school_class)

    own = await api.get(f"/api/v1/students/{mine.id}", headers=bearer(parent))
    other = await api.get(f"/api/v1/students/{theirs.id}", headers=bearer(parent))

    assert own.status_code == 200
    assert other.status_code == 404
    dues = await api.get(f"/api/v1/students/{theirs.id}/dues", headers=bearer(parent))
    assert dues.status_code == 404
