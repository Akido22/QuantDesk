# ADR-023: T-Bank — основной источник данных для RU-акций

- **Дата:** 2026-12-05
- **Статус:** принято
- **Связанные:** ADR-001 (стек), ADR-012 (T-Bank), ADR-022 (IBKR вне scope)

## Контекст

MOEX ISS в текущей сети работает нестабильно: TLS-проверка требует `VERIFY_TLS=false`,
история и лимиты ограничены. При этом T-Bank Invest API уже подключён как брокер и отдаёт
рыночные данные официальным REST. Проверка вживую: SBER, 1h, 01.10–05.12.2026 — 1246 свечей.

## Решение

1. **T-Bank — primary source для `ru_stocks`**, MOEX ISS — fallback.
2. Новый провайдер `tbank` (`backend/app/data/providers/tbank.py`):
   - `InstrumentsService/Shares` для ticker → FIGI (кэш на процесс);
   - `MarketDataService/GetCandles` с постраничной загрузкой;
   - таймфреймы 1m/5m/15m/30m/1h/4h/1d/1w/1M, Quotation → float.
3. Миграция `0009_tbank_market_data.sql`: провайдер + source-строки для всех `MOEX:*`
   (`priority=5`, `is_primary=1`), MOEX переведён в fallback.
4. Адаптер регистрируется только при наличии `QUANTDESK_TBANK_TOKEN`; без токена source-строки
   игнорируются, цепочка падает на MOEX ISS.
5. Alfa не используем: официального стабильного API не подтверждено, web-эндпоинты — риск.

## Проверка

- Live ingest: `MOEX:SBER`, 1h, 30 дней → **577 баров через `tbank`**, fallback не понадобился.
- Unit: парсинг Quotation/volume, резолв тикера, интервалы.
- Миграция: 16 targeted-тестов зелёные; полный suite — в CI.

## Ограничения

- История зависит от интервала/тарифа; провайдер режет запросы по `_MAX_SPAN`.
- Токен T-Bank нужен и для данных; sandbox-данные могут быть ограничены.
- Фьючерсы/облигации требуют multiplier/expiry/CA — вне scope этого ADR.
