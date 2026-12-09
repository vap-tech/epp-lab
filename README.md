# EPP Lab

Лаборатория для изучения EPP (Extensible Provisioning Protocol) — протокола
взаимодействия между регистраторами доменов и реестрами.

Симулятор позволяет подключить EPP-клиент по взаимному TLS, выполнить операции
с контактами и доменами, а затем посмотреть сессии и XML-транзакции в веб-панели.

**Состояние:** проект в разработке, предназначен для обучения и экспериментов.
Реализована часть команд EPP. Для промышленной эксплуатации реестра проект
не предназначен.

```mermaid
flowchart LR
    Client[EPP-клиент] -->|EPP через mTLS| Registry[Симулятор реестра на Rust]
    Browser[Веб-панель администратора] -->|HTTPS API| Registry
    Registry --> DB[(PostgreSQL)]
```

## Возможности

| Область | Что реализовано |
| --- | --- |
| Транспорт | TLS/mTLS, кадрирование EPP, тайм-ауты, корректное завершение работы |
| Сессии | Приветствие, hello, login, logout, согласование сервисов |
| Контакты | check, create, info, update, delete; правила раскрытия данных и проверки прав |
| Домены | check, create, info, update, delete; политики зон и связи с контактами |
| Администрирование | Вход по сессии, регистраторы и сертификаты, зоны и политики контактов |
| Просмотр данных | Сессии, транзакции, XML, поиск по контактам и доменам |
| Тестовые клиенты | Python-клиент для проверки mTLS и жизненного цикла контактов и доменов |

Подробности — в [описании поддержки протокола](docs/protocol-support.md).

## Локальный запуск

Понадобятся Rust (версия закреплена в `backend/rust-toolchain.toml`), свежий
Node.js/npm, совместимый с Vite 8, Docker Compose, OpenSSL и Python 3.
`just` используется по желанию.

1. Склонируйте репозиторий и запустите PostgreSQL:

   ```bash
   git clone https://github.com/vap-tech/epp-lab.git
   cd epp-lab
   docker compose up -d postgres
   ```

2. Создайте сертификаты и экспортируйте переменные окружения по
   [инструкции настройки](docs/development.md). Backend требует настройки TLS;
   одного копирования `.env.example` недостаточно.

3. Соберите веб-панель и запустите backend из корня репозитория:

   ```bash
   npm --prefix frontend ci
   npm --prefix frontend run build
   cargo +1.96.0 run --manifest-path backend/Cargo.toml --bin epp-registry-simulator
   ```

4. В другом терминале задайте тот же `DATABASE_URL` и создайте администратора:

   ```bash
   cargo +1.96.0 run --manifest-path backend/Cargo.toml --bin registry-admin -- create-admin admin
   ```

   Сначала запустите backend, чтобы он применил миграции. Откройте
   `https://localhost:8080`, настройте доверие к локальному сертификату и войдите.

Для подключения EPP-клиента перейдите к
[настройке регистратора и проверкам](docs/testing.md).

## Проверки

```bash
just check         # Форматирование Rust, Clippy, тесты без игнорируемых тестов БД
just test-with-db  # Включает тесты PostgreSQL; останавливает БД Compose при выходе
```

Сборка, проверка стиля и браузерные тесты описаны в
[инструкции по тестированию](docs/testing.md).
Автоматизация GitHub Actions пока не настроена.

## Структура проекта

| Путь | Назначение |
| --- | --- |
| [`backend/`](backend/) | Rust: EPP-сервер, API Axum, правила реестра, хранение и миграции |
| [`frontend/`](frontend/) | React, TypeScript, Vite, TanStack Router/Query, Radix UI и Tailwind CSS |
| [`client/`](client/) | Локальные тестовые EPP-клиенты |
| [`docs/`](docs/) | Настройка, архитектура, поддержка протокола и тестирование |
| [`docker-compose.yml`](docker-compose.yml) | Локальная БД PostgreSQL 17 |
| [`justfile`](justfile) | Команды сборки и разработки |

## Документация

- [Настройка локального окружения](docs/development.md)
- [Архитектура](docs/architecture.md)
- [Поддержка протокола](docs/protocol-support.md)
- [Настройка регистратора и тестирование](docs/testing.md)
- [Нагрузочные измерения и отчёты](docs/load-results/INDEX.md)
- [Участие в разработке](CONTRIBUTING.md)
- [История изменений](CHANGELOG.md)

## Лицензия

Проект распространяется по [лицензии MIT](LICENSE).
