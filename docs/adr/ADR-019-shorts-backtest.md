# ADR-019: шорты в event-driven бэктесте (фаза 1)

- **Дата:** 2026-12-05
- **Статус:** принято; включено флагом `allow_shorts`
- **Связанные:** ADR-005 (бэктест), ADR-008 (paper/risk)

## Контекст

Бэктест был long-only: SELL-сигналы игнорировались. Полноценные шорты затрагивают портфель,
брокера, движок, риск и paper. Решено сделать фазово: сначала бэктест за флагом, long-путь
не меняется, paper/live остаются long-only до отдельного ADR.

## Решения

1. **`BacktestConfig.allow_shorts` (default `false`).** При `false` поведение идентично M3:
   SELL-сигнал игнорируется. Флаг проброшен в `BacktestParams`, API (`allow_shorts`) и UI.
2. **Модель маржи — 100%.** Шорт открывается только если `qty * price <= cash`; выручка
   зачисляется в cash, позиция учитывается как обязательство: `equity = cash - qty * mark`.
   Залоговых ставок, borrow fee и ликвидации нет.
3. **Sign-aware portfolio:** `Position.side = buy|sell`; `open_position` для short кредитует
   выручку, `close_position` списывает выкуп и считает `gross = (entry - exit) * qty`;
   `exposure_notional` использует `abs`.
4. **Broker:** вход SELL исполняется по цене `execution_price(side="sell")`; для short стоп
   срабатывает по `high >= stop` (гап вверх — хуже), тейк по `low <= take`; выход — buy.
5. **Движок:** при `allow_shorts` SELL-сигнал создаёт pending-вход; исполнение по-прежнему на
   открытии следующего бара (без look-ahead). Размер — `cash * position_size_pct`.
6. **Paper/live не тронуты:** риск-движок по-прежнему long-only. Шорты в paper/live — фаза 2.

## Проверка

Новый тест: SELL-сигнал, `allow_shorts=true`, вход 100 → тейк 80 → `side="sell"`,
`pnl=2000`, equity 12 000. Старый тест «SELL игнорируется» остаётся зелёным.
Полный прогон: **437 passed**, mypy 167, ruff чисто.

## Ограничения и риски

- Нет borrow fee/финансирования, маржин-колла и принудительного закрытия.
- Шорт-сигналы стратегий используют их stop/take; качество этих уровней для SELL не проверялось
  отдельно.
- Paper/risk/live не умеют шортить; UI-бейджи и лимиты остаются long-only.
