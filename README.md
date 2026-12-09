# Flowbench

Flowbench is an internal, browser-based, drag-and-drop data workflow tool. Users build data
workflows visually by connecting steps on a canvas, see a preview of the data under every step,
and get an interactive dashboard as the output. Workflows are compiled to SQL and run on DuckDB
locally (and on Databricks in a later phase).

See [docs/architecture.md](docs/architecture.md) for the full solution architecture.

## Prerequisites

- [Node.js](https://nodejs.org/) 24 or newer (includes npm)
- [uv](https://docs.astral.sh/uv/) (installs and manages Python 3.13 for the backend)

## Setup

```sh
npm run setup
```

This installs the root tools, the backend's Python environment (`backend/.venv`, via `uv sync`)
and the frontend's packages.

## Run locally

```sh
npm run dev
```

This starts both parts in one terminal; press Ctrl+C to stop them.

- Frontend: <http://localhost:5173> (shows "Backend is up" when everything works)
- Backend API: <http://localhost:8000/api/health>, interactive docs at <http://localhost:8000/docs>

## Test, lint and format

```sh
npm test          # backend (pytest) then frontend (Vitest)
npm run lint      # Ruff check + format check, oxlint + Prettier check
npm run format    # auto-fix formatting on both sides
```

Each part can also be run on its own, e.g. `npm run test:api`, `npm run lint:web`,
`npm run dev:api`.

## Project layout

```
backend/    FastAPI app (app/) and tests (tests/), managed by uv
frontend/   React + TypeScript app built with Vite
docs/       Architecture and design documents
scripts/    Helper scripts (e.g. the demo data generator, from Phase 1)
```
