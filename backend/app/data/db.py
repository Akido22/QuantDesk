"""SQLite engine factory with the PRAGMAs fixed by SPEC §9.8 / ADR-002.

The DBAPI connection runs in autocommit mode (`isolation_level=None`) and
SQLAlchemy emits an explicit `BEGIN`. This is the documented SQLAlchemy recipe
for SQLite and it matters for us: with pysqlite's legacy implicit transaction
control, `CREATE TABLE` is committed before the migration finishes, so a broken
migration would leave a half-applied schema behind.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event


def create_db_engine(database_path: Path) -> Engine:
    """Create a sync SQLite engine.

    One writer (`app`), plus low-frequency writes from `worker` (SPEC §8): WAL with
    `busy_timeout` is enough for both. The DBAPI connection is allowed to move
    between threads because FastAPI runs sync dependencies in a thread pool.
    """
    database_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite+pysqlite:///{database_path.as_posix()}",
        future=True,
        connect_args={"check_same_thread": False, "timeout": 5.0},
    )
    event.listen(engine, "connect", _on_connect)
    event.listen(engine, "begin", _on_begin)
    return engine


def _on_connect(dbapi_connection: Any, _connection_record: Any) -> None:
    # Let SQLAlchemy own the transaction boundaries (transactional DDL).
    dbapi_connection.isolation_level = None
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA foreign_keys=ON")
    finally:
        cursor.close()


def _on_begin(connection: Any) -> None:
    connection.exec_driver_sql("BEGIN")
