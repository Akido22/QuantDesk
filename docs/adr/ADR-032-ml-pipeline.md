# ADR-032: ML pipeline — offline logistic model

- **Дата:** 2026-12-09
- **Статус:** принято; backend + strategy + UI обучения
- **Связанные:** ADR-025 (strategies), ADR-030 (portfolio)

## Контекст

Нужен первый ML-контур: признаки → обучение → модель → сигналы, без тяжёлого
sklearn и без изменения risk/execution.

## Решения

1. **`sdk/ml.py`** (numpy + polars):
   - 9 признаков: ret1/3/5/10, vol20, sma20/50, rsi14, volume_z;
   - label: forward return за `horizon` > 0;
   - стандартизированная логистическая регрессия (400 итераций, L2);
   - артефакт — JSON, без pickle.
2. **`MlStrategy`** (`key="ml"`):
   - загружает `data/models/latest.json`;
   - `p >= threshold` → buy, `p <= 1-threshold` → sell;
   - ATR stop/take, confidence = max(p, 1-p);
   - без модели — тихий (нет сигналов).
3. **API**:
   - `POST /api/v1/ml/train` — instrument/timeframe/horizon/threshold;
   - `GET /api/v1/ml/model` — статус;
   - модель сохраняется в `settings.data_dir/models/latest.json`.
4. **Миграция 0013** добавляет `ml` в каталог стратегий.
5. **Авто-скринер не запускает `ml`** без явного `strategy_keys`: одна глобальная
   модель не должна сканировать все инструменты.
6. `QUANTDESK_DATA_DIR` выставляется приложением, чтобы SDK и API видели один путь.

## Проверка

- Train на MOEX:SBER 1h: 535 строк, accuracy 0.607.
- Backtest `ml` на SBER 120 дней: 200.
- `schema 0013`, `GET /ml/model -> trained=true`.
- **476 backend passed**.

## Ограничения

- Одна глобальная модель `latest.json`, без registry per instrument.
- Нет walk-forward/calibration, только holdout 20%.
- Модель, обученная на SBER, не предназначена для других инструментов.
- Модель одна; registry по инструментам — следующий этап.
