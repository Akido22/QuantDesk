-- 0009_tbank_market_data.sql — T-Bank as the primary source for RU equities.
--
-- MOEX ISS stays the fallback. The adapter is registered only when
-- QUANTDESK_TBANK_TOKEN is set, so source rows are harmless without a token:
-- ProviderRegistry.resolve_chain() skips providers without an adapter.

INSERT OR IGNORE INTO providers (id, kind, enabled, config, weight_default) VALUES
    ('tbank', 'broker', 1, '{"note": "Invest API market data; token from env"}', 5);

INSERT OR IGNORE INTO instrument_sources
    (instrument_id, provider, provider_symbol, priority, is_primary, history_from, capabilities)
SELECT
    id,
    'tbank',
    replace(symbol, 'MOEX:', ''),
    5,
    1,
    '2020-01-01',
    '{"timeframes": ["1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w", "1M"], "realtime": false, "delayed": false, "trade": false, "history_from": {"1m": "2024-01-01", "1h": "2020-01-01", "1d": "2020-01-01"}}'
FROM instruments
WHERE symbol LIKE 'MOEX:%';

UPDATE instrument_sources
SET is_primary = 0
WHERE provider = 'moex_iss'
  AND instrument_id IN (SELECT id FROM instruments WHERE symbol LIKE 'MOEX:%');
