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
data-quality problems (missing regions, duplicate customers, a few odd order lines, about
15 orders placed before the customer signed up). Options:
`npm run demo-data -- --seed 7 --scale 0.1`.

## Run locally

```sh
npm run dev
```

This starts both parts in one terminal; press Ctrl+C to stop them.

- Frontend: <http://localhost:5173>
- Backend API: <http://localhost:8000/api/health>, interactive docs at <http://localhost:8000/docs>

The ports are fixed. If 5173 or 8000 is already taken, `npm run dev` stops with a message
instead of picking another port. `npm run stop` stops leftover Flowbench servers (see
[Troubleshooting](#troubleshooting)).

## Demo mode

For showing Flowbench to someone: one server, no hot reload, and a sandbox of its own.

```sh
npm run demo          # then open http://localhost:8000
npm run demo:reset    # start the next demo fresh (stop the demo first)
```

- `npm run demo` builds the frontend (`frontend/dist`) and serves it together with the API from
  the backend on one port, 8000. Press Ctrl+C to stop it. Port 8000 must be free: stop
  `npm run dev` first (or use `npm run demo -- --port 8010`).
- It runs from its own folder, `data/demo-run/`: the demo database, uploaded CSVs and the
  workflows. The first time, it generates the demo data there (about 5 seconds) and copies the
  example workflows from Git. Your own `workflows/` and `data/demo.duckdb` are never read or
  changed. Saving during the demo writes to `data/demo-run/workflows/`.
- `npm run demo:reset` moves `data/demo-run/` to `data/demo-backups/<date>_<time>/` (nothing is
  deleted) and sets it up again from scratch. Delete old backups by hand when you no longer
  need them.
- `npm run demo -- --lan` also makes the demo reachable from other computers on the same network
  and prints the address(es) to give them. **There is no login**: anyone on that network can
  open it, upload files and save workflows. Use it only on a trusted office network and stop
  the demo afterwards. Windows may ask to let Python through the firewall: allow it for private
  networks only. Without `--lan` the demo only listens on this computer.

A 10-minute demo, with what to click and say, is in [docs/demo-script.md](docs/demo-script.md).

## Using the canvas

- **Add a step:** drag a tool from the left onto the canvas (or click it).
- **Connect:** drag from a step's output dot (right) to another step's input dot (left). Join has
  two inputs (top = left, bottom = right); Filter and Join have several outputs (T/F, =/L/R).
- **Configure:** click a step; its settings open on the right. Problems show in red next to the
  field, and on the step itself.
- **Data:** clicking a step shows its first 1,000 rows below the canvas, with the row count and a
  profile per column (distinct and empty values, min … max). After you change its settings the
  data refreshes by itself after about a second; **Run** refreshes it on demand. If a step can't
  run, the data area says why. **▶ SQL** shows the query the step runs.
- **Delete:** select a step or connection and press Delete (or use *Delete step*).
- **Open / Save:** workflow files live in `workflows/` (e.g. `revenue-by-region.yaml`).

## Dashboards

A **Dashboard** step (palette group *Output*) turns one or more steps into KPI tiles, charts,
highlights, an optional table and a data-quality section. Try it with `revenue-dashboard`:

1. **Open… → revenue-dashboard**, click the **board** step, then **Open dashboard** (or the
   **Dashboard** button in the top bar).
2. **Filter:** pick a date range, choose values in the filter menus, or click a bar. Filters show
   as chips; ✕ removes one. Going back to an earlier filter is instant (cached).
3. **Highlights** say what stands out and, under *Why?*, which rule found it.
4. **Settings** (click the board step in the Workflow view): number locale, date column and
   period, filters, tiles and charts with their format (number, € currency, percent) and chart
   type. *Suggest tiles and charts from the data* fills in a first version.

### Data quality

Below the highlights, the dashboard checks each of its inputs (all rows; the filters don't
apply) and shows:

- **A score from 0 to 100** per input, *Good* (90 or more), *Needs attention* (70 or more) or
  *Poor*, and a score for each of four areas: **Completeness** (empty values), **Uniqueness**
  (duplicate rows, repeated ids and e-mail addresses), **Validity** (negative numbers,
  percentages outside 0–100%, far-out numbers, odd dates, spaces around text) and
  **Consistency** (dates in the wrong order, also against another input, missing references,
  the same value spelled differently).
  The score is the weakest of the four areas; each area loses points for how bad its worst
  problem is and for how much of the data is affected. In numbers: an area's score is
  100 − the points of its worst problem (high 15, medium 5, low 1) − the percentage of checked
  values with a problem. **How is this calculated?** under each area shows its own sum and every
  check that ran.
- **Problems per column:** a heat map with a row per column and a column per area. The colour is
  the worst severity, the text the share of rows with a problem (– means not checked). Click a
  cell to see those rows.
- **Issues by impact** (rows × severity), each with an explanation, *Show rows*, and:
  - **Add fix step**: puts the suggested step (a Formula, Filter or Unique) right after the
    input, on the canvas, and the score shows *before the fix steps → now*. *Review on canvas*
    shows it in the workflow; *Remove* takes it out again.
  - **Copy for the data owner**: a short message with the advice and a few example rows, to fix
    the problem where the data comes from.
  - **Accept as expected…**: with a reason, the issue no longer counts. It is written in the
    workflow (`quality.accept`); an acceptance that no longer matches any check is shown as a
    warning with *Remove*.

Fix steps and acceptances are changes to the workflow: **Save** keeps them.

The demo data has these problems on purpose: customers without a region, customers entered twice
(same e-mail), negative quantities, discounts above 100%, and about 15 orders placed before the
customer signed up.

The dashboard follows your system's dark mode. The URL keeps the saved workflow and the view
(`#workflow=revenue-dashboard&view=dashboard&step=board`), so a reload comes back to it.

## API

With `npm run dev` running, the interactive API docs are at <http://localhost:8000/docs>.

| Endpoint | What it does |
| --- | --- |
| `GET /api/tables` | Tables Input steps can read (demo data and uploaded CSVs), with columns |
| `POST /api/uploads?filename=x.csv` | Upload a CSV (raw body, max 100 MB) as `uploads.main.<name>` |
| `POST /api/validate` | Check a workflow: per step status, issues and output columns |
| `POST /api/run` | Run a workflow (or only `steps`): first 1,000 rows, row count and profile per output |
| `POST /api/dashboard` | Numbers of a dashboard step for the given filters: KPIs, chart points, table, highlights; with `overview`, also filter values and the date range |
| `POST /api/quality` | Data quality of a dashboard's inputs: scores, checks, heat-map cells and issues with fixes (before and after fix steps) |
| `POST /api/quality/rows` | The rows of an input with the given issues (first 1,000, or `limit`) |
| `GET /api/workflows`, `GET`/`PUT /api/workflows/{name}` | List, load and save files in `workflows/` |

The workflow format is described in [docs/workflow-format.md](docs/workflow-format.md).

## Test, lint and format

```sh
npm test          # backend (pytest) then frontend (Vitest)
npm run lint      # Ruff check + format check, oxlint + Prettier check
npm run format    # auto-fix formatting on both sides
npm run e2e       # end-to-end tests in Edge (Playwright), with screenshots
```

`npm run e2e` uses the Microsoft Edge that comes with Windows (no browser download) and starts
its own backend and frontend (ports 8099 and 5199) on small generated demo data and a copy of
`workflows/`, so it can run next to `npm run dev` and never changes your files. Results:
screenshots in `frontend/e2e-results/screenshots/`, the full report with
`npx playwright show-report e2e-results/report` (from `frontend/`).

Each part can also be run on its own, e.g. `npm run test:api`, `npm run lint:web`,
`npm run dev:api`. `npm run stop` stops leftover dev servers.

## Troubleshooting

- **No data showing?** Stop all running `npm run dev` terminals, restart, and reload the page.
  (An old server still running in the background can answer instead of the new one.)
- **"Port 5173 is in use, probably an old `npm run dev`"** (or 8000)? Run `npm run stop`. It
  finds Flowbench servers on ports 5173, 5174 and 8000, plus leftover backend worker processes,
  and stops them. Other programs on those ports are listed but left alone. Then start
  `npm run dev` again.
- **Still stuck?** Check by hand in PowerShell:

  ```powershell
  # Which process listens on the Flowbench ports?
  Get-NetTCPConnection -LocalPort 5173,5174,8000 -State Listen |
    Select-Object LocalPort, OwningProcess
  # What is that process? (replace 1234 with the OwningProcess number)
  Get-CimInstance Win32_Process -Filter "ProcessId = 1234" |
    Select-Object ProcessId, ParentProcessId, CommandLine
  # Leftover backend workers (python ... spawn_main(parent_pid=...))
  Get-CimInstance Win32_Process |
    Where-Object CommandLine -like '*spawn_main*' |
    Select-Object ProcessId, ParentProcessId, CommandLine
  # Stop one, after checking it's a Flowbench process
  Stop-Process -Id 1234 -Force
  ```

## Project layout

```
backend/    FastAPI app (app/) and tests (tests/), managed by uv
frontend/   React + TypeScript app built with Vite
docs/       Architecture and design documents
scripts/    Helper scripts
workflows/  Saved workflow files (YAML)
data/       Generated local data (demo.duckdb, uploads.duckdb); not in Git
```
