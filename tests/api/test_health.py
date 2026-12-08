from httpx import AsyncClient


async def test_health_reports_503_when_the_database_is_unreachable(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")

    assert response.status_code == 503
    assert response.json() == {
        "error": {
            "code": "DATABASE_UNAVAILABLE",
            "message": "The database is not reachable.",
            "details": {},
        }
    }
