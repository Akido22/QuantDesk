"""Cross-platform backup / verify / restore for QuantDesk (SPEC §7, M7).

A backup is a timestamped directory:

    backups/<yyyyMMdd-HHmmss>/
        quantdesk.db        consistent VACUUM INTO snapshot of the live DB
        bronze/ silver/     immutable Parquet layers (when present)
        manifest.json       sha256/sizes, schema versions, created_at

`verify` opens the snapshot read-only and runs `PRAGMA integrity_check`, so a
restore is never attempted from a broken file. `restore` refuses to overwrite a
live DB unless `--force` is given.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

CORE_TABLES = (
    "schema_migrations",
    "instruments",
    "bars",
    "signals",
    "backtests",
    "optimization_jobs",
    "accounts",
    "orders",
    "risk_limits",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def create_backup(
    *,
    db_path: Path,
    data_dir: Path,
    backup_root: Path,
    stamp: str | None = None,
) -> dict[str, Any]:
    data_dir, backup_root = resolve_backup_paths(data_dir=data_dir, backup_root=backup_root)
    if not db_path.exists():
        raise FileNotFoundError(f"database not found: {db_path}")
    if stamp is not None:
        if not stamp or stamp in {".", ".."} or Path(stamp).name != stamp:
            msg = f"invalid backup stamp: {stamp!r}"
            raise ValueError(msg)
        created = stamp
    else:
        created = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    target = backup_root / created
    if target.exists():
        raise FileExistsError(f"backup already exists: {target}")
    target.mkdir(parents=True)

    db_copy = target / "quantdesk.db"
    with closing(sqlite3.connect(db_path)) as connection:
        connection.execute("VACUUM INTO ?", (str(db_copy),))

    layers: dict[str, Any] = {}
    for layer in ("bronze", "silver"):
        source = data_dir / layer
        if not source.exists():
            continue
        destination = target / layer
        shutil.copytree(source, destination)
        files = sorted(path for path in destination.rglob("*") if path.is_file())
        layers[layer] = {
            "files": len(files),
            "bytes": sum(path.stat().st_size for path in files),
            "sha256": {str(path.relative_to(destination)): _sha256(path) for path in files},
        }

    with closing(sqlite3.connect(db_copy)) as snapshot:
        migrations = [
            row[0]
            for row in snapshot.execute("SELECT version FROM schema_migrations ORDER BY version")
        ]
    manifest: dict[str, Any] = {
        "created_at": datetime.now(UTC).isoformat(),
        "database": {
            "file": "quantdesk.db",
            "bytes": db_copy.stat().st_size,
            "sha256": _sha256(db_copy),
        },
        "migrations": migrations,
        "layers": layers,
    }
    (target / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {"path": str(target), **manifest}


def verify_backup(backup_dir: Path) -> dict[str, Any]:
    manifest_path = backup_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    db_copy = backup_dir / "quantdesk.db"
    if not db_copy.exists():
        raise FileNotFoundError(f"database snapshot not found: {db_copy}")
    expected = manifest.get("database", {}).get("sha256")
    actual = _sha256(db_copy)
    if expected and expected != actual:
        raise ValueError("database checksum mismatch")

    with closing(sqlite3.connect(f"file:{db_copy.as_posix()}?mode=ro", uri=True)) as connection:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        migrations = [
            row[0]
            for row in connection.execute("SELECT version FROM schema_migrations ORDER BY version")
        ]
        counts: dict[str, int] = {}
        for table in CORE_TABLES:
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
            ).fetchone()
            if exists:
                row = connection.execute(f"SELECT count(1) FROM {table}").fetchone()
                counts[table] = int(row[0])
    if integrity != "ok":
        raise ValueError(f"integrity check failed: {integrity}")
    if migrations != manifest.get("migrations"):
        raise ValueError("migration list differs from manifest")
    return {
        "path": str(backup_dir),
        "integrity": integrity,
        "migrations": migrations,
        "counts": counts,
    }


def restore_backup(
    *,
    backup_dir: Path,
    data_dir: Path,
    force: bool = False,
) -> dict[str, Any]:
    verified = verify_backup(backup_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    db_target = data_dir / "quantdesk.db"
    if db_target.exists() and not force:
        raise FileExistsError(f"refusing to overwrite {db_target}; pass --force")
    shutil.copy2(backup_dir / "quantdesk.db", db_target)
    for layer in ("bronze", "silver"):
        source = backup_dir / layer
        if not source.exists():
            continue
        destination = data_dir / layer
        if destination.exists():
            if not force:
                raise FileExistsError(f"refusing to overwrite {destination}; pass --force")
            shutil.rmtree(destination)
        shutil.copytree(source, destination)
    return {"database": str(db_target), "verified": verified}


def resolve_backup_paths(*, data_dir: Path, backup_root: Path | None = None) -> tuple[Path, Path]:
    """Return canonical `(data_dir, backup_root)` for a backup.

    The default root is `<data_dir>.parent / "backups"` (the project `backups/`
    directory). A root located inside the data directory is rejected so a backup
    can never copy itself.
    """
    data = data_dir.expanduser().resolve()
    root = (
        (backup_root if backup_root is not None else data.parent / "backups").expanduser().resolve()
    )
    if root == data or root.is_relative_to(data):
        msg = f"backup root must be outside the data directory: {root}"
        raise ValueError(msg)
    return data, root


def _created_at_text(backup_dir: Path) -> str | None:
    try:
        manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = manifest.get("created_at")
    return value if isinstance(value, str) else None


def completed_backups(backup_root: Path) -> list[Path]:
    """Completed backup directories (those with a manifest), oldest first."""
    if not backup_root.is_dir():
        return []
    directories = [
        path
        for path in backup_root.iterdir()
        if path.is_dir() and (path / "manifest.json").is_file()
    ]
    return sorted(directories, key=lambda path: (_created_at_text(path) or "", path.name))


def prune_backups(backup_root: Path, keep: int, *, protect: Path | None = None) -> list[Path]:
    """Delete the oldest completed backups, keeping the newest `keep`.

    Only called after a successful backup. The newest backup and `protect`
    (the just-created directory) are never removed. Returns removed paths.
    """
    if keep < 1:
        msg = "keep must be at least 1"
        raise ValueError(msg)
    backups = completed_backups(backup_root)
    if len(backups) <= keep:
        return []
    protected = protect.expanduser().resolve() if protect is not None else None
    newest = backups[-1].resolve()
    removed: list[Path] = []
    for path in backups[:-keep]:
        resolved = path.resolve()
        if resolved == newest or (protected is not None and resolved == protected):
            continue
        shutil.rmtree(path)
        removed.append(path)
    return removed


def list_backups(backup_root: Path) -> list[dict[str, Any]]:
    if not backup_root.exists():
        return []
    items: list[dict[str, Any]] = []
    for path in sorted(backup_root.iterdir(), reverse=True):
        manifest = path / "manifest.json"
        if path.is_dir() and manifest.exists():
            created_at = json.loads(manifest.read_text(encoding="utf-8")).get("created_at")
            items.append({"path": str(path), "created_at": created_at})
    return items


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QuantDesk backup/verify/restore.")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--backup-root", type=Path, default=Path("backups"))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="list available backups")
    create = sub.add_parser("create", help="create a new backup")
    create.add_argument("--stamp", default=None)
    verify = sub.add_parser("verify", help="verify a backup directory")
    verify.add_argument("path", type=Path)
    restore = sub.add_parser("restore", help="restore a backup into the data dir")
    restore.add_argument("path", type=Path)
    restore.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    try:
        if args.command == "list":
            for item in list_backups(args.backup_root):
                print(item["path"], item["created_at"])
            return 0
        if args.command == "create":
            result = create_backup(
                db_path=args.data_dir / "quantdesk.db",
                data_dir=args.data_dir,
                backup_root=args.backup_root,
                stamp=args.stamp,
            )
            print(f"backup written: {result['path']}")
            return 0
        if args.command == "verify":
            print(json.dumps(verify_backup(args.path), ensure_ascii=False, indent=2))
            return 0
        result = restore_backup(backup_dir=args.path, data_dir=args.data_dir, force=args.force)
        print(f"restored: {result['database']}")
        return 0
    except (FileNotFoundError, FileExistsError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
