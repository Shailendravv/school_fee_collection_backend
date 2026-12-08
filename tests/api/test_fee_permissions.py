"""Every fee, student, invoice and collection route against every role it must refuse."""

import re
from collections.abc import Callable

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.models.user import STAFF_ROLES, Role, User
from tests.api.conftest import MakeUser

Bearer = Callable[[User], dict[str, str]]

ACCOUNTS = (Role.ACCOUNTANT, Role.ADMIN)
EVERYONE = tuple(Role)
ALLOWED: dict[tuple[str, str], tuple[Role, ...]] = {
    ("get", "/academic-years"): STAFF_ROLES,
    ("post", "/academic-years"): ACCOUNTS,
    ("patch", "/academic-years/{year_id}"): (Role.ADMIN,),
    ("get", "/classes"): ACCOUNTS,
    ("post", "/classes"): ACCOUNTS,
    ("patch", "/classes/{class_id}"): ACCOUNTS,
    ("get", "/fee-heads"): ACCOUNTS,
    ("post", "/fee-heads"): ACCOUNTS,
    ("patch", "/fee-heads/{head_id}"): ACCOUNTS,
    ("get", "/fee-structures"): ACCOUNTS,
    ("post", "/fee-structures"): ACCOUNTS,
    ("patch", "/fee-structures/{structure_id}"): ACCOUNTS,
    ("get", "/students"): STAFF_ROLES,
    ("post", "/students"): ACCOUNTS,
    ("get", "/students/{student_id}"): EVERYONE,
    ("patch", "/students/{student_id}"): ACCOUNTS,
    ("get", "/students/{student_id}/dues"): EVERYONE,
    ("post", "/invoices/generate"): ACCOUNTS,
    ("get", "/invoices"): STAFF_ROLES,
    ("get", "/invoices/{invoice_id}"): EVERYONE,
    ("post", "/collections"): STAFF_ROLES,
    ("get", "/receipts/{receipt_no}"): EVERYONE,
    ("get", "/students/{student_id}/receipts"): EVERYONE,
}
REFUSED = [
    pytest.param(method, path, role, id=f"{method} {path} {role}")
    for (method, path), allowed in ALLOWED.items()
    for role in Role
    if role not in allowed
]


@pytest.mark.parametrize(("method", "path", "role"), REFUSED)
async def test_a_role_without_permission_gets_403(
    api: AsyncClient,
    make_user: MakeUser,
    bearer: Bearer,
    method: str,
    path: str,
    role: Role,
) -> None:
    user = await make_user(role)
    url = "/api/v1" + re.sub(r"\{\w+\}", "1", path)

    response = await api.request(method.upper(), url, headers=bearer(user))

    assert (response.status_code, response.json()["error"]["code"]) == (403, "FORBIDDEN")


async def test_the_table_above_covers_every_route(app: FastAPI) -> None:
    prefixes = (
        "/academic-years",
        "/classes",
        "/fee-",
        "/students",
        "/invoices",
        "/collections",
        "/receipts",
    )
    routes = {
        (method, path.removeprefix("/api/v1"))
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        if path.removeprefix("/api/v1").startswith(prefixes)
    }

    assert routes == set(ALLOWED)
