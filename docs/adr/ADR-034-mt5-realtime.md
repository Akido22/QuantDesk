# ADR-034: MT5 realtime через polling моста

- **Дата:** 2026-12-10
- **Статус:** принято
- **Связанные:** ADR-024 (MT5 close), ADR-029 (realtime)

## Контекст

MT5-мост отдаёт бары по HTTP `/bars`, но не имеет push/WebSocket. Forex-инструменты
обновлялись только periodic refresh раз в 5 минут.

## Решения

1. `Mt5MarketStream` в API:
   - пары — active instruments с source `mt5` и существующей silver M15/H1;
   - каждые **10 с** (config `mt5_realtime_seconds`) запрашивает `/bars` за последние 4 бара;
   - берёт только **закрытый** бар (`ts + timeframe <= now`);
   - `append_silver_bar` + broadcast `bar`.
2. Config:
   ```env
   QUANTDESK_MT5_REALTIME_ENABLED=true
   QUANTDESK_MT5_REALTIME_SECONDS=10
   ```
3. Crypto-stream (Bybit/Binance) и MT5-stream работают одновременно.
4. Если мост/терминал недоступен — polling пропускается, periodic refresh остаётся fallback.
5. `source="mt5"` у realtime-баров; dedupe по `ts` в silver.

## Проверка

- Bridge `terminal_available=true`.
- `realtime mt5 polling`, 11 пар.
- `realtime bybit connected` параллельно.
- **481 backend passed** (2 unit: закрытый/текущий бар).

## Ограничения

- Задержка до 10 с, не tick-level.
- Требуется запущенный terminal64 и mt5_bridge.
- M15/H1; другие TF — periodic refresh.
