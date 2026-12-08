"""Reading a receipt back, and a student's list of them."""

from uuid import uuid4

from httpx import AsyncClient

from app.models.user import Role
from app.services.billing import today_in_india
from tests.api.conftest import MakeUser
from tests.api.school import School
from tests.api.test_collections import Bearer, cheque, year_covering_today


async def test_a_receipt_shows_what_was_paid_and_only_its_family_may_see_it(
    api: AsyncClient, bearer: Bearer, school: School, make_user: MakeUser
) -> None:
    year = await year_covering_today(school)
    school_class = await school.school_class()
    parent = await make_user(Role.PARENT)
    stranger = await make_user(Role.PARENT)
    cashier = await make_user(Role.CASHIER, full_name="Sample Counter Clerk")
    student = await school.student(school_class, section="B", parent_user_id=parent.id)
    _, april = await school.invoice(student, year, "1000.00", "500.00", period_key="2026-04")
    _, may = await school.invoice(student, year, "1000.00", period_key="2026-05")
    today = today_in_india()
    posted = await api.post(
        "/api/v1/collections",
        json={
            "student_id": student.id,
            "payment_mode": "cheque",
            "cheque": cheque(today),
            "lines": [
                {"invoice_line_id": may[0].id, "amount": "250.00"},
                {"invoice_line_id": april[1].id, "amount": "500.00"},
            ],
        },
        headers=bearer(cashier) | {"Idempotency-Key": str(uuid4())},
    )
    number = posted.json()["data"]["receipt_no"]

    response = await api.get(f"/api/v1/receipts/{number}", headers=bearer(parent))

    assert response.status_code == 200
    data = response.json()["data"]
    assert data.pop("issued_at")
    assert data == {
        "receipt_no": number,
        "school_name": None,
        "student_id": student.id,
        "student_name": student.name,
        "admission_no": student.admission_no,
        "class": school_class.name,
        "section": "B",
        "payment_mode": "cheque",
        "reference": None,
        "cheque": cheque(today) | {"status": "pending"},
        "collected_by": "Sample Counter Clerk",
        "lines": [
            {"description": "Sample fee 2", "period_key": "2026-04", "amount": "500.00"},
            {"description": "Sample fee 1", "period_key": "2026-05", "amount": "250.00"},
        ],
        "total": "750.00",
    }

    listed = await api.get(f"/api/v1/students/{student.id}/receipts", headers=bearer(cashier))
    assert listed.json()["meta"]["total"] == 1
    row = listed.json()["data"][0]
    assert (row["receipt_no"], row["payment_mode"], row["total"]) == (number, "cheque", "750.00")

    for url in (f"/api/v1/receipts/{number}", f"/api/v1/students/{student.id}/receipts"):
        assert (await api.get(url, headers=bearer(stranger))).status_code == 404


async def test_an_unknown_receipt_is_not_found(
    api: AsyncClient, bearer: Bearer, make_user: MakeUser
) -> None:
    cashier = await make_user(Role.CASHIER)

    response = await api.get("/api/v1/receipts/REC-1900-0001", headers=bearer(cashier))

    assert response.status_code == 404
