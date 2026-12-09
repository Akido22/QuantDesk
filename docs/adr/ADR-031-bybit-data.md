# ADR-031: Bybit как primary crypto data + realtime

- **Дата:** 2026-12-09
- **Статус:** принято; Bybit spot, Binance fallback
- **Связанные:** ADR-023 (data), ADR-029 (realtime)

## Контекст

Crypto-инструменты были привязаны к Binance; realtime тоже шёл с Binance.
Bybit уже используется как брокер, а публичные klines не требуют ключа.

## Решения

1. `BybitProvider` (`/v5/market/kline`, category=spot):
   - интервалы 1m…1M, пагинация по 1000;
   - `realtime=True`, `trade=True`;
   - зарегистрирован в `ProviderRegistry`.
2. Миграция `0012_bybit_market_data.sql`:
   - для всех `BINANCE:*` создаётся source `bybit` (priority 5, primary);
   - Binance остаётся fallback (is_primary=0).
3. Realtime:
   - `BybitMarketStream` (`wss://stream.bybit.com/v5/public/spot`),
     `kline.15|60.SYMBOL`, `confirm=true`;
   - config `QUANTDESK_REALTIME_PROVIDER=bybit|binance`, default **bybit**;
   - закрытый бар → `append_silver_bar` + WS `bar`.
4. Periodic refresh worker теперь идёт через Bybit (primary), Binance — fallback.

## Проверка

- Bybit REST: BTCUSDT H1 200 OK.
- `realtime bybit connected`, 35 подписок.
- Миграция применена: schema `0012_bybit_market_data`, 35 bybit sources.
- **470 backend passed** (включая provider/realtime tests).

## Ограничения

- Bybit public spot; futures/linear не подключены.
- Realtime — только 15m/1h.
- При отсутствии Bybit-доступа fallback на Binance periodic refresh.
