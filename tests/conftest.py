import asyncio
import os
import sys
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Engine, create_engine

from alembic import command

BACKEND_DIR = Path(__file__).resolve().parents[1]

# app.main builds an app at import time, so a URL must exist before anything imports it.
# Port 1 is closed: nothing in the unit or API tests can reach a real database by accident.
UNREACHABLE_DATABASE_URL = "postgresql+psycopg://nobody:nobody@127.0.0.1:1/none"
os.environ.setdefault("DATABASE_URL", UNREACHABLE_DATABASE_URL)
TEST_JWT_SECRET = "test-only-signing-key-not-used-anywhere-else"
os.environ.setdefault("JWT_SECRET", TEST_JWT_SECRET)


def pytest_asyncio_loop_factories() -> dict[str, Callable[[], asyncio.AbstractEventLoop]]:
    # psycopg's async mode cannot run on Windows' default ProactorEventLoop.
    if sys.platform == "win32":
        return {"selector": asyncio.SelectorEventLoop}
    return {"default": asyncio.new_event_loop}


def client_for(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    from app.core.config import Settings
    from app.main import create_app

    app = create_app(Settings(_env_file=None, database_url=UNREACHABLE_DATABASE_URL))
    async with client_for(app) as http:
        yield http


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    """A migrated test database, shared by every test that needs the real schema."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "head")
    test_engine = create_engine(url)
    yield test_engine
    test_engine.dispose()
