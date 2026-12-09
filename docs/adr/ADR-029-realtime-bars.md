# ADR-029: Realtime-бары Binance

- **Дата:** 2026-12-09
- **Статус:** принято; Binance, 15m/1h
- **Связанные:** ADR-001 (стек), ADR-002 (Parquet), ADR-023 (data)

## Контекст

До сих пор бары обновлялись только periodic REST-refresh (5 минут). Для графиков и
стратегий нужна меньшая задержка. Tradon показал рабочую схему: WebSocket + fallback
на polling.

## Решения

1. **`RealtimeMarketStream`** в API-процессе:
   - подписка на Binance combined stream `symbol@kline_15m|1h`;
   - только инструменты с source `binance` и уже существующей silver-партицией;
   - закрытые kline (`k.x=true`) → `ParquetStore.append_silver_bar`;
   - broadcast `{"type":"bar", ...}` в существующий `/ws/status`.
2. **Silver append:** чтение текущего месяца, merge по `ts`, атомарная замена партиции;
   дубликат по `ts` игнорируется.
3. **Fallback:** periodic refresh (5 мин) остаётся; при обрыве WS — reconnect через 5 с.
4. **Frontend:** `useMarketStream` слушает `bar` и инвалидирует `bars`/`instrument`/
   `instruments`, график перезапрашивается сразу.
5. **Тесты:** `test/<env>` не запускает реальный WS (`env=test`); парсер kline и append
   покрыты unit-тестами.

## Проверка

- Логи: `realtime binance connected`.
- 3 unit-теста (closed/open kline, append/dedupe).
- Полный suite: **466 passed**; frontend typecheck/build зелёные.

## Ограничения

- Только Binance и только 15m/1h.
- Нет order book/trades; только closed candles.
- Стрим живёт в API-процессе; при нескольких API-инстансах нужен leader election.
- Periodic refresh остаётся основным fallback.

## Последствия

Графики и scan видят закрытый бар в момент его появления, без ожидания 5 минут.
