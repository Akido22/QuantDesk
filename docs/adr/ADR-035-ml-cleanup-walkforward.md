# ADR-035: ML cleanup и walk-forward

- **Дата:** 2026-12-10
- **Статус:** принято
- **Связанные:** ADR-032 (pipeline), ADR-033 (registry)

## Контекст

Registry копил старые модели без ограничений; удаление активной оставляло пару без
модели. Оценка качества по одному holdout недостаточна.

## Решения

1. **Walk-forward** (`sdk.ml.walk_forward`):
   - expanding window, `windows` 2..20, train_ratio 0.6;
   - на каждом окне — `fit_logistic` на прошлом, метрики на следующем блоке;
   - агрегат: средние accuracy/precision/recall.
2. API `POST /ml/walk-forward`; модель не сохраняется, это оценка.
3. **Auto-replacement:** удаление активной модели активирует самую новую оставшуюся
   модель той же пары, если она есть; manifest обновляется.
4. **Prune:** `POST /ml/models/prune?keep=5` удаляет старые неактивные модели,
   сохраняя active и до `keep` моделей на пару; файлы удаляются.
5. UI `/ml`: карточка Walk-forward (окна, таблица фолдов) и кнопка
   «Очистить старые» (keep=5).

## Проверка

- Core: 4 окна, folds > 0.
- API: walk-forward 3 окна; prune 3→1; удаление active активирует предыдущую.
- **485 backend passed**; frontend typecheck/build/Vitest.

## Ограничения

- Walk-forward не сохраняет модель и не пишет метрики в registry.
- Prune не удаляет active; можно оставить больше `keep` при нескольких active.
- Нет автоматического prune после каждого train.
