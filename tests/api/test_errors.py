import logging

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.core.config import Settings
from app.core.errors import AppError
from app.main import create_app
from tests.conftest import UNREACHABLE_DATABASE_URL, client_for


def app_with_failing_routes() -> FastAPI:
    app = create_app(Settings(_env_file=None, database_url=UNREACHABLE_DATABASE_URL))

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret internal detail")

    @app.get("/rule")
    async def rule() -> None:
        raise AppError("INVOICE_ALREADY_PAID", "This invoice is already paid.", 422)

    @app.get("/number/{value}")
    async def number(value: int) -> int:
        return value

    return app


async def test_app_error_becomes_the_error_envelope() -> None:
    async with client_for(app_with_failing_routes()) as client:
        response = await client.get("/rule")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVOICE_ALREADY_PAID"


async def test_validation_errors_are_400_and_name_the_field() -> None:
    async with client_for(app_with_failing_routes()) as client:
        response = await client.get("/number/abc")

    error = response.json()["error"]
    assert response.status_code == 400
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"]["fields"][0]["field"] == "path.value"


async def test_unknown_route_uses_the_error_envelope(client: AsyncClient) -> None:
    response = await client.get("/api/v1/nope")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


async def test_unexpected_errors_hide_details_and_log_the_request_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.ERROR):
        async with client_for(app_with_failing_routes()) as client:
            response = await client.get("/boom")

    request_id = response.headers["X-Request-ID"]
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert request_id in response.json()["error"]["message"]
    assert "secret internal detail" not in response.text
    assert any(getattr(r, "request_id", None) == request_id for r in caplog.records)


async def test_a_client_supplied_request_id_is_not_trusted(client: AsyncClient) -> None:
    response = await client.get("/api/v1/nope", headers={"X-Request-ID": "forged"})

    assert response.headers["X-Request-ID"] != "forged"
