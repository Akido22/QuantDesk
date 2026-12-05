-- 0003_seed_market.sql — instruments and provider mappings for stage M1.
--
-- The four instruments of the M1 Definition of Done. `instruments.symbol` is the
-- canonical `EXCHANGE:SYMBOL` notation from FR-1; the same ticker at another
-- venue (e.g. `MT5:SBER`) would be a separate instrument (SPEC §9.7).
--
-- `instrument_sources.priority` is the fallback chain: the lowest number wins,
-- the rest fill gaps and are marked `fallback` in the UI (FR-1.1 level 3).
-- `capabilities` carries the provider x instrument matrix: timeframes, delay
-- flag and the per-timeframe history depth that the UI must show honestly.

INSERT OR IGNORE INTO providers (id, kind, enabled, config, weight_default) VALUES
    ('demo', 'synthetic', 0, '{"note": "offline demo bars, SPEC 17"}', 1000);

INSERT OR IGNORE INTO instruments
    (tenant_id, symbol, asset_class, base_ccy, quote_ccy, tick_size, lot_size,
     contract_size, trading_hours, timezone, supports_live, is_active)
VALUES
    (1, 'MOEX:SBER', 'ru_stocks', 'RUB', 'RUB', 0.01, 10, 1,
     '10:00-18:40, evening 19:00-23:50 MSK', 'Europe/Moscow', 0, 1),
    (1, 'YF:AAPL', 'us_stocks', 'USD', 'USD', 0.01, 1, 1,
     '09:30-16:00 America/New_York', 'America/New_York', 0, 1),
    (1, 'YF:EURUSD=X', 'forex', 'EUR', 'USD', 0.00001, 1, 100000,
     '24/5', 'UTC', 0, 1),
    (1, 'BINANCE:BTCUSDT', 'crypto', 'BTC', 'USDT', 0.01, 0.00001, 1,
     '24/7', 'UTC', 0, 1);

INSERT OR IGNORE INTO instrument_sources
    (instrument_id, provider, provider_symbol, priority, is_primary, history_from, capabilities)
VALUES
    ((SELECT id FROM instruments WHERE symbol = 'MOEX:SBER'), 'moex_iss', 'SBER', 10, 1,
     '2013-01-01',
     '{"timeframes": ["1m", "1h", "1d", "1w"], "realtime": false, "delayed": false, "trade": false, "history_from": {"1m": "2024-01-01", "1h": "2013-01-01", "1d": "2013-01-01"}}'),
    ((SELECT id FROM instruments WHERE symbol = 'MOEX:SBER'), 'yahoo', 'SBER.ME', 20, 0,
     '2019-01-01',
     '{"timeframes": ["1h", "1d"], "realtime": false, "delayed": true, "trade": false, "history_from": {"1h": "2019-01-01", "1d": "2019-01-01"}}'),

    ((SELECT id FROM instruments WHERE symbol = 'YF:AAPL'), 'yahoo', 'AAPL', 10, 1,
     '1980-12-12',
     '{"timeframes": ["1m", "5m", "15m", "30m", "1h", "1d", "1w"], "realtime": false, "delayed": true, "trade": false, "history_from": {"1m": "2023-01-01", "1h": "2019-01-01", "1d": "1980-12-12"}}'),

    -- MT5 stays primary for forex (SPEC §3 Р2); without a running terminal the
    -- chain falls through to Yahoo (`EURUSD=X`), which is what M1 does here.
    ((SELECT id FROM instruments WHERE symbol = 'YF:EURUSD=X'), 'mt5', 'EURUSD', 10, 1,
     '2003-01-01',
     '{"timeframes": ["1m", "5m", "15m", "30m", "1h", "4h", "1d"], "realtime": false, "delayed": false, "trade": false, "history_from": {"1m": "2003-01-01"}}'),
    ((SELECT id FROM instruments WHERE symbol = 'YF:EURUSD=X'), 'yahoo', 'EURUSD=X', 20, 0,
     '2003-12-01',
     '{"timeframes": ["1m", "5m", "15m", "30m", "1h", "1d", "1w"], "realtime": false, "delayed": true, "trade": false, "history_from": {"1m": "2023-01-01", "1h": "2019-01-01", "1d": "2003-12-01"}}'),

    ((SELECT id FROM instruments WHERE symbol = 'BINANCE:BTCUSDT'), 'binance', 'BTCUSDT', 10, 1,
     '2017-08-17',
     '{"timeframes": ["1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w", "1M"], "realtime": true, "delayed": false, "trade": false, "history_from": {"1m": "2017-08-17", "1h": "2017-08-17", "1d": "2017-08-17"}}'),
    ((SELECT id FROM instruments WHERE symbol = 'BINANCE:BTCUSDT'), 'yahoo', 'BTC-USD', 20, 0,
     '2014-09-17',
     '{"timeframes": ["1h", "1d"], "realtime": false, "delayed": true, "trade": false, "history_from": {"1h": "2019-01-01", "1d": "2014-09-17"}}');
