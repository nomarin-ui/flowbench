"""API routes: tables, uploads, validate, run, dashboard and workflow files."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.api.schemas import (
    DashboardOut,
    DataQualityOut,
    InputQualityOut,
    PlanOut,
    QualityReportOut,
    QualityRowsOut,
    SavedOut,
    TableOut,
    WorkflowSummary,
    column_out,
    dashboard_out,
    json_value,
    plan_out,
    quality_report_out,
    table_out,
)
from app.engine.compiler import CompileError
from app.engine.dashboard import DashboardError, Filters, dashboard_data, dashboard_plan
from app.engine.planner import Plan, plan_workflow
from app.engine.quality import (
    ATTENTION,
    EXPLANATION,
    GOOD,
    POINTS,
    InputQuality,
    affected_rows,
    dashboard_quality,
)
from app.engine.runner import all_outputs, parse_refs, run_outputs
from app.engine.tools.base import PlanContext
from app.engine.workflow import (
    Issue,
    Workflow,
    WorkflowFormatError,
    load_workflow_file,
    save_workflow_file,
    split_ref,
    step_inputs,
    workflow_from_data,
    workflow_path,
)
from app.settings import Settings
from app.targets.base import ExecutionTarget, QueryError, TableInfo, TableNotFoundError
from app.targets.duckdb_target import DuckDBTarget
from app.uploads import UploadError, exists_error, import_csv, table_exists, table_name_for

EXAMPLE_WORKFLOW: dict[str, Any] = {
    "name": "revenue-by-region",
    "version": 1,
    "connection": "local",
    "steps": {
        "lines": {"tool": "input", "table": "demo.sales.order_lines"},
        "orders": {"tool": "input", "table": "demo.sales.orders"},
        "customers": {"tool": "input", "table": "demo.sales.customers"},
        "with_order": {"tool": "join", "left": "lines", "right": "orders", "keys": ["order_id"]},
        "with_cust": {
            "tool": "join",
            "left": "with_order",
            "right": "customers",
            "keys": ["customer_id"],
        },
        "revenue": {
            "tool": "formula",
            "input": "with_cust",
            "set": {"revenue": "quantity * unit_price * (1 - discount)"},
        },
        "this_year": {
            "tool": "filter",
            "input": "revenue",
            "where": "order_date >= DATE '2026-01-01'",
        },
        "by_region": {
            "tool": "summarize",
            "input": "this_year",
            "group_by": ["region"],
            "measures": {"revenue": {"sum": "revenue"}, "orders": {"count_distinct": "order_id"}},
        },
        "ranked": {"tool": "sort", "input": "by_region", "by": {"revenue": "desc"}},
    },
}

WorkflowBody = Annotated[
    dict[str, Any],
    Body(description="A workflow, same structure as the YAML file", examples=[EXAMPLE_WORKFLOW]),
]


class RunRequest(BaseModel):
    workflow: dict[str, Any] = Field(examples=[EXAMPLE_WORKFLOW])
    steps: list[str] | None = Field(
        None,
        description="Outputs to run, as `step` or `step.port`. Leave out to run everything.",
        examples=[["by_region", "this_year.false"]],
    )


class ResultCache:
    """Recent answers (dashboard, data quality), so going back to an earlier filter is instant.

    Keyed on the dashboard step and the steps feeding it (not the layout or other steps), the
    filters, ``overview`` and the data's version. Answers with a failed tile are not kept, and
    nothing is kept longer than ``ttl_s`` (data on a remote target can change without notice).
    """

    def __init__(self, size: int = 64, ttl_s: float = 600) -> None:
        self.size, self.ttl_s = size, ttl_s
        self._items: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> Any:
        with self._lock:
            item = self._items.get(key)
            if item is None or time.monotonic() - item[0] > self.ttl_s:
                self._items.pop(key, None)
                return None
            self._items.move_to_end(key)
            return item[1]

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            self._items[key] = (time.monotonic(), value)
            self._items.move_to_end(key)
            while len(self._items) > self.size:
                self._items.popitem(last=False)


DashboardCache = ResultCache


def upstream_chain(plan: Plan, step: str) -> list[str]:
    """``step`` and every step it reads from, directly or not."""
    seen: list[str] = []
    todo = [step]
    while todo:
        name = todo.pop()
        if name in seen or name not in plan.checked.steps:
            continue
        seen.append(name)
        todo += [split_ref(ref)[0] for ref in step_inputs(plan.checked.steps[name])]
    return sorted(seen)


def has_failed_tile(data: DashboardOut) -> bool:
    tiles: list[Any] = [*data.kpis, *data.charts, *([data.table] if data.table else [])]
    return any(t.error for t in tiles)


class DashboardRequest(BaseModel):
    workflow: dict[str, Any] = Field(examples=[EXAMPLE_WORKFLOW])
    step: str = Field(description="The dashboard step", examples=["board"])
    filters: dict[str, list[Any]] = Field(
        default_factory=dict,
        description="Column → values to keep (null = empty). Applies to every input that "
        "has the column.",
        examples=[{"region": ["North", "South"]}],
    )
    date_from: dt.date | None = Field(None, description="Keep rows on or after this day")
    date_to: dt.date | None = Field(None, description="Keep rows on or before this day")
    overview: bool = Field(
        True,
        description="Also return what doesn't depend on the filters (filter lists, date "
        "range). Leave it off when only the filters changed.",
    )


class QualityRequest(BaseModel):
    workflow: dict[str, Any] = Field(examples=[EXAMPLE_WORKFLOW])
    step: str = Field(description="The dashboard step whose inputs are checked")


class QualityRowsRequest(QualityRequest):
    input: str = Field(description="One of the dashboard's inputs, as the dashboard names it")
    before: bool = Field(False, description="Rows of the step its fix steps fix")
    issues: list[str] = Field(min_length=1, description="Issue ids: rows with any of them")
    limit: int | None = Field(None, ge=1, description="At most this many rows (default 1,000)")


def create_router(settings: Settings) -> APIRouter:
    router = APIRouter(prefix="/api")
    dashboard_cache = ResultCache()
    quality_cache = ResultCache(size=16)

    def data_version() -> list[int]:
        files = (settings.demo_db, settings.uploads_db)
        return [f.stat().st_mtime_ns if f.exists() else 0 for f in files]

    targets: dict[str, ExecutionTarget] = {
        "local": DuckDBTarget({"demo": settings.demo_db, "uploads": settings.uploads_db}),
    }

    def plan_for(workflow: Workflow) -> tuple[Plan, list[Issue], ExecutionTarget | None]:
        target = targets.get(workflow.connection)
        if target is None:
            known = ", ".join(targets)
            issue = Issue(None, f"unknown connection {workflow.connection!r} (available: {known})")

            def no_tables(name: str) -> TableInfo:
                raise TableNotFoundError(f"connection {workflow.connection!r} is unknown")

            return plan_workflow(workflow, PlanContext(no_tables)), [issue], None
        return plan_workflow(workflow, PlanContext(target.describe_table)), [], target

    @router.get("/health")
    def health() -> dict[str, str]:
        """Liveness check."""
        return {"status": "ok"}

    @router.get("/tables")
    def tables() -> list[TableOut]:
        """Tables that Input steps can read (demo data and uploaded CSVs)."""
        return [table_out(t) for t in targets["local"].list_tables()]

    @router.post("/uploads", status_code=201)
    async def upload(
        request: Request,
        filename: Annotated[str, Query(description="Original file name, e.g. sales.csv")],
    ) -> TableOut:
        """Upload a CSV as the raw request body. It becomes the table
        `uploads.main.<name>`, with the name made from the file name. Max 100 MB; an existing
        table is never replaced."""
        try:
            table = table_name_for(filename)
            if table_exists(settings.uploads_db, table):
                raise exists_error(table)
            declared = request.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > settings.max_upload_bytes:
                raise _too_large(settings)
            settings.data_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=settings.data_dir) as tmp:
                csv_path = Path(tmp) / "upload.csv"
                size = 0
                with csv_path.open("wb") as f:
                    async for chunk in request.stream():
                        size += len(chunk)
                        if size > settings.max_upload_bytes:
                            raise _too_large(settings)
                        f.write(chunk)
                if size == 0:
                    raise UploadError(400, "the file is empty")
                info = await run_in_threadpool(import_csv, settings.uploads_db, csv_path, table)
        except UploadError as exc:
            raise HTTPException(exc.status_code, exc.message) from exc
        return table_out(info)

    @router.post("/validate")
    def validate(workflow: WorkflowBody) -> PlanOut:
        """Check a workflow without running it: every step's status, issues and output
        columns."""
        parsed = _parse(workflow)
        plan, extra, _ = plan_for(parsed)
        return plan_out(plan, extra_issues=extra)

    @router.post("/run")
    def run(request: RunRequest) -> PlanOut:
        """Run a workflow (or only the outputs in `steps`) and return, per output, the first
        rows, the total row count, a column profile and warnings. Same shape as /api/validate,
        with `result` filled in for the outputs that ran. Without `steps` the whole workflow
        must be free of problems; with `steps`, each output runs if its own upstream chain is
        fine (others get an error in their result)."""
        parsed = _parse(request.workflow)
        plan, extra, target = plan_for(parsed)
        full_run = request.steps is None
        if extra or target is None or (full_run and not plan.ok):
            issue = Issue(None, "fix the problems in the workflow before running it")
            return plan_out(plan, extra_issues=[*extra, issue])
        try:
            outputs = (
                all_outputs(plan) if request.steps is None else parse_refs(plan, request.steps)
            )
        except CompileError as exc:
            raise HTTPException(422, {"issues": [{"step": None, "message": str(exc)}]}) from exc
        results = run_outputs(
            plan,
            target,
            outputs,
            max_rows=settings.preview_rows,
            timeout_s=settings.query_timeout_s,
        )
        return plan_out(plan, results)

    @router.post("/dashboard")
    def dashboard(request: DashboardRequest) -> DashboardOut:
        """The numbers of a dashboard step for the given filters: KPI tiles (with the change
        against the previous period when the dashboard has a date column), chart points and
        the detail table. Calculated where the data lives; only aggregates come back."""
        parsed = _parse(request.workflow)
        plan, extra, target = plan_for(parsed)
        if extra or target is None:
            raise HTTPException(422, {"issues": [issue_out_dict(i) for i in extra]})
        filters = Filters(request.filters, request.date_from, request.date_to)
        chain = {name: parsed.steps[name] for name in upstream_chain(plan, request.step)}
        key = hashlib.sha256(
            json.dumps(
                [
                    parsed.connection,
                    chain,
                    request.step,
                    sorted(request.filters.items()),
                    request.date_from,
                    request.date_to,
                    request.overview,
                    data_version(),
                ],
                sort_keys=True,
                default=str,
            ).encode()
        ).hexdigest()
        cached = dashboard_cache.get(key)
        if cached is not None:
            return cached
        try:
            data = dashboard_data(
                plan,
                request.step,
                target,
                filters,
                overview=request.overview,
                max_rows=settings.preview_rows,
                timeout_s=settings.query_timeout_s,
            )
        except DashboardError as exc:
            raise HTTPException(
                422, {"issues": [{"step": request.step, "message": str(exc)}]}
            ) from exc
        except QueryError as exc:
            raise HTTPException(500, f"the dashboard query failed: {exc}") from exc
        answer = dashboard_out(data)
        if not has_failed_tile(answer):
            dashboard_cache.put(key, answer)
        return answer

    def quality_of(request: QualityRequest) -> tuple[Plan, list[InputQuality]]:
        """The (cached) data quality of a dashboard's inputs."""
        parsed = _parse(request.workflow)
        plan, extra, target = plan_for(parsed)
        if extra or target is None:
            raise HTTPException(422, {"issues": [issue_out_dict(i) for i in extra]})
        try:
            dashboard_plan(plan, request.step)
        except DashboardError as exc:
            raise HTTPException(
                422, {"issues": [{"step": request.step, "message": str(exc)}]}
            ) from exc
        chain = {name: parsed.steps[name] for name in upstream_chain(plan, request.step)}
        key = hashlib.sha256(
            json.dumps(
                [parsed.connection, chain, request.step, data_version(), dt.date.today()],
                sort_keys=True,
                default=str,
            ).encode()
        ).hexdigest()
        cached = quality_cache.get(key)
        if cached is None:
            try:
                cached = dashboard_quality(
                    plan, request.step, target, timeout_s=settings.query_timeout_s
                )
            except QueryError as exc:
                raise HTTPException(500, f"the data-quality query failed: {exc}") from exc
            quality_cache.put(key, cached)
        return plan, cached

    @router.post("/quality")
    def quality(request: QualityRequest) -> DataQualityOut:
        """Data quality of a dashboard's inputs: a score per input and dimension, the checks
        that ran, a heat map (column × dimension) and the issues by impact, each with a fix
        step and advice for the data owner. An input made of fix steps (``fixes:``) also has
        its score before the fixes. Calculated where the data lives, not filtered."""
        plan, inputs = quality_of(request)

        def out(report: Any) -> QualityReportOut:
            settings_ = getattr(plan.checked.steps.get(report.step), "quality", None)
            accepts = {a.issue: a for a in settings_.accept} if settings_ else {}
            return quality_report_out(report, accepts)

        return DataQualityOut(
            step=request.step,
            explanation=EXPLANATION,
            points=dict(POINTS),
            bands={"good": GOOD, "attention": ATTENTION},
            inputs=[
                InputQualityOut(
                    input=i.input,
                    after=out(i.after),
                    before=out(i.before) if i.before else None,
                    fixes=i.fixes,
                )
                for i in inputs
            ],
        )

    @router.post("/quality/rows")
    def quality_rows(request: QualityRowsRequest) -> QualityRowsOut:
        """The rows with any of the given issues (e.g. a heat-map cell), first rows by id."""
        _, inputs = quality_of(request)
        found = next((i for i in inputs if i.input == request.input), None)
        if found is None:
            raise HTTPException(
                422,
                {
                    "issues": [
                        {
                            "step": request.step,
                            "message": f"{request.input!r} is not an input of {request.step!r}",
                        }
                    ]
                },
            )
        report = found.before if request.before else found.after
        if report is None:
            raise HTTPException(
                422,
                {
                    "issues": [
                        {"step": request.step, "message": f"{request.input!r} has no fix steps"}
                    ]
                },
            )
        by_id = {i.id: i for i in report.issues}
        unknown = [i for i in request.issues if i not in by_id]
        if unknown:
            raise HTTPException(
                422,
                {
                    "issues": [
                        {"step": report.step, "message": f"no such issue: {', '.join(unknown)}"}
                    ]
                },
            )
        limit = min(request.limit or settings.preview_rows, settings.preview_rows)
        try:
            columns, rows, count = affected_rows(
                found.profiles[report.step], [by_id[i] for i in request.issues], limit
            )
        except QueryError as exc:
            raise HTTPException(500, f"the query failed: {exc}") from exc
        return QualityRowsOut(
            columns=[column_out(c) for c in columns],
            rows=[[json_value(v) for v in row] for row in rows],
            row_count=count,
            truncated=count > len(rows),
        )

    @router.get("/workflows")
    def list_workflows() -> list[WorkflowSummary]:
        """Workflow files in the workflows folder."""
        if not settings.workflows_dir.exists():
            return []
        summaries = []
        for path in sorted(settings.workflows_dir.glob("*.yaml")):
            try:
                workflow = load_workflow_file(settings.workflows_dir, path.stem)
                summaries.append(
                    WorkflowSummary(name=workflow.name, description=workflow.description)
                )
            except (WorkflowFormatError, OSError) as exc:
                summaries.append(WorkflowSummary(name=path.stem, error=str(exc)))
        return summaries

    @router.get("/workflows/{name}")
    def get_workflow(name: str) -> dict[str, Any]:
        """Load a workflow file, as JSON in the same structure as the YAML."""
        try:
            path = workflow_path(settings.workflows_dir, name)
            if not path.exists():
                raise HTTPException(404, f"no workflow named {name!r}")
            workflow = load_workflow_file(settings.workflows_dir, name)
        except WorkflowFormatError as exc:
            raise _format_error(exc) from exc
        return workflow.model_dump(exclude_none=True)

    @router.put("/workflows/{name}")
    def save_workflow(name: str, workflow: WorkflowBody) -> SavedOut:
        """Save a workflow file (replacing the previous version). Workflows with broken
        steps can be saved; they just can't run."""
        parsed = _parse(workflow)
        if parsed.name != name:
            raise HTTPException(
                422,
                {
                    "issues": [
                        {
                            "step": None,
                            "message": f"the workflow is named {parsed.name!r}, not {name!r}",
                        }
                    ]
                },
            )
        try:
            path = save_workflow_file(settings.workflows_dir, parsed)
        except WorkflowFormatError as exc:
            raise _format_error(exc) from exc
        return SavedOut(name=name, file=path.name)

    return router


def _parse(data: dict[str, Any]) -> Workflow:
    try:
        return workflow_from_data(data)
    except WorkflowFormatError as exc:
        raise _format_error(exc) from exc


def issue_out_dict(issue: Issue) -> dict[str, Any]:
    return {"step": issue.step, "message": issue.message, "field": issue.field}


def _format_error(exc: WorkflowFormatError) -> HTTPException:
    issues = [{"step": i.step, "message": i.message, "field": i.field} for i in exc.issues]
    return HTTPException(422, {"issues": issues})


def _too_large(settings: Settings) -> UploadError:
    mb = settings.max_upload_bytes / (1024 * 1024)
    return UploadError(413, f"the file is larger than {mb:g} MB")
