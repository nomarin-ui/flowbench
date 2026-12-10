# CLAUDE.md

Guidance for Claude (and humans) working in this repository. Keep it up to date as we go.

## Project summary

Flowbench is an internal, browser-based, drag-and-drop data workflow tool inspired by
Alteryx Designer. A user picks input tables, builds a visual workflow of steps (filter, join,
formula, summarize…) on a canvas, sees a preview grid under every step, and gets an
interactive dashboard as the output. Workflows are plain YAML files, compiled to a single SQL
query and run where the data lives: DuckDB for demo data and local files now, Azure Databricks
in a later phase.

**Source of truth:** [docs/architecture.md](docs/architecture.md) for scope, stack,
components, workflow file format, tool set, demo data plan and the phased roadmap.

## Stack (from the architecture doc)

- **Frontend:** React + TypeScript, React Flow (canvas), TanStack Table (preview grid),
  ECharts or Vega-Lite (dashboard; to be decided in the Phase 2 plan)
- **Backend:** Python, FastAPI
- **Engine:** planner (Python), SQL compiler (SQLGlot, DuckDB dialect now, Databricks later),
  Polars fallback (later)
- **Execution:** DuckDB (in-process) now; Databricks SQL warehouse in Phase 3
- **Demo data:** Python generator using Faker with seeded randomness
- **Later phases:** PostgreSQL/SQLite metadata DB, Parquet result cache, Docker /
  docker compose, Entra ID, Key Vault

### Tooling (agreed in Phase 0)

| Area | Backend (Python 3.13) | Frontend (Node 24) |
| --- | --- | --- |
| Package manager | uv (`backend/pyproject.toml`, `backend/uv.lock`) | npm (`package-lock.json`) |
| Runtime libraries | FastAPI, uvicorn, PyYAML | React (Vite react-ts template: Vite ^8.4, TypeScript ~7.0) |
| Tests | pytest + httpx2 (for FastAPI's `TestClient`) | Vitest + @testing-library/react (+ its peer @testing-library/dom) + jsdom; end to end: @playwright/test in the installed Edge (`npm run e2e`) |
| Lint | Ruff (`ruff check`) | oxlint (run with `--deny-warnings`) |
| Format | Ruff (`ruff format`) | Prettier |
| Type checker | none for now (revisit later) | `tsc -b` runs as part of `npm run build` |
| Root | `concurrently` runs both dev servers from the repo root `package.json` | |

In development, the Vite dev server forwards `/api/*` to the backend on port 8000, so no CORS
setup is needed.

## How we work together (important)

I want to stay in control of the decisions. You do the implementation; I make the calls.

You MUST stop and ask me before:
- choosing or changing any technology, framework or library that is not named in
  docs/architecture.md (including adding any new dependency, even a small one)
- changing the architecture, folder structure, API design, workflow file format,
  database schema or the SQL compilation approach after we have agreed on it
- choosing between two or more reasonable approaches where the choice affects more than
  one file or will be hard to change later
- anything involving credentials, secrets, authentication, Azure or Databricks
- deleting or rewriting a large part of existing code
- going beyond the scope of the current phase, even if it seems helpful

When you ask, give me the options (2–3 max), the trade-offs in a few lines each, and your
recommendation. Then wait for my answer. Do not guess and continue.

Small, local decisions (variable names, helper functions, styling details inside a
component, test cases) you can make yourself, but mention notable ones in your summary.

Working rules:
- Work in small steps. Before each phase, show me a short plan (files you will create,
  in what order, how we will test it) and wait for my approval.
- After each step: run the tests and the linter, make sure the app still starts, and make
  a git commit with a clear message. Never commit secrets or .env files.
- At the end of every step, give me a short summary: what you built, how I can try it
  (exact commands), and any open questions.
- If something fails or is unclear in the architecture doc, stop and ask; don't invent
  requirements.
- Keep it simple. Prefer fewer files and fewer dependencies. This is a small team project.
- After every UI change: run `npm run e2e` **and look at the screenshots yourself**
  (`frontend/e2e-results/screenshots/`) before saying something works. Unit tests in jsdom
  don't show layout problems.
- Never copy Alteryx names, icons or branding. We recreate functionality only.

## Decisions log

Agreed with the project owner; change only after asking.

| # | Date | Decision |
| --- | --- | --- |
| D1 | 2026-12-09 | The architecture doc lives at `docs/architecture.md`. |
| D2 | 2026-12-09 | The 8 core tools for Phase 1 are **Input, Select, Filter, Formula, Join, Union, Summarize, Sort**. There is no Browse tool; the preview grid under every step covers it. |
| D3 | 2026-12-09 | **Expressions** (Formula, Filter) are SQL expressions in Phase 1, with Alteryx-style syntax (`IF … THEN … ELSE … ENDIF`, `[Field]`) added later as a translation layer. Only a **single expression** is accepted: SQLGlot is used to reject anything else (DDL, DML, SELECT/subqueries, semicolons / multiple statements) and to validate column names. The rejections must have tests. |
| D4 | 2026-12-09 | **Multi-output tools** are referenced as `step.port` (e.g. `joined.left`, `filtered.false`). A plain step name means that step's default output. |
| D5 | 2026-12-09 | **Phase 1 inputs:** demo DuckDB tables plus CSV. No Excel yet. |
| D6 | 2026-12-09 | **Workflow storage (Phase 1):** YAML files in a `workflows/` folder on disk. No metadata DB yet. |
| D7 | 2026-12-09 | **Runs are synchronous** in Phase 1. No background workers and no Parquet cache yet. |
| D8 | 2026-12-09 | Query execution sits behind a small **execution target interface**. DuckDB is the only implementation for now, so a Databricks target can be added in Phase 3 without touching the planner or compiler. |
| D9 | 2026-12-09 | Dashboard chart library: leaning towards ECharts, but **ask again in the Phase 2 plan**. |
| D10 | 2026-12-09 | **Git:** one branch per phase (e.g. `phase-0-setup`) with a commit per step on that branch. The project owner reviews and merges to `main`. **Never merge without explicit OK.** |
| D11 | 2026-12-09 | Use **npm** (pnpm is not installed). Do not install new global tools without asking. |
| D12 | 2026-12-09 | Tooling and one-command startup approved as listed under *Tooling*. `npm run dev` uses `concurrently`. **Commit all lockfiles** (`backend/uv.lock`, `frontend/package-lock.json`, root `package-lock.json`). |
| D13 | 2026-12-09 | **PyYAML** is approved for Phase 1. Load YAML with **SafeLoader-based loaders only** (`yaml.safe_load`, or `yaml.load(..., Loader=<subclass of SafeLoader>)`). Never the default or full loader. *(Amended by D21.)* |
| D14 | 2026-12-09 | **No type checker** for Python for now; revisit later. |
| D15 | 2026-12-09 | Frontend linter is **oxlint** (the Vite template default), not ESLint. We can move to ESLint later if we need a plugin oxlint doesn't support. |
| D16 | 2026-12-09 | Backend test client uses **httpx2** instead of httpx, because Starlette deprecated httpx in `TestClient`. pytest must run without that deprecation warning. |
| D17 | 2026-12-09 | **Workflow format v1** as written in [docs/workflow-format.md](docs/workflow-format.md). `version` is the **file format version**; revisions come from Git. Canvas positions live in an optional `layout:` block in the same file. Join keys are in the field **`keys`** (not `on`, which YAML 1.1 reads as a boolean). *(Amended 2026-12-09: `on` → `keys`.)* |
| D18 | 2026-12-09 | **Join**: keys in `keys: [col]` or `keys: [{left: a, right: b}]`. Ports are `inner` (default), `left_unmatched`, `right_unmatched`. Same-name join keys appear once; other clashing right-side columns get `_right`, then `_right_2`, `_right_3`, … |
| D19 | 2026-12-09 | **Summarize measures** use only the long form: `output_name: { function: column }`. Functions: sum, avg, min, max, count, count_distinct. |
| D20 | 2026-12-09 | **Column types per step** are worked out statically with SQLGlot (no target round trip). Unknown types show as `unknown`; real types come back with the run preview. |
| D21 | 2026-12-09 | Duplicate keys in workflow YAML are **rejected**, using a SafeLoader subclass. |
| D22 | 2026-12-09 | Expressions may only call functions on an **allowlist** (about 40 common text, number, date, condition and null functions), extended on request. |
| D23 | 2026-12-09 | **CSV uploads** are imported into `data/uploads.duckdb` at upload time and used as `uploads.main.<table>`. The file goes in the raw request body with the file name as a parameter (no multipart dependency). Max **100 MB**. The file name is turned into a safe table name `[a-z][a-z0-9_]*`. An existing name is **rejected with a clear error**, never silently overwritten. |
| D24 | 2026-12-09 | The **DuckDB target** opens a fresh in-memory connection per run, attaches the demo and uploads databases **read-only**, turns off external (file) access, locks the configuration, and enforces a 30 s query limit. Interface in `backend/app/targets/base.py`. |
| D25 | 2026-12-09 | **`POST /api/run`** accepts an optional `steps` list (`step` or `step.port`). If it's left out, every step runs. The per-step result shape is the same either way. |
| D26 | 2026-12-09 | Phase 1 dependencies approved: backend `faker`, `duckdb`, `sqlglot`, `pydantic` (explicit); frontend `@xyflow/react`, `@tanstack/react-table`, `@tanstack/react-virtual`. Frontend state is plain React (no state library), styling is plain CSS (no UI kit). |
| D27 | 2026-12-09 | **YAML quoting:** the writer double-quotes any text a YAML 1.1 or 1.2 parser could read as a boolean, null, number or date, or that starts with a special character or space. The loader **rejects** such values unquoted wherever text is expected, with a "write it as \"...\"" message; never converts silently. Anchors/aliases are rejected. Plain `yaml.safe_load` must read our files the same as our loader (tested). |
| D28 | 2026-12-09 | Workflows with **broken steps can be loaded and saved, but not run**. Steps downstream of a broken step are "blocked", not errors. |
| D29 | 2026-12-09 | **Expressions are always DuckDB-flavoured SQL**, whatever the target; the compiler writes them out in the target's dialect, so workflows stay portable. Column names match case-insensitively and are rewritten to exact, quoted names. The function allowlist is a set of SQLGlot node types in `backend/app/engine/expressions.py`; every allowed function has a test that it parses and runs in DuckDB. |
| D30 | 2026-12-09 | **Select casts use TRY_CAST** (values that can't be converted become NULL, the run doesn't fail); `decimal` = DECIMAL(38, 9). Column names are matched case-insensitively everywhere and must be unique ignoring case within a step's output. *(Implementation choice in step 5; owner may revisit.)* |
| D31 | 2026-12-09 | **Summarize output is sorted** by its group columns (empty last) so previews are stable. **API:** request bodies use the workflow JSON shape; request-shape errors are HTTP 422 with `{detail: {issues: [...]}}`; `/api/validate` and `/api/run` return the same `PlanOut` shape (`result` only filled by run). Decimals are sent as JSON numbers, dates as ISO text. Paths come from `FLOWBENCH_DATA_DIR` / `FLOWBENCH_WORKFLOWS_DIR` (defaults `data/`, `workflows/`). |
| D32 | 2026-12-09 | **Partial runs:** `/api/run` with `steps` runs each requested output whose own upstream chain is ok, even if other steps are broken; without `steps` the whole workflow must be ok (amends D28). |
| D33 | 2026-12-09 | **Canvas Run = run the selected step's output on demand.** Results are cached in the browser, keyed on that step's own upstream chain (its config plus everything feeding it), so editing a downstream step keeps upstream previews. |
| D34 | 2026-12-09 | **Select casts keep TRY_CAST, with a warning:** values non-empty before and empty after a cast are counted and returned as a warning in the run result (`warnings`, next to `error`), e.g. "312 values in `amount` couldn't be converted to decimal and are now empty". Tools can add such checks via `warning_checks()`. |
| D35 | 2026-12-09 | **The data area explains itself:** selecting a step shows its data (cached or run at once); after an edit the selected step refreshes by itself about 1 s later (once validation is up to date); Run refreshes on demand. Loading shows a spinner; problems, blocked steps and failed runs are explained in plain words in the data area; Run's tooltip says what it does or why it is unavailable (`aria-disabled`, so the tooltip shows). Amends D33 (on demand only). |
| D36 | 2026-12-09 | **Canvas:** always light (also in system dark mode); opening a workflow fits all steps on screen; the selected step is kept in view when the settings panel narrows the canvas. A dismissible **Getting started** hint (remembered in `localStorage`, back via **?**). SQL opens in a box below its toggle inside the data area (max ~40%, scrolls, Copy button). |
| D37 | 2026-12-09 | **End-to-end tests:** `@playwright/test` in the installed Microsoft Edge (`channel: 'msedge'`, no browser download), `npm run e2e`, at 1366×657 (a 1366×768 screen minus browser bars), one test in dark mode. Own servers on ports 8099/5199 with small demo data and a copy of `workflows/` (Vite runs with `--bypass-lock` so it can run next to `npm run dev`). Screenshots in `frontend/e2e-results/` (gitignored). |
| D38 | 2026-12-09 | **Settings panel always visible** at a fixed width (360 px); with nothing selected it says "Select a step to see its settings." so the canvas width never changes. Fit on open stays; the canvas re-fits on resize until the user pans, zooms or drags. Min zoom 0.2. Summarize rows read as one line: `[output name] = [function] of [column]` with captions. |
| D39 | 2026-12-09 | **Strict dev ports:** web 5173, API 8000. `scripts/check-ports.mjs` fails with "Port N is in use … Run `npm run stop` first." **`npm run stop`** (`scripts/stop.mjs`) stops only Flowbench processes (command line contains the repo path) on 5173/5174/8000 and orphaned uvicorn reload workers. The backend worker exits when its parent dies (`exit_with_parent` in `app/main.py`). |
| D44 | 2026-12-10 | **Demo mode** (owner's request): `npm run demo` (`scripts/demo.mjs`) builds the frontend and serves it from the backend on one port (8000; `--port N`), via `FLOWBENCH_STATIC_DIR` (`StaticFiles` mounted after the API; off unless set, so `npm run dev` is unchanged). It runs from its own folder **`data/demo-run/`** (demo DB generated if missing, example workflows copied from Git `HEAD`, uploads), never `workflows/` or `data/demo.duckdb`. **`npm run demo:reset`** moves that folder to `data/demo-backups/<date>_<time>/` and sets it up again. **`--lan`** binds 0.0.0.0, prints the LAN addresses and warns that there is no login; default 127.0.0.1. |

## Phase 1 plan (approved 2026-12-09)

Branch `phase-1-local-core`, one commit per step:

1. Demo data generator → `data/demo.duckdb` (catalog `demo`, schema `sales`)
2. Execution target interface + DuckDB target
3. Workflow model, YAML load/save, graph checks
4. Expression validator (D3, D22)
5. Tools part 1: Input, Select, Filter, Formula, Sort + planner + compiler
6. Tools part 2: Join, Union, Summarize
7. API (tables, uploads, validate, run, workflows). **Checkpoint: stop, give the owner a summary
   and example requests for the `/docs` page, and wait before starting the frontend.**
8. Canvas (palette, drag/drop, connect, open/save/run)
9. Config panels
10. Preview grid + demo workflow `workflows/revenue-by-region.yaml`

Out of scope: Output, Sample, Unique, Data Cleansing and other later tools; Excel; dashboards;
Alteryx-style syntax; one-sentence step descriptions (only row counts for now); run history
and caching; undo; anything Databricks.

## Phase 2 plan (dashboard)

Owner chose option A for all five questions (2026-12-09): **ECharts** (`echarts`, used
directly), a **`dashboard` step** in the workflow file, numbers calculated in the database via
**`POST /api/dashboard`**, KPI change for a **chosen date column and period**, and a
**Workflow | Dashboard switch** in the top bar (state in the URL hash). Built overnight on
branch `phase-2-dashboard` without the owner, one commit per step:

1. Dashboard step in the workflow format (model, checks, YAML writer, docs)
2. Backend dashboard data: KPIs (with change vs previous period), charts, detail table, filters
3. Highlights and data-quality panel (backend, rule-based)
4. Frontend: Dashboard tool, its settings, the Dashboard screen with ECharts
5. Global filters, click-to-filter, URL hash
6. Demo dashboard workflow, end-to-end test, README, `docs/overnight-report.md`

Out of scope: share links, PDF export, scheduled refresh, alerts, dragging/resizing tiles,
Databricks, AI-written highlights.

### Decided overnight, pending review

The owner was asleep; each item below is the recommended option, implemented, and can be
overruled. The alternatives are listed in `docs/overnight-report.md`.

| # | Decision |
| --- | --- |
| N1 | **Dashboard config shape:** `inputs` (list), optional `title`, `date: {column, period}` (month/quarter/year), `filters` (columns), `kpis` and `charts` as lists of widgets with `measure: {function: column}` (same functions as Summarize), optional `label` and `source` (one of the inputs; default the first), chart `type` auto/bar/line, optional `table: {source, columns}`. |
| N2 | The writer puts a **dashboard step in block style, one line per field and per widget** (other steps stay one line each), so Git diffs stay readable. |
| N3 | A dashboard has **no output ports**; referencing it from another step is an error; `/api/run` with `steps: [board]` is a 422 "is a dashboard". |
| N4 | **`POST /api/dashboard`** `{workflow, step, filters: {column: [values]}, date_from, date_to, overview}` → period, KPIs, chart points, detail table, and (with `overview`) filter lists and the date range. Dashboard problems are 422 `{detail: {issues}}`, failed queries 500. One query per tile group / chart, built on the input's CTE chain (`app/engine/dashboard.py`). |
| N5 | **Latest complete period:** the period containing the "as of" day (end of the date filter, else the latest date in the data) if that day is the period's last day, otherwise the period before. A KPI tile shows the **total for the filtered rows** as its main number, plus that period's value and the change vs the period before. |
| N6 | **Charts:** over a date column values are grouped per `date.period` (month if no date is set) and rows with an empty date are left out; bars show the **20 largest** values (empty is a category of its own); a filter or date range applies to every input that has that column. |
| N7 | **Highlight rules** (`app/engine/insights.py`, for the current filters): per bar chart with ≥ 3 named categories the highest and (if all categories are shown) the lowest value, with the share of the total for sums/counts of non-negative values; per bar chart the **biggest mover** (≥ 10 % change, latest complete period vs the one before; a tie goes to the category listed first); per chart over dates (≥ 6 points) up to 2 **stand-out periods**: robust z-score > 3.5 **and** ≥ 25 % away from the median. Plain English sentences, numbers in the dashboard's locale and formats (N9). |
| N8 | **Data-quality rules** (per input, not filtered, only with `overview`): empty values; empty texts `''`; exact duplicate rows; **repeated values in an almost-unique column** (text/integer, ≥ 20 values, ≥ 90 % distinct); **negative numbers** where ≥ 95 % are ≥ 0; **far-out numbers** beyond Q1 − 3·IQR / Q3 + 3·IQR, reported only if ≤ 1 % of the values; dates in the future or before 1900; texts starting/ending with a space. Id columns (`id`, `*_id`) skip the number rules. |
| N9 | **Number formats:** each KPI/chart has `format: number \| currency \| percent` (default number; percent means the value is a fraction, 0.061 → 6,1%); the dashboard has one `locale` (`nl-NL` default, also `en-GB`, `en-US`, `de-DE`); currency is always **EUR**. Formatting is **written by hand** in `app/engine/numbers.py` and `src/numbers.ts` (not `Intl`), so highlight sentences and tiles match exactly; both are tested against the shared `src/format-cases.json`. Short form: from 10.000 → `412k`, `1,2M`, `3,4B`; full value in the tile's tooltip. |
| N10 | **Chart type:** `auto` picks **line over a date column, bars otherwise** (horizontal, sorted, largest first); never pie or stacked. The settings show what Auto picks ("Auto (line)"), and **Suggest tiles and charts** fills an empty dashboard from the input's columns (money-like numbers first, a date → line, up to 3 text columns → bars and filters). |
| N11 | **Colours:** one series colour per chart (`#257de0` light / `#338ced` dark, validated for contrast and colour-blindness against the card surfaces), values written next to bars, selected bars marked with **✓** and the filter shown as a chip, so colour is never the only cue. The dashboard follows the system dark mode; the rest of the app stays light (D36). |
| N12 | **Highlights** carry `rule` (shown as a tag: Top, Bottom, Mover, Stands out) and `why` (the rule and the numbers it compared, under "Why?"), and the sentence itself names the values. |
| N13 | **Crossfilter:** a filter from clicking a chart applies to every tile and chart **except the chart on that same column**, which keeps showing all its bars (the chosen one marked ✓), so you can add or change values. |
| N14 | **Tile states:** every KPI tile and chart shows its own *Loading…*, *No data for this filter*, or *Couldn't load: …* (the error of the request, or of that tile alone). The previous numbers stay visible, dimmed, while new ones load. |
| N15 | **Parallel tile queries:** the execution target interface gets **`max_parallel`** (DuckDB: 4, each query has its own connection); `/api/dashboard` runs the KPI (one per input), chart, table, highlight and overview queries in a thread pool of that size. A failing KPI, chart or table query sets `error` on that tile only (HTTP 200); a failing period query still fails the request (500). With no rows for the filters, KPI values are empty (not 0). |
| N16 | **Server cache** (in memory, per API process): the last **64** answers, kept at most **10 min**, keyed on the dashboard step and the steps feeding it (not the layout or unrelated steps), the filters, `overview` and the data files' modification times. Answers with a failed tile aren't kept. The browser keeps its own cache (50 answers) and waits **300 ms** after a filter change. |
| N17 | **URL hash** `#workflow=<saved name>&view=dashboard&step=<board>`: a reload or shared link reopens the saved workflow (not unsaved edits) and the view. Only saved workflows get a name in the hash. |

### Phase 2b (data quality), branch `phase-2b-data-quality`

Plan approved 2026-12-10 with Q1 (a) Unique tool, Q2 (b) optional `fixes: <step>` field, Q3 two
new endpoints, Q4 plant ~15 orders before signup, Q5 (a) severity points + % of rows, plus
"accept as expected" (storage format pending approval) and a wide-table test. The quality view
lives **inside the existing dashboard** (replacing its data-quality panel), not in a separate tab.

| # | Decision |
| --- | --- |
| N18 | **Checks and thresholds** as listed in the docstring of `app/engine/quality.py` (13 checks over completeness, uniqueness, validity, consistency). Repeated values are only checked in ids (≥ 99 % distinct) and identifier-like text (email, phone, code, sku, `*_number`; ≥ 90 % distinct), not in names (241 demo customers share a name legitimately). Blank text counts as empty. A value counts once per dimension (percentage > negative > far out). Issue ids are `kind:columns`, stable across runs. |
| N19 | **Queries per step:** one profile aggregate (`SUM(CASE WHEN … THEN 1 ELSE 0 END)` per check, `APPROX_QUANTILE` → `PERCENTILE_APPROX` on Databricks), one detail aggregate only for windows (repeated values, duplicate rows), quartile fences and links to other steps, one small GROUP BY per column with spelling variants, and one query for heat-map cells with two problems. Windows are skipped when the profile proves there can't be repeats (a unique column). Steps run side by side (`max_parallel`). Demo: all 7 tables in about 1.2 s. |
| N20 | **Fix configs:** Formula for empty text ('Unknown'), spaces (TRIM) and spellings (CASE); Filter for empty numbers/dates, negatives, percentages, odd dates and date order within a row; Unique for duplicate rows and repeated ids/identifiers (keep first, lowest id); none for far-out numbers, cross-step date order and missing references (source advice only). |
| D40 | *(approved 2026-12-10)* **Quality score:** per dimension 100 − the points of its most severe issue (high 15, medium 5, low 1) − the % of checked values (rows × checked columns) with a problem; **overall = the weakest dimension**; bands 90 / 70. Explained as "The score is the weakest of the four areas; each area loses points for how bad its worst problem is and for how much of the data is affected." The 60-column table in `test_quality.py` is the regression test (50.2, or 84.8 with its optional columns accepted). |
| D41 | *(approved 2026-12-10)* **Format v1 additions on every step:** `fixes: <step>` (that step must feed it; renaming keeps it) and `quality: {accept: [{issue, reason, by?, date?}]}` (`date` not `on`; dates always quoted, unquoted rejected; the same issue once). Unused acceptances are reported (`unused_accepted`), never ignored. A step with `quality` is written in block style, one line per acceptance. |
| D42 | *(approved 2026-12-10)* Quality leaves `/api/dashboard`; it comes from `POST /api/quality` and `POST /api/quality/rows`, shown in a quality section **inside the dashboard**. |
| D43 | *(approved 2026-12-10, Q1)* **Unique tool**: `{tool: unique, input, keys, keep: first|last, order_by}`, ports `unique` (default, `U`) and `duplicates` (`D`); `ROW_NUMBER() OVER (PARTITION BY keys ORDER BY order_by)` in a subquery (no QUALIFY, for portability); without `order_by` ordered by all columns so results are stable. Palette group Prepare. |
| N21 | **Quality section UI** (`QualitySection.tsx`, below the highlights, not dimmed by filter changes): an input switch, the overall score with a bar (status colour + icon + label, ticks at 70/90) and before/after the fix steps, four area cards with **How is this calculated?** (the D40 sentence, the area's own sum, its checks), a heat map and the issues by impact side by side, and the affected rows (first 200) under them. **Heat map** (ECharts heatmap + a hidden piecewise visualMap): a row per column (whole-row checks as "(whole row)"), a column per area; colour = worst severity on one **ordinal blue ramp** (light 250/500/650, dark 600/400/200 of the reference palette, validated with `--ordinal`), text = % of rows always ("<0,1%" for tiny shares, "–" not checked, "accepted"); every text colour ≥ 4.5:1 on its fill. Severity tags in the issue list use the same fills. Checks in `/api/quality` carry a `title`. |
| N22 | **Quality actions** change the workflow in the browser (unsaved until Save; pure functions in `workflow.ts`). **Add fix step** inserts `<fixed step>_fix_<n>` = the suggested config + `input: <the dashboard input>` + `fixes: <the step the chain fixes>`, right after the input, and rewires **every** step that read that input (also joins, so the fix reaches other inputs built on it); a second fix chains after the first. Undo / **Remove** put the input back. **Accept as expected** asks a reason (required) and a name (remembered in `localStorage`), writes `quality.accept` on the step the chain fixes with today's date; the acceptances of a chain are those of that step and its fix steps together (backend `acceptances()`), so adding or removing fixes keeps them. **Copy for the data owner** copies title, explanation, advice and up to 5 example rows (`/api/quality/rows`, limit 5); if the clipboard refuses, the text is shown to copy by hand. **Review on canvas** opens the Workflow view with the step selected. Issue list items are named `title (columns)`. While new scores load after an action, the section stays on the same input (matched through its fix chain, `pickInput`) and its buttons are disabled. |

## Notes and gotchas

- **DuckDB 2.0:** relations (`con.sql(...)`) no longer have `fetchone()`/`fetchall()` caching;
  use `con.execute(sql).fetchone()` for one-off results.
- **Demo data** lives in `data/demo.duckdb` (gitignored); regenerate with `npm run demo-data`.
  Generator: `backend/app/demo_data.py`. Keys are named `<entity>_id` in every table.
- **React Flow v13** (`@xyflow/react`): `onNodesChange` gets a `NodeChangeset` (use
  `changes.applyTo(nodes)`, iterate it for the individual changes); there is no
  `applyNodeChanges`. Keep the React Flow attribution visible.
- **TanStack Table v9** (not v8): `useTable` + `tableFeatures({})` + `createColumnHelper<typeof
  features, Row>()`, render with `table.FlexRender`. The package ships API notes in
  `node_modules/@tanstack/react-table/skills/`. The virtualizer reads the scroll box's
  `clientHeight`; jsdom tests must set it (see `DataGrid.test.tsx`).
- **Frontend state:** the `Workflow` object (same JSON shape as the API) is the single source
  of truth; canvas nodes/edges are rebuilt from it (`canvasGraph.ts`). All edits are pure
  functions in `workflow.ts` that return a new workflow. oxlint forbids `setState` in effects
  and non-component exports from `.tsx` files (fast refresh), so helpers live in `.ts` files.
- **Windows + uvicorn `--reload`:** the port belongs to the reloader process; the worker is a
  plain `python.exe … spawn_main(parent_pid=N)` without the repo path in its command line.
  Killing only the reloader used to leave the worker running and still answering; a second
  uvicorn can also bind the same port on Windows. Hence `exit_with_parent` and `npm run stop`.
  Never stop processes you didn't start (the owner often runs their own `npm run dev`).
- **Vitest "failed to find the runner / current suite" (every test file fails):** caused by a
  lower-case drive letter. Started from a folder spelled `c:\...`, npm loads the Vitest CLI from
  `file:///c:/...` while the workers load `file:///C:/...`; Node sees two modules. Fixed by
  `frontend/vitest.mjs`, which `npm test` uses to start Vitest via the `C:` spelling. Plain
  `npx vitest` from a `c:\` folder still fails: use `npm test` (`-- <file>` for one file).

## Known limitations (revisit before Phase 3)

- **Auto-refresh after edits (D35)** runs a query about 1 s after every valid edit of the
  selected step. On Databricks every refresh costs warehouse time: revisit (e.g. refresh only
  on Run, or a longer delay) before Phase 3.

- **Decimals are sent to the browser as JSON numbers** (D31): large or very precise decimals
  lose precision in the browser (beyond about 15 significant digits). Consider sending them
  as text, or text plus number, before company data arrives in Phase 3.
- **Profile uses exact distinct counts**; on Databricks, approximate counts may be needed for
  cost and speed.

## Scope

- Phases 1, 2 and 2b are merged into `main` (2 and 2b on 2026-12-10, at the owner's request for
  a demo). Demo preparation (D44) on branch `demo-prep`.
- Do **not** start Phase 3 (Databricks, Entra ID) or anything later until explicitly told.

## Folder layout

```
flowbench/
├── CLAUDE.md, README.md, .env.example, .gitignore, .gitattributes, .editorconfig
├── package.json          # root scripts only (dev/test/lint/format); devDependency: concurrently
├── backend/
│   ├── pyproject.toml    # deps + ruff + pytest config (uv)
│   ├── uv.lock
│   ├── app/
│   │   ├── main.py       # create_app(settings); routes in api/routes.py, shapes in api/schemas.py
│   │   ├── settings.py   # paths and limits (env overrides)
│   │   ├── uploads.py    # CSV → uploads.main.<table>
│   │   ├── demo_data.py  # seeded demo data generator (npm run demo-data)
│   │   ├── engine/       # workflow.py (format, YAML), graph.py (checks, order),
│   │   │                 # expressions.py, columns.py, planner.py, compiler.py,
│   │   │                 # runner.py (preview + profile), tools/ (one module per tool),
│   │   │                 # dashboard.py + insights.py (dashboard numbers, highlights),
│   │   │                 # quality.py (data-quality checks, scores, fixes), numbers.py
│   │   └── targets/      # execution targets: base.py (interface), duckdb_target.py
│   └── tests/
├── frontend/             # Vite React-TS app
│   ├── package.json, vite.config.ts (dev proxy + Vitest config), tsconfig*.json
│   ├── playwright.config.ts, e2e/ (end-to-end tests, npm run e2e; results in e2e-results/)
│   ├── vitest.mjs        # starts Vitest for npm test (Windows drive-letter fix)
│   ├── .oxlintrc.json, .prettierrc.json
│   └── src/              # App.tsx (top bar, state), Canvas.tsx, StepNode.tsx, Palette.tsx,
│                         # ResultPanel.tsx (data area), GettingStarted.tsx, status.ts (can it run?), ConfigPanel.tsx + ToolForms.tsx (settings);
│                         # DataGrid.tsx (preview grid, TanStack Table v9 + Virtual);
│                         # api.ts (typed client), workflow.ts (edits), config.ts (form helpers),
│                         # canvasGraph.ts, usePreviews.ts (D33 cache);
│                         # Dashboard.tsx (dashboard screen), Chart.tsx + chartOptions.ts (ECharts),
│                         # dashboard.ts (suggestions, filters, URL hash), useDashboard.ts (fetch,
│                         # 300 ms wait, cache), numbers.ts (+ format-cases.json, shared with the
│                         # backend's numbers.py), useDarkMode.ts;
│                         # QualitySection.tsx (data quality in the dashboard), Heatmap.tsx,
│                         # quality.ts (labels, heat-map options, copy text), useQuality.ts;
│                         # tests as *.test.ts(x)
├── docs/architecture.md
├── scripts/              # check-ports.mjs (strict dev ports), stop.mjs (npm run stop),
│                         # demo.mjs (npm run demo / demo:reset)
├── workflows/            # workflow YAML files (Phase 1, D6)
└── data/                 # generated local data, e.g. the DuckDB file (gitignored);
                          # demo-run/ and demo-backups/ for npm run demo
```

The backend layout for Phase 1 (`app/engine/`, `app/targets/`, `app/api/`) is proposed in the
Phase 1 plan.

## Commands

Run from the repo root. Requires Node 24+ and uv; nothing is installed globally.

| Task | Command |
| --- | --- |
| Install everything | `npm run setup` |
| Generate demo data (`data/demo.duckdb`) | `npm run demo-data` |
| Run both (API :8000, web :5173) | `npm run dev` |
| Run one side | `npm run dev:api` / `npm run dev:web` |
| Stop leftover dev servers | `npm run stop` |
| Demo on one port (http://localhost:8000) | `npm run demo` (`-- --lan`, `-- --port N`); fresh start: `npm run demo:reset` |
| End-to-end tests (Edge) | `npm run e2e` |
| Test both | `npm test` (`npm run test:api` / `npm run test:web`) |
| Lint both | `npm run lint` (`npm run lint:api` / `npm run lint:web`) |
| Auto-format both | `npm run format` |
| Frontend production build | `npm run build --prefix frontend` |
| Add a backend dependency | `uv add <pkg> --directory backend` (ask first) |
| Add a frontend dependency | `npm install <pkg> --prefix frontend` (ask first) |
