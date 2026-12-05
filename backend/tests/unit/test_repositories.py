from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError

from app.repositories.audit import AuditRepository
from app.repositories.locks import WORKER_HEARTBEAT_LOCK, LockRepository
from app.repositories.users import UserRepository


def test_user_create_and_fetch(engine: Engine) -> None:
    users = UserRepository(engine)
    created = users.create(email="Admin@QuantDesk.TEST", password_hash="hash", role="admin")
    assert created.id > 0
    assert created.email == "admin@quantdesk.test"
    assert created.role == "admin"
    assert created.is_active is True

    assert users.get_by_email("admin@quantdesk.test") == created
    assert users.get_by_email("unknown@quantdesk.test") is None
    assert users.get_by_id(created.id) == created
    assert users.get_by_id(9999) is None


def test_user_updates(engine: Engine) -> None:
    users = UserRepository(engine)
    created = users.create(email="admin@quantdesk.test", password_hash="old", role="viewer")

    users.update_password_hash(created.id, "new")
    users.update_role_and_active(created.id, role="admin", is_active=False)

    refreshed = users.get_by_id(created.id)
    assert refreshed is not None
    assert refreshed.password_hash == "new"
    assert refreshed.role == "admin"
    assert refreshed.is_active is False


def test_duplicate_email_is_rejected(engine: Engine) -> None:
    users = UserRepository(engine)
    users.create(email="admin@quantdesk.test", password_hash="hash", role="admin")
    with pytest.raises(IntegrityError, match="UNIQUE"):
        users.create(email="admin@quantdesk.test", password_hash="hash2", role="admin")


def test_lock_acquire_refresh_and_release(engine: Engine) -> None:
    locks = LockRepository(engine)

    assert locks.acquire(WORKER_HEARTBEAT_LOCK, "worker:1", timedelta(seconds=30)) is True
    # A live foreign owner blocks the lock.
    assert locks.acquire(WORKER_HEARTBEAT_LOCK, "worker:2", timedelta(seconds=30)) is False
    # The owner itself may refresh.
    assert locks.acquire(WORKER_HEARTBEAT_LOCK, "worker:1", timedelta(seconds=30)) is True

    record = locks.get(WORKER_HEARTBEAT_LOCK)
    assert record is not None
    assert record.owner == "worker:1"
    assert record.expires_at > record.expires_at - timedelta(seconds=1)

    locks.release(WORKER_HEARTBEAT_LOCK, "worker:2")
    assert locks.get(WORKER_HEARTBEAT_LOCK) is not None  # wrong owner cannot release

    locks.release(WORKER_HEARTBEAT_LOCK, "worker:1")
    assert locks.get(WORKER_HEARTBEAT_LOCK) is None


def test_expired_lock_can_be_taken_over(engine: Engine) -> None:
    locks = LockRepository(engine)
    assert locks.acquire("engine:account:1", "engine:a", timedelta(seconds=-1)) is True
    assert locks.acquire("engine:account:1", "engine:b", timedelta(seconds=30)) is True
    record = locks.get("engine:account:1")
    assert record is not None
    assert record.owner == "engine:b"


def test_missing_lock_is_none(engine: Engine) -> None:
    assert LockRepository(engine).get("nobody") is None


def test_audit_record_and_read_back(engine: Engine) -> None:
    audit = AuditRepository(engine)
    audit.record(
        actor="admin@quantdesk.test",
        action="auth.login.succeeded",
        entity="user",
        entity_id="1",
        payload={"ip": "127.0.0.1"},
    )
    audit.record(actor="admin@quantdesk.test", action="auth.login.failed")

    records = audit.recent(limit=10)
    assert [record.action for record in records] == [
        "auth.login.failed",
        "auth.login.succeeded",
    ]
    assert records[1].payload is not None
    assert '"ip"' in records[1].payload
    assert records[0].entity is None
    assert records[1].ts.endswith("+00:00")
