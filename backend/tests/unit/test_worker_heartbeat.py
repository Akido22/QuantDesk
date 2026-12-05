from __future__ import annotations

import threading

from sqlalchemy import Engine

from app.repositories.locks import WORKER_HEARTBEAT_LOCK, LockRepository
from worker.heartbeat import HeartbeatSender


def test_beat_writes_a_lock_with_ttl(engine: Engine) -> None:
    locks = LockRepository(engine)
    sender = HeartbeatSender(locks, owner="worker:test", ttl_seconds=30)

    assert sender.beat() is True
    record = locks.get(WORKER_HEARTBEAT_LOCK)
    assert record is not None
    assert record.owner == "worker:test"


def test_release_removes_the_heartbeat(engine: Engine) -> None:
    locks = LockRepository(engine)
    sender = HeartbeatSender(locks, owner="worker:test", ttl_seconds=30)
    sender.beat()
    sender.release()
    assert locks.get(WORKER_HEARTBEAT_LOCK) is None


def test_run_forever_stops_on_the_event(engine: Engine) -> None:
    locks = LockRepository(engine)
    sender = HeartbeatSender(locks, owner="worker:test", ttl_seconds=30, interval_seconds=0.01)
    stop = threading.Event()
    thread = threading.Thread(target=sender.run_forever, args=(stop,), daemon=True)
    thread.start()
    assert locks.get(WORKER_HEARTBEAT_LOCK) is not None
    stop.set()
    thread.join(timeout=5)
    assert not thread.is_alive()


def test_beat_survives_a_database_error() -> None:
    class BrokenLocks(LockRepository):
        def __init__(self) -> None:
            pass

        def acquire(self, name: str, owner: str, ttl: object) -> bool:
            raise RuntimeError("database is gone")

    sender = HeartbeatSender(BrokenLocks(), owner="worker:test", ttl_seconds=30)
    assert sender.beat() is False
