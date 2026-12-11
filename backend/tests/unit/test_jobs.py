from __future__ import annotations

import json
import sys
import types
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import huey as huey_module
import pytest
from sqlalchemy import Engine

from app.core.config import Settings
from app.repositories.locks import LockRepository
from worker.jobs import (
    BACKUP_LOCK,
    echo_job,
    maintenance_tick,
    register_jobs,
    run_backup_cycle,
)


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


def seed_backup(root: Path, name: str, created_at: str) -> Path:
    path = root / name
    path.mkdir(parents=True)
    (path / "quantdesk.db").write_bytes(b"db")
    (path / "manifest.json").write_text(json.dumps({"created_at": created_at}), encoding="utf-8")
    return path


def make_fake_create_backup(created_at: str) -> Callable[..., dict[str, Any]]:
    def fake_create_backup(
        *,
        db_path: Path,
        data_dir: Path,
        backup_root: Path,
        stamp: str | None = None,
    ) -> dict[str, Any]:
        del data_dir
        target = backup_root / (stamp or "20260102-000000")
        target.mkdir(parents=True)
        (target / "quantdesk.db").write_bytes(db_path.read_bytes())
        (target / "manifest.json").write_text(
            json.dumps({"created_at": created_at, "database": {"bytes": 2}}),
            encoding="utf-8",
        )
        return {"path": str(target), "created_at": created_at, "database": {"bytes": 2}}

    return fake_create_backup


def test_run_backup_cycle_creates_and_prunes(
    settings: Settings, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    backup_root = settings.data_dir.parent / "backups"
    oldest = seed_backup(backup_root, "20200101-000000", "2020-01-01T00:00:00+00:00")
    settings.backup_keep = 1
    monkeypatch.setattr(
        "worker.jobs.create_backup", make_fake_create_backup("2026-01-02T00:00:00+00:00")
    )
    locks = LockRepository(engine)

    result = run_backup_cycle(settings=settings, locks=locks)

    assert result["status"] == "created"
    created = Path(str(result["path"]))
    assert created.is_dir()
    assert result["removed"] == [str(oldest)]
    assert not oldest.exists()
    assert locks.get(BACKUP_LOCK) is None


def test_run_backup_cycle_is_disabled_by_config(
    settings: Settings, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.backup_enabled = False

    def boom(**kwargs: Any) -> dict[str, Any]:
        raise AssertionError("create_backup must not be called when disabled")

    monkeypatch.setattr("worker.jobs.create_backup", boom)
    result = run_backup_cycle(settings=settings, locks=LockRepository(engine))

    assert result["status"] == "skipped"
    assert result["reason"] == "disabled"


def test_run_backup_cycle_skips_when_database_is_missing(
    settings: Settings, engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    settings.data_dir = empty

    def boom(**kwargs: Any) -> dict[str, Any]:
        raise AssertionError("create_backup must not be called without a database")

    monkeypatch.setattr("worker.jobs.create_backup", boom)
    result = run_backup_cycle(settings=settings, locks=LockRepository(engine))

    assert result["status"] == "skipped"
    assert result["reason"] == "no-database"


def test_run_backup_cycle_skips_when_another_cycle_holds_the_lock(
    settings: Settings, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    locks = LockRepository(engine)
    assert locks.acquire(BACKUP_LOCK, "other-worker", timedelta(hours=1))

    def boom(**kwargs: Any) -> dict[str, Any]:
        raise AssertionError("create_backup must not run under a foreign lock")

    monkeypatch.setattr("worker.jobs.create_backup", boom)
    try:
        result = run_backup_cycle(settings=settings, locks=locks)
    finally:
        locks.release(BACKUP_LOCK, "other-worker")

    assert result["status"] == "skipped"
    assert result["reason"] == "locked"


def test_run_backup_cycle_releases_the_lock_on_failure(
    settings: Settings, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(**kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("disk is full")

    monkeypatch.setattr("worker.jobs.create_backup", boom)
    locks = LockRepository(engine)
    result = run_backup_cycle(settings=settings, locks=locks)

    assert result["status"] == "failed"
    assert locks.get(BACKUP_LOCK) is None


class _RecordingQueue:
    """Records huey decorators without starting a consumer or broker."""

    def __init__(self) -> None:
        self.tasks: dict[str, Callable[..., Any]] = {}
        self.periodic: dict[str, Callable[..., Any]] = {}
        self.schedules: dict[str, Callable[[datetime], bool]] = {}

    def task(self, **options: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        del options

        def decorator(function: Callable[..., Any]) -> Callable[..., Any]:
            self.tasks[function.__name__] = function
            return function

        return decorator

    def periodic_task(
        self, schedule: Callable[[datetime], bool]
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorator(function: Callable[..., Any]) -> Callable[..., Any]:
            self.periodic[function.__name__] = function
            self.schedules[function.__name__] = schedule
            return function

        return decorator


def test_register_jobs_registers_a_periodic_backup(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.core.config.Settings", lambda: settings)
    monkeypatch.setitem(
        sys.modules,
        "app.services.optimization_queue",
        types.ModuleType("app.services.optimization_queue"),
    )
    queue = _RecordingQueue()

    register_jobs(cast("huey_module.Huey", queue))

    assert "periodic_backup" in queue.periodic
    schedule = queue.schedules["periodic_backup"]
    assert schedule(datetime(2026, 1, 1, 0, 15, tzinfo=UTC)) is True
    assert schedule(datetime(2026, 1, 1, 1, 15, tzinfo=UTC)) is False
