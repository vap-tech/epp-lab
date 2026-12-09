# Локальное окружение

Если не указано иное, выполняйте команды из корня репозитория. Инструкция
рассчитана на Bash, Docker Compose, OpenSSL, Rust/rustup, Node.js/npm и Python 3.

Версия Rust закреплена в `backend/rust-toolchain.toml`. При запуске из корня
явно выбирайте её через `cargo +1.96.0`, если версия rustup по умолчанию отличается.
Для frontend нужен свежий Node.js, совместимый с Vite 8.

## База данных

```bash
docker compose up -d postgres
docker compose exec postgres pg_isready -U epp_lab -d epp_lab
```

Дождитесь сообщения `accepting connections`. PostgreSQL доступен на локальном
порту 5433. Данные хранятся в именованном томе `epp_lab_postgres_data`.
Команда `docker compose stop postgres` сохраняет данные.

## Сертификаты для разработки

Создайте локальный центр сертификации (CA), сертификат сервера и сертификат
клиента. Сертификат сервера действует для `localhost` и `127.0.0.1`.
Файлы сохраняются в исключённом из Git каталоге `certs/` и предназначены
для локальной разработки.

```bash
mkdir -p certs
openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
  -keyout certs/ca.key -out certs/ca.crt -subj '/CN=EPP Lab Development CA' \
  -addext 'basicConstraints=critical,CA:TRUE' \
  -addext 'keyUsage=critical,keyCertSign,cRLSign'

openssl req -newkey rsa:2048 -nodes \
  -keyout certs/server.key -out certs/server.csr -subj '/CN=localhost'
cat > certs/server.ext <<'EXT'
basicConstraints=critical,CA:FALSE
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:localhost,IP:127.0.0.1
EXT
openssl x509 -req -in certs/server.csr -CA certs/ca.crt -CAkey certs/ca.key \
  -CAcreateserial -days 365 -out certs/server.crt -extfile certs/server.ext

openssl req -newkey rsa:2048 -nodes \
  -keyout certs/client.key -out certs/client.csr -subj '/CN=Demo Registrar'
cat > certs/client.ext <<'EXT'
basicConstraints=critical,CA:FALSE
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
keyUsage=critical,digitalSignature
extendedKeyUsage=clientAuth
EXT
openssl x509 -req -in certs/client.csr -CA certs/ca.crt -CAkey certs/ca.key \
  -CAcreateserial -days 365 -out certs/client.crt -extfile certs/client.ext
chmod 600 certs/*.key
```

## Переменные окружения backend

Сервер читает переменные процесса и не загружает `backend/.env.example`
автоматически. Этот файл содержит пример транспортных настроек.
Для локального запуска экспортируйте:

```bash
export APP_ENV=development
export DATABASE_URL=postgres://epp_lab:epp_lab@localhost:5433/epp_lab
export ADMIN_BIND=127.0.0.1:8080
export EPP_BIND=127.0.0.1:1700
export ADMIN_TLS_CERT="$PWD/certs/server.crt"
export ADMIN_TLS_KEY="$PWD/certs/server.key"
export EPP_TLS_CERT="$PWD/certs/server.crt"
export EPP_TLS_KEY="$PWD/certs/server.key"
export EPP_CLIENT_CA="$PWD/certs/ca.crt"
export FRONTEND_DIST="$PWD/frontend/dist"
export RUST_LOG=info
```

Вместо стандартного порта EPP 700 здесь используется 1700, чтобы не требовать
прав на привилегированные порты. Один раз создайте ключ шифрования authInfo
и сохраняйте его между запусками:

```bash
(umask 077; openssl rand -hex 32 > certs/authinfo.key)
export CONTACT_AUTHINFO_KEY_HEX="$(cat certs/authinfo.key)"
```

При последующих запусках выполняйте только строку `export`, без повторной
генерации ключа. Ключ содержит 32 байта в виде 64 шестнадцатеричных символов.
После потери или замены ключа существующие authInfo расшифровать не получится.

## Сборка и запуск

```bash
npm --prefix frontend ci
npm --prefix frontend run build
cargo +1.96.0 run --manifest-path backend/Cargo.toml --bin epp-registry-simulator
```

Сервер применяет миграции при запуске. Оставьте его работающим. Во втором
терминале задайте тот же `DATABASE_URL` и создайте администратора:

```bash
cargo +1.96.0 run --manifest-path backend/Cargo.toml --bin registry-admin -- create-admin admin
```

Команда читает пароль из стандартного ввода; текущая реализация не скрывает
вводимые символы. Откройте `https://localhost:8080` и настройте доверие к локальному
сертификату в браузере. Backend обслуживает собранный интерфейс и API
с одного адреса.

Проверьте доступность backend с локальным CA:

```bash
curl --fail --cacert certs/ca.crt https://localhost:8080/api/health
```

Далее — [настройка регистратора и тестирование](testing.md).

## Особенность режима разработки frontend

`npm --prefix frontend run dev` запускает Vite, но текущий прокси `/api`
направлен на `http://localhost:8080`, тогда как backend обслуживает HTTPS.
Существующий прокси не может напрямую подключиться к этому backend.
Поэтому инструкция выше использует собранный интерфейс, который отдаёт Axum.
Vite также подходит для браузерных тестов с подменёнными ответами API.
Исправление прокси — отдельная задача настройки приложения.

## Основные параметры

| Переменная | Назначение |
| --- | --- |
| `DATABASE_URL` | Строка подключения PostgreSQL; обязательна |
| `ADMIN_TLS_CERT`, `ADMIN_TLS_KEY` | Сертификат и ключ HTTPS панели; обязательны |
| `EPP_TLS_CERT`, `EPP_TLS_KEY`, `EPP_CLIENT_CA` | Сертификат сервера EPP, ключ и доверенный CA клиентов; обязательны |
| `ADMIN_BIND`, `EPP_BIND` | Адреса прослушивания; по умолчанию `0.0.0.0:8080` и `0.0.0.0:700` |
| `FRONTEND_DIST` | Путь к статическим файлам; по умолчанию `frontend/dist` относительно рабочего каталога процесса |
| `CONTACT_AUTHINFO_KEY_HEX` | Общий ключ шифрования authInfo контактов и доменов |
| `APP_ENV` | Окружение и поведение cookie администратора; локально используйте `development` |
| `RUST_LOG` | Фильтр журналирования |
| `EPP_OBJECT_URIS`, `EPP_EXTENSION_URIS` | Объявляемые сервисы протокола |

Ограничения размера кадров, тайм-ауты и TCP keepalive описаны в
[`settings.rs`](../backend/src/config/settings.rs) и
[`.env.example`](../backend/.env.example).
