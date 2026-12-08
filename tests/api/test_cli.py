"""The command that creates the first admin (there is no self-registration)."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app import cli
from app.core.errors import AppError


async def test_create_admin_makes_an_account_that_must_change_its_password(
    api: AsyncClient, connection: AsyncConnection
) -> None:
    async with AsyncSession(bind=connection, join_transaction_mode="create_savepoint") as session:
        password = await cli.create_admin(session, "Sample.Admin@example.test", "Sample Admin")

    login = await api.post(
        "/api/v1/auth/login", json={"email": "sample.admin@example.test", "password": password}
    )

    user = login.json()["data"]["user"]
    assert (user["role"], user["must_change_password"]) == ("admin", True)


async def test_create_admin_refuses_a_bad_email(connection: AsyncConnection) -> None:
    async with AsyncSession(bind=connection, join_transaction_mode="create_savepoint") as session:
        with pytest.raises((AppError, ValueError)):
            await cli.create_admin(session, "not-an-email", "Sample Admin")
