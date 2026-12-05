# ADR-010: Bybit вместо Binance в ядре M6, testnet-первый запуск

- **Дата:** 2026-12-03
- **Статус:** принято
- **Версия SPEC:** 1.3.1
- **Связанные:** ADR-009 (брокеры РФ), ADR-008 (paper/риск)

## Контекст

Владелец выбрал **Bybit** как крипто-биржу для live-этапа и подтвердил, что старт — с **testnet**.
Ранее SPEC §13 для M6 фиксировал Binance spot + OANDA; Bybit в SPEC не входил. Для ALOR прислан
UUID, который оказался **refresh_token** (client_id ещё нужен); T-Bank sandbox-токен пока не
предоставлен. Платный US real-time отклонён навсегда (ADR-009).

## Решения

1. **Bybit spot заменяет Binance spot в ядре M6.** Ядро M6 = Bybit spot (testnet → production) +
   OANDA. Адаптер Binance не реализуется и в план не возвращается; если когда-нибудь понадобится —
   это отдельный ADR, а не «молчаливая» поддержка.
2. **Testnet — обязательный первый шаг.** Production-ключи не используются, пока не выполнены:
   contract tests, реконсиляция на testnet, kill switch, трёхшаговое включение и явное подтверждение
   владельца. Bybit testnet и production — разные базовые URL и ключи.
3. **Аутентификация Bybit v5:** API key + secret, HMAC-SHA256 подпись, `timestamp` + `recv_window`,
   защита от расхождения часов. Секреты — только в `.env`; ключи, попавшие в чат, подлежат
   перевыпуску.
4. **Идемпотентность** — `orderLinkId` (аналог `client_order_id`), уникальный на попытку; повторная
   отправка не создаёт дубль, ответ с существующим `orderLinkId` трактуется как тот же ордер.
5. **OANDA остаётся вторым адаптером ядра** (v20 REST, practice-аккаунт). Для его запуска нужны
   `QUANTDESK_OANDA_API_TOKEN` и `QUANTDESK_OANDA_ACCOUNT_ID`.
6. **ALOR (M6.1):** refresh_token есть, нужен `client_id`; OAuth refresh-flow, фоновое обновление
   access-токена, статус `degraded` и алерт при истечении. **T-Bank (M6.1):** нужен sandbox-токен.
7. **Секреты.** Владелец добавляет значения в локальный `.env` сам; в чат и git они не попадают.
   Уже опубликованные Bybit key и ALOR refresh_token перевыпускаются после настройки.
8. **Roadmap не растёт по числу задач:** замена Binance→Bybit сохраняет 7 задач ядра M6; M6.1
   (T-Bank + ALOR) — 4–5 задач; итого 28–29, как в ADR-009.

## Что нужно от владельца

| Секрет | Куда | Статус |
|---|---|---|
| `QUANTDESK_BYBIT_API_KEY` | `.env` | получен, перевыпустить |
| `QUANTDESK_BYBIT_API_SECRET` | `.env` | **нужен** (без него подпись невозможна) |
| `QUANTDESK_BYBIT_TESTNET` | `.env` | `true` |
| `QUANTDESK_OANDA_API_TOKEN` | `.env` | **нужен** (practice) |
| `QUANTDESK_OANDA_ACCOUNT_ID` | `.env` | **нужен** (practice) |
| `QUANTDESK_ALOR_CLIENT_ID` | `.env` | **нужен** |
| `QUANTDESK_ALOR_REFRESH_TOKEN` | `.env` | получен, перевыпустить |
| `QUANTDESK_TBANK_TOKEN` | `.env` | **нужен** (sandbox) |

## Последствия

**Проще:** один крипто-адаптер вместо двух; testnet снижает риск; Bybit v5 даёт `orderLinkId` для
идемпотентности.
**Сложнее:** SPEC-отклонение (Binance → Bybit) нужно помнить; testnet и production различаются
поведением инструментов и ликвидностью; OANDA-практика и ALOR-OAuth добавляют два независимых
набора секретов.
