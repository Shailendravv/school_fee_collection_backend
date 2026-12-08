from collections.abc import Callable

from httpx import AsyncClient

from app.models.user import Role, User
from tests.api.conftest import CSRF, PASSWORD, MakeUser, Query

Bearer = Callable[[User], dict[str, str]]
NEW_PASSWORD = "silver kettle hums"


def change(current: str = PASSWORD, new: str = NEW_PASSWORD) -> dict[str, str]:
    return {"current_password": current, "new_password": new}


async def test_changing_the_password_clears_the_temporary_flag(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer, query: Query
) -> None:
    user = await make_user(must_change_password=True)

    response = await api.post("/api/v1/auth/password", json=change(), headers=bearer(user))

    assert response.status_code == 204
    login = await api.post(
        "/api/v1/auth/login", json={"email": user.email, "password": NEW_PASSWORD}
    )
    assert login.json()["data"]["user"]["must_change_password"] is False
    audit = await query("SELECT action FROM audit_logs WHERE user_id = :id", id=user.id)
    assert "auth.password_changed" in [r.action for r in audit]


async def test_other_sessions_end_but_this_one_continues(
    api: AsyncClient, make_user: MakeUser
) -> None:
    user = await make_user()
    credentials = {"email": user.email, "password": PASSWORD}
    elsewhere = (await api.post("/api/v1/auth/login", json=credentials)).cookies["el_refresh"]
    api.cookies.clear()
    here = await api.post("/api/v1/auth/login", json=credentials)
    auth = {"Authorization": f"Bearer {here.json()['data']['access_token']}"}

    assert (await api.post("/api/v1/auth/password", json=change(), headers=auth)).is_success

    assert (await api.post("/api/v1/auth/refresh", headers=CSRF)).status_code == 200
    api.cookies.clear()
    api.cookies.set("el_refresh", elsewhere)
    assert (await api.post("/api/v1/auth/refresh", headers=CSRF)).status_code == 401


async def test_the_current_password_must_be_right_and_guessing_is_limited(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer
) -> None:
    user = await make_user()
    wrong = change(current="not the password")

    first = await api.post("/api/v1/auth/password", json=wrong, headers=bearer(user))
    for _ in range(4):
        await api.post("/api/v1/auth/password", json=wrong, headers=bearer(user))
    sixth = await api.post("/api/v1/auth/password", json=change(), headers=bearer(user))

    assert (first.status_code, first.json()["error"]["code"]) == (422, "INVALID_CURRENT_PASSWORD")
    assert sixth.status_code == 429


async def test_weak_or_unchanged_new_passwords_are_refused(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer
) -> None:
    user = await make_user()

    weak = await api.post("/api/v1/auth/password", json=change(new="short"), headers=bearer(user))
    same = await api.post("/api/v1/auth/password", json=change(new=PASSWORD), headers=bearer(user))

    assert weak.json()["error"]["code"] == "WEAK_PASSWORD"
    assert same.json()["error"]["code"] == "PASSWORD_UNCHANGED"


async def test_parents_have_no_password_to_change(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer
) -> None:
    parent = await make_user(Role.PARENT)

    response = await api.post("/api/v1/auth/password", json=change(), headers=bearer(parent))

    assert response.status_code == 403


async def test_a_temporary_password_blocks_other_work(
    api: AsyncClient, make_user: MakeUser, bearer: Bearer
) -> None:
    admin = await make_user(Role.ADMIN, must_change_password=True)

    blocked = await api.get("/api/v1/users", headers=bearer(admin))
    own_profile = await api.get("/api/v1/me", headers=bearer(admin))

    assert blocked.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"
    assert own_profile.status_code == 200
