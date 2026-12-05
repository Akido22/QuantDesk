from __future__ import annotations

from datetime import UTC, datetime

from worker.jobs import echo_job, maintenance_tick


def test_echo_job_returns_the_payload() -> None:
    assert echo_job("payload") == "payload"
    assert echo_job() == ""


def test_maintenance_tick_uses_the_given_moment() -> None:
    moment = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
    assert maintenance_tick(moment) == "2026-03-01T12:00:00+00:00"


def test_maintenance_tick_defaults_to_now() -> None:
    timestamp = maintenance_tick()
    assert timestamp.endswith("+00:00")
    assert datetime.fromisoformat(timestamp).tzinfo is not None
