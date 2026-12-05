# ADR-014: MT5 execution through the bridge (M7)

- **Дата:** 2026-12-05
- **Статус:** принято; код и unit-тесты готовы, живой demo-ордер ждёт открытия рынка
- **Связанные:** ADR-012 (T-Bank), ADR-011 (live core), SPEC §8/§13

## Контекст

Терминал MT5 запущен в демо (MetaQuotes-Demo, 100 000 USD), `EURUSD` доступен, пакет
`MetaTrader5` установлен в `.venv`. До этого мост умел только `/healthz` и `/bars`; исполнения
не было.

## Решения

1. **Исполнение живёт только в `mt5_bridge`:** `POST /order`, `GET /orders`, `GET /order`
   (по ticket или comment), `DELETE /order`, плюс `/account`, `/positions`, `/quote`.
   Основное приложение по-прежнему не импортирует `MetaTrader5`.
2. **Объём — в лотах MT5.** Адаптер `brokers/mt5.py` реализует `ExecutionBroker`; `qty` = lots.
   Для FX это не notional, поэтому адаптер пока не включается в риск-контур live-сервиса
   (это следующий шаг: contract size / notional).
3. **Суффикс/префикс символа** применяется в адаптере, не в мосте: `USDCAD` → `USDCADrfd`
   при `symbol_suffix="rfd"`.
4. **Статусы:** `state` MT5 (placed/partial/filled/canceled/rejected/expired) маппится в
   `submitted/partially_filled/filled/canceled/rejected/expired`. Рыночные ордера —
   `TRADE_ACTION_DEAL`, лимитные — `TRADE_ACTION_PENDING`, отмена — `TRADE_ACTION_REMOVE`.
5. **Демо-защита:** production-счёт не используется; при закрытом рынке MT5 возвращает
   `retcode=10018` (market closed), адаптер превращает это в `BrokerError`, ордер не считается
   принятым.

## Смоук (2026-12-05)

`/healthz` → terminal available; `/account` → 100 000 USD; `/quote EURUSD` → 1.08273.
Лимитный buy 0.01 по 1.05025 → **retcode 10018 (market closed)**, отвергнут; открытых ордеров 0.
Это ожидаемо: демо-форекс закрыт в выходные. Повторить в торговую сессию.

## Ограничения

- Риск-движок пока не видит MT5-позиции в notional (лоты); прямое подключение к live-сервису
  требует contract size.
- Нет стрима сделок MT5; статусы — по запросу/реконсиляции.
- IBKR не входит в этот ADR — нужен TWS/IB Gateway.
