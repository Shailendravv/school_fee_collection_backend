from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient

from app.models.user import Role, User
from tests.api.conftest import CSRF, PASSWORD, MakeUser, Query

Bearer = Callable[[User], dict[str, str]]
NEW_USER = {
    "full_name": "Sample New Cashier",
    "email": "Sample.New@Example.test",
    "role": "cashier",
}


@pytest.mark.parametrize("role", [Role.CASHIER, Role.ACCOUNTANT, Role.PARENT])
@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/api/v1/users", None),
        ("POST", "/api/v1/users", NEW_USER),
        ("PATCH", "/api/v1/users/1", {"is_active": False}),
    ],
)
async def test_only_admins_manage_users(
    api: AsyncClient,
    make_user: MakeUser,
    bearer: Bearer,
    role: Role,
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    user = await make_user(role)

    response = await api.request(method, path, json=body, headers=bearer(user))

    assert (response.status_code, response.json()["error"]["code"]) == (403, "FORBIDDEN")


async def test_admin_creates_staff_with_a_one_time_password(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer, query: Query
) -> None:
    admin = await make_user(Role.ADMIN)

    response = await api.post("/api/v1/users", json=NEW_USER, headers=bearer(admin))

    assert response.status_code == 201
    data = response.json()["data"]
    assert data["user"]["email"] == "sample.new@example.test"
    assert data["user"]["must_change_password"] is True
    assert data["user"]["is_active"] is True
    assert response.headers["cache-control"] == "no-store"
    login = await api.post(
        "/api/v1/auth/login",
        json={"email": NEW_USER["email"], "password": data["temporary_password"]},
    )
    assert login.status_code == 200
    audit = await query(
        "SELECT new_value FROM audit_logs WHERE action = 'user.created' AND entity_id = :id",
        id=data["user"]["id"],
    )
    assert audit[0].new_value["role"] == "cashier"
    assert data["temporary_password"] not in str(audit[0].new_value)


async def test_a_duplicate_email_is_a_conflict(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer
) -> None:
    admin = await make_user(Role.ADMIN)
    existing = await make_user()
    assert existing.email

    response = await api.post(
        "/api/v1/users", json=NEW_USER | {"email": existing.email.upper()}, headers=bearer(admin)
    )

    assert (response.status_code, response.json()["error"]["code"]) == (409, "EMAIL_TAKEN")


@pytest.mark.parametrize(
    "change", [{"role": "parent"}, {"email": "not-an-email"}, {"full_name": "  "}]
)
async def test_invalid_new_users_are_refused(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer, change: dict[str, str]
) -> None:
    admin = await make_user(Role.ADMIN)

    response = await api.post("/api/v1/users", json=NEW_USER | change, headers=bearer(admin))

    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_the_list_shows_staff_only_and_is_paginated(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer
) -> None:
    admin = await make_user(Role.ADMIN)
    await make_user(Role.CASHIER)
    await make_user(Role.PARENT)

    response = await api.get("/api/v1/users?page_size=1&page=2", headers=bearer(admin))

    assert response.status_code == 200
    assert response.json()["meta"] == {"page": 2, "page_size": 1, "total": 2}
    assert [user["role"] for user in response.json()["data"]] == ["cashier"]
    assert "password_hash" not in response.text


async def test_page_size_is_capped(api: AsyncClient, make_user: MakeUser, bearer: Bearer) -> None:
    admin = await make_user(Role.ADMIN)

    response = await api.get("/api/v1/users?page_size=101", headers=bearer(admin))

    assert response.status_code == 400


@pytest.mark.parametrize(
    ("change", "action"),
    [
        ({"role": "accountant"}, "user.role_changed"),
        ({"is_active": False}, "user.deactivated"),
        ({"reset_password": True}, "user.password_reset"),
    ],
)
async def test_security_changes_end_the_users_sessions_and_are_audited(
    api: AsyncClient,
    make_user: MakeUser,
    bearer: Bearer,
    query: Query,
    change: dict[str, Any],
    action: str,
) -> None:
    admin = await make_user(Role.ADMIN)
    cashier = await make_user()
    await api.post("/api/v1/auth/login", json={"email": cashier.email, "password": PASSWORD})

    response = await api.patch(f"/api/v1/users/{cashier.id}", json=change, headers=bearer(admin))

    assert response.status_code == 200
    assert (await api.post("/api/v1/auth/refresh", headers=CSRF)).status_code in (401, 403)
    audit = await query(
        "SELECT user_id FROM audit_logs WHERE action = :action AND entity_id = :id",
        action=action,
        id=cashier.id,
    )
    assert [r.user_id for r in audit] == [admin.id]


async def test_a_reset_gives_a_new_one_time_password(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer
) -> None:
    admin = await make_user(Role.ADMIN)
    cashier = await make_user()

    response = await api.patch(
        f"/api/v1/users/{cashier.id}", json={"reset_password": True}, headers=bearer(admin)
    )

    temporary = response.json()["data"]["temporary_password"]
    assert response.json()["data"]["user"]["must_change_password"] is True
    old = {"email": cashier.email, "password": PASSWORD}
    assert (await api.post("/api/v1/auth/login", json=old)).status_code == 401
    new = {"email": cashier.email, "password": temporary}
    assert (await api.post("/api/v1/auth/login", json=new)).status_code == 200


async def test_name_and_email_can_be_corrected(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer
) -> None:
    admin = await make_user(Role.ADMIN)
    cashier = await make_user()

    response = await api.patch(
        f"/api/v1/users/{cashier.id}",
        json={"full_name": "Sample Renamed", "email": "Renamed@Example.test"},
        headers=bearer(admin),
    )

    data = response.json()["data"]
    assert data["temporary_password"] is None
    assert (data["user"]["full_name"], data["user"]["email"]) == (
        "Sample Renamed",
        "renamed@example.test",
    )


async def test_an_admin_cannot_deactivate_themselves(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer
) -> None:
    admin = await make_user(Role.ADMIN)
    await make_user(Role.ADMIN)

    response = await api.patch(
        f"/api/v1/users/{admin.id}", json={"is_active": False}, headers=bearer(admin)
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CANNOT_DEACTIVATE_SELF"


async def test_the_last_admin_cannot_give_up_the_role(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer
) -> None:
    admin = await make_user(Role.ADMIN)

    response = await api.patch(
        f"/api/v1/users/{admin.id}", json={"role": "accountant"}, headers=bearer(admin)
    )

    assert (response.status_code, response.json()["error"]["code"]) == (422, "LAST_ADMIN")


async def test_a_second_admin_can_be_demoted(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer
) -> None:
    admin = await make_user(Role.ADMIN)
    other = await make_user(Role.ADMIN)

    response = await api.patch(
        f"/api/v1/users/{other.id}", json={"role": "accountant"}, headers=bearer(admin)
    )

    assert response.json()["data"]["user"]["role"] == "accountant"


async def test_parents_and_unknown_ids_are_not_found(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer
) -> None:
    admin = await make_user(Role.ADMIN)
    parent = await make_user(Role.PARENT)

    for user_id in (parent.id, 999_999_999):
        response = await api.patch(
            f"/api/v1/users/{user_id}", json={"is_active": False}, headers=bearer(admin)
        )
        assert response.status_code == 404


async def test_unknown_fields_are_refused(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer
) -> None:
    admin = await make_user(Role.ADMIN)

    response = await api.patch(
        f"/api/v1/users/{admin.id}", json={"password_hash": "x"}, headers=bearer(admin)
    )

    assert response.status_code == 400


async def test_changing_to_a_taken_email_is_a_conflict(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer
) -> None:
    admin = await make_user(Role.ADMIN)
    cashier = await make_user()

    response = await api.patch(
        f"/api/v1/users/{cashier.id}", json={"email": admin.email}, headers=bearer(admin)
    )

    assert (response.status_code, response.json()["error"]["code"]) == (409, "EMAIL_TAKEN")
