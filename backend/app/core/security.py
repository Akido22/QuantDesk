"""Password hashing (Argon2id) and JWT access tokens."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any, Final

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from pydantic import SecretStr

from app.core.config import Settings

ALGORITHM: Final = "HS256"
TOKEN_TYPE_ACCESS: Final = "access"


class TokenError(Exception):
    """Raised when an access token is missing, malformed, expired or signed by another key."""


_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    """Hash a password with Argon2id (SPEC §7)."""
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Constant-ish time verification; never raises for wrong passwords or bad hashes."""
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


@lru_cache(maxsize=1)
def dummy_password_hash() -> str:
    """Hash of an unknown password, used to keep login timing uniform for unknown e-mails."""
    return _hasher.hash("quantdesk-dummy-password-that-nobody-knows")


def create_access_token(
    *,
    settings: Settings,
    subject: str,
    role: str,
    now: datetime | None = None,
    ttl_minutes: int | None = None,
) -> str:
    """Issue a short-lived HS256 access token (SPEC §7, FR-13)."""
    issued_at = now or datetime.now(UTC)
    ttl = ttl_minutes if ttl_minutes is not None else settings.access_token_ttl_minutes
    payload: dict[str, Any] = {
        "sub": subject,
        "role": role,
        "type": TOKEN_TYPE_ACCESS,
        "iss": settings.jwt_issuer,
        "iat": int(issued_at.timestamp()),
        "exp": int((issued_at + timedelta(minutes=ttl)).timestamp()),
    }
    return jwt.encode(payload, settings.secret_key.get_secret_value(), algorithm=ALGORITHM)


def decode_access_token(token: str, *, settings: Settings) -> dict[str, Any]:
    """Validate a token and return its claims, or raise `TokenError`."""
    if not token:
        msg = "empty token"
        raise TokenError(msg)
    key: SecretStr = settings.secret_key
    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            key.get_secret_value(),
            algorithms=[ALGORITHM],
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "iss"]},
        )
    except jwt.ExpiredSignatureError as exc:
        msg = "token expired"
        raise TokenError(msg) from exc
    except jwt.InvalidTokenError as exc:
        msg = "invalid token"
        raise TokenError(msg) from exc
    if claims.get("type") != TOKEN_TYPE_ACCESS:
        msg = "not an access token"
        raise TokenError(msg)
    return claims
