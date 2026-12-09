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

## Demo data

```sh
npm run demo-data
```

This generates `data/demo.duckdb` (about 5 seconds): a made-up retail company with 7 tables,
readable in workflows as `demo.sales.<table>` (customers, products, stores, orders, order_lines,
returns, campaigns). The data is the same on every run (fixed seed). It has seasonality, a
holiday peak, a struggling region (East) and one campaign that works, plus some deliberate
data-quality problems (missing regions, duplicate customers, a few odd order lines). Options:
`npm run demo-data -- --seed 7 --scale 0.1`.

## Run locally

```sh
npm run dev
```

This starts both parts in one terminal; press Ctrl+C to stop them.

- Frontend: <http://localhost:5173>
- Backend API: <http://localhost:8000/api/health>, interactive docs at <http://localhost:8000/docs>

## Using the canvas

- **Add a step:** drag a tool from the left onto the canvas (or click it).
- **Connect:** drag from a step's output dot (right) to another step's input dot (left). Join has
  two inputs (top = left, bottom = right); Filter and Join have several outputs (T/F, =/L/R).
- **Configure:** click a step; its settings open on the right. Problems show in red next to the
  field, and on the step itself.
- **Preview:** selecting a step that is ready runs it and shows the first 1,000 rows below the
  canvas, with the row count and a profile per column (distinct and empty values, min … max).
  Results are cached; **Run** runs the selected step again.
- **Delete:** select a step or connection and press Delete (or use *Delete step*).
- **Open / Save:** workflow files live in `workflows/` (e.g. `revenue-by-region.yaml`).

## API

With `npm run dev` running, the interactive API docs are at <http://localhost:8000/docs>.

| Endpoint | What it does |
| --- | --- |
| `GET /api/tables` | Tables Input steps can read (demo data and uploaded CSVs), with columns |
| `POST /api/uploads?filename=x.csv` | Upload a CSV (raw body, max 100 MB) as `uploads.main.<name>` |
| `POST /api/validate` | Check a workflow: per step status, issues and output columns |
| `POST /api/run` | Run a workflow (or only `steps`): first 1,000 rows, row count and profile per output |
| `GET /api/workflows`, `GET`/`PUT /api/workflows/{name}` | List, load and save files in `workflows/` |

The workflow format is described in [docs/workflow-format.md](docs/workflow-format.md).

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
scripts/    Helper scripts
workflows/  Saved workflow files (YAML)
data/       Generated local data (demo.duckdb, uploads.duckdb); not in Git
```
