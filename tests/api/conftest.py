"""API tests against the real schema, signed in to Postgres as the application role.

Everything runs inside one transaction that is rolled back: each session joins it with
savepoints, so service-level commits behave normally without persisting anything.
"""

import itertools
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, create_async_engine

from app.core import security
from app.core.config import Settings
from app.core.db import get_session
from app.main import create_app
from app.models.user import Role, User
from tests.api.school import School
from tests.conftest import UNREACHABLE_DATABASE_URL, client_for

ORIGIN = "http://localhost:3000"
CSRF = {"Origin": ORIGIN, "X-Requested-With": "eduledger"}
PASSWORD = "purple tractor sings"

_serial = itertools.count(1)


@pytest.fixture
async def connection(engine: Engine) -> AsyncIterator[AsyncConnection]:
    async_engine = create_async_engine(os.environ["TEST_DATABASE_URL"])
    async with async_engine.connect() as conn:
        transaction = await conn.begin()
        await conn.execute(text("SET LOCAL ROLE eduledger_app"))
        yield conn
        await transaction.rollback()
    await async_engine.dispose()


def _session(connection: AsyncConnection) -> AsyncSession:
    return AsyncSession(
        bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, database_url=UNREACHABLE_DATABASE_URL, cors_origins=ORIGIN)


@pytest.fixture
def app(connection: AsyncConnection, settings: Settings) -> FastAPI:
    application = create_app(settings)

    async def session_in_test_transaction() -> AsyncIterator[AsyncSession]:
        async with _session(connection) as session:
            yield session

    application.dependency_overrides[get_session] = session_in_test_transaction
    return application


@pytest.fixture
async def api(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with client_for(app) as http:
        yield http


MakeUser = Callable[..., Awaitable[User]]


@pytest.fixture
async def password_hash() -> str:
    return await security.hash_password(PASSWORD)


@pytest.fixture
def make_user(connection: AsyncConnection, password_hash: str) -> MakeUser:
    async def make(role: Role = Role.CASHIER, **fields: Any) -> User:
        values: dict[str, Any] = {
            "email": f"sample.staff{next(_serial)}@example.test",
            "full_name": f"Sample {role.value.title()}",
            "role": role,
            "password_hash": password_hash,
        }
        user = User(**(values | fields))
        async with _session(connection) as session, session.begin():
            session.add(user)
        return user

    return make


Query = Callable[..., Awaitable[list[Any]]]


@pytest.fixture
def query(connection: AsyncConnection) -> Query:
    async def run(sql: str, **params: Any) -> list[Any]:
        return list((await connection.execute(text(sql), params)).all())

    return run


@pytest.fixture
def bearer(settings: Settings) -> Callable[[User], dict[str, str]]:
    def header(user: User) -> dict[str, str]:
        token = security.create_access_token(
            user.id, user.role.value, settings.jwt_secret.get_secret_value(), ttl_minutes=15
        )
        return {"Authorization": f"Bearer {token}"}

    return header


@pytest.fixture
def school(connection: AsyncConnection) -> School:
    return School(connection)
