-- M5: paper account state, risk limits and audit-friendly order outcomes (SPEC FR-7, FR-9).

ALTER TABLE accounts ADD COLUMN initial_balance_minor INTEGER NOT NULL DEFAULT 0;
ALTER TABLE accounts ADD COLUMN cash_minor INTEGER NOT NULL DEFAULT 0;
ALTER TABLE accounts ADD COLUMN day_start_equity_minor INTEGER;
ALTER TABLE accounts ADD COLUMN day_start_date TEXT;
ALTER TABLE accounts ADD COLUMN created_at TEXT;

INSERT INTO accounts (broker, label, mode, currency, is_enabled,
                      initial_balance_minor, cash_minor, created_at)
SELECT 'paper', 'Paper account', 'paper', 'USD', 1, 10000000, 10000000, datetime('now')
WHERE NOT EXISTS (SELECT 1 FROM accounts WHERE mode = 'paper');

CREATE TABLE IF NOT EXISTS risk_limits (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    scope      TEXT NOT NULL CHECK (scope IN ('global', 'strategy', 'instrument')),
    ref_id     INTEGER,
    name       TEXT NOT NULL,
    value      REAL NOT NULL,
    action     TEXT NOT NULL DEFAULT 'reject' CHECK (action IN ('reject', 'reduce_size')),
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1))
);

CREATE INDEX IF NOT EXISTS idx_risk_limits_scope ON risk_limits (scope, ref_id, name);

INSERT INTO risk_limits (scope, ref_id, name, value, action, is_enabled)
SELECT 'global', NULL, 'max_order_notional', 20000.0, 'reduce_size', 1
WHERE NOT EXISTS (SELECT 1 FROM risk_limits WHERE scope = 'global' AND name = 'max_order_notional');

INSERT INTO risk_limits (scope, ref_id, name, value, action, is_enabled)
SELECT 'global', NULL, 'max_position_notional', 50000.0, 'reduce_size', 1
WHERE NOT EXISTS (SELECT 1 FROM risk_limits WHERE scope = 'global' AND name = 'max_position_notional');

INSERT INTO risk_limits (scope, ref_id, name, value, action, is_enabled)
SELECT 'global', NULL, 'max_open_positions', 10.0, 'reject', 1
WHERE NOT EXISTS (SELECT 1 FROM risk_limits WHERE scope = 'global' AND name = 'max_open_positions');

INSERT INTO risk_limits (scope, ref_id, name, value, action, is_enabled)
SELECT 'global', NULL, 'max_daily_loss', 2000.0, 'reject', 1
WHERE NOT EXISTS (SELECT 1 FROM risk_limits WHERE scope = 'global' AND name = 'max_daily_loss');

INSERT INTO risk_limits (scope, ref_id, name, value, action, is_enabled)
SELECT 'global', NULL, 'max_gross_exposure', 100000.0, 'reject', 1
WHERE NOT EXISTS (SELECT 1 FROM risk_limits WHERE scope = 'global' AND name = 'max_gross_exposure');

INSERT INTO risk_limits (scope, ref_id, name, value, action, is_enabled)
SELECT 'global', NULL, 'max_leverage', 1.0, 'reject', 1
WHERE NOT EXISTS (SELECT 1 FROM risk_limits WHERE scope = 'global' AND name = 'max_leverage');

INSERT INTO risk_limits (scope, ref_id, name, value, action, is_enabled)
SELECT 'global', NULL, 'max_risk_per_trade_pct', 2.0, 'reduce_size', 1
WHERE NOT EXISTS (SELECT 1 FROM risk_limits WHERE scope = 'global' AND name = 'max_risk_per_trade_pct');
