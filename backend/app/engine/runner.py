"""Runner: run a planned workflow's step outputs on an execution target.

For each requested output it runs two queries: the first rows (the preview) and a profile
(row count plus, per column, non-empty and distinct counts, min and max). Only aggregates and
the first rows come back; full results stay on the target.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.engine.compiler import (
    CompileError,
    compile_profile_query,
    compile_query,
    compile_warning_query,
)
from app.engine.planner import Plan, resolve_ref
from app.targets.base import Column, ExecutionTarget, QueryError


@dataclass
class ColumnProfile:
    column: str
    non_empty: int
    empty: int
    distinct: int
    min: Any = None
    max: Any = None


@dataclass
class OutputResult:
    sql: str
    columns: list[Column] = field(default_factory=list)  # types as reported by the target
    rows: list[tuple[Any, ...]] = field(default_factory=list)
    row_count: int | None = None
    truncated: bool = False
    profile: list[ColumnProfile] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None


def all_outputs(plan: Plan) -> list[tuple[str, str]]:
    """Every output (step, port) of every ok step, in run order."""
    return [(name, port) for name in plan.order for port in plan.steps[name].outputs]


def parse_refs(plan: Plan, refs: list[str]) -> list[tuple[str, str]]:
    """``step`` / ``step.port`` → (step, port). Raises CompileError for unknown ones."""
    tools = {n: s.tool for n, s in plan.steps.items() if s.tool}
    outputs = []
    for ref in refs:
        step = ref.partition(".")[0]
        if step not in tools:
            raise CompileError(f"unknown step {step!r}")
        if tools[step] == "dashboard":
            raise CompileError(f"step {step!r} is a dashboard: open it to see its data")
        key = resolve_ref(ref, tools)
        if plan.steps[step].status == "ok" and key[1] not in plan.steps[step].outputs:
            raise CompileError(f"step {step!r} has no output {key[1]!r}")
        if key not in outputs:
            outputs.append(key)
    return outputs


def run_outputs(
    plan: Plan,
    target: ExecutionTarget,
    outputs: list[tuple[str, str]],
    *,
    max_rows: int,
    timeout_s: float,
) -> dict[tuple[str, str], OutputResult]:
    results = {}
    warnings: dict[str, list[str]] = {}  # per step, computed once
    for step, port in outputs:
        ref = f"{step}.{port}"
        try:
            sql = compile_query(plan, ref, target.dialect)
        except CompileError as exc:
            results[(step, port)] = OutputResult(sql="", error=str(exc))
            continue
        result = OutputResult(sql=sql)
        results[(step, port)] = result
        try:
            preview = target.execute(
                compile_query(plan, ref, target.dialect, limit=max_rows + 1),
                max_rows + 1,
                timeout_s,
            )
            result.columns = preview.columns
            result.rows = preview.rows[:max_rows]
            result.truncated = len(preview.rows) > max_rows
            stats = target.execute(compile_profile_query(plan, ref, target.dialect), 1, timeout_s)
        except QueryError as exc:
            result.error = str(exc)
            continue
        try:
            if step not in warnings:
                warnings[step] = step_warnings(plan, target, step, timeout_s)
        except QueryError as exc:
            result.error = str(exc)
            continue
        result.warnings = warnings[step]
        values = stats.rows[0]
        result.row_count = values[0]
        for i, column in enumerate(plan.steps[step].outputs[port]):
            non_empty, distinct, low, high = values[1 + 4 * i : 5 + 4 * i]
            result.profile.append(
                ColumnProfile(
                    column.name, non_empty, result.row_count - non_empty, distinct, low, high
                )  # fmt: skip
            )
    return results


def step_warnings(plan: Plan, target: ExecutionTarget, step: str, timeout_s: float) -> list[str]:
    compiled = compile_warning_query(plan, step, target.dialect)
    if compiled is None:
        return []
    sql, messages = compiled
    counts = target.execute(sql, 1, timeout_s).rows[0]
    return [
        message.replace("{n}", f"{n:,} value" if n == 1 else f"{n:,} values").replace(
            "{verb}", "is" if n == 1 else "are"
        )
        for n, message in zip(counts, messages, strict=True)
        if n
    ]
