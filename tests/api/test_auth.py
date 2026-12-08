import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response

from app.core import security
from app.core.config import Settings
from app.models.user import Role, User
from tests.api.conftest import CSRF, PASSWORD, MakeUser, Query
from tests.conftest import client_for

Bearer = Callable[[User], dict[str, str]]


async def sign_in(api: AsyncClient, email: str | None, password: str = PASSWORD) -> Response:
    return await api.post("/api/v1/auth/login", json={"email": email, "password": password})


async def refresh(api: AsyncClient, token: str | None = None) -> Response:
    if token is not None:
        api.cookies.clear()
        api.cookies.set("el_refresh", token)
    return await api.post("/api/v1/auth/refresh", headers=CSRF)


async def test_login_returns_an_access_token_and_a_refresh_cookie(
    api: AsyncClient, make_user: MakeUser, query: Query
) -> None:
    user = await make_user(Role.CASHIER)

    response = await sign_in(api, user.email)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["token_type"] == "bearer"
    assert data["expires_in"] == 900
    assert data["user"] == {
        "id": user.id,
        "email": user.email,
        "full_name": "Sample Cashier",
        "role": "cashier",
        "must_change_password": False,
    }
    cookie = response.headers["set-cookie"].lower()
    for attribute in ("el_refresh=", "httponly", "samesite=lax", "path=/api/v1/auth"):
        assert attribute in cookie
    assert "max-age=604800" in cookie
    assert "secure" not in cookie
    assert response.headers["cache-control"] == "no-store"
    rows = await query("SELECT token_hash FROM refresh_tokens WHERE user_id = :id", id=user.id)
    assert [r.token_hash for r in rows] == [security.hash_token(response.cookies["el_refresh"])]
    audit = await query("SELECT action FROM audit_logs WHERE user_id = :id", id=user.id)
    assert [r.action for r in audit] == ["auth.login"]


async def test_the_cookie_is_secure_outside_local_development(
    app: FastAPI, settings: Settings, make_user: MakeUser
) -> None:
    app.state.settings = settings.model_copy(update={"environment": "production"})
    user = await make_user()

    async with client_for(app) as http:
        response = await sign_in(http, user.email)

    assert "secure" in response.headers["set-cookie"].lower()


async def test_email_is_matched_without_regard_to_case_or_spaces(
    api: AsyncClient, make_user: MakeUser
) -> None:
    await make_user(email="Sample.Mixed@Example.test")

    response = await sign_in(api, "  sample.mixed@EXAMPLE.test ")

    assert response.status_code == 200


async def test_wrong_password_and_unknown_email_look_the_same(
    api: AsyncClient, make_user: MakeUser
) -> None:
    user = await make_user()

    wrong = await sign_in(api, user.email, "not the password")
    unknown = await sign_in(api, "nobody@example.test")

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert wrong.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert "set-cookie" not in wrong.headers


async def test_parents_cannot_use_the_staff_login(api: AsyncClient, make_user: MakeUser) -> None:
    parent = await make_user(Role.PARENT)

    response = await sign_in(api, parent.email)

    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"


async def test_a_deactivated_user_cannot_sign_in(api: AsyncClient, make_user: MakeUser) -> None:
    user = await make_user(is_active=False)

    right = await sign_in(api, user.email)
    wrong = await sign_in(api, user.email, "not the password")

    assert (right.status_code, right.json()["error"]["code"]) == (403, "ACCOUNT_INACTIVE")
    # Only someone who knows the password learns that the account exists.
    assert wrong.json()["error"]["code"] == "INVALID_CREDENTIALS"


async def test_failed_logins_are_audited_without_the_full_email(
    api: AsyncClient, query: Query
) -> None:
    await sign_in(api, "someone.private@example.test", "not the password")

    rows = await query(
        "SELECT user_id, new_value FROM audit_logs WHERE action = 'auth.login_failed'"
    )
    assert len(rows) == 1
    assert rows[0].user_id is None
    assert "someone.private" not in str(rows[0].new_value)
    assert "not the password" not in str(rows[0].new_value)


@pytest.mark.parametrize("known", [True, False], ids=["known-email", "unknown-email"])
async def test_sixth_attempt_after_five_failures_is_blocked(
    api: AsyncClient, make_user: MakeUser, known: bool
) -> None:
    email = (await make_user()).email if known else "nobody@example.test"
    for _ in range(5):
        assert (await sign_in(api, email, "not the password")).status_code == 401

    blocked = await sign_in(api, email)

    assert (blocked.status_code, blocked.json()["error"]["code"]) == (429, "TOO_MANY_ATTEMPTS")
    assert 0 < int(blocked.headers["Retry-After"]) <= 900
    assert (await sign_in(api, (await make_user()).email)).status_code == 200


async def test_failures_older_than_fifteen_minutes_no_longer_count(
    api: AsyncClient, make_user: MakeUser, query: Query
) -> None:
    user = await make_user()
    assert user.email
    for _ in range(5):
        await query(
            "INSERT INTO audit_logs (action, entity_type, new_value, created_at) "
            "VALUES ('auth.login_failed', 'auth', jsonb_build_object('login_hash', "
            "CAST(:hash AS text)), now() - interval '16 minutes') RETURNING id",
            hash=security.hash_token(user.email.lower()),
        )

    assert (await sign_in(api, user.email)).status_code == 200


async def test_login_validates_its_input(api: AsyncClient) -> None:
    response = await api.post("/api/v1/auth/login", json={"email": "ab", "password": ""})

    assert (response.status_code, response.json()["error"]["code"]) == (400, "VALIDATION_ERROR")


async def test_refresh_rotates_the_token(
    api: AsyncClient, make_user: MakeUser, query: Query
) -> None:
    user = await make_user()
    first = (await sign_in(api, user.email)).cookies["el_refresh"]

    response = await refresh(api)

    assert response.status_code == 200
    assert response.json()["data"]["user"]["id"] == user.id
    second = response.cookies["el_refresh"]
    assert second != first
    rows = await query(
        "SELECT family_id, revoked_at, replaced_by FROM refresh_tokens "
        "WHERE user_id = :id ORDER BY id",
        id=user.id,
    )
    assert rows[0].revoked_at is not None
    assert rows[0].replaced_by is not None
    assert rows[1].revoked_at is None
    assert rows[0].family_id == rows[1].family_id


async def test_reusing_a_rotated_token_revokes_the_whole_family(
    api: AsyncClient, make_user: MakeUser, query: Query
) -> None:
    user = await make_user()
    stolen = (await sign_in(api, user.email)).cookies["el_refresh"]
    current = (await refresh(api)).cookies["el_refresh"]

    replay = await refresh(api, stolen)

    assert (replay.status_code, replay.json()["error"]["code"]) == (401, "UNAUTHENTICATED")
    assert (await refresh(api, current)).status_code == 401
    audit = await query("SELECT action FROM audit_logs WHERE user_id = :id", id=user.id)
    assert "auth.refresh_reuse" in [r.action for r in audit]


async def test_an_expired_or_unknown_refresh_token_is_refused(
    api: AsyncClient, make_user: MakeUser, query: Query
) -> None:
    user = await make_user()
    await query(
        "INSERT INTO refresh_tokens (user_id, family_id, token_hash, expires_at) "
        "VALUES (:id, gen_random_uuid(), :hash, :expired) RETURNING id",
        id=user.id,
        hash=security.hash_token("expired-token"),
        expired=datetime.now(UTC) - timedelta(seconds=1),
    )

    assert (await refresh(api, "expired-token")).status_code == 401
    assert (await refresh(api, "never-issued")).status_code == 401
    api.cookies.clear()
    assert (await refresh(api)).status_code == 401


async def test_a_deactivated_user_cannot_refresh(
    api: AsyncClient, make_user: MakeUser, query: Query
) -> None:
    user = await make_user()
    await sign_in(api, user.email)
    await query("UPDATE users SET is_active = false WHERE id = :id RETURNING id", id=user.id)

    response = await refresh(api)

    assert (response.status_code, response.json()["error"]["code"]) == (403, "ACCOUNT_INACTIVE")


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": CSRF["Origin"]},
        {"X-Requested-With": "eduledger"},
        {"Origin": "https://evil.example", "X-Requested-With": "eduledger"},
    ],
    ids=["nothing", "no-header", "no-origin", "foreign-origin"],
)
async def test_refresh_needs_the_csrf_checks(
    api: AsyncClient, make_user: MakeUser, headers: dict[str, str]
) -> None:
    await sign_in(api, (await make_user()).email)

    response = await api.post("/api/v1/auth/refresh", headers=headers)

    assert (response.status_code, response.json()["error"]["code"]) == (403, "FORBIDDEN")


async def test_logout_revokes_the_session_and_clears_the_cookie(
    api: AsyncClient, make_user: MakeUser, query: Query
) -> None:
    user = await make_user()
    login = await sign_in(api, user.email)
    token = login.cookies["el_refresh"]
    auth = {"Authorization": f"Bearer {login.json()['data']['access_token']}"}

    response = await api.post("/api/v1/auth/logout", headers=CSRF | auth)

    assert response.status_code == 204
    assert 'el_refresh=""' in response.headers["set-cookie"]
    assert (await refresh(api, token)).status_code == 401
    audit = await query("SELECT action FROM audit_logs WHERE user_id = :id", id=user.id)
    assert "auth.logout" in [r.action for r in audit]


async def test_me_returns_the_signed_in_user(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer
) -> None:
    user = await make_user(Role.ACCOUNTANT)

    response = await api.get("/api/v1/me", headers=bearer(user))

    assert response.status_code == 200
    assert response.json()["data"]["role"] == "accountant"
    assert "password_hash" not in response.text


async def test_a_token_stops_working_when_the_user_is_deactivated(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer
) -> None:
    user = await make_user(is_active=False)

    response = await api.get("/api/v1/me", headers=bearer(user))

    assert (response.status_code, response.json()["error"]["code"]) == (403, "ACCOUNT_INACTIVE")


PUBLIC_ROUTES = {
    ("get", "/api/v1/health"),
    ("post", "/api/v1/auth/login"),
    ("post", "/api/v1/auth/refresh"),
}


async def test_every_route_that_is_not_public_needs_a_token(app: FastAPI, api: AsyncClient) -> None:
    checked = []
    for path, operations in app.openapi()["paths"].items():
        for method in operations:
            if (method, path) in PUBLIC_ROUTES:
                continue
            url = re.sub(r"\{\w+\}", "1", path)
            response = await api.request(method.upper(), url, headers=CSRF)
            assert response.status_code == 401, f"{method} {path}"
            checked.append(path)

    assert "/api/v1/me" in checked
