"""Summarize: group rows and calculate measures per group (one row without ``group_by``).

``count`` counts non-empty values; ``count_distinct`` counts different non-empty values.
Rows with an empty (NULL) group value form their own group. The output is sorted by the
group columns (empty last), so previews are stable.
"""

from __future__ import annotations

from sqlglot import exp

from app.engine.columns import ColumnError, check_unique, quoted, resolve
from app.engine.tools.base import CompiledPort, PlanContext, Planned, ToolError, wrap
from app.engine.workflow import SummarizeStep
from app.targets.base import Column, LogicalType

_NUMBERS = {"integer", "decimal", "double", "unknown"}


def plan(step: SummarizeStep, inputs: list[list[Column]], ctx: PlanContext) -> Planned:
    columns = inputs[0]
    groups: list[Column] = []
    for name in step.group_by:
        column = _find(name, columns, "group_by")
        if column in groups:
            raise ToolError(f"column '{column.name}' is listed twice", "group_by")
        groups.append(column)

    measures = []  # (output name, function, input column)
    outputs = list(groups)
    for out, spec in step.measures.items():
        ((function, name),) = spec.items()
        field = f"measures.{out}"
        column = _find(name, columns, field)
        if function in ("sum", "avg") and column.type not in _NUMBERS:
            raise ToolError(
                f"{function} needs a number column, but '{column.name}' is {column.type}", field
            )
        measures.append((out, function, column.name))
        outputs.append(Column(out, _result_type(function, column.type)))
    try:
        check_unique(c.name for c in outputs)
    except ColumnError as exc:
        raise wrap(exc, "measures") from exc
    return Planned({"out": outputs}, {"groups": [g.name for g in groups], "measures": measures})


def compile(step: SummarizeStep, planned: Planned, sources: list) -> dict[str, CompiledPort]:
    groups = [quoted(g) for g in planned.state["groups"]]
    aggregates = [
        exp.alias_(_aggregate(function, quoted(name)), out, quoted=True)
        for out, function, name in planned.state["measures"]
    ]
    query = exp.select(*groups, *aggregates).from_(sources[0].copy())
    if not groups:
        return {"out": CompiledPort(query)}
    query = query.group_by(*(g.copy() for g in groups))
    # Sorted by the group columns, so the preview shows the same rows on every run.
    order = [exp.Ordered(this=g.copy(), desc=False, nulls_first=False) for g in groups]
    return {"out": CompiledPort(query, order=order)}


def _aggregate(function: str, column: exp.Column) -> exp.Expression:
    if function == "count_distinct":
        return exp.Count(this=exp.Distinct(expressions=[column]))
    return {
        "sum": exp.Sum, "avg": exp.Avg, "min": exp.Min, "max": exp.Max, "count": exp.Count,
    }[function](this=column)  # fmt: skip


def _result_type(function: str, input_type: LogicalType) -> LogicalType:
    if function in ("count", "count_distinct"):
        return "integer"
    if function == "avg":
        return "double" if input_type != "unknown" else "unknown"
    return input_type


def _find(name: str, columns: list[Column], field: str) -> Column:
    try:
        return resolve(name, columns)
    except ColumnError as exc:
        raise wrap(exc, field) from exc
