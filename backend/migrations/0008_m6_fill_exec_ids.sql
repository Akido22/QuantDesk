-- M6: exchange execution ids make fill ingestion idempotent on reconnect.
ALTER TABLE fills ADD COLUMN exec_id TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_fills_exec_id ON fills (exec_id);
