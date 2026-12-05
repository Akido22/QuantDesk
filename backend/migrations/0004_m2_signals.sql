-- 0004_m2_signals.sql — strategies for stage M2 and a timeframe column on signals.
--
-- SPEC §10 leaves `signals` without a timeframe, while FR-4 puts `timeframe` into
-- the Signal model. A signal without its frame is not actionable, so the column is
-- added explicitly rather than smuggled into `reasons`.
--
-- `strategies.code_ref` is the strategy key from `app.services.strategies`; the
-- params JSON mirrors the defaults declared in code. `mode='alert'` means the
-- screener only stores and notifies; `manual`/`auto` arrive with the risk engine.

ALTER TABLE signals ADD COLUMN timeframe TEXT NOT NULL DEFAULT '1h';

CREATE INDEX IF NOT EXISTS idx_signals_lookup
    ON signals (strategy_id, instrument_id, side, created_at);

CREATE INDEX IF NOT EXISTS idx_signals_status_created
    ON signals (status, created_at);

INSERT OR IGNORE INTO strategies (name, code_ref, params, mode, status, created_by) VALUES
    ('EMA cross', 'ema_cross',
     '{"fast": 20, "slow": 50, "atr_period": 14, "stop_atr": 2.0, "take_atr": 4.0}',
     'alert', 'active', NULL),
    ('RSI reversion', 'rsi_reversion',
     '{"period": 14, "lower": 30.0, "upper": 70.0, "atr_period": 14, "stop_atr": 1.5, "take_atr": 3.0}',
     'alert', 'active', NULL),
    ('Bollinger breakout', 'bollinger_breakout',
     '{"period": 20, "deviations": 2.0, "atr_period": 14, "stop_atr": 2.0, "take_atr": 4.0}',
     'alert', 'active', NULL),
    ('Donchian breakout', 'donchian_breakout',
     '{"period": 20, "atr_period": 14, "stop_atr": 2.0, "take_atr": 4.0}',
     'alert', 'active', NULL),
    ('MACD trend', 'macd_trend',
     '{"fast": 12, "slow": 26, "signal": 9, "atr_period": 14, "stop_atr": 2.0, "take_atr": 4.0}',
     'alert', 'active', NULL);
