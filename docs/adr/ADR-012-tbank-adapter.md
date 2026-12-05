# ADR-012: T-Bank Invest API adapter (sandbox)

- **Дата:** 2026-12-04
- **Статус:** принято; T-Bank-часть M6.1 работает в песочнице, ALOR ещё нет
- **Связанные:** ADR-009 (брокеры РФ), ADR-011 (live core)

## Контекст

Получен токен песочницы T-Bank Invest API. Сеть перехватывает TLS (self-signed в цепочке),
поэтому обычный `verify=True` падает. API — gRPC с REST-фасадом:
`POST /rest/tinkoff.public.invest.api.contract.v1.<Service>/<Method>` и Bearer-токен.

## Решения

1. **REST-фасад, sandbox-first:** `brokers/tbank.py`, `sandbox-invest-public-api.tinkoff.ru` по
   умолчанию; production-хост только при `tbank_sandbox=false`. Токен — только из `.env`.
2. **Тот же `ExecutionBroker`-контракт:** balance/positions/price/place/cancel/get/open orders.
   `LiveTradingService` выбирает адаптер через `QUANTDESK_LIVE_BROKER=bybit|tbank`.
3. **Лоты:** T-Bank принимает количество в лотах, QuantDesk — в штуках. Адаптер делит на
   `instrument.lot` и возвращает `qty/filled_qty` в штуках.
4. **Идемпотентность:** T-Bank сам присваивает `orderId`, а клиентский ключ возвращает как
   `orderRequestId`. `orderId` в запросе = `uuid5("quantdesk:"+client_order_id)`; поиск заказа
   идёт по `orderId`, при `NOT_FOUND` — по `orderRequestId` в списке ордеров.
5. **Статусы:** `NEW→submitted`, `PARTIALLYFILL→partially_filled`, `FILL→filled`,
   `REJECTED→rejected`, `CANCELLED→canceled`.
6. **TLS:** `QUANTDESK_TBANK_VERIFY_TLS=false` — диагностический escape hatch для корпоративного
   MITM, по аналогии с MOEX; в `.env` этой машины включён, в примере — `true`.
7. **Реконсиляция:** сначала по сохранённому `broker_order_id`, затем по client id; иначе
   отменённые ранее заказы выглядели бы «missing».

## Смоук (2026-12-04)

Sandbox-счёт создан и пополнен на 100 000 ₽. `balance` = 100 000 RUB, `SBER` = 283.16.
Лимитный buy 1 шт. рядом с рынком → `submitted`; `reconcile` → `missing=[]`; `cancel` →
`canceled`; `disable` → live выключен. Ордера на production не отправлялись.

## Ограничения

- Нет websocket-стрима T-Bank: статусы обновляются реконсиляцией/поллингом.
- Поддержаны акции TQBR и облигации TQCB; фьючерсы/фонды — по мере надобности.
- **ALOR остаётся блокером M6.1:** нужен `client_id` (refresh_token есть).
