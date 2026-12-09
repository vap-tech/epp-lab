# EPP Lab

A personal lab for exploring EPP (Extensible Provisioning Protocol), the
protocol between domain registrars and registries.

Run a registry simulator, connect an EPP client over mutual TLS, and inspect
sessions, XML transactions, contacts, and domains in a web admin panel.

**Status:** work in progress, intended for learning and protocol experiments.
The implemented command set is a subset of EPP; this is not a production registry.

```mermaid
flowchart LR
    Client[EPP client] -->|EPP over mTLS| Registry[Rust registry simulator]
    Browser[Admin web UI] -->|HTTPS API| Registry
    Registry --> DB[(PostgreSQL)]
```

## What works

| Area | Available today |
| --- | --- |
| Transport | TLS/mTLS, EPP framing, timeouts, graceful shutdown |
| Sessions | Greeting, hello, login, logout, service negotiation |
| Contacts | Check, create, info, update, delete; disclosure and authorization rules |
| Domains | Check, create, info, update, delete; zone policies and contact associations |
| Administration | Session authentication, registrars and certificates, zones and contact policies |
| Inspection | Session and transaction views, XML viewer, searchable contact and domain lists |
| Test clients | Python mTLS smoke client with contact and domain lifecycle checks |

See [protocol support and limitations](docs/protocol-support.md) for scope.

## Run locally

You need Rust (the version is pinned in `backend/rust-toolchain.toml`), a recent
Node.js/npm compatible with Vite 8, Docker Compose, OpenSSL, and Python 3.
`just` is optional.

1. Clone the repository and start PostgreSQL:

   ```bash
   git clone https://github.com/vap-tech/epp-lab.git
   cd epp-lab
   docker compose up -d postgres
   ```

2. Follow [local setup](docs/development.md) to create development certificates
   and export the backend environment. The backend requires TLS configuration;
   copying `.env.example` alone is not enough.

3. Build the admin UI and start the backend from the repository root:

   ```bash
   npm --prefix frontend ci
   npm --prefix frontend run build
   cargo +1.96.0 run --manifest-path backend/Cargo.toml --bin epp-registry-simulator
   ```

4. In another terminal, with the same database environment, create an admin:

   ```bash
   cargo +1.96.0 run --manifest-path backend/Cargo.toml --bin registry-admin -- create-admin admin
   ```

   Start the backend first so it applies database migrations. Open
   `https://localhost:8080`, trust your local development certificate, and sign in.

For an EPP session, continue with [registrar setup and smoke testing](docs/testing.md).

## Development checks

```bash
just check         # Rust formatting, Clippy, tests without ignored DB tests
just test-with-db  # Also run PostgreSQL tests; stops the Compose database on exit
```

Frontend build, lint, and browser checks are described in [testing](docs/testing.md).
There is no GitHub Actions workflow yet.

## Project map

| Path | Purpose |
| --- | --- |
| [`backend/`](backend/) | Rust: EPP server, Axum admin API, registry rules, storage and migrations |
| [`frontend/`](frontend/) | React, TypeScript, Vite, TanStack Router/Query, Radix UI and Tailwind CSS |
| [`client/`](client/) | Local EPP test clients |
| [`docs/`](docs/) | Setup, architecture, protocol support and testing |
| [`docker-compose.yml`](docker-compose.yml) | Local PostgreSQL 17 service |
| [`justfile`](justfile) | Build and development commands |

## Documentation

- [Local setup and configuration](docs/development.md)
- [Architecture](docs/architecture.md)
- [Protocol support](docs/protocol-support.md)
- [Registrar setup and testing](docs/testing.md)
- [Contributing](CONTRIBUTING.md)
- [Changelog](CHANGELOG.md)

## License

A license has not been selected yet. This repository does not currently grant
an open-source license.
