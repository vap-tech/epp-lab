# Architecture

EPP Lab runs two listeners in one Rust process: an EPP TCP server protected by
mutual TLS and an Axum HTTPS server for the admin API and built frontend.
Both use the same PostgreSQL database.

```mermaid
flowchart TD
    EPP[EPP client] --> TLS[TLS and framing]
    TLS --> Protocol[XML parsing and command dispatch]
    Protocol --> Application[Application and domain rules]
    Browser[React admin UI] --> API[Axum admin API]
    API --> Application
    Application --> Storage[SQLx storage]
    Protocol --> Storage
    API --> Storage
    Storage --> PostgreSQL[(PostgreSQL)]
```

## Backend

- `config/`: environment configuration, listener addresses and timeouts.
- `tls/` and `epp/`: certificates, transport framing, XML parsing, service
  negotiation, command dispatch and responses.
- `registry/`, `domain/`, and `application*.rs`: sessions, certificate identity,
  registry objects, validation and application operations.
- `admin/`: authenticated JSON endpoints and frontend static-file serving.
- `storage/`: PostgreSQL queries and persistence models.
- `migrations/`: versioned SQL migrations applied at server startup.
- `security.rs`: AES-256-GCM encryption for object authInfo.
- `observability/`: tracing setup.

The `registry-admin` binary bootstraps an admin user directly in the database.
It requires an already migrated database and does not start either listener.

## Identity and secrets

EPP clients present a certificate trusted by the configured client CA. A
certificate registered to a registrar identifies the client, while EPP login
also validates the registrar's client ID and password. Passwords are hashed
with Argon2. Contact and domain authInfo use the configured encryption key;
secret responses are redacted before persistence where implemented.

The admin API uses cookie sessions and CSRF tokens for mutations. Its HTTPS
certificate is configured separately from EPP, although local setup can reuse
the same server certificate.

## Frontend and clients

React uses TanStack Router for navigation and TanStack Query for API state.
The backend serves `frontend/dist` with an SPA fallback. The Python smoke
client talks directly to the EPP listener and checks protocol responses.

Docker Compose currently runs only PostgreSQL. It does not build or start
the backend or frontend.
