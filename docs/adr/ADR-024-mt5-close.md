# ADR-024: MT5 — закрытие по тикету и filling mode

- **Дата:** 2026-12-07
- **Статус:** принято
- **Связанные:** ADR-014 (MT5), ADR-021 (live-шорты)

## Контекст

MT5 demo (MetaQuotes-Demo, EURUSD) работает в **hedging**-режиме (`margin_mode=2`), а
ордер отклонялся с `retcode=10030 Unsupported filling mode` при `ORDER_FILLING_IOC`.
Кроме того, `kill_switch(flatten=True)` закрывал позиции встречным SELL, что на hedging-счёте
открывает новую позицию вместо закрытия.

## Решения

1. **Filling mode выбирается из символа:** `symbol_info.filling_mode` → FOK / IOC / RETURN.
2. **Мост получил `POST /close`**: закрывает позицию по `ticket` через `TRADE_ACTION_DEAL`
   с `position=ticket`, противоположным типом и ценой bid/ask.
3. **`BrokerPosition.position_id`** хранит venue-тикет; `Mt5Broker.close_position()` вызывает
   `/close`, а `kill_switch` использует его, если брокер умеет точное закрытие. Для остальных
   брокеров остаётся прежний reduce-only SELL.
4. Частичное закрытие не поддерживается: закрывается весь объём позиции.

## Проверка

- Demo-счёт 116699880, MetaQuotes-Demo, USD 100 000.
- Buy 0.01 EURUSD → ticket `11748795619`, цена 1.08174.
- `POST /close {"ticket": ...}` → `retcode=10009`, `closed=true`; `/positions` пуст.
- Unit: `test_close_position_sends_the_ticket`; live-service тесты зелёные.

## Ограничения

- Нет закрытия по части объёма, SL/TP и mass-close.
- `start.cmd` не поднимает MT5-мост; для live-режима его запускают отдельно.
