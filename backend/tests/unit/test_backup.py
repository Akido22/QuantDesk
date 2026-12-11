from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from scripts.backup import (
    completed_backups,
    create_backup,
    list_backups,
    prune_backups,
    resolve_backup_paths,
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


def make_completed_backup(root: Path, name: str, created_at: str) -> Path:
    path = root / name
    path.mkdir(parents=True)
    (path / "quantdesk.db").write_bytes(b"db")
    (path / "manifest.json").write_text(json.dumps({"created_at": created_at}), encoding="utf-8")
    return path


def test_resolve_backup_paths_defaults_to_a_sibling_of_data(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    data, root = resolve_backup_paths(data_dir=data_dir)
    assert data == data_dir.resolve()
    assert root == (tmp_path / "backups").resolve()


def test_resolve_backup_paths_accepts_an_explicit_outside_root(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data, root = resolve_backup_paths(
        data_dir=data_dir, backup_root=tmp_path / "elsewhere" / "backups"
    )
    assert data == data_dir.resolve()
    assert root == (tmp_path / "elsewhere" / "backups").resolve()


@pytest.mark.parametrize("suffix", [Path("backups"), Path("nested") / "backups"])
def test_resolve_backup_paths_refuses_a_root_inside_data(tmp_path: Path, suffix: Path) -> None:
    data_dir = tmp_path / "data"
    with pytest.raises(ValueError, match="outside the data directory"):
        resolve_backup_paths(data_dir=data_dir, backup_root=data_dir / suffix)


def test_create_backup_refuses_a_root_inside_data(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = make_live_db(data_dir)
    with pytest.raises(ValueError, match="outside the data directory"):
        create_backup(
            db_path=db_path, data_dir=data_dir, backup_root=data_dir / "backups", stamp="nested"
        )


@pytest.mark.parametrize("stamp", ["../escape", "a/b", "..", ""])
def test_create_backup_rejects_an_escaping_stamp(tmp_path: Path, stamp: str) -> None:
    data_dir = tmp_path / "data"
    db_path = make_live_db(data_dir)
    with pytest.raises(ValueError, match="invalid backup stamp"):
        create_backup(
            db_path=db_path,
            data_dir=data_dir,
            backup_root=tmp_path / "backups",
            stamp=stamp,
        )


def test_completed_backups_ignores_dirs_without_a_manifest(tmp_path: Path) -> None:
    root = tmp_path / "backups"
    first = make_completed_backup(root, "20260101-000000", "2026-01-01T00:00:00+00:00")
    second = make_completed_backup(root, "20260102-000000", "2026-01-02T00:00:00+00:00")
    in_progress = root / "20260103-000000"
    in_progress.mkdir()
    assert completed_backups(root) == [first, second]
    assert completed_backups(tmp_path / "missing") == []


def test_prune_backups_keeps_the_newest_and_protects_the_new_one(tmp_path: Path) -> None:
    root = tmp_path / "backups"
    oldest = make_completed_backup(root, "20260101-000000", "2026-01-01T00:00:00+00:00")
    middle = make_completed_backup(root, "20260102-000000", "2026-01-02T00:00:00+00:00")
    newest = make_completed_backup(root, "20260103-000000", "2026-01-03T00:00:00+00:00")
    in_progress = root / "20260104-000000"
    in_progress.mkdir()

    removed = prune_backups(root, keep=1, protect=newest)

    assert removed == [oldest, middle]
    assert not oldest.exists()
    assert not middle.exists()
    assert newest.exists()
    assert in_progress.exists()


def test_prune_backups_does_nothing_when_within_retention(tmp_path: Path) -> None:
    root = tmp_path / "backups"
    make_completed_backup(root, "20260101-000000", "2026-01-01T00:00:00+00:00")
    make_completed_backup(root, "20260102-000000", "2026-01-02T00:00:00+00:00")
    assert prune_backups(root, keep=2) == []


def test_prune_backups_never_removes_the_newest_even_if_it_is_not_protected(
    tmp_path: Path,
) -> None:
    root = tmp_path / "backups"
    oldest = make_completed_backup(root, "20260101-000000", "2026-01-01T00:00:00+00:00")
    newest = make_completed_backup(root, "20260102-000000", "2026-01-02T00:00:00+00:00")
    removed = prune_backups(root, keep=1, protect=None)
    assert removed == [oldest]
    assert newest.exists()


@pytest.mark.parametrize("keep", [0, -1])
def test_prune_backups_rejects_non_positive_keep(tmp_path: Path, keep: int) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        prune_backups(tmp_path / "backups", keep=keep)
