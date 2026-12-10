from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError

from app.data.migrations import (
    DEFAULT_MIGRATIONS_DIR,
    MigrationError,
    applied_versions,
    apply_migrations,
    discover_migrations,
    pending_migrations,
    split_sql_statements,
)

EXPECTED_VERSIONS = [
    "0001_init",
    "0002_seed_providers",
    "0003_seed_market",
    "0004_m2_signals",
    "0005_m4_optimization",
    "0006_m5_paper_risk",
    "0007_m6_live_orders",
    "0008_m6_fill_exec_ids",
    "0009_tbank_market_data",
    "0010_strategy_definitions",
    "0011_strategy_definition_signals",
    "0012_bybit_market_data",
    "0013_ml_strategy",
    "0014_ml_model_registry",
]

EXPECTED_TABLES = {
    "providers",
    "instruments",
    "instrument_sources",
    "ingest_runs",
    "users",
    "accounts",
    "strategies",
    "orders",
    "fills",
    "positions",
    "runs",
    "signals",
    "optimization_jobs",
    "optimization_trials",
    "risk_limits",
    "jobs",
    "locks",
    "audit_log",
    "secrets",
    "schema_migrations",
}


def table_names(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        rows = connection.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).all()
    return {str(row[0]) for row in rows}


def test_bundled_migrations_are_discovered_in_order() -> None:
    versions = [migration.version for migration in discover_migrations()]
    assert versions[:3] == ["0001_init", "0002_seed_providers", "0003_seed_market"]
    assert versions == sorted(versions)


def test_missing_directory_is_reported(tmp_path: Path) -> None:
    with pytest.raises(MigrationError, match="not found"):
        discover_migrations(tmp_path / "absent")


def test_split_handles_comments_strings_and_triggers() -> None:
    script = """
    -- leading comment
    CREATE TABLE t (x INTEGER, s TEXT);
    INSERT INTO t (x, s) VALUES (1, 'a;b');
    CREATE TRIGGER t_ai AFTER INSERT ON t
    BEGIN
        UPDATE t SET x = x + 1 WHERE rowid = new.rowid;
    END;
    """
    statements = split_sql_statements(script)
    assert len(statements) == 3
    assert statements[0].startswith("CREATE TABLE")
    assert "a;b" in statements[1]
    assert statements[2].startswith("CREATE TRIGGER")


def test_split_rejects_incomplete_tail() -> None:
    with pytest.raises(MigrationError, match="incomplete"):
        split_sql_statements("CREATE TABLE t (x INTEGER)")


def test_apply_creates_the_spec_schema(engine: Engine) -> None:
    assert table_names(engine) >= EXPECTED_TABLES
    assert applied_versions(engine) == EXPECTED_VERSIONS


def test_apply_is_idempotent(engine: Engine) -> None:
    assert apply_migrations(engine) == []
    assert pending_migrations(engine) == []
    assert applied_versions(engine) == EXPECTED_VERSIONS


def test_providers_are_seeded(engine: Engine) -> None:
    with engine.connect() as connection:
        rows = connection.exec_driver_sql("SELECT id, kind FROM providers ORDER BY id").all()
    providers = {str(row[0]): str(row[1]) for row in rows}
    assert providers["moex_iss"] == "market_data"
    assert providers["oanda"] == "both"
    assert {"yahoo", "mt5", "binance", "bybit", "ccxt"} <= set(providers)


def test_failed_migration_is_rolled_back(engine: Engine, tmp_path: Path) -> None:
    directory = tmp_path / "broken"
    directory.mkdir()
    (directory / "0001_broken.sql").write_text(
        "CREATE TABLE will_vanish (x INTEGER);\nINSERT INTO missing_table VALUES (1);\n",
        encoding="utf-8",
    )
    with pytest.raises(MigrationError, match=r"0001_broken\.sql"):
        apply_migrations(engine, directory)
    assert "will_vanish" not in table_names(engine)
    assert "0001_broken" not in applied_versions(engine)


def test_migration_file_error_mentions_the_failing_statement(
    engine: Engine, tmp_path: Path
) -> None:
    directory = tmp_path / "syntax"
    directory.mkdir()
    (directory / "0001_syntax.sql").write_text("THIS IS NOT SQL;\n", encoding="utf-8")
    with pytest.raises(MigrationError, match=r"0001_syntax\.sql"):
        apply_migrations(engine, directory)


def test_wal_mode_is_enabled(engine: Engine) -> None:
    with engine.connect() as connection:
        mode = str(connection.exec_driver_sql("PRAGMA journal_mode").scalar_one())
    assert mode.lower() == "wal"


def test_foreign_keys_pragma_is_on(engine: Engine) -> None:
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1


def test_money_columns_are_integer(engine: Engine) -> None:
    with engine.connect() as connection:
        info = connection.exec_driver_sql("PRAGMA table_info(fills)").all()
    types = {str(row[1]).lower(): str(row[2]).upper() for row in info}
    assert types["fee_minor"] == "INTEGER"
    assert types["price"] == "REAL"

    with engine.connect() as connection:
        info = connection.exec_driver_sql("PRAGMA table_info(positions)").all()
    types = {str(row[1]).lower(): str(row[2]).upper() for row in info}
    assert types["realized_pnl_minor"] == "INTEGER"


def test_unique_constraints_are_enforced(engine: Engine) -> None:
    with engine.connect() as connection:
        connection.exec_driver_sql(
            "INSERT INTO users (email, password_hash, role) VALUES ('a@b.c', 'h', 'admin')"
        )
        with pytest.raises(IntegrityError):
            connection.exec_driver_sql(
                "INSERT INTO users (email, password_hash, role) VALUES ('a@b.c', 'h2', 'viewer')"
            )


def test_instrument_symbol_is_unique_per_tenant(engine: Engine) -> None:
    with engine.connect() as connection:
        connection.exec_driver_sql(
            "INSERT INTO instruments (symbol, asset_class, base_ccy)"
            " VALUES ('MOEX:GAZP', 'ru_stocks', 'RUB')"
        )
        with pytest.raises(IntegrityError):
            connection.exec_driver_sql(
                "INSERT INTO instruments (symbol, asset_class, base_ccy)"
                " VALUES ('MOEX:GAZP', 'ru_stocks', 'RUB')"
            )
        # The same ticker at another venue is a different instrument (SPEC §9.7).
        connection.exec_driver_sql(
            "INSERT INTO instruments (symbol, asset_class, base_ccy)"
            " VALUES ('MT5:SBER', 'cfd', 'RUB')"
        )


def test_spec_fragment_is_importable() -> None:
    # The bundled migrations must stay readable next to the package (ADR-002).
    assert (DEFAULT_MIGRATIONS_DIR / "0001_init.sql").is_file()
