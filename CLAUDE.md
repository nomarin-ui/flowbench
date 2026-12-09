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

Tooling (package managers, linters, test runners) is recorded below once agreed.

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

## Scope

- Current phase: **Phase 0 (project setup)**.
- Do **not** start Phase 3 (Databricks, Entra ID) or anything later until explicitly told.

## Folder layout

_To be agreed in Phase 0 step 3._

## Commands

_To be filled in once tooling is agreed (install, run, test, lint)._
