-- 0001_init.sql — transactional schema from SPEC §10 (SQLite).
--
-- Conventions (SPEC §9.8, ADR-002):
--   * money is INTEGER in minor units (cents/kopecks); prices are REAL;
--   * every timestamp is TEXT in UTC ISO-8601 (e.g. 2026-11-30T12:00:00+00:00);
--   * booleans are INTEGER 0/1;
--   * JSON blobs are TEXT;
--   * indexes exist only for queries the application actually runs.
--
-- Forward-only: never edit an applied migration, add the next numbered file.

CREATE TABLE IF NOT EXISTS providers (
    id             TEXT PRIMARY KEY,
    kind           TEXT NOT NULL,
    enabled        INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    config         TEXT NOT NULL DEFAULT '{}',
    weight_default INTEGER NOT NULL DEFAULT 100
);

-- One instrument may be served by several providers: the "combination" model
-- of FR-1.1. `MOEX:SBER` and `MT5:SBER` are different rows in `instruments`.
CREATE TABLE IF NOT EXISTS instruments (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id      INTEGER NOT NULL DEFAULT 1,
    symbol         TEXT NOT NULL,
    asset_class    TEXT NOT NULL,
    base_ccy       TEXT NOT NULL,
    quote_ccy      TEXT NOT NULL DEFAULT '',
    tick_size      REAL,
    lot_size       REAL,
    contract_size  REAL,
    trading_hours  TEXT,
    timezone       TEXT NOT NULL DEFAULT 'UTC',
    supports_live  INTEGER NOT NULL DEFAULT 0 CHECK (supports_live IN (0, 1)),
    is_active      INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    UNIQUE (tenant_id, symbol)
);

CREATE TABLE IF NOT EXISTS instrument_sources (
    instrument_id   INTEGER NOT NULL REFERENCES instruments(id) ON DELETE CASCADE,
    provider        TEXT NOT NULL REFERENCES providers(id),
    provider_symbol TEXT NOT NULL,
    priority        INTEGER NOT NULL DEFAULT 100,
    is_primary      INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0, 1)),
    history_from    TEXT,
    capabilities    TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (instrument_id, provider)
);

CREATE TABLE IF NOT EXISTS ingest_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    instrument_id INTEGER REFERENCES instruments(id) ON DELETE CASCADE,
    provider      TEXT NOT NULL,
    timeframe     TEXT NOT NULL,
    from_ts       TEXT,
    to_ts         TEXT,
    status        TEXT NOT NULL DEFAULT 'pending',
    rows_written  INTEGER NOT NULL DEFAULT 0,
    started_at    TEXT,
    finished_at   TEXT
);

CREATE INDEX IF NOT EXISTS idx_ingest_runs_instrument
    ON ingest_runs (instrument_id, started_at);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('viewer', 'trader', 'admin')),
    totp_secret   TEXT,
    is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS accounts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    broker     TEXT NOT NULL,
    label      TEXT NOT NULL,
    mode       TEXT NOT NULL CHECK (mode IN ('paper', 'live')),
    currency   TEXT NOT NULL DEFAULT 'USD',
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1))
);

CREATE TABLE IF NOT EXISTS strategies (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,
    code_ref   TEXT,
    params     TEXT NOT NULL DEFAULT '{}',
    -- 'mode' is the signal delivery / trading mode placeholder; the exact
    -- vocabulary (paper|live or alert|manual|auto) is fixed in M2/M5 (FR-4).
    mode       TEXT NOT NULL DEFAULT 'paper',
    status     TEXT NOT NULL DEFAULT 'draft',
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    client_order_id TEXT NOT NULL UNIQUE,
    account_id      INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    strategy_id     INTEGER REFERENCES strategies(id) ON DELETE SET NULL,
    instrument_id   INTEGER REFERENCES instruments(id) ON DELETE SET NULL,
    side            TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    type            TEXT NOT NULL,
    qty             REAL NOT NULL,
    price           REAL,
    stop            REAL,
    take            REAL,
    status          TEXT NOT NULL,
    broker_order_id TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    error           TEXT
);

-- SPEC §9.8: only indexes under real queries.
CREATE INDEX IF NOT EXISTS idx_orders_account_status ON orders (account_id, status);

CREATE TABLE IF NOT EXISTS fills (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id  INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    ts        TEXT NOT NULL,
    qty       REAL NOT NULL,
    price     REAL NOT NULL,
    fee_minor INTEGER NOT NULL DEFAULT 0,
    fee_ccy   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_fills_order ON fills (order_id, ts);

CREATE TABLE IF NOT EXISTS positions (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id         INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    instrument_id      INTEGER NOT NULL REFERENCES instruments(id) ON DELETE CASCADE,
    qty                REAL NOT NULL DEFAULT 0,
    avg_price          REAL NOT NULL DEFAULT 0,
    realized_pnl_minor INTEGER NOT NULL DEFAULT 0,
    updated_at         TEXT NOT NULL,
    UNIQUE (account_id, instrument_id)
);

CREATE TABLE IF NOT EXISTS runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy_id  INTEGER REFERENCES strategies(id) ON DELETE SET NULL,
    kind         TEXT NOT NULL,
    params       TEXT NOT NULL DEFAULT '{}',
    period_start TEXT,
    period_end   TEXT,
    status       TEXT NOT NULL DEFAULT 'queued',
    metrics      TEXT,
    report_path  TEXT,
    started_at   TEXT,
    finished_at  TEXT
);

CREATE INDEX IF NOT EXISTS idx_runs_strategy ON runs (strategy_id, started_at);

CREATE TABLE IF NOT EXISTS signals (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy_id   INTEGER NOT NULL REFERENCES strategies(id) ON DELETE CASCADE,
    instrument_id INTEGER NOT NULL REFERENCES instruments(id) ON DELETE CASCADE,
    side          TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    entry         REAL,
    stop          REAL,
    take          REAL,
    confidence    REAL CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
    reasons       TEXT,
    status        TEXT NOT NULL DEFAULT 'new',
    created_at    TEXT NOT NULL,
    expires_at    TEXT
);

CREATE INDEX IF NOT EXISTS idx_signals_created ON signals (created_at);

CREATE TABLE IF NOT EXISTS risk_limits (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    scope      TEXT NOT NULL,
    ref_id     INTEGER,
    name       TEXT NOT NULL,
    value      REAL NOT NULL,
    action     TEXT NOT NULL DEFAULT 'reject',
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1))
);

CREATE TABLE IF NOT EXISTS jobs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,
    payload    TEXT NOT NULL DEFAULT '{}',
    status     TEXT NOT NULL DEFAULT 'queued',
    attempts   INTEGER NOT NULL DEFAULT 0,
    run_after  TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs (status, run_after);

-- One engine per account: the lock row has an expiry, so a crashed process
-- does not block the account forever (FR-8).
CREATE TABLE IF NOT EXISTS locks (
    name       TEXT PRIMARY KEY,
    owner      TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    actor     TEXT NOT NULL,
    action    TEXT NOT NULL,
    entity    TEXT,
    entity_id TEXT,
    payload   TEXT,
    ts        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_log_ts ON audit_log (ts);

-- Broker keys: AES-256-GCM ciphertext + nonce, master key from the environment
-- (SPEC §7, §12). Populated from M1/M6, never in git.
CREATE TABLE IF NOT EXISTS secrets (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,
    ciphertext BLOB NOT NULL,
    nonce      BLOB NOT NULL,
    updated_at TEXT NOT NULL
);
