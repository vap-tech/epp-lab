# EPP Lab frontend

React/Vite admin application using TanStack Router, TanStack Query, Radix UI,
Tailwind CSS and browser `fetch`.

See the [project README](../README.md) for an overview and
[local setup](../docs/development.md) for a complete backend/UI environment.

## Development

```bash
npm ci
npm run dev
```

Vite's current `/api` proxy targets `http://localhost:8080`, while the backend
serves HTTPS. See the [proxy caveat](../docs/development.md#frontend-development-caveat).
For a working local backend integration without configuration changes, build the
UI and serve it through Axum as described in local setup.

## Checks

```bash
npx biome check .
npm run build
npx playwright install chromium
npm test
```

`npm run lint` applies automatic fixes, including unsafe fixes. Use the command
above for a check without changes. See [testing](../docs/testing.md) for details.

Production assets are written to `frontend/dist` and served by Axum.
