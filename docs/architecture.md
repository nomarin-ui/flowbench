# Flowbench: Alteryx-style analytics on Databricks, solution architecture

Dec 9, 2026 · @Nick · Draft for discussion. *Flowbench* is a working name.

## Summary

Flowbench is a browser-based, drag-and-drop data workflow tool in the spirit of Alteryx Designer, built for a company whose data already lives in **Azure Databricks**. A user picks **input** tables, builds a visual **workflow** of steps (filter, join, formula, summarise and so on), and gets an interactive **dashboard** as the output, all in one tool.

It is designed around the gaps Alteryx users complain about most: cost per seat, a Windows-only desktop app, processing data on the analyst's own laptop, weak built-in dashboards, and no native version control. The core design decision is that **Flowbench does not move data to the user's machine**. Each workflow is compiled to SQL and runs inside Databricks, where the data and the permissions already are. Small local previews and the demo dataset run on DuckDB.

## What Alteryx users are missing

Alteryx is well liked for ease of use and automation (G2 rating 4.6/5 from about 880 reviews), so these are gaps, not reasons it fails. They come from review sites, the Alteryx Community forums and competitor comparisons; competitor articles are marked as such.

| # | Gap | What users report |
| --- | --- | --- |
| 1 | **Price and per-seat licensing** | "Expensive" is the most-tagged con on G2 (88 reviews). Pricing is mostly quote-only; listed entry prices are about $3,000 per user per year, and per-seat costs grow faster than value as teams scale. |
| 2 | **Learning curve** | The second most-tagged con on G2 (80 reviews). Capterra reviewers say you have to master the tool to get full value, and call it clunky in places. |
| 3 | **Desktop-first, Windows-only** | Designer runs on Windows only; Mac users need a VM or a cloud product. Competitors describe desktop-first workflows as friction when the data platform is fully in the cloud. |
| 4 | **Performance on large data** | Alteryx is memory-intensive and runs on the analyst's machine. Community threads are full of slow workflows, "more than available physical memory" errors and advice to raise memory limits or batch data. Users on Databricks also ask about egress costs from pulling data out of the lake. |
| 5 | **Weak dashboards and reporting** | G2 scores Alteryx dashboards at about 7.0 against 9.1 for Tableau and Power BI. Most teams need a separate BI tool; community users say Alteryx would be more competitive with stronger built-in reporting and visualisation. |
| 6 | **No native version control or collaboration** | No out-of-the-box Git integration; versioning is proprietary and tied to Alteryx Server. Long-standing ideas ask for diffs, check-in/check-out and collaborative editing. Teams using Git hit problems with stored connection credentials and broken macro paths. |
| 7 | **Lock-in and cloud parity** | Workflows are proprietary .yxmd/.yxmc files, which makes migration harder. Some tools behave differently in Designer Cloud than on the desktop, and connections don't always carry over *(Dataiku, a competitor)*. |
| 8 | **Governance at scale** | Workflows are often owned by individuals on their own machines, so standardising and governing them across teams gets harder as usage grows *(Dataiku)*. |

## How Flowbench answers each gap

| Gap | Flowbench design decision |
| --- | --- |
| 1 Price | Built in-house on open-source parts; no per-seat licence. Compute is paid in Databricks, where the company already pays for it. |
| 2 Learning curve | Small, opinionated tool set; every step shows a plain-language description of what it did ("kept 41,203 of 52,880 rows where Region = North") and a data profile. Templates for common jobs. Optional assistant later (see roadmap). |
| 3 Desktop-only | Runs in any browser on any OS. Nothing to install for end users. |
| 4 Performance | **Pushdown execution**: the whole workflow is compiled to one SQL query and run on a Databricks SQL warehouse. Only previews (first rows) and dashboard aggregates come back. No egress of full tables. |
| 5 Dashboards | **Dashboard is a first-class output tool.** Connect any step to it and get KPI tiles, charts, tables and filters, with automatic highlights and a data-quality panel. Export to PDF or a shareable link. |
| 6 Version control | Workflows are **plain, readable YAML files** stored in Git. Visual diff between versions. **No secrets in workflow files**: connections are referenced by name, credentials live in Azure Key Vault or the user's own sign-in. |
| 7 Lock-in | Open file format, and any workflow can be **exported as SQL or a Databricks notebook**, so the logic is never trapped in the tool. |
| 8 Governance | Users sign in with Microsoft Entra ID and queries run **as that user**, so Unity Catalog permissions apply automatically. Run history and lineage (which tables fed which dashboard) are recorded. |

## Architecture overview

The user journey maps onto three screens: **Input** (browse Databricks catalogs or upload a file, see a profile of the data), **Workflow** (the canvas, with a preview grid under every step) and **Dashboard** (the output, interactive and shareable).

&#91;embedded content: Flowbench architecture · 4 layers, 2 execution targets\]

Each layer talks only to the one below it. The heavy work happens in Databricks under the user's own identity; DuckDB covers demo data and local files.

### Components

| Layer | Component | Responsibility | Technology |
| --- | --- | --- | --- |
| Front end | Canvas | Drag tools from a palette, connect them, configure in a side panel | React + TypeScript, React Flow |
| Front end | Results grid | Show the rows at any selected step, with a column profile | TanStack Table (virtualised) |
| Front end | Dashboard view | KPI tiles, charts, tables, filters, highlights | Apache ECharts or Vega-Lite |
| API | Workflow service | Save, load, validate, version workflows | Python, FastAPI |
| API | Catalog service | List catalogs, schemas, tables and columns from Unity Catalog | Databricks SDK |
| API | Run service | Start runs, stream progress, return previews and aggregates, keep run history | FastAPI + background workers |
| API | Dashboard service | Store dashboard layouts, render exports, share links | FastAPI, headless browser for PDF |
| Engine | Planner | Turn the workflow file into a validated graph (DAG), check types and column names step by step | Python |
| Engine | SQL compiler | Turn each tool into a SQL CTE and the whole graph into one query, in the right dialect | SQLGlot (DuckDB and Databricks dialects) |
| Engine | Python fallback | Run the few tools SQL can't express well (e.g. fuzzy matching) on small data | Polars |
| Execution | Local target | Previews of uploaded files, the demo dataset, offline development | DuckDB (in-process) |
| Execution | Databricks target | Full runs on company data | Databricks SQL warehouse via databricks-sql-connector |
| Storage | Metadata DB | Users, runs, dashboards, schedules | PostgreSQL (SQLite in local mode) |
| Storage | Workflow repository | Workflow YAML files with full history | Git (Azure DevOps or GitHub) |
| Storage | Result cache | Cached step previews and dashboard data | Parquet files |
| Platform | Identity and secrets | Sign-in, on-behalf-of tokens to Databricks, connection secrets | Microsoft Entra ID, Azure Key Vault |
| Platform | Hosting | One container image for app + API | Docker; locally `docker compose`, later Azure Container Apps on the company network |

### How a run works

1. The user clicks **Run**. The front end sends the workflow file to the Run service.
2. The Planner validates it and works out the output columns of every step, so errors show on the canvas before anything runs.
3. The SQL compiler turns each step into a CTE: Filter becomes `WHERE`, Summarize becomes `GROUP BY`, Join becomes `JOIN` and so on. The chain becomes one query.
4. The query runs on the chosen target: DuckDB for local and demo data, a Databricks SQL warehouse for company data, using the user's own token.
5. Each step's preview (first 1,000 rows plus a column profile) and each dashboard's aggregates come back and are cached. Full results stay in Databricks, or are written to a Delta table by an Output step.

### Workflow file format

Workflows are small, readable files that diff cleanly in Git and hold no credentials:

```yaml
name: revenue-by-region
version: 1                       # file format version; revisions come from Git
connection: databricks-sandbox   # name only, secret lives in Key Vault
steps:
  lines:     { tool: input,  table: demo.sales.order_lines }
  orders:    { tool: input,  table: demo.sales.orders }
  customers: { tool: input,  table: demo.sales.customers }
  with_order: { tool: join,  left: lines, right: orders, keys: [order_id] }
  joined:    { tool: join,   left: with_order, right: customers, keys: [customer_id] }
  revenue:   { tool: formula, input: joined, set: { revenue: "quantity * unit_price * (1 - discount)" } }
  this_year: { tool: filter, input: revenue, where: "order_date >= DATE '2026-01-01'" }
  by_region: { tool: summarize, input: this_year, group_by: [region], measures: { revenue: { sum: revenue } } }
  board:     { tool: dashboard, inputs: [this_year, by_region] }
```

Steps with more than one output are referenced as `step.port`, for example `this_year.false` or
`joined.left_unmatched`; a plain step name means the default output. The full schema is in
[workflow-format.md](workflow-format.md).

## Tool set for the first version

| Group | Tools |
| --- | --- |
| In / out | Input (Databricks table, CSV, Excel), Output (Delta table, CSV, Excel), Browse |
| Preparation | Select (rename, retype, drop), Filter (with true/false outputs), Formula, Sort, Sample, Unique, Data Cleansing |
| Join | Join (outputs `inner`, `left_unmatched`, `right_unmatched`, comparable to Alteryx's J, L, R), Union |
| Transform | Summarize, Cross Tab, Transpose |
| Output | Dashboard |

The formula language follows Alteryx's style so Alteryx users feel at home (`IF … THEN … ELSE … ENDIF`, `[Field]` references) and is translated to SQL by the compiler.

## The dashboard output

The Dashboard tool takes one or more step outputs and builds a page from them:

- **KPI tiles** with change against the previous period
- **Charts** chosen from the data's shape (time → line, category → bar), changeable by the user
- **Detail tables**, sortable and searchable
- **Global filters** (date range, region, product) and click-to-drill-down across all charts
- **Automatic highlights**: top and bottom performers, biggest movers and outliers, written as short sentences
- **Data-quality panel**: empty values, duplicates and odd values per column, so issues are caught before presenting
- **Sharing**: a link inside the company, PDF export, and later a scheduled refresh with email alerts on thresholds

## Demo data plan

The Databricks contents are not known yet, so the first versions use a **synthetic dataset** for a made-up retail company. It is generated by a Python script (Faker plus seeded random values, so it is the same every time) and can be loaded into DuckDB locally or as Delta tables into a sandbox schema in Databricks.

| Table | Contents | Approx. rows |
| --- | --- | --- |
| customers | id, name, segment, region, signup date | 5,000 |
| products | id, name, category, list price, cost | 300 |
| stores | id, city, region, channel (store / web) | 40 |
| orders | id, customer, store, order date, status | 120,000 |
| order\_lines | order, product, quantity, unit price, discount | 350,000 |
| returns | order line, return date, reason | 8,000 |
| campaigns | id, channel, start/end date, spend | 60 |

The generator adds realistic patterns (seasonality, a holiday peak, a struggling region, one campaign that works) so the dashboard has a story to tell, and a few deliberate data-quality problems (missing regions, duplicate customers, negative quantities, discounts above 100%, orders before the customer's signup) so the profiling features have something to find. Once the real Databricks tables are known, the demo workflows are repointed at them.

## Roadmap

| Phase | Delivers | Demo-able result |
| --- | --- | --- |
| 1 Local core | Canvas, 8 core tools, planner, SQL compiler, DuckDB target, preview grid, demo data generator | Build Input → Join → Filter → Summarize on demo data and see every step |
| 2 Dashboard | Dashboard tool, KPI tiles, charts, filters, highlights, data-quality panel | Input → Workflow → Dashboard, end to end |
| 3 Databricks | Entra ID sign-in, Unity Catalog browser, Databricks SQL target, Output to Delta | Same workflow on company data, running inside Databricks |
| 4 Team features | Git-backed versions and visual diff, run history, scheduled refresh, alerts, PDF export | A dashboard that refreshes every morning |
| 5 Extras | Export to SQL or notebook, more tools (Cross Tab, fuzzy match), optional assistant that suggests steps from a plain-language request, using a company-approved model only | Lock-in-free workflows and faster building |

Phases 1 and 2 need no company access at all, so they can start right away.

## Risks and open questions

- **IT approval**: confirm early that an internal tool may connect to Databricks, and whether it can be hosted on the company's Azure subscription.
- **Databricks access**: a SQL warehouse to run against, a sandbox schema for demo tables, and OAuth sign-in rather than personal access tokens.
- **Compute cost**: every run uses warehouse time. Previews should use row limits, and small warehouses should auto-stop.
- **Data protection**: no company data leaves Azure. Any AI feature must use a company-approved model endpoint.
- **Scope**: Alteryx has 300+ tools. Flowbench should stay small and finish each phase before adding tools.
- **Branding**: own name, icons and look. The tool recreates functionality, not Alteryx's assets.

## Sources

- [G2: Alteryx reviews, pros and cons](https://g2.com/products/alteryx/reviews?page=6) and [Alteryx vs Tableau comparison](https://www.g2.com/compare/alteryx-vs-tableau)
- [Capterra: Alteryx Designer reviews](https://www.capterra.com/p/145696/Alteryx-Designer/reviews/?page=2)
- [Pecan: Alteryx alternatives (Windows-only, pricing)](https://www.pecan.ai/blog/best-alteryx-alternatives/)
- [Domo: Alteryx alternatives (licensing, cloud gaps)](https://www.domo.com/learn/article/alteryx-alternatives)
- [Dataiku: Alteryx alternatives (competitor view)](https://www.dataiku.com/stories/blog/alteryx-data-analytics-alternatives)
- [Alteryx Community: large dataset performance](https://community.alteryx.com/t5/Alteryx-Designer-Desktop-Discussions/Advice-Needed-Best-Practices-for-Optimizing-Large-Dataset/m-p/1335955)
- [Alteryx Community: Databricks connection and egress](https://community.alteryx.com/discussion/650758/understanding-the-databricks-connection-in-alteryx)
- [Alteryx Community: Git and version control](https://community.alteryx.com/t5/Alteryx-Server-Discussions/Version-control-system-for-Alteryx/m-p/4868/highlight/true) and [collaborative editing idea](https://community.alteryx.com/t5/Alteryx-Server-Ideas/Collaborative-workflow-editing-tracking-and-version-control/idc-p/745007)
- [Alteryx Community: built-in visualisation](https://community.alteryx.com/discussion/1254528/how-to-create-data-visualization-with-alteryx)
