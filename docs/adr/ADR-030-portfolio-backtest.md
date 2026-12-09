# ADR-030: Portfolio backtest — стратегии по инструментам

- **Дата:** 2026-12-09
- **Статус:** принято; backend и UI
- **Связанные:** ADR-006 (backtest), ADR-025 (strategies)

## Контекст

Движок уже поддерживал несколько инструментов с общим `Portfolio`, но одна
стратегия применялась ко всем. Tradon показывает полезный режим: у каждого
инструмента своя стратегия и доля капитала.

## Решения

1. `BacktestEngine` принимает `StrategyLike | Mapping[int, StrategyLike]`;
   при mapping сигналы строятся своей стратегией на каждый инструмент.
2. `BacktestConfig.position_size_pct_by_instrument` задаёт долю капитала;
   по умолчанию используется общий `position_size_pct`.
3. `BacktestParams.allocations`:
   - уникальные инструменты;
   - положительные веса, сумма ≤ 100%;
   - каждая аллокация ссылается на существующую strategy.
4. API `/backtests` принимает `allocations`; отчёт получает
   `strategy.key="portfolio"` и список аллокаций. Старый режим не изменён.
5. Денежный поток и `Portfolio` общие: позиции разных инструментов делят капитал.

## Проверка

- Integration: SBER с `ema_cross` + EURUSD с `rsi_reversion` по 50% → 200,
  report `portfolio`, 2 allocations.
- Полный suite: **467 passed**.
- UI: режим «Портфель», инструмент + стратегия + вес, сумма ≤ 100%.
