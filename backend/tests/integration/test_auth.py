from __future__ import annotations

from typing import cast

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.security import create_access_token
from app.repositories.audit import AuditRepository
from tests.support import TEST_ADMIN_EMAIL, TEST_ADMIN_PASSWORD, login


def test_login_returns_a_bearer_token(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": TEST_ADMIN_EMAIL, "password": TEST_ADMIN_PASSWORD},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 60 * 60
    assert body["user"] == {"id": 1, "email": TEST_ADMIN_EMAIL, "role": "admin"}
    assert len(body["access_token"].split(".")) == 3


def test_login_is_case_insensitive_for_email(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": TEST_ADMIN_EMAIL.upper(), "password": TEST_ADMIN_PASSWORD},
    )
    assert response.status_code == 200


def test_login_rejects_wrong_password(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": TEST_ADMIN_EMAIL, "password": "wrong-password"},
    )
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert "invalid e-mail or password" in response.json()["detail"]


def test_login_rejects_unknown_email(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "ghost@quantdesk.test", "password": TEST_ADMIN_PASSWORD},
    )
    assert response.status_code == 401


def test_login_validates_the_payload(client: TestClient) -> None:
    empty_password = client.post("/api/v1/auth/login", json={"email": "x@y", "password": ""})
    empty_email = client.post("/api/v1/auth/login", json={"email": "", "password": "x"})
    assert empty_password.status_code == 422
    assert empty_email.status_code == 422
    assert client.post("/api/v1/auth/login", json={}).status_code == 422


def test_failed_login_is_audited(client: TestClient, app: FastAPI) -> None:
    client.post(
        "/api/v1/auth/login",
        json={"email": TEST_ADMIN_EMAIL, "password": "wrong-password"},
    )
    records = AuditRepository(app.state.engine).recent()
    assert records[0].action == "auth.login.failed"
    assert records[0].actor == TEST_ADMIN_EMAIL


def test_successful_login_is_audited(client: TestClient, app: FastAPI) -> None:
    login(client)
    records = AuditRepository(app.state.engine).recent()
    assert records[0].action == "auth.login.succeeded"
    assert records[0].entity_id == "1"


def test_me_requires_a_token(client: TestClient) -> None:
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_me_rejects_a_garbage_token(client: TestClient) -> None:
    response = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert response.status_code == 401


def test_me_rejects_a_non_bearer_scheme(client: TestClient, auth_headers: dict[str, str]) -> None:
    token = auth_headers["Authorization"].removeprefix("Bearer ")
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Basic {token}"})
    assert response.status_code == 401


def test_me_returns_the_current_user(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.get("/api/v1/auth/me", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["email"] == TEST_ADMIN_EMAIL


def test_expired_token_is_rejected(client: TestClient, app: FastAPI) -> None:
    settings = cast(Settings, app.state.settings)
    expired = create_access_token(settings=settings, subject="1", role="admin", ttl_minutes=-1)
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert response.status_code == 401
    assert "expired" in response.json()["detail"]


def test_token_for_unknown_user_is_rejected(client: TestClient, app: FastAPI) -> None:
    settings = cast(Settings, app.state.settings)
    token = create_access_token(settings=settings, subject="999", role="admin")
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


def test_status_requires_auth_and_returns_the_report(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    assert client.get("/api/v1/status").status_code == 401
    response = client.get("/api/v1/status", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["version"] == "0.3.6"
    assert body["live_trading_enabled"] is False
    assert body["trading_mode"] == "paper"
