"""Dashboard: an end point that shows KPI tiles, charts, a detail table, highlights and a
data-quality panel for one or more step outputs (its ``inputs``).

It has no output ports: nothing reads from it, and it is not part of a run. Its numbers come
from ``app.engine.dashboard``, which builds one aggregate query per tile or chart on top of the
inputs' queries. ``plan`` only checks the config against the input columns and resolves the
column names (case-insensitively), so the dashboard queries can use the exact names.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.engine.columns import ColumnError, resolve
from app.engine.tools.base import CompiledPort, PlanContext, Planned, ToolError, wrap
from app.engine.workflow import DashboardStep
from app.targets.base import Column, LogicalType

NUMBERS = {"integer", "decimal", "double", "unknown"}
DATES = {"date", "timestamp"}
_LABELS = {
    "sum": "total {}",
    "avg": "average {}",
    "min": "lowest {}",
    "max": "highest {}",
    "count": "count of {}",
    "count_distinct": "distinct {}",
}


@dataclass
class Measure:
    label: str
    function: str
    column: str  # exact name in the source
    source: int  # index into the dashboard's inputs
    format: str = "number"  # number, currency, percent


@dataclass
class Chart:
    measure: Measure
    type: str  # "bar" or "line" (auto resolved)
    x: str
    x_type: LogicalType


@dataclass
class DashboardPlan:
    inputs: list[list[Column]]
    locale: str
    period: str
    date: dict[int, str]  # input index → exact date column name (inputs that have it)
    filters: dict[str, dict[int, str]]  # filter name → input index → exact column name
    kpis: list[Measure] = field(default_factory=list)
    charts: list[Chart] = field(default_factory=list)
    table: tuple[int, list[str]] | None = None  # (input index, columns)


def default_label(function: str, column: str) -> str:
    return _LABELS[function].format(column)


def plan(step: DashboardStep, inputs: list[list[Column]], ctx: PlanContext) -> Planned:
    def source_index(ref: str | None) -> int:
        return 0 if ref is None else step.inputs.index(ref)

    def find(name: str, index: int, where: str) -> Column:
        try:
            return resolve(name, inputs[index])
        except ColumnError as exc:
            if len(inputs) > 1:
                exc = ColumnError(f"{exc} in input '{step.inputs[index]}'")
            raise wrap(exc, where) from exc

    date: dict[int, str] = {}
    if step.date is not None:
        for i, columns in enumerate(inputs):
            try:
                column = resolve(step.date.column, columns)
            except ColumnError:
                continue
            if column.type not in DATES | {"unknown"}:
                raise ToolError(
                    f"the date column '{column.name}' is {column.type}, not a date", "date.column"
                )
            date[i] = column.name
        if not date:
            find(step.date.column, 0, "date.column")  # raises with a suggestion

    filters: dict[str, dict[int, str]] = {}
    for n, name in enumerate(step.filters):
        found = {}
        for i, columns in enumerate(inputs):
            try:
                found[i] = resolve(name, columns).name
            except ColumnError:
                continue
        if not found:
            find(name, 0, f"filters.{n}")
        if name.lower() in (f.lower() for f in filters):
            raise ToolError(f"filter '{name}' is listed twice", f"filters.{n}")
        filters[name] = found

    def measure(spec, where: str) -> Measure:  # noqa: ANN001 (a DashboardKpi or DashboardChart)
        ((function, name),) = spec.measure.items()
        index = source_index(spec.source)
        column = find(name, index, f"{where}.measure")
        if function in ("sum", "avg") and column.type not in NUMBERS:
            raise ToolError(
                f"{function} needs a number column, but '{column.name}' is {column.type}",
                f"{where}.measure",
            )
        label = spec.label or default_label(function, column.name)
        return Measure(label, function, column.name, index, spec.format)

    period = step.date.period if step.date else "month"
    result = DashboardPlan(inputs, step.locale, period, date, filters)
    for i, kpi in enumerate(step.kpis):
        result.kpis.append(measure(kpi, f"kpis.{i}"))
    for i, chart in enumerate(step.charts):
        m = measure(chart, f"charts.{i}")
        x = find(chart.x, m.source, f"charts.{i}.x")
        kind = chart.type
        if kind == "auto":
            kind = "line" if x.type in DATES else "bar"
        result.charts.append(Chart(m, kind, x.name, x.type))
    if step.table is not None:
        index = source_index(step.table.source)
        names = step.table.columns or [c.name for c in inputs[index]]
        result.table = (index, [find(n, index, "table.columns").name for n in names])
    return Planned({}, {"dashboard": result})


def compile(step: DashboardStep, planned: Planned, sources: list) -> dict[str, CompiledPort]:
    return {}  # no outputs; see app.engine.dashboard
