-- 0013_ml_strategy.sql — register the ML code strategy in the catalog.
--
-- The model itself lives in data/models/latest.json and is produced by
-- POST /api/v1/ml/train.

INSERT OR IGNORE INTO strategies (name, code_ref, params, mode, status, created_by) VALUES
    ('ML logistic', 'ml',
     '{"threshold": 0.55, "atr_period": 14, "stop_atr": 2.0, "take_atr": 4.0}',
     'alert', 'active', NULL);
