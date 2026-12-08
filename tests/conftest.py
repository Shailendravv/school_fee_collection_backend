import asyncio
import os
import sys
from collections.abc import AsyncIterator, Callable

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

# app.main builds an app at import time, so a URL must exist before anything imports it.
# Port 1 is closed: nothing in the unit or API tests can reach a real database by accident.
UNREACHABLE_DATABASE_URL = "postgresql+psycopg://nobody:nobody@127.0.0.1:1/none"
os.environ.setdefault("DATABASE_URL", UNREACHABLE_DATABASE_URL)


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
