# Testing and registrar setup

## Rust checks

From the repository root:

```bash
just check
```

This runs formatting, Clippy with warnings denied, and tests. Database-dependent
tests are ignored by default. To include them:

```bash
just test-with-db
```

The recipe starts the Compose database, waits for readiness, runs tests including
ignored tests, and stops PostgreSQL on exit. This also stops a local development
database already running through the same Compose project. SQLx database tests
need a PostgreSQL role allowed to create test databases (the local Compose role
has that permission).

Without `just`, run `cargo fmt --check`,
`cargo clippy --all-targets --all-features -- -D warnings`, and `cargo test`
from `backend/`.

## Frontend checks

```bash
cd frontend
npm ci
npx biome check .
npm run build
npx playwright install chromium
npm test
```

`npx biome check .` reports issues without rewriting files. The existing
`npm run lint` command uses `--write --unsafe` and may change source files.
Playwright starts Vite automatically unless `PLAYWRIGHT_BASE_URL` is set.
Current UI tests mock API responses; they do not prove a live backend integration.
On Linux, Playwright may also require system libraries for Chromium.

## Provision an EPP registrar

Complete [local setup](development.md), start the server, and create an admin.
The following Python example uses only the standard library. Run it from the
repository root. It prompts for the admin password and a new EPP password, logs
in over HTTPS, creates a registrar, and registers the generated client certificate.
It retains session cookies in memory and sends the required CSRF token.

Use a fresh registrar handle/client ID for subsequent provisioning runs.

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
    'username': input('Admin username [admin]: ') or 'admin',
    'password': getpass.getpass('Admin password: '),
})
csrf = session['csrf_token']
registrar = post('/api/registrars', {
    'handle': 'demo', 'name': 'Demo Registrar', 'client_id': 'DEMO-1',
    'password': getpass.getpass('New EPP password: '),
})
post('/api/registrars/' + registrar['id'] + '/certificates', {
    'pem': Path('certs/client.crt').read_text(),
})
print('Created registrar:', registrar['client_id'])
PY
```

The legacy `client/create_dev_registrar.sh` script does not implement admin
session authentication or CSRF and defaults to HTTP. Use the authenticated flow
above with the current backend.

## Run the EPP smoke client

Create an active `com` zone in the admin UI before running the default domain
cycle. Its contact policy must permit the generated domain's contacts: the default
smoke domain has no contact associations, so use a contactless policy for this
local experiment (all contact roles forbidden). Alternatively supply
`EPP_DOMAIN_REGISTRANT` with an existing contact ID and configure compatible
zone requirements.

```bash
export EPP_HOST=localhost
export EPP_PORT=1700
export EPP_CLIENT_ID=DEMO-1
read -r -s -p 'EPP password: ' EPP_PASSWORD; echo
export EPP_PASSWORD
export EPP_SERVER_CA="$PWD/certs/ca.crt"
export EPP_CLIENT_CERT="$PWD/certs/client.crt"
export EPP_CLIENT_KEY="$PWD/certs/client.key"
python3 client/epp_smoke.py
```

The default run checks mTLS, greeting, login, hello, contact lifecycle, domain
lifecycle, and logout. It creates and deletes test objects; use a development
registry. A failed run can leave objects behind.

To check rejected login credentials:

```bash
python3 client/epp_smoke.py --wrong-password
python3 client/epp_smoke.py --wrong-client-id
```

For other flags run `python3 client/epp_smoke.py --help`.
The `client/run_integration.sh` wrapper loads `EPP_CLIENT_ENV` (default:
`/etc/epp-lab/client.env`) and can also check `ADMIN_HEALTH_URL`.
