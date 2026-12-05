from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.security import (
    ALGORITHM,
    TokenError,
    create_access_token,
    decode_access_token,
    dummy_password_hash,
    hash_password,
    verify_password,
)


@pytest.fixture()
def settings(tmp_path: object) -> Settings:
    return Settings(
        _env_file=None,
        secret_key=SecretStr("test-secret-key-that-is-long-enough-32-plus"),
        admin_email="admin@quantdesk.test",
        admin_password=SecretStr("test-admin-password"),
    )


def test_hash_is_salted_and_verifiable() -> None:
    first = hash_password("correct horse battery staple")
    second = hash_password("correct horse battery staple")
    assert first != second  # Argon2 salt
    assert first.startswith("$argon2id$")
    assert verify_password(first, "correct horse battery staple")
    assert not verify_password(first, "wrong password")


def test_verify_does_not_raise_on_garbage_hash() -> None:
    assert not verify_password("not-a-hash", "anything")


def test_dummy_hash_never_matches() -> None:
    assert not verify_password(dummy_password_hash(), "test-admin-password")


def test_token_roundtrip(settings: Settings) -> None:
    token = create_access_token(settings=settings, subject="7", role="admin")
    claims = decode_access_token(token, settings=settings)
    assert claims["sub"] == "7"
    assert claims["role"] == "admin"
    assert claims["type"] == "access"
    assert claims["iss"] == "quantdesk"
    assert claims["exp"] > claims["iat"]


def test_expired_token_is_rejected(settings: Settings) -> None:
    token = create_access_token(
        settings=settings,
        subject="7",
        role="admin",
        now=datetime.now(UTC) - timedelta(hours=3),
        ttl_minutes=1,
    )
    with pytest.raises(TokenError, match="expired"):
        decode_access_token(token, settings=settings)


def test_token_signed_with_other_key_is_rejected(settings: Settings) -> None:
    other = Settings(
        _env_file=None,
        secret_key=SecretStr("another-secret-key-that-is-long-enough-32-chars"),
        admin_email="admin@quantdesk.test",
        admin_password=SecretStr("test-admin-password"),
    )
    token = create_access_token(settings=other, subject="7", role="admin")
    with pytest.raises(TokenError, match="invalid token"):
        decode_access_token(token, settings=settings)


def test_non_access_token_type_is_rejected(settings: Settings) -> None:
    now = int(datetime.now(UTC).timestamp())
    payload = {
        "sub": "7",
        "role": "admin",
        "type": "refresh",
        "iss": settings.jwt_issuer,
        "iat": now,
        "exp": now + 600,
    }
    token = jwt.encode(payload, settings.secret_key.get_secret_value(), algorithm=ALGORITHM)
    with pytest.raises(TokenError, match="not an access token"):
        decode_access_token(token, settings=settings)


def test_token_without_subject_is_rejected(settings: Settings) -> None:
    now = int(datetime.now(UTC).timestamp())
    payload = {
        "role": "admin",
        "type": "access",
        "iss": settings.jwt_issuer,
        "iat": now,
        "exp": now + 600,
    }
    token = jwt.encode(payload, settings.secret_key.get_secret_value(), algorithm=ALGORITHM)
    with pytest.raises(TokenError):
        decode_access_token(token, settings=settings)


def test_empty_token_is_rejected(settings: Settings) -> None:
    with pytest.raises(TokenError, match="empty token"):
        decode_access_token("", settings=settings)


def test_ttl_override_is_honoured(settings: Settings) -> None:
    token = create_access_token(settings=settings, subject="1", role="admin", ttl_minutes=5)
    claims = decode_access_token(token, settings=settings)
    assert claims["exp"] - claims["iat"] == 5 * 60
