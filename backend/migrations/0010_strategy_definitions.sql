-- 0010_strategy_definitions.sql — user-defined composite strategies (ADR-026).
--
-- Rules are JSON: [{"kind": "macd", "params": [12, 26, 9],
--                  "condition": "bullish", "value": null}, ...]
-- The instrument's provider chain chooses data; `provider` is an optional
-- explicit override validated by the service.

CREATE TABLE IF NOT EXISTS strategy_definitions (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    name                TEXT NOT NULL UNIQUE,
    instrument_id       INTEGER NOT NULL REFERENCES instruments(id) ON DELETE CASCADE,
    provider            TEXT,
    timeframe           TEXT NOT NULL,
    mode                TEXT NOT NULL CHECK (mode IN ('signal', 'paper', 'live')),
    min_matches         INTEGER NOT NULL DEFAULT 2 CHECK (min_matches >= 2),
    require_no_conflict INTEGER NOT NULL DEFAULT 1,
    direction           TEXT NOT NULL DEFAULT 'both'
                        CHECK (direction IN ('both', 'buy', 'sell')),
    rules               TEXT NOT NULL,
    status              TEXT NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active', 'paused')),
    created_by          INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_strategy_definitions_instrument
    ON strategy_definitions (instrument_id, timeframe);
