-- 0014_ml_model_registry.sql — one active ML model per instrument/timeframe.

CREATE TABLE IF NOT EXISTS ml_models (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    instrument_id INTEGER NOT NULL REFERENCES instruments(id),
    timeframe     TEXT    NOT NULL,
    horizon       INTEGER NOT NULL,
    threshold     REAL    NOT NULL,
    symbol        TEXT    NOT NULL,
    rows          INTEGER NOT NULL,
    metrics_json  TEXT    NOT NULL DEFAULT '{}',
    path          TEXT    NOT NULL,
    is_active     INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ml_models_pair
    ON ml_models(instrument_id, timeframe, created_at DESC);

CREATE UNIQUE INDEX IF NOT EXISTS ux_ml_models_active
    ON ml_models(instrument_id, timeframe)
    WHERE is_active = 1;
