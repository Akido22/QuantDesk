-- 0011_strategy_definition_signals.sql — audit trail for user strategies.

CREATE TABLE IF NOT EXISTS strategy_definition_signals (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    definition_id INTEGER NOT NULL REFERENCES strategy_definitions(id) ON DELETE CASCADE,
    instrument_id INTEGER NOT NULL REFERENCES instruments(id) ON DELETE CASCADE,
    side          TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    entry         REAL NOT NULL,
    stop          REAL NOT NULL,
    take          REAL NOT NULL,
    confidence    REAL NOT NULL,
    qty           REAL NOT NULL,
    reasons       TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('paper', 'live', 'rejected')),
    order_ref     TEXT,
    message       TEXT,
    created_at    TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_strategy_definition_signals_definition
    ON strategy_definition_signals (definition_id, id DESC);
