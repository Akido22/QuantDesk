# ADR-033: Registry ML-моделей по инструментам

- **Дата:** 2026-12-10
- **Статус:** принято; backend + UI
- **Связанные:** ADR-032 (ML pipeline)

## Контекст

Одна `latest.json` не позволяет держать разные модели для разных инструментов
и таймфреймов и не даёт выбрать активную модель.

## Решения

1. Таблица `ml_models` (миграция 0014):
   - `instrument_id`, `timeframe`, `horizon`, `threshold`, `symbol`, `rows`;
   - `metrics_json`, `path`, `is_active`, `created_at`;
   - partial unique index: одна активная модель на `(instrument_id, timeframe)`.
2. Артефакт каждой модели — отдельный файл `data/models/<instrument>-<tf>-<uuid>.json`.
3. `MLModelRepository`: create/finish/get/list/active/activate.
4. API:
   - `POST /ml/train` создаёт модель и сразу активирует её для пары;
   - `GET /ml/models` — список;
   - `POST /ml/models/{id}/activate` — переключение active;
   - `GET /ml/model?instrument_id&timeframe` — активная модель пары.
5. `registry.json` — manifest `instrument:timeframe -> path`; SDK читает его без БД.
6. `MlStrategy` при наличии `instrument_id` в барах выбирает активную модель пары;
   timeframe выводится из медианного интервала (`infer_timeframe`), fallback — latest.json.
7. UI: таблица реестра на `/ml`, кнопка «Активировать», статус active.

## Проверка

- Train двух моделей SBER 1h → активна последняя; activate первой переключает флаг.
- `GET /ml/models` содержит `is_active`.
- **477 backend passed**, frontend typecheck/build/Vitest.

## Ограничения

- Автомаршрутизация по медианному интервалу баров: 1h/4h/1d.
- Удаление модели удаляет строку и файл; активная модель при удалении не заменяется.
- Модель применяется только к своему инструменту при наличии `instrument_id`;
  screener передаёт его, backtest — после правки `_frame`.
