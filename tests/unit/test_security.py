from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core import security
from app.core.errors import AppError

SECRET = "unit-test-signing-key-of-sufficient-length"


async def test_passwords_are_hashed_with_argon2id_and_verified() -> None:
    hashed = await security.hash_password("correct horse battery")

    assert hashed.startswith("$argon2id$")
    assert await security.verify_password(hashed, "correct horse battery")
    assert not await security.verify_password(hashed, "wrong horse battery")


async def test_verifying_without_a_stored_hash_is_false() -> None:
    assert not await security.verify_password(None, "anything at all")


def test_access_token_round_trip() -> None:
    token = security.create_access_token(7, "cashier", SECRET, ttl_minutes=15)

    assert security.decode_access_token(token, SECRET) == 7


def test_expired_access_token_is_reported_as_expired() -> None:
    long_ago = datetime.now(UTC) - timedelta(hours=1)
    token = security.create_access_token(7, "cashier", SECRET, ttl_minutes=15, now=long_ago)

    with pytest.raises(AppError) as error:
        security.decode_access_token(token, SECRET)

    assert (error.value.code, error.value.status_code) == ("TOKEN_EXPIRED", 401)


def claims(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "sub": "7",
        "iss": "eduledger-api",
        "aud": "eduledger",
        "exp": datetime.now(UTC) + timedelta(minutes=5),
    }
    return base | overrides


@pytest.mark.parametrize(
    "token",
    [
        "not-a-token",
        jwt.encode(claims(), "a-different-signing-key-of-enough-length", algorithm="HS256"),
        jwt.encode(claims(aud="someone-else"), SECRET, algorithm="HS256"),
        jwt.encode(claims(iss="someone-else"), SECRET, algorithm="HS256"),
        jwt.encode(claims(), None, algorithm="none"),
        jwt.encode(claims(), SECRET * 2, algorithm="HS512"),
    ],
    ids=["garbage", "wrong-key", "wrong-audience", "wrong-issuer", "unsigned", "wrong-algorithm"],
)
def test_forged_tokens_are_rejected(token: str) -> None:
    with pytest.raises(AppError) as error:
        security.decode_access_token(token, SECRET)

    assert (error.value.code, error.value.status_code) == ("UNAUTHENTICATED", 401)


def test_refresh_tokens_are_random_and_stored_as_a_sha256_digest() -> None:
    first, second = security.new_refresh_token(), security.new_refresh_token()

    assert first != second
    assert len(first) >= 43
    assert len(security.hash_token(first)) == 64
    assert first not in security.hash_token(first)


@pytest.mark.parametrize("password", ["short", "password123", "1234567890", "Qwertyuiop"])
def test_weak_passwords_are_refused(password: str) -> None:
    with pytest.raises(AppError) as error:
        security.check_password_policy(password)

    assert (error.value.code, error.value.status_code) == ("WEAK_PASSWORD", 422)


def test_a_long_uncommon_password_passes_and_temporary_ones_do_too() -> None:
    security.check_password_policy("purple tractor sings")
    security.check_password_policy(security.generate_temporary_password())
