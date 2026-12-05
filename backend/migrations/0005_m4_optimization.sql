-- M4: optimization jobs and their trials (SPEC FR-6).
-- Each walk-forward window stores IS trials and the OOS check of the best one.

CREATE TABLE IF NOT EXISTS optimization_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy_key TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    instrument_ids TEXT NOT NULL,
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    objective TEXT NOT NULL,
    sampler TEXT NOT NULL,
    trials INTEGER NOT NULL,
    train_days INTEGER NOT NULL,
    test_days INTEGER NOT NULL,
    step_days INTEGER NOT NULL,
    anchored INTEGER NOT NULL DEFAULT 0,
    workers INTEGER NOT NULL,
    initial_cash REAL NOT NULL,
    commission_bps REAL NOT NULL,
    spread_bps REAL NOT NULL,
    slippage_bps REAL NOT NULL,
    status TEXT NOT NULL,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    progress_total INTEGER NOT NULL DEFAULT 0,
    progress_done INTEGER NOT NULL DEFAULT 0,
    best_params TEXT,
    metrics TEXT,
    report_path TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS optimization_trials (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES optimization_jobs(id) ON DELETE CASCADE,
    window_index INTEGER NOT NULL,
    trial_index INTEGER NOT NULL,
    phase TEXT NOT NULL,
    params TEXT NOT NULL,
    metrics TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_optimization_trials_job
    ON optimization_trials (job_id, window_index, phase, trial_index);
