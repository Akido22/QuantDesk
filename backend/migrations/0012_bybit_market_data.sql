-- 0012_bybit_market_data.sql — Bybit spot is the primary crypto data source.
--
-- Binance stays as fallback. Bybit public klines need no API key.

INSERT OR IGNORE INTO providers (id, kind, enabled, config, weight_default) VALUES
    ('bybit', 'both', 1, '{"note": "public spot klines; trading via API key"}', 5);

INSERT OR IGNORE INTO instrument_sources
    (instrument_id, provider, provider_symbol, priority, is_primary, history_from, capabilities)
SELECT
    id,
    'bybit',
    replace(symbol, 'BINANCE:', ''),
    5,
    1,
    '2020-01-01',
    '{"timeframes": ["1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w", "1M"], "realtime": true, "delayed": false, "trade": true, "history_from": {"1m": "2024-01-01", "1h": "2020-01-01", "1d": "2020-01-01"}}'
FROM instruments
WHERE symbol LIKE 'BINANCE:%';

UPDATE instrument_sources
SET is_primary = 0
WHERE provider = 'binance'
  AND instrument_id IN (SELECT id FROM instruments WHERE symbol LIKE 'BINANCE:%');
