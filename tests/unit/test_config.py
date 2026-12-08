import pytest
from pydantic import ValidationError

from app.core.config import DatabaseSettings, Settings


def test_missing_database_url_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError, match="database_url"):
        Settings(_env_file=None)


def test_cors_origins_are_read_from_a_comma_separated_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:3000, https://app.example.test")
    settings = Settings(_env_file=None)
    assert settings.cors_origin_list == ["http://localhost:3000", "https://app.example.test"]


def test_wildcard_cors_origin_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "*")
    with pytest.raises(ValidationError, match="wildcard"):
        Settings(_env_file=None)


def test_migrations_use_the_direct_url_when_it_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL_DIRECT", raising=False)
    pooled = "postgresql+psycopg://a:b@pooled/db"
    direct = "postgresql+psycopg://a:b@direct/db"
    assert Settings(_env_file=None, database_url=pooled).migration_url == pooled
    settings = Settings(_env_file=None, database_url=pooled, database_url_direct=direct)
    assert settings.migration_url == direct


def test_missing_jwt_secret_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(ValidationError, match="jwt_secret"):
        Settings(_env_file=None)


def test_a_short_jwt_secret_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "too-short")
    with pytest.raises(ValidationError, match="32"):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    ("environment", "secure"), [("local", False), ("preview", True), ("production", True)]
)
def test_cookies_are_secure_outside_local_development(environment: str, secure: bool) -> None:
    assert Settings(_env_file=None, environment=environment).cookie_secure is secure


def test_migrations_do_not_need_the_jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET", raising=False)
    monkeypatch.delenv("DATABASE_URL_DIRECT", raising=False)
    url = "postgresql+psycopg://a:b@host/db"
    assert DatabaseSettings(_env_file=None, database_url=url).migration_url == url
