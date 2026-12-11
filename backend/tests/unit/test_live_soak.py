from __future__ import annotations

from typing import Any

import httpx
from scripts.live_soak import (
    HttpLiveSource,
    collect_cycle,
    run_soak,
    summary_exit_code,
)


class FakeLiveSource:
    def __init__(self, *, ready: bool = True, healthy: bool = True) -> None:
        self.ready = ready
        self.healthy = healthy
        self.status_calls = 0
        self.readiness_calls = 0
        self.reconcile_calls = 0

    def status(self) -> dict[str, Any]:
        self.status_calls += 1
        return {
            "environment": "sandbox",
            "broker": "tbank",
            "broker_configured": True,
            "broker_healthy": self.healthy,
            "balance": {"currency": "RUB", "equity": 100_000.0},
        }

    def readiness(self) -> dict[str, Any]:
        self.readiness_calls += 1
        return {
            "ready": self.ready,
            "blockers": [] if self.ready else ["backup_recent"],
            "warnings": ["reconciliation"],
        }

    def reconcile(self, *, actor: str) -> dict[str, Any]:
        assert actor == "live-soak"
        self.reconcile_calls += 1
        return {"checked": 2, "updated": 1, "missing": []}


def test_soak_is_read_only_by_default() -> None:
    source = FakeLiveSource()

    summary = run_soak(source, cycles=3, interval=0, sleep=lambda _seconds: None)

    assert summary["ok"] is True
    assert summary_exit_code(summary) == 0
    assert summary["cycles_count"] == 3
    assert source.status_calls == 3
    assert source.readiness_calls == 3
    assert source.reconcile_calls == 0
    assert summary["environment"] == "sandbox"
    assert summary["broker"] == "tbank"
    assert summary["equity"] == 100_000.0
    assert summary["readiness"] == {
        "ready": True,
        "blockers": [],
        "warnings": ["reconciliation"],
    }
    assert all("reconcile" not in cycle for cycle in summary["cycles"])


def test_soak_reconciles_only_when_requested() -> None:
    source = FakeLiveSource()

    summary = run_soak(
        source,
        cycles=2,
        interval=0,
        reconcile=True,
        sleep=lambda _seconds: None,
    )

    assert summary["reconcile_requested"] is True
    assert source.reconcile_calls == 2
    assert summary["cycles"][0]["reconcile"] == {
        "checked": 2,
        "updated": 1,
        "missing": [],
    }


def test_soak_skips_reconcile_for_unhealthy_broker() -> None:
    source = FakeLiveSource(healthy=False)

    summary = run_soak(
        source,
        cycles=1,
        interval=0,
        reconcile=True,
        sleep=lambda _seconds: None,
    )

    assert source.reconcile_calls == 0
    assert "reconcile_skipped" in summary["cycles"][0]
    assert summary_exit_code(summary) == 1


def test_soak_fails_when_readiness_is_false() -> None:
    source = FakeLiveSource(ready=False)

    summary = run_soak(source, cycles=1, interval=0, sleep=lambda _seconds: None)

    assert summary["ok"] is False
    assert summary_exit_code(summary) == 1
    assert summary["readiness"]["ready"] is False
    assert "backup_recent" in summary["readiness"]["blockers"]


def test_soak_records_transient_errors_and_keeps_going() -> None:
    class FlakySource(FakeLiveSource):
        def __init__(self) -> None:
            super().__init__()
            self.calls = 0

        def status(self) -> dict[str, Any]:
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("connection reset")
            return super().status()

    summary = run_soak(FlakySource(), cycles=2, interval=0, sleep=lambda _seconds: None)

    assert summary["ok"] is False
    assert summary["cycles_count"] == 1
    assert summary["errors"] == [{"cycle": 1, "error": "connection reset"}]
    assert summary_exit_code(summary) == 1


def test_collect_cycle_has_no_reconcile_by_default() -> None:
    source = FakeLiveSource()

    record = collect_cycle(source, cycle=7)

    assert record["cycle"] == 7
    assert record["equity"] == 100_000.0
    assert "reconcile" not in record
    assert source.reconcile_calls == 0


def test_http_source_only_uses_read_endpoints() -> None:
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path == "/api/v1/auth/login":
            return httpx.Response(200, json={"access_token": "token"})
        if request.url.path == "/api/v1/live/status":
            return httpx.Response(
                200,
                json={
                    "environment": "sandbox",
                    "broker": "tbank",
                    "broker_configured": True,
                    "broker_healthy": True,
                    "balance": {"currency": "RUB", "equity": 1_000.0},
                },
            )
        if request.url.path == "/api/v1/live/readiness":
            return httpx.Response(200, json={"ready": True, "blockers": [], "warnings": []})
        raise AssertionError(f"unexpected request: {request.method} {request.url.path}")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    source = HttpLiveSource(
        base_url="http://testserver",
        email="admin@example.com",
        password="secret",
        client=client,
    )

    summary = run_soak(source, cycles=1, interval=0, sleep=lambda _seconds: None)

    assert summary_exit_code(summary) == 0
    assert calls == [
        ("POST", "/api/v1/auth/login"),
        ("GET", "/api/v1/live/status"),
        ("GET", "/api/v1/live/readiness"),
    ]
    client.close()
