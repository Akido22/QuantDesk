"""Consistent SQLite backup with `VACUUM INTO` (SPEC §7, §9.8).

Works on a live database: SQLite writes a transactionally consistent snapshot
into a new file. Parquet directories are copied by `scripts/backup.ps1`.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path


def vacuum_into(source: Path, destination: Path) -> Path:
    if not source.exists():
        msg = f"database not found: {source}"
        raise FileNotFoundError(msg)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        msg = f"refusing to overwrite existing backup: {destination}"
        raise FileExistsError(msg)
    with sqlite3.connect(source) as connection:
        connection.execute("VACUUM INTO ?", (str(destination),))
    return destination


def default_destination(source: Path) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    return source.parent / f"backup-{stamp}.db"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create a consistent SQLite snapshot.")
    parser.add_argument("--db", type=Path, default=Path("data/quantdesk.db"))
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    source: Path = args.db
    destination: Path = args.out if args.out is not None else default_destination(source)
    try:
        written = vacuum_into(source, destination)
    except (FileNotFoundError, FileExistsError) as exc:
        print(f"backup failed: {exc}", file=sys.stderr)
        return 1
    print(f"backup written: {written}")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
