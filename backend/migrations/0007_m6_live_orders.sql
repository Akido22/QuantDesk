-- M6: live orders need the exchange symbol (Bybit symbols are not our instrument refs yet).
ALTER TABLE orders ADD COLUMN symbol TEXT;

CREATE INDEX IF NOT EXISTS idx_orders_symbol ON orders (symbol);
