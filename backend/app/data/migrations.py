"""Minimal forward-only SQL migration runner.

Chosen over Alembic in ADR-002: migrations are plain SQL from SPEC §10, readable
without Python, and applied atomically. Every statement runs in one transaction
with the version row, so a failure leaves the schema untouched (SQLite DDL is
transactional). There is no `downgrade`: restore from a backup instead.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine

from app.core.clock import utc_now_iso

# backend/app/data/migrations.py -> parents: [0]=data [1]=app [2]=backend
DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"

_SCHEMA_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
)
"""


@dataclass(frozen=True, slots=True)
class Migration:
    version: str
    path: Path


class MigrationError(RuntimeError):
    """A migration file is malformed or failed to apply."""


def discover_migrations(directory: Path | None = None) -> list[Migration]:
    """Return migrations sorted by numeric prefix; names are `NNNN_description.sql`."""
    root = directory if directory is not None else DEFAULT_MIGRATIONS_DIR
    if not root.is_dir():
        msg = f"migrations directory not found: {root}"
        raise MigrationError(msg)
    migrations = [Migration(version=path.stem, path=path) for path in sorted(root.glob("*.sql"))]
    versions = [migration.version for migration in migrations]
    if len(versions) != len(set(versions)):
        msg = f"duplicate migration versions in {root}"
        raise MigrationError(msg)
    return migrations


def split_sql_statements(sql: str) -> list[str]:
    """Split a SQL script into complete statements.

    `exec_driver_sql` runs exactly one statement, and `sqlite3.complete_statement`
    understands triggers and semicolons inside string literals, unlike naive
    splitting on `;`.
    """
    statements: list[str] = []
    buffer = ""
    for line in sql.splitlines(keepends=True):
        if not buffer and (not line.strip() or line.lstrip().startswith("--")):
            continue
        buffer += line
        if sqlite3.complete_statement(buffer):
            statements.append(buffer.strip())
            buffer = ""
    tail = buffer.strip()
    if tail and not _is_comment_only(tail):
        msg = f"incomplete SQL statement at end of script: {tail[:60]!r}"
        raise MigrationError(msg)
    return statements


def _is_comment_only(text: str) -> bool:
    return all(not line.strip() or line.lstrip().startswith("--") for line in text.splitlines())


def _ensure_schema_table(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql(_SCHEMA_TABLE_DDL)


def applied_versions(engine: Engine) -> list[str]:
    _ensure_schema_table(engine)
    with engine.connect() as connection:
        rows = connection.exec_driver_sql(
            "SELECT version FROM schema_migrations ORDER BY version"
        ).all()
    return [str(row[0]) for row in rows]


def pending_migrations(engine: Engine, directory: Path | None = None) -> list[Migration]:
    applied = set(applied_versions(engine))
    return [m for m in discover_migrations(directory) if m.version not in applied]


def apply_migrations(engine: Engine, directory: Path | None = None) -> list[str]:
    """Apply every pending migration. Returns the versions applied by this call."""
    applied_now: list[str] = []
    migrations = discover_migrations(directory)
    with engine.begin() as connection:
        connection.exec_driver_sql(_SCHEMA_TABLE_DDL)
        applied = {
            str(row[0])
            for row in connection.exec_driver_sql("SELECT version FROM schema_migrations").all()
        }
        for migration in migrations:
            if migration.version in applied:
                continue
            sql = migration.path.read_text(encoding="utf-8")
            try:
                for statement in split_sql_statements(sql):
                    connection.exec_driver_sql(statement)
            except Exception as exc:
                msg = f"migration {migration.path.name} failed: {exc}"
                raise MigrationError(msg) from exc
            connection.exec_driver_sql(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (migration.version, utc_now_iso()),
            )
            applied_now.append(migration.version)
    return applied_now
