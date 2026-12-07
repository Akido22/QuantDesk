from __future__ import annotations

from datetime import timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.clock import utc_now
from app.repositories.locks import WORKER_HEARTBEAT_LOCK, LockRepository
from app.services.status import ComponentStatus, StatusReport


def beat_worker(app: FastAPI) -> None:
    LockRepository(app.state.engine).acquire(
        WORKER_HEARTBEAT_LOCK, "worker:test", timedelta(seconds=30)
    )


def test_root_returns_fingerprint(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "QuantDesk"
    assert body["docs"] == "/docs"


def test_healthz_is_ok_without_database_access(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.2.0", "env": "test"}


def test_readyz_is_degraded_before_the_worker_beats(client: TestClient) -> None:
    response = client.get("/readyz")
    assert response.status_code == 200
    body = response.json()
    assert body["ready"] is True
    assert body["status"] == "degraded"
    components = {component["name"]: component["status"] for component in body["components"]}
    assert components == {"database": "ok", "worker": "degraded"}
    assert body["pending_migrations"] == 0
    assert body["schema_version"] == "0011_strategy_definition_signals"


def test_readyz_is_ok_after_the_worker_beats(client: TestClient, app: FastAPI) -> None:
    beat_worker(app)
    response = client.get("/readyz")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["ready"] is True


def test_readyz_returns_503_when_not_ready(
    client: TestClient, app: FastAPI, monkeypatch: object
) -> None:
    class NotReady:
        def build(self) -> StatusReport:
            return StatusReport(
                status="down",
                version="0.2.0",
                env="test",
                ready=False,
                server_time=utc_now(),
                uptime_seconds=0.0,
                schema_version=None,
                pending_migrations=1,
                components=[ComponentStatus(name="database", status="down", detail="boom")],
            )

    monkeypatch.setattr(app.state, "status_service", NotReady())  # type: ignore[attr-defined]
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["ready"] is False


def test_openapi_contains_the_m0_contract(client: TestClient) -> None:
    response = client.get("/openapi.json")
    assert response.status_code == 200
    schema = response.json()
    assert schema["info"]["title"] == "QuantDesk"
    assert schema["info"]["version"] == "0.2.0"
    paths = set(schema["paths"])
    assert {
        "/healthz",
        "/readyz",
        "/api/v1/auth/login",
        "/api/v1/auth/me",
        "/api/v1/status",
    } <= paths
    # JWT bearer auth is advertised so generated clients can authenticate.
    assert "HTTPBearer" in schema["components"]["securitySchemes"]


def test_docs_are_served(client: TestClient) -> None:
    response = client.get("/docs")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
