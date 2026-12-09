"""Response and request shapes of the API (also shown on the /docs page)."""

from __future__ import annotations

import base64
import datetime as dt
import math
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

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
        ],  # fmt: skip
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
