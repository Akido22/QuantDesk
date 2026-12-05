# frontend — правила для веб-интерфейса

- TypeScript strict, никаких `any` в API-клиенте.
- Данные — только через TanStack Query, без ручных `fetch` в компонентах.
- Бейджи `paper / live / delayed / degraded` обязательны на всех экранах с ценами.
- Графики — `lightweight-charts`, без сторонних чарт-библиотек.
- Тёмная тема по умолчанию, все строки через i18n (RU + EN).
