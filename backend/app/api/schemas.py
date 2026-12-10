"""Response and request shapes of the API (also shown on the /docs page)."""

from __future__ import annotations

import base64
import datetime as dt
import math
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.engine.dashboard import DashboardData
from app.engine.planner import Plan
from app.engine.runner import OutputResult
from app.engine.workflow import Issue
from app.targets.base import Column, TableInfo


class ColumnOut(BaseModel):
    name: str
    type: str


class IssueOut(BaseModel):
    step: str | None
    message: str
    field: str | None = None


class ProfileOut(BaseModel):
    column: str
    non_empty: int
    empty: int
    distinct: int
    min: Any = None
    max: Any = None


class ResultOut(BaseModel):
    sql: str
    columns: list[ColumnOut] = Field(description="column types as reported by the target")
    rows: list[list[Any]] = Field(description="the first rows (at most the preview limit)")
    row_count: int | None = Field(description="total rows of this output")
    truncated: bool
    profile: list[ProfileOut]
    warnings: list[str] = Field(description="problems that didn't stop the run")
    error: str | None = None


class OutputOut(BaseModel):
    columns: list[ColumnOut] = Field(description="columns worked out by the planner")
    result: ResultOut | None = Field(None, description="only filled in by /api/run")


class StepOut(BaseModel):
    tool: str | None
    status: Literal["ok", "error", "blocked"]
    issues: list[IssueOut]
    outputs: dict[str, OutputOut]


class PlanOut(BaseModel):
    ok: bool
    issues: list[IssueOut] = Field(description="all issues: workflow-level and per step")
    steps: dict[str, StepOut]


class TableOut(BaseModel):
    name: str
    columns: list[ColumnOut]


class WorkflowSummary(BaseModel):
    name: str
    description: str | None = None
    error: str | None = None


class SavedOut(BaseModel):
    name: str
    file: str


def column_out(column: Column) -> ColumnOut:
    return ColumnOut(name=column.name, type=column.type)


def issue_out(issue: Issue) -> IssueOut:
    return IssueOut(step=issue.step, message=issue.message, field=issue.field)


def table_out(table: TableInfo) -> TableOut:
    return TableOut(name=table.name, columns=[column_out(c) for c in table.columns])


def plan_out(
    plan: Plan,
    results: dict[tuple[str, str], OutputResult] | None = None,
    extra_issues: list[Issue] | None = None,
) -> PlanOut:
    results = results or {}
    issues = [issue_out(i) for i in (extra_issues or []) + plan.issues]
    steps = {}
    for name, step in plan.steps.items():
        outputs = {
            port: OutputOut(
                columns=[column_out(c) for c in columns],
                result=_result_out(results[(name, port)]) if (name, port) in results else None,
            )
            for port, columns in step.outputs.items()
        }
        steps[name] = StepOut(
            tool=step.tool,
            status=step.status,
            issues=[issue_out(i) for i in step.issues],
            outputs=outputs,
        )
    return PlanOut(ok=plan.ok and not extra_issues, issues=issues, steps=steps)


def _result_out(result: OutputResult) -> ResultOut:
    return ResultOut(
        sql=result.sql,
        columns=[column_out(c) for c in result.columns],
        rows=[[json_value(v) for v in row] for row in result.rows],
        row_count=result.row_count,
        truncated=result.truncated,
        profile=[
            ProfileOut(
                column=p.column,
                non_empty=p.non_empty,
                empty=p.empty,
                distinct=p.distinct,
                min=json_value(p.min),
                max=json_value(p.max),
            )
            for p in result.profile
        ],
        warnings=result.warnings,
        error=result.error,
    )


def json_value(value: Any) -> Any:
    """A database value as JSON: decimals as numbers, dates and times as ISO text."""
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dt.date | dt.datetime | dt.time):
        return value.isoformat()
    if isinstance(value, dt.timedelta):
        return str(value)
    if isinstance(value, bytes):
        return base64.b64encode(value).decode("ascii")
    if isinstance(value, list | tuple):
        return [json_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): json_value(v) for k, v in value.items()}
    return str(value)


# ---------------------------------------------------------------- dashboard


class PeriodOut(BaseModel):
    column: str
    period: Literal["month", "quarter", "year"]
    start: dt.date = Field(description="first day of the latest complete period")
    end: dt.date = Field(description="first day after it")
    previous_start: dt.date
    label: str = Field(examples=["Nov 2026"])
    previous_label: str = Field(examples=["Oct 2026"])


class KpiOut(BaseModel):
    label: str
    function: str
    column: str
    format: Literal["number", "currency", "percent"]
    value: Any = Field(description="for all rows the filters let through")
    current: Any = Field(None, description="in the latest complete period (needs `date`)")
    previous: Any = Field(None, description="in the period before")
    change: float | None = Field(None, description="(current - previous) / |previous|")
    error: str | None = Field(None, description="this tile's query failed (the others are fine)")


class ChartOut(BaseModel):
    label: str
    type: Literal["bar", "line"]
    x: str
    x_type: str
    function: str
    column: str
    format: Literal["number", "currency", "percent"]
    points: list[tuple[Any, Any]] = Field(description="[x, y] pairs")
    total_categories: int | None = Field(None, description="bars: categories before the top 20")
    error: str | None = Field(None, description="this tile's query failed (the others are fine)")


class TableDataOut(BaseModel):
    columns: list[ColumnOut]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    error: str | None = Field(None, description="this tile's query failed (the others are fine)")


class FilterOptionsOut(BaseModel):
    column: str
    values: list[Any] = Field(description="the values to choose from; null = empty")
    more: bool = Field(description="there are more values than listed")


class ColumnQualityOut(BaseModel):
    column: str
    type: str
    empty: int = Field(description="empty (NULL) values")
    problems: list[str] = Field(description="other findings, as short sentences")


class QualityOut(BaseModel):
    source: str = Field(description="the input (step or step.port)")
    row_count: int
    duplicate_rows: int = Field(description="rows that repeat another row exactly")
    columns: list[ColumnQualityOut]


class HighlightOut(BaseModel):
    rule: Literal["top", "bottom", "mover", "stand_out"]
    why: str = Field(description="the rule that produced it, in words")
    text: str = Field(description="the sentence, with the numbers it is based on")


class DashboardOut(BaseModel):
    step: str
    title: str | None
    inputs: list[str]
    locale: str = Field(description="number format of the dashboard, e.g. nl-NL")
    period: PeriodOut | None
    kpis: list[KpiOut]
    charts: list[ChartOut]
    table: TableDataOut | None
    filter_options: list[FilterOptionsOut] = Field(description="only with `overview`")
    date_range: tuple[Any, Any] | None = Field(description="only with `overview`")
    highlights: list[HighlightOut] = Field(description="rule-based, for the current filters")
    quality: list[QualityOut] = Field(description="per input, not filtered; only with `overview`")


def dashboard_out(data: DashboardData) -> DashboardOut:
    period = data.period
    return DashboardOut(
        step=data.step,
        title=data.title,
        inputs=data.inputs,
        locale=data.locale,
        period=PeriodOut(**vars(period)) if period else None,
        kpis=[
            KpiOut(
                label=k.label,
                function=k.function,
                column=k.column,
                format=k.format,
                value=json_value(k.value),
                current=json_value(k.current),
                previous=json_value(k.previous),
                change=k.change,
                error=k.error,
            )
            for k in data.kpis
        ],
        charts=[
            ChartOut(
                label=c.label,
                type=c.type,
                x=c.x,
                x_type=c.x_type,
                function=c.function,
                column=c.column,
                format=c.format,
                total_categories=c.total_categories,
                points=[(json_value(x), json_value(y)) for x, y in c.points],
                error=c.error,
            )
            for c in data.charts
        ],
        table=TableDataOut(
            columns=[column_out(c) for c in data.table.columns],
            rows=[[json_value(v) for v in row] for row in data.table.rows],
            row_count=data.table.row_count,
            truncated=data.table.truncated,
            error=data.table.error,
        )
        if data.table
        else None,
        filter_options=[
            FilterOptionsOut(column=f.column, values=[json_value(v) for v in f.values], more=f.more)
            for f in data.filter_options
        ],
        date_range=(json_value(data.date_range[0]), json_value(data.date_range[1]))
        if data.date_range
        else None,
        highlights=[HighlightOut(**vars(h)) for h in data.highlights],
        quality=[
            QualityOut(
                source=q.source,
                row_count=q.row_count,
                duplicate_rows=q.duplicate_rows,
                columns=[ColumnQualityOut(**vars(c)) for c in q.columns],
            )
            for q in data.quality
        ],
    )


# ---------------------------------------------------------------- data quality


class AcceptOut(BaseModel):
    issue: str
    reason: str
    by: str | None = None
    date: str | None = None


class QualityIssueOut(BaseModel):
    id: str = Field(description="check:column(s), the same in every run (use it to accept)")
    kind: str
    dimension: Literal["completeness", "uniqueness", "validity", "consistency"]
    columns: list[str] = Field(description='"*" for checks on whole rows')
    severity: Literal["high", "medium", "low"]
    affected: int = Field(description="rows with this problem")
    rows: int
    share: float
    impact: int = Field(description="affected rows × 3 (high), 2 (medium) or 1 (low)")
    title: str
    explanation: str
    fix: dict[str, Any] | None = Field(description="a step config that fixes it (no input)")
    fix_note: str
    source_advice: str
    accepted: AcceptOut | None = Field(None, description="accepted as expected: not counted")


class QualityCheckOut(BaseModel):
    id: str
    kind: str
    dimension: str
    columns: list[str]
    affected: int
    status: Literal["passed", "issue", "not_reported"]
    note: str


class QualityCellOut(BaseModel):
    column: str
    dimension: str
    checked: bool
    affected: int
    share: float
    severity: Literal["high", "medium", "low"] | None
    accepted: bool


class DimensionOut(BaseModel):
    name: str
    checked: bool
    score: float | None
    band: Literal["good", "attention", "poor"] | None
    points: float = Field(description="of its most severe issue")
    worst: str | None
    affected_values: int
    checked_values: int
    issues: list[str]


class QualityReportOut(BaseModel):
    step: str
    source: str
    rows: int
    score: float
    band: Literal["good", "attention", "poor"]
    dimensions: list[DimensionOut]
    issues: list[QualityIssueOut]
    checks: list[QualityCheckOut]
    cells: list[QualityCellOut]
    unused_accepted: list[AcceptOut] = Field(description="acceptances that match no check")


class InputQualityOut(BaseModel):
    input: str = Field(description="as the dashboard names it")
    after: QualityReportOut = Field(description="the data the dashboard reads")
    before: QualityReportOut | None = Field(description="before the fix steps, if any")
    fixes: list[str] = Field(description="the fix steps, in order")


class DataQualityOut(BaseModel):
    step: str
    explanation: str
    points: dict[str, float]
    bands: dict[str, float]
    inputs: list[InputQualityOut]


class QualityRowsOut(BaseModel):
    columns: list[ColumnOut]
    rows: list[list[Any]]
    row_count: int
    truncated: bool


def quality_report_out(report: Any, accepts: dict[str, Any]) -> QualityReportOut:
    """``accepts``: issue id → the step's acceptance (from ``quality.accept``)."""

    def accept_out(issue_id: str) -> AcceptOut | None:
        a = accepts.get(issue_id)
        return AcceptOut(issue=a.issue, reason=a.reason, by=a.by, date=a.date) if a else None

    rows = report.rows
    return QualityReportOut(
        step=report.step,
        source=report.source,
        rows=rows,
        score=report.score,
        band=report.band,
        dimensions=[DimensionOut(**vars(d)) for d in report.dimensions],
        issues=[
            QualityIssueOut(
                id=i.id,
                kind=i.kind,
                dimension=i.dimension,
                columns=i.columns,
                severity=i.severity,
                affected=i.affected,
                rows=i.rows,
                share=i.share,
                impact=i.impact,
                title=i.title,
                explanation=i.explanation,
                fix=i.fix,
                fix_note=i.fix_note,
                source_advice=i.source_advice,
                accepted=accept_out(i.id) if i.id in report.accepted else None,
            )
            for i in report.issues
        ],
        checks=[QualityCheckOut(**vars(c)) for c in report.checks],
        cells=[
            QualityCellOut(
                column=c.column,
                dimension=c.dimension,
                checked=c.checked,
                affected=c.affected,
                share=c.affected / rows if rows else 0.0,
                severity=c.severity,
                accepted=c.accepted,
            )
            for c in report.cells
        ],
        unused_accepted=[a for i in report.unused_accepted if (a := accept_out(i))],
    )
