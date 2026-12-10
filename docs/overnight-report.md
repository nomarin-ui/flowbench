# Phase 2 (dashboard): overnight report

Branch `phase-2-dashboard`, 6 commits on top of `main`. Nothing merged or pushed. All
choices I made for you are logged in CLAUDE.md as **N1–N17** ("Decided overnight, pending
review"). Each one is listed below with the alternative I didn't pick, so you can overrule it.

## Try it (5 minutes)

```sh
git switch phase-2-dashboard
npm run setup        # installs echarts, the only new dependency
npm run demo-data    # only if data/demo.duckdb is missing
npm run dev          # http://localhost:5173
```

1. **Open… → revenue-dashboard.** The workflow joins order lines, orders and customers,
   calculates `revenue`, and ends in a **Dashboard** step called `board` (palette group
   *Output*).
2. Click **board**. The settings show the number locale (nl-NL), the date column and period,
   filters, KPI tiles and charts, each with its format. Chart 1 says **Auto (line)** because
   it's over a date. The data area says it's a dashboard and has an **Open dashboard** button.
3. Open the dashboard (or click **Dashboard** in the top bar). You should see:
   - three tiles: **€ 3,4M** revenue, **6.000** orders, **5,6%** average discount, each with
     "Nov 2026: … · ▲ +x% vs Oct 2026";
   - four charts: revenue per month (line), by region and by segment (bars), orders by status;
   - **Highlights:** the December peaks, North highest, East lowest, the biggest mover. Each has
     a tag for its rule and a *Why?* with the rule and the numbers it compared;
   - **Data quality:** negative quantities, far-out discounts, missing regions, duplicate
     customer names and e-mails.
4. Click the **North** bar. A chip "region = North" appears, every tile and chart updates,
   and the region chart keeps all its bars with North marked **✓**. Remove the chip: the old
   numbers come back at once (cached).
5. Set **From** to a date after November 2026: every tile says *No data for this filter*.
6. Reload the page: you're back on the same dashboard (the URL is
   `#workflow=revenue-dashboard&view=dashboard&step=board`).
7. Switch your system to dark mode: the dashboard follows it, the rest of the app stays light
   (D36).
8. To build one yourself: drag **Dashboard** onto the canvas, connect a step to it, then click
   **Suggest tiles and charts from the data**.

Screenshots of all of this are in `frontend/e2e-results/screenshots/` after `npm run e2e`
(`9-dashboard*.png`, `7b-dark-dashboard.png`).

## What was built, per step

| Step | Commit | What |
| --- | --- | --- |
| 1 | `b4ea01c` | **Dashboard step in the workflow format:** model, checks (columns exist, sources are inputs, no step can read from a dashboard), YAML writer in block style, `docs/workflow-format.md`. |
| 2 | `6429f2f` | **`POST /api/dashboard`:** KPIs with the change vs the previous period, chart points (per period over dates, top 20 bars), detail table, filter values and date range. All calculated in DuckDB on the input's own query. |
| 3 | `c198e2a` | **Highlights** (top/bottom, biggest mover, stand-out periods) and the **data-quality panel** (empties, duplicates, near-unique repeats, negatives, far-out values, odd dates, spaces). |
| 4 | `94b2bb6` | **Frontend:** Dashboard tool and settings form, Workflow/Dashboard switch, dashboard screen with ECharts, filter bar and chips, click to filter, highlights with *Why?*, quality, detail table, dark mode. **Additions 1, 2, 3, 6, 7:** number formats and locale (shared test cases for Python and TypeScript), chart type suggestion, highlight rule and numbers, colour-blind-safe colours with ✓ and chips, and per-tile loading, empty and error states. Demo workflow `workflows/revenue-dashboard.yaml`. |
| 5 | `6eaf2be` | **Addition 5:** tile queries run in parallel (`max_parallel` on the target), a server-side cache per upstream chain + filters, errors per tile, empty KPI tiles when no rows match, the URL hash. The 300 ms wait and browser cache were already in step 4. |
| 6 | this commit | README (dashboard section), CLAUDE.md (N-list, folder layout), the dashboard is loaded only when opened (main bundle 1,123 kB → 590 kB), and this report. |

### The 7 additions

| # | Addition | Where |
| --- | --- | --- |
| 1 | Number formats per tile/axis, short forms, one locale (nl-NL default), tests | Step 4, N9 |
| 2 | Chart type from the data, changeable, never pie | Steps 1 and 4, N10 |
| 3 | Highlights show their numbers and their rule | Steps 3 and 4, N12 |
| 4 | Keep the odd-value rules for review | Step 3, N8 (unchanged) |
| 5 | All tiles in one request, parallel, cache, ~300 ms wait | Steps 2, 4 and 5, N4/N15/N16 |
| 6 | Colour-blind-safe, light and dark, never colour alone, dark e2e screenshot | Step 4, N11, e2e 7b |
| 7 | Empty, loading and error state per tile | Steps 4 and 5, N14/N15 |

## Decisions to review (N1–N17)

| # | Picked | Not picked |
| --- | --- | --- |
| N1 | **Config shape:** `inputs`, `title`, `date {column, period}`, `filters`, `kpis` and `charts` as widget lists with `measure: {function: column}`, optional `label`, `source`, `format`; optional `table`. | A single `tiles:` list mixing kinds with grid positions (more flexible later, but much more to type and validate now). |
| N2 | Writer puts a dashboard in **block style**, one line per widget. | One flow-style line like every other step (consistent, but unreadable diffs). |
| N3 | A dashboard has **no output ports**; reading from it is an error. | Pass its first input through as an output (lets you chain, but means nothing). |
| N4 | **One request for the whole dashboard**, one query per tile group/chart on the input's CTE chain. | One request per tile (simpler code, many round trips), or calculating from preview rows in the browser (wrong beyond 1,000 rows). |
| N5 | KPI change is for the **latest complete period** vs the one before; the main number is the total for the filtered rows. | The latest period even if it's still running (a half month looks like a drop), or today's period. |
| N6 | Over dates, points per period (month by default), empty dates left out; bars show the **20 largest**, empty is its own bar. | An "Other" bar for the rest (adds a query and hides which ones), or all bars with scrolling. |
| N7 | Highlight rules: top/bottom (≥ 3 categories), biggest mover (≥ 10 %), stand-out periods (robust z > 3.5 **and** ≥ 25 % from the median). | Only top/bottom (too little), or plain z-scores (flags normal seasonality). AI-written text was out of scope. |
| N8 | Data-quality rules as listed in CLAUDE.md, fixed thresholds, not filtered. | Thresholds configurable per dashboard (more settings to explain), or quality on the filtered rows (changes as you click, confusing). |
| N9 | **Formats** `number` / `currency` (EUR) / `percent` per tile and chart; one `locale` per dashboard (nl-NL, en-GB, en-US, de-DE); formatting **hand-written** in Python and TS with shared test cases; short forms from 10.000 (`412k`, `1,2M`). | `Intl.NumberFormat` in the browser plus Babel in Python (a new dependency, and the two never quite agree), or a currency choice per tile (no need yet). |
| N10 | `auto` = **line over dates, bars otherwise**; the settings show what Auto picks; **Suggest** fills a first dashboard. | No auto (you always pick), or more chart types (pie, area, stacked) that are harder to read. |
| N11 | **One colour per chart** (blue, validated for colour-blindness and contrast in light and dark), values next to bars, ✓ plus a chip for the filter. Dashboard follows dark mode, the rest of the app stays light. | A colour per category (adds a legend, nothing to compare), or the whole app in dark mode (D36 says light). |
| N12 | Highlights carry a **rule tag** and a **Why?** with the numbers. | The rule only in a tooltip (hard to find, no touch support). |
| N13 | **Crossfilter:** a click filter applies everywhere except the chart it came from. | Filter that chart too (it collapses to one bar and you can't pick another). |
| N14 | **Tile states:** each tile shows Loading… / *No data for this filter* / *Couldn't load: …*; old numbers stay, dimmed, while loading. | Blank every tile with a spinner on each change (jumpy). |
| N15 | **`max_parallel` on the execution target** (DuckDB 4) and a thread pool; errors per tile (KPIs, charts, table); empty KPI values when no rows match. | A fixed pool size in the dashboard code (wrong for Databricks), or one combined query with GROUPING SETS (fewer queries, but one failure kills all tiles). **This changes the target interface (D8):** please confirm. |
| N16 | **Server cache** in memory: 64 answers, 10 min, keyed on the dashboard's upstream chain, filters, `overview` and the data files' times; failed tiles aren't kept. | Browser cache only (a second user or tab recalculates), or a disk/Parquet cache (planned for later phases). |
| N17 | **URL hash** with the saved workflow's name, the view and the dashboard. | The whole workflow in the URL (too long, includes unsaved edits), or only the view. |

Smaller choices: the palette group is called **Output** with a ▦ icon; the browser keeps 50
dashboard answers; the dashboard screen is loaded on first use (`React.lazy`, no new
dependency).

## Known issues and limits

- **Databricks not tried:** `PERCENTILE_CONT`, `DATE_TRUNC` and running queries in parallel
  are only tested on DuckDB. `max_parallel` and the 10-minute cache need a fresh look in
  Phase 3 (warehouse cost, data that changes without a file time).
- **Each answer still plans the workflow** before the cache lookup (about 0.1 s on the demo),
  so a cached answer takes about 0.1 s, not 0.
- **The server cache lives in the API process:** it's lost on restart and not shared between
  processes.
- **Text is English** whatever the locale: month labels ("Nov 2026"), highlight sentences and
  quality notes. Only the numbers follow the locale.
- **Currency is always EUR.**
- **Detail table columns** can only be picked in the YAML; the form has an on/off switch and
  the source.
- **The top bar stays light** in dark mode, next to the dark dashboard (D36 keeps the app
  light; only the dashboard follows the system).
- **Filter menus list at most 200 values** per column (the menu then says "Only the first 200 values are listed").
- **The dashboard chunk is 534 kB** (ECharts); the build still warns about chunks over 500 kB.
- **The URL only knows saved workflows.** Unsaved edits are lost on reload, same as before.
- **The 7 additions arrived after steps 1–3** (your message didn't reach me overnight); they
  were folded into steps 4–5 this morning, and steps 1–3 were adjusted where needed (formats,
  rule tags).
- `workflows/completed-by-region.yaml` is yours and uncommitted; I left it alone.

## Test results (last run)

| Check | Result |
| --- | --- |
| Backend `npm run test:api` (pytest) | **510 passed** |
| Frontend `npm run test:web` (Vitest) | **96 passed** (11 files) |
| Lint `npm run lint` (Ruff, oxlint, Prettier) | clean |
| Build `npm run build --prefix frontend` | OK (chunk-size warning, see above) |
| End to end `npm run e2e` (Edge) | **10 passed**, screenshots checked by eye |

Timing on the demo data (17,360 rows): first dashboard load **1.1 s** (1.7 s before parallel
queries), a filter change about **0.4 s**, a repeated request about **0.1 s**.
