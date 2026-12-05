# ADR-021: live-шорты (только MT5)

- **Дата:** 2026-12-05
- **Статус:** принято; `QUANTDESK_LIVE_ALLOW_SHORTS=true`, только для MT5
- **Связанные:** ADR-014 (MT5), ADR-020 (paper-шорты)

## Контекст

Risk engine и paper уже умеют знаковые позиции, но live-сервис считал `position_qty = abs(qty)`
и не разрешал шорт. Из live-адаптеров шорт реально поддерживает только MT5 (Bybit spot — нет,
T-Bank Invest sandbox — нет).

## Решения

1. **`live_allow_shorts` (default false).** Пробрасывается в `RiskEngine.evaluate`; статус live
   отдаёт `allow_shorts`.
2. **Знаковые позиции в live.** Для символа `signed_qty = +qty` для buy и `-qty` для sell;
   `RiskState.position_qty` получает знак, поэтому risk-engine сам делит заявку на closing/opening.
3. **Guard по брокеру:** при `allow_shorts=true` SELL сверх длинной позиции разрешён только если
   `broker.name == "mt5"`; иначе `LiveTradingError("shorting is not supported by <broker>")`.
   Закрытие существующего лонга на Bybit/T-Bank по-прежнему работает.
4. **MT5:** contract size уже приводит лоты к единицам базового актива, поэтому notional и лимиты
   считаются корректно. Позиции MT5 приходят с `side`, который live-сервис переводит в знак.
5. **Ограничения:** нет borrow fee/маржин-колла; плечо ограничено `max_leverage`; шорт на
   Bybit/T-Bank запрещён на уровне сервиса, а не адаптера.

## Проверка

- MT5-брокер + `live_allow_shorts=true`: SELL 1 без позиции → ордер принят.
- Bybit-брокер + флаг: SELL сверх лонга → `LiveTradingError`.
- Полный прогон: 445 passed, mypy 169, ruff чисто.

## Последствия

Live-шорты доступны только на MT5 и только с явным флагом. Для остальных брокеров поведение
остаётся long-only; расширение потребует их собственных ADR.
