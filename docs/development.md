# Local setup

Run commands from the repository root unless stated otherwise. The instructions
below use Bash, Docker Compose, OpenSSL, Rust/rustup, Node.js/npm and Python 3.
Rust is pinned in `backend/rust-toolchain.toml`; commands using a manifest path
from the repository root should explicitly select that pinned toolchain if your
rustup default differs (`cargo +1.96.0 ...`). For the frontend, use a recent
Node.js release compatible with the installed Vite 8 package.

## Database

```bash
docker compose up -d postgres
docker compose exec postgres pg_isready -U epp_lab -d epp_lab
```

Wait for `accepting connections`. PostgreSQL is exposed on local port 5433.
Data lives in the `epp_lab_postgres_data` named volume. `docker compose stop
postgres` preserves it.

## Development certificates

Create a local CA and separate server/client certificates. The server certificate
covers `localhost` and `127.0.0.1`. These commands create local files under the
ignored `certs/` directory; they are for development only.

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
keyUsage=critical,digitalSignature
extendedKeyUsage=clientAuth
EXT
openssl x509 -req -in certs/client.csr -CA certs/ca.crt -CAkey certs/ca.key \
  -CAcreateserial -days 365 -out certs/client.crt -extfile certs/client.ext
chmod 600 certs/*.key
```

## Backend environment

The server reads process environment variables; it does not automatically load
`backend/.env.example`. The example lists the available transport settings.
For this local setup, export:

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

Use local port 1700 for EPP to avoid privileged port 700 on systems that restrict
low ports. Generate an authInfo encryption key once and keep it across restarts:

```bash
(umask 077; openssl rand -hex 32 > certs/authinfo.key)
export CONTACT_AUTHINFO_KEY_HEX="$(cat certs/authinfo.key)"
```

On later starts, only repeat the `export` line, not key generation. The key must
be 32 bytes encoded as 64 hex characters. Losing or replacing it prevents
existing encrypted authInfo from being decrypted.

## Build and start

```bash
npm --prefix frontend ci
npm --prefix frontend run build
cargo +1.96.0 run --manifest-path backend/Cargo.toml --bin epp-registry-simulator
```

Startup applies migrations automatically. Leave the server running and, in a
second terminal, export the same `DATABASE_URL`, then bootstrap an admin:

```bash
cargo +1.96.0 run --manifest-path backend/Cargo.toml --bin registry-admin -- create-admin admin
```

The command reads a password from standard input (the current prompt does not
hide terminal input). Open `https://localhost:8080` and trust the local certificate
for your browser. The backend serves the built UI and API on the same origin.

Verify the backend using the local CA:

```bash
curl --fail --cacert certs/ca.crt https://localhost:8080/api/health
```

Continue with [registrar provisioning and smoke testing](testing.md).

## Frontend development caveat

`npm --prefix frontend run dev` starts Vite, but its committed `/api` proxy points
to `http://localhost:8080`. The backend currently serves HTTPS on that port.
Therefore the existing proxy cannot reach this backend directly. The local
instructions above use the built UI served by Axum. Vite remains useful for
browser tests that mock API calls. Changing the proxy is a separate application
configuration task.

## Configuration reference

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection string; required |
| `ADMIN_TLS_CERT`, `ADMIN_TLS_KEY` | Admin HTTPS certificate and key; required |
| `EPP_TLS_CERT`, `EPP_TLS_KEY`, `EPP_CLIENT_CA` | EPP server identity and client trust; required |
| `ADMIN_BIND`, `EPP_BIND` | Listener addresses; defaults `0.0.0.0:8080` and `0.0.0.0:700` |
| `FRONTEND_DIST` | Static asset path; default `frontend/dist`, relative to process working directory |
| `CONTACT_AUTHINFO_KEY_HEX` | Shared contact/domain authInfo encryption key |
| `APP_ENV` | Environment label and admin cookie behavior; use `development` locally |
| `RUST_LOG` | Tracing filter |
| `EPP_OBJECT_URIS`, `EPP_EXTENSION_URIS` | Advertised protocol services |

See [`settings.rs`](../backend/src/config/settings.rs) and
[`.env.example`](../backend/.env.example) for frame limits, timeouts and TCP keepalive.
