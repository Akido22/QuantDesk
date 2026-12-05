# ADR-011: M6 core — контракт исполнения, Bybit testnet и трёхшаговое включение

- **Дата:** 2026-12-03
- **Статус:** принято (M6 core закрыт на Bybit testnet)
- **Версия SPEC:** 1.3.1
- **Связанные:** ADR-009 (брокеры РФ), ADR-010 (Bybit вместо Binance), ADR-008 (paper/риск)

## Контекст

M6 core начинался как «Binance spot + OANDA», затем заменён на Bybit (ADR-010). OANDA-аккаунт
недоступен, ALOR `client_id` не найден — поэтому ядро M6 временно **только Bybit**. Публичные
эндпоинты testnet проверены: `/v5/market/time` отвечает, `instruments-info` отдаёт и `spot`, и
`linear` для BTCUSDT. Аутентифицированные вызовы пока невозможны: в `.env` есть
`QUANTDESK_BYBIT_API_SECRET`, но нет `QUANTDESK_BYBIT_API_KEY`.

## Решения

1. **Контракт `ExecutionBroker`** (`engine/execution.py`): `health`, `get_balance`,
   `get_positions`, `get_price`, `place_order`, `cancel_order`, `get_order`, `get_open_orders`.
   Адаптер знает только протокол биржи; движок знает lifecycle. Верхний слой — единственный
   вызывающий, и он всегда проходит риск-движок.
2. **Bybit v5 REST** (`brokers/bybit.py`): HMAC-SHA256 подпись
   `timestamp + api_key + recv_window + (query|body)`, testnet по умолчанию, `category`
   `spot|linear`, маппинг `retCode` в `BrokerAuthError`/`BrokerError`/`BrokerUnavailableError`,
   никаких секретов в логах.
3. **Машина состояний** (`engine/orders.py`): NEW → VALIDATED → SUBMITTED → PARTIALLY_FILLED →
   FILLED | CANCELED | REJECTED | EXPIRED; недопустимые переходы бросают исключение; Bybit-статусы
   маппятся в те же состояния. Идемпотентность — `orderLinkId` (генерируется `qd-<uuid>`).
4. **Трёхшаговое включение live** (`LiveTradingService`):
   - master-флаг `QUANTDESK_LIVE_TRADING_ENABLED` (по умолчанию false);
   - preflight: ключи есть, биржа доступна, эквити > 0 → nonce;
   - arm: nonce → короткоживущий token;
   - enable: token + фраза `ENABLE LIVE`.
   Состояние живёт **только в памяти процесса**: рестарт API снова выключает live.
5. **Риск-движок обязателен для live** так же, как для paper. Архитектурный тест разрешает импорт
   `engine.risk` только в `services/paper.py` и `services/live.py` и проверяет порядок
   «risk → broker». Лимиты берутся из общей таблицы `risk_limits`.
6. **Kill switch** отменяет все открытые ордера и снимает live-флаг; закрытие позиций (`flatten`)
   отложено — для spot это отдельная логика продажи остатков.
7. **Что ещё не сделано в M6 core:** UI live-страницы, сохранение live-ордеров в `orders`,
   реконсиляция при старте/реконнекте, websocket-стрим `order`/`execution`, автоматический
   мониторинг статусов, OANDA-адаптер (нет аккаунта), production-ключи.
8. **Secrets:** значения только в `.env`. Ключи, попавшие в чат, перевыпускаются. Без
   `QUANTDESK_BYBIT_API_KEY` аутентифицированный testnet-прогон не выполняется — это известный
   блокер, а не «зелёный» результат.

## Последствия

**Проще:** один контракт для paper/live/тестов; Bybit-адаптер можно проверять MockTransport'ом;
включение live невозможно случайно (три независимых шага + master-флаг).
**Сложнее:** REST-only и без реконсиляции — M6 ещё не закрыт; spot-позиции в Bybit представлены
балансами монет, а не парами, поэтому риск/учёт позиций потребуют нормализации в следующем шаге.

## Обновление 2026-12-03: ключ mainnet и синхронизация времени

Проверка .env показала, что QUANTDESK_BYBIT_API_KEY — **mainnet-ключ**: pi-testnet.bybit.com
отвечает HTTP 401 с пустым телом, pi-demo.bybit.com — 
etCode 10003, а mainnet read-only
(GET /v5/account/wallet-balance) — 
etCode 0. Поэтому testnet-сценарий не выполнялся, и ни один
ордер на mainnet не отправлялся. Дополнительно найдено расхождение локальных часов с Bybit (~6 с):
адаптер получил sync_time() и подписывает запросы серверным timestamp, что делает его устойчивым
к дрейфу часов. Для продолжения нужен **testnet-ключ** и QUANTDESK_BYBIT_TESTNET=true (уже true).

## Итог M6 core (2026-12-04)

Testnet-ключи получены, средства переведены из FUND в UNIFIED. Смоук прошёл полностью:
`preflight → arm → enable` → limit buy `BTCUSDT 0.001 @ 25000` (orderId
`2362643068550998272`, статус `New`) → `reconcile` (`checked=1, updated=0, missing=[]`) →
`cancel` (`Cancelled`, открытых ордеров 0) → `disable`. По ходу найден баг: USDT учитывался
как spot-позиция, из-за чего gross exposure превышал лимит и риск блокировал ордера; стейблкоины
исключены из позиций (тест обновлён). OANDA-адаптер остаётся отложенным — нет аккаунта.
