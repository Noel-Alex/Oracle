# ORACLE Command Center Frontend

This is the Vite + React frontend for the ORACLE command center.

## Prerequisites

- Node.js and npm
- The backend running on `http://localhost:8010`

## Start The Frontend

```bash
cd command-center/frontend
npm install
npm run dev -- --host 0.0.0.0
```

Verified local URL:

- `http://localhost:5173`

## Backend Dependency

The frontend assumes the backend is available at `http://localhost:8010`.

The Vite dev proxy is already configured:

- `/api/*` -> `http://localhost:8010`
- `/ws/*` -> `ws://localhost:8010`

That means browser requests should stay relative, for example:

- `/api/system/metrics`
- `/api/v1/ingestion`
- `/ws/system`

## Typical Full-Stack Bring-Up

From the repo root:

```bash
set -a
source .env
export ORACLE_LEDGER_DSN="postgresql://oracle:${POSTGRES_PASSWORD}@localhost:15432/oracle"
export FALKORDB_HOST=localhost
export FALKORDB_PORT=17379
.venv/bin/python command-center/api/main.py
```

Then in another terminal:

```bash
cd command-center/frontend
npm run dev -- --host 0.0.0.0
```

## Useful Commands

```bash
npm run dev
npm run build
npm run lint
npm run preview
```

## Verified Behavior

The current frontend was verified with:

- backend health on `http://localhost:8010/health`
- frontend served on `http://localhost:5173`
- proxied request to `http://localhost:5173/api/system/metrics`

*Last updated: 2026-05-29*
