import os

import pytest

from app.core.config import Settings
from app.main import create_app
from tests.conftest import client_for

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")
async def test_health_is_ok_against_a_real_database() -> None:
    assert TEST_DATABASE_URL
    app = create_app(Settings(_env_file=None, database_url=TEST_DATABASE_URL))

    async with app.router.lifespan_context(app), client_for(app) as client:
        response = await client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"data": {"status": "ok", "db": "ok", "version": "dev"}}
