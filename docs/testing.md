# Тестирование и настройка регистратора

## Проверки Rust

Из корня репозитория:

```bash
just check
```

Команда проверяет форматирование, запускает Clippy с запретом предупреждений
и тесты. Тесты, которым нужна БД, по умолчанию игнорируются. Чтобы включить их:

```bash
just test-with-db
```

Команда запускает PostgreSQL через Compose, ждёт готовности, выполняет тесты
вместе с игнорируемыми и останавливает БД при выходе. Это остановит и уже
работающую БД разработки из того же проекта Compose. Тестам SQLx нужна роль
PostgreSQL с правом создавать тестовые базы; локальная роль Compose имеет
это право.

Без `just` выполните из `backend/`: `cargo fmt --check`,
`cargo clippy --all-targets --all-features -- -D warnings` и `cargo test`.

## Проверки frontend

```bash
cd frontend
npm ci
npx biome check .
npm run build
npx playwright install chromium
npm test
```

`npx biome check .` сообщает об ошибках без изменения файлов. Существующий
`npm run lint` использует `--write --unsafe` и может менять исходники.
Playwright автоматически запускает Vite, если не задан `PLAYWRIGHT_BASE_URL`.
Текущие тесты интерфейса подменяют ответы API и не проверяют интеграцию
с работающим backend. В Linux для Chromium могут понадобиться системные библиотеки.

## Создание EPP-регистратора

Выполните [локальную настройку](development.md), запустите сервер и создайте
администратора. Пример ниже использует только стандартную библиотеку Python.
Запускайте его из корня репозитория. Он запрашивает пароль администратора
и новый пароль EPP, входит по HTTPS, создаёт регистратора и привязывает
сертификат клиента. Cookie сессии хранятся в памяти; запросы передают CSRF-токен.

При повторном создании укажите новые `handle` и `client_id`.

```bash
python3 - <<'PY'
import getpass
import http.cookiejar
import json
from pathlib import Path
import ssl
import urllib.request

context = ssl.create_default_context(cafile='certs/ca.crt')
opener = urllib.request.build_opener(
    urllib.request.HTTPSHandler(context=context),
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
)
base = 'https://localhost:8080'
csrf = None


def post(path, payload):
    headers = {'Content-Type': 'application/json'}
    if csrf:
        headers['X-CSRF-Token'] = csrf
    request = urllib.request.Request(
        base + path, data=json.dumps(payload).encode(),
        headers=headers, method='POST',
    )
    with opener.open(request) as response:
        return json.load(response)


session = post('/api/auth/login', {
    'username': input('Имя администратора [admin]: ') or 'admin',
    'password': getpass.getpass('Пароль администратора: '),
})
csrf = session['csrf_token']
registrar = post('/api/registrars', {
    'handle': 'demo', 'name': 'Demo Registrar', 'client_id': 'DEMO-1',
    'password': getpass.getpass('Новый пароль EPP: '),
})
post('/api/registrars/' + registrar['id'] + '/certificates', {
    'pem': Path('certs/client.crt').read_text(),
})
print('Создан регистратор:', registrar['client_id'])
PY
```

Старый скрипт `client/create_dev_registrar.sh` не поддерживает сессию
администратора и CSRF, а по умолчанию обращается по HTTP. Для текущего backend
используйте пример выше.

## Проверка EPP-клиентом

Перед стандартным циклом проверки домена создайте активную зону `com`
в панели администратора. Политика контактов должна разрешать набор контактов
тестового домена. По умолчанию домен создаётся без связей с контактами:
для этого локального эксперимента задайте политику без контактов — все роли
`forbidden`. Другой вариант: задать `EPP_DOMAIN_REGISTRANT` с ID существующего
контакта и настроить совместимые требования зоны.

```bash
export EPP_HOST=localhost
export EPP_PORT=1700
export EPP_CLIENT_ID=DEMO-1
read -r -s -p 'Пароль EPP: ' EPP_PASSWORD; echo
export EPP_PASSWORD
export EPP_SERVER_CA="$PWD/certs/ca.crt"
export EPP_CLIENT_CERT="$PWD/certs/client.crt"
export EPP_CLIENT_KEY="$PWD/certs/client.key"
python3 client/epp_smoke.py
```

Стандартный запуск проверяет mTLS, приветствие, login, hello, жизненный цикл
контакта, жизненный цикл домена и logout. Он создаёт и удаляет тестовые объекты;
используйте реестр для разработки. После неудачного запуска объекты могут остаться.

Проверка отклонения неверных учётных данных:

```bash
python3 client/epp_smoke.py --wrong-password
python3 client/epp_smoke.py --wrong-client-id
```

Остальные параметры: `python3 client/epp_smoke.py --help`.
Обёртка `client/run_integration.sh` загружает `EPP_CLIENT_ENV`
(по умолчанию `/etc/epp-lab/client.env`) и может проверить `ADMIN_HEALTH_URL`.

## Нагрузочные проверки

[Сценарии Locust и команды запуска](../client/load/README.md) проверяют EPP,
HTTPS API, открытые сессии и смешанную нагрузку. Используйте отдельную тестовую БД.

Первый [отчёт локальных измерений от 9 декабря 2026 года](load-results/2026-12-09-local/REPORT.md)
содержит результаты, ограничения методики и исходные метрики.
