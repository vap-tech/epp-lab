# Веб-интерфейс EPP Lab

Панель администратора на React/Vite с TanStack Router, TanStack Query,
Radix UI, Tailwind CSS и браузерным `fetch`.

Обзор проекта — в [корневом README](../README.md), полная настройка backend
и интерфейса — в [инструкции запуска](../docs/development.md).

## Разработка

```bash
npm ci
npm run dev
```

Текущий прокси Vite для `/api` обращается к `http://localhost:8080`, а backend
использует HTTPS. См. [особенность режима разработки](../docs/development.md#особенность-режима-разработки-frontend).
Для подключения к backend без изменения конфигурации соберите интерфейс
и запустите его через Axum по инструкции локальной настройки.

## Проверки

```bash
npx biome check .
npm run build
npx playwright install chromium
npm test
```

`npm run lint` применяет автоматические исправления, включая небезопасные.
Команда выше проверяет файлы без изменений. Подробности —
в [инструкции тестирования](../docs/testing.md).

Результат сборки сохраняется в `frontend/dist` и обслуживается Axum.
