"""Password hashing and tokens. Argon2 is deliberately slow, so it runs off the event loop."""

import asyncio
import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.errors import AppError

ALGORITHM = "HS256"
ISSUER = "eduledger-api"
AUDIENCE = "eduledger"
MIN_PASSWORD_LENGTH = 10
COMMON_PASSWORDS = frozenset(
    {
        "0123456789",
        "1234567890",
        "123456789a",
        "1q2w3e4r5t",
        "abcdefghij",
        "admin12345",
        "iloveyou123",
        "password123",
        "password1234",
        "passwordpassword",
        "qwerty12345",
        "qwertyuiop",
        "school12345",
        "welcome123",
    }
)

_hasher = PasswordHasher()
# Checked when no account matches, so an unknown email takes as long as a wrong password.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(32))


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_hasher.hash, password)


def _matches(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


async def verify_password(password_hash: str | None, password: str) -> bool:
    matched = await asyncio.to_thread(_matches, password_hash or _DUMMY_HASH, password)
    return matched and password_hash is not None


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def check_password_policy(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH or password.lower() in COMMON_PASSWORDS:
        raise AppError(
            "WEAK_PASSWORD",
            f"Use at least {MIN_PASSWORD_LENGTH} characters and avoid common passwords.",
            422,
        )


def generate_temporary_password() -> str:
    return secrets.token_urlsafe(12)


def create_access_token(
    user_id: int, role: str, secret: str, ttl_minutes: int, now: datetime | None = None
) -> str:
    issued_at = now or datetime.now(UTC)
    claims = {
        "sub": str(user_id),
        "role": role,
        "iat": issued_at,
        "exp": issued_at + timedelta(minutes=ttl_minutes),
        "jti": uuid.uuid4().hex,
        "iss": ISSUER,
        "aud": AUDIENCE,
    }
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def decode_access_token(token: str, secret: str) -> int:
    """Return the user id, or raise a 401. The role is read from the database, not the token."""
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            audience=AUDIENCE,
            options={"require": ["sub", "exp", "iss", "aud"]},
        )
        return int(claims["sub"])
    except jwt.ExpiredSignatureError as error:
        raise AppError("TOKEN_EXPIRED", "Your session expired.", 401) from error
    except (jwt.InvalidTokenError, ValueError) as error:
        raise AppError("UNAUTHENTICATED", "Please sign in.", 401) from error


def new_refresh_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
