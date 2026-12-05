from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from scripts.backup import (
    create_backup,
    list_backups,
    restore_backup,
    verify_backup,
)


def make_live_db(data_dir: Path) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "quantdesk.db"
    with closing(sqlite3.connect(db_path)) as connection:
        connection.executescript(
            """
            CREATE TABLE schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL);
            INSERT INTO schema_migrations VALUES ('0001_init', '2026-01-01');
            INSERT INTO schema_migrations VALUES ('0002_seed', '2026-01-01');
            CREATE TABLE instruments (id INTEGER PRIMARY KEY, symbol TEXT);
            INSERT INTO instruments (symbol) VALUES ('SBER');
            CREATE TABLE bars (id INTEGER PRIMARY KEY, instrument_id INTEGER, ts TEXT);
            INSERT INTO bars (instrument_id, ts) VALUES (1, '2026-01-01');
            """
        )
    layer = data_dir / "bronze" / "yahoo" / "AAPL"
    layer.mkdir(parents=True)
    (layer / "part.parquet").write_bytes(b"parquet-bytes")
    return db_path


def test_create_verify_restore_roundtrip(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = make_live_db(data_dir)
    backup_root = tmp_path / "backups"

    created = create_backup(
        db_path=db_path, data_dir=data_dir, backup_root=backup_root, stamp="20260101-000000"
    )
    backup_dir = Path(created["path"])
    assert (backup_dir / "quantdesk.db").exists()
    assert (backup_dir / "manifest.json").exists()
    assert created["migrations"] == ["0001_init", "0002_seed"]
    assert created["layers"]["bronze"]["files"] == 1

    verified = verify_backup(backup_dir)
    assert verified["integrity"] == "ok"
    assert verified["counts"]["instruments"] == 1
    assert verified["counts"]["bars"] == 1

    restored_dir = tmp_path / "restored"
    result = restore_backup(backup_dir=backup_dir, data_dir=restored_dir)
    assert Path(result["database"]).exists()
    with closing(sqlite3.connect(restored_dir / "quantdesk.db")) as connection:
        assert connection.execute("SELECT count(1) FROM instruments").fetchone()[0] == 1
    assert (restored_dir / "bronze" / "yahoo" / "AAPL" / "part.parquet").exists()


def test_restore_refuses_overwrite_without_force(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = make_live_db(data_dir)
    backup_root = tmp_path / "backups"
    created = create_backup(db_path=db_path, data_dir=data_dir, backup_root=backup_root, stamp="s1")
    with pytest.raises(FileExistsError):
        restore_backup(backup_dir=Path(created["path"]), data_dir=data_dir)
    restore_backup(backup_dir=Path(created["path"]), data_dir=data_dir, force=True)


def test_verify_detects_corruption_and_missing_manifest(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = make_live_db(data_dir)
    created = create_backup(
        db_path=db_path, data_dir=data_dir, backup_root=tmp_path / "backups", stamp="s2"
    )
    backup_dir = Path(created["path"])
    (backup_dir / "quantdesk.db").write_bytes(b"broken")
    with pytest.raises(ValueError, match="checksum"):
        verify_backup(backup_dir)

    (backup_dir / "manifest.json").unlink()
    with pytest.raises(FileNotFoundError):
        verify_backup(backup_dir)


def test_list_and_duplicate_stamp(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = make_live_db(data_dir)
    root = tmp_path / "backups"
    create_backup(db_path=db_path, data_dir=data_dir, backup_root=root, stamp="b1")
    create_backup(db_path=db_path, data_dir=data_dir, backup_root=root, stamp="b2")
    listed = list_backups(root)
    assert len(listed) == 2
    with pytest.raises(FileExistsError):
        create_backup(db_path=db_path, data_dir=data_dir, backup_root=root, stamp="b1")
