-- 0002_seed_providers.sql — provider registry from SPEC §6 (FR-1).
--
-- `enabled=1` means "may be used", not "connected": connections are configured
-- per instrument in `instrument_sources` from M1.
-- `capabilities` stays empty here: the provider x instrument matrix
-- (timeframes, history_from, delayed, live) is filled by the adapters in M1.

INSERT OR IGNORE INTO providers (id, kind, enabled, config, weight_default) VALUES
    ('moex_iss', 'market_data', 1, '{}', 100),
    ('yahoo',    'market_data', 1, '{}', 100),
    ('mt5',      'both',        1, '{}', 100),
    ('oanda',    'both',        1, '{}', 100),
    ('binance',  'both',        1, '{}', 100),
    ('bybit',    'market_data', 1, '{}', 100),
    ('ccxt',     'market_data', 1, '{}', 100);
