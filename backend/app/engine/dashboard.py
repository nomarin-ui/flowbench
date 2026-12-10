"""Dashboard data: the numbers behind a dashboard step, calculated where the data lives.

Every tile, chart and the detail table is one aggregate query on top of the query of the input
it reads from (the same CTE chain as a step preview), with the dashboard's filters applied as a
WHERE clause. Only aggregates and at most ``max_rows`` table rows come back.

Periods: with a ``date`` set, each KPI shows its value for the **latest complete period** and
the change against the period before. The latest complete period is the period containing the
"as of" day (the end of the date-range filter, otherwise the latest date in the data) if that
day is the period's last day, otherwise the period before it.
"""

from __future__ import annotations

import datetime as dt
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from sqlglot import exp

from app.engine.columns import ColumnError, quoted, resolve
from app.engine.compiler import build_query
from app.engine.planner import Plan
from app.engine.tools.dashboard_tool import DATES, Chart, DashboardPlan, Measure
from app.engine.tools.summarize_tool import _aggregate
from app.targets.base import Column, ExecutionTarget, QueryError

MAX_BARS = 20
MAX_POINTS = 1000
MAX_FILTER_VALUES = 200


class DashboardError(ValueError):
    """The dashboard can't be shown (unknown step, a problem upstream, a bad filter)."""


@dataclass
class Filters:
    values: dict[str, list[Any]] = field(default_factory=dict)  # column → allowed values
    date_from: dt.date | None = None
    date_to: dt.date | None = None


@dataclass
class Period:
    column: str
    period: str  # month, quarter, year
    start: dt.date  # of the latest complete period
    end: dt.date  # exclusive
    previous_start: dt.date
    label: str
    previous_label: str


@dataclass
class Kpi:
    label: str
    function: str
    column: str
    format: str
    value: Any = None  # for everything the filters let through
    current: Any = None  # latest complete period (None without a date)
    previous: Any = None
    change: float | None = None  # (current - previous) / |previous|
    error: str | None = None  # this tile's query failed; the others still show


@dataclass
class ChartData:
    label: str
    type: str
    x: str
    x_type: str
    function: str
    column: str
    format: str
    points: list[tuple[Any, Any]] = field(default_factory=list)
    total_categories: int | None = None  # bars: categories before keeping the top MAX_BARS
    error: str | None = None


@dataclass
class TableData:
    columns: list[Column]
    rows: list[tuple[Any, ...]]
    row_count: int
    truncated: bool
    error: str | None = None


@dataclass
class FilterOptions:
    column: str
    values: list[Any]
    more: bool  # more than MAX_FILTER_VALUES values


@dataclass
class DashboardData:
    step: str
    title: str | None
    inputs: list[str]
    locale: str = "nl-NL"
    period: Period | None = None
    kpis: list[Kpi] = field(default_factory=list)
    charts: list[ChartData] = field(default_factory=list)
    table: TableData | None = None
    filter_options: list[FilterOptions] = field(default_factory=list)
    date_range: tuple[Any, Any] | None = None
    highlights: list[Any] = field(default_factory=list)  # insights.Highlight
    quality: list[Any] = field(default_factory=list)


class Sources:
    """Builds queries over the dashboard's inputs, with the filters applied."""

    def __init__(self, plan: Plan, step: str, dash: DashboardPlan, target: ExecutionTarget,
                 filters: Filters, timeout_s: float) -> None:  # fmt: skip
        self.plan, self.step, self.dash, self.target = plan, step, dash, target
        self.filters, self.timeout_s = filters, timeout_s
        self.refs = [f"{s}.{p}" for s, p in plan.steps[step].inputs]
        self.names = list(plan.checked.steps[step].inputs)  # as written in the workflow
        for name in filters.values:
            if not any(self.column(i, name) for i in range(len(self.refs))):
                raise DashboardError(f"can't filter on '{name}': no input has that column")

    def column(self, index: int, name: str) -> str | None:
        try:
            return resolve(name, self.dash.inputs[index]).name
        except ColumnError:
            return None

    def where(
        self, index: int, *, filtered: bool = True, skip: str | None = None
    ) -> list[exp.Expression]:
        """The filter conditions for one input; ``skip`` leaves out the filter on that column
        (a chart keeps showing every bar of its own column, the chosen ones marked)."""
        if not filtered:
            return []
        conditions: list[exp.Expression] = []
        for name, values in self.filters.values.items():
            column = self.column(index, name)
            if column is None or (skip is not None and column == skip):
                continue
            known = [v for v in values if v is not None]
            options: list[exp.Expression] = []
            if known:
                options.append(quoted(column).isin(*(exp.convert(v) for v in known)))
            if len(known) < len(values):
                options.append(exp.Is(this=quoted(column), expression=exp.Null()))
            conditions.append(exp.or_(*options) if options else exp.false())
        date = self.dash.date.get(index)
        if date is not None and self.filters.date_from is not None:
            conditions.append(as_date(quoted(date)) >= date_literal(self.filters.date_from))
        if date is not None and self.filters.date_to is not None:
            conditions.append(as_date(quoted(date)) <= date_literal(self.filters.date_to))
        return conditions

    def query(
        self,
        index: int,
        projections: list[exp.Expression],
        *,
        where: list[exp.Expression] | None = None,
        filtered: bool = True,
        skip: str | None = None,
        group: list[exp.Expression] | None = None,
        order: list[exp.Expression] | None = None,
        limit: int | None = None,
    ) -> exp.Select:
        base = build_query(self.plan, self.refs[index])
        ctes = base.args.get("with")
        base.set("with", None)
        base.set("order", None)
        query = exp.select(*projections).from_(base.subquery("_src"))
        conditions = self.where(index, filtered=filtered, skip=skip) + (where or [])
        if conditions:
            query = query.where(exp.and_(*conditions))
        if group:
            query = query.group_by(*group)
        if order:
            query = query.order_by(*order)
        if limit is not None:
            query = query.limit(limit)
        query.set("with", ctes)
        return query

    def run(self, query: exp.Select, max_rows: int = 1) -> list[tuple[Any, ...]]:
        return self.target.execute(query.sql(dialect=self.target.dialect), max_rows,
                                   self.timeout_s).rows  # fmt: skip

    def run_one(self, query: exp.Select) -> tuple[Any, ...]:
        return self.run(query)[0]


def dashboard_plan(plan: Plan, step: str) -> DashboardPlan:
    step_plan = plan.steps.get(step)
    if step_plan is None:
        raise DashboardError(f"unknown step {step!r}")
    if step_plan.tool != "dashboard":
        raise DashboardError(f"step {step!r} is not a dashboard")
    if step_plan.status == "error":
        raise DashboardError(f"fix the problems in {step!r} first")
    if step_plan.status != "ok" or step_plan.planned is None:
        raise DashboardError(f"a step before {step!r} has a problem; fix that first")
    return step_plan.planned.state["dashboard"]


def dashboard_data(
    plan: Plan,
    step: str,
    target: ExecutionTarget,
    filters: Filters,
    *,
    overview: bool,
    max_rows: int,
    timeout_s: float,
) -> DashboardData:
    """Everything the dashboard shows for these filters. ``overview`` adds what doesn't depend
    on the filters: filter lists, the date range and the data-quality panel.

    The tile, chart, table and overview queries run side by side, up to the target's
    ``max_parallel``. A failing KPI, chart or table query is reported on that tile only."""
    from app.engine.insights import chart_highlights, quality_of  # uses this module's helpers

    dash = dashboard_plan(plan, step)
    config = plan.checked.steps[step]
    sources = Sources(plan, step, dash, target, filters, timeout_s)
    data = DashboardData(step, getattr(config, "title", None), sources.names, dash.locale)
    with ThreadPoolExecutor(max(1, getattr(target, "max_parallel", 1))) as pool:
        data.period = latest_period(sources)  # the KPIs and highlights need it
        data.kpis = [Kpi(m.label, m.function, m.column, m.format) for m in dash.kpis]
        kpi_jobs = [
            pool.submit(kpi_group, sources, data.period, index, data.kpis)
            for index in sorted({m.source for m in dash.kpis})
        ]
        chart_jobs = [pool.submit(chart_data, sources, chart) for chart in dash.charts]
        table_job = (
            pool.submit(table_data, sources, *dash.table, max_rows=max_rows)
            if dash.table is not None else None
        )  # fmt: skip
        if overview:
            option_jobs = [pool.submit(filter_options, sources, name) for name in dash.filters]
            range_job = pool.submit(date_range, sources)
            today = dt.date.today()
            quality_jobs = [
                pool.submit(quality_of, sources, index, today) for index in range(len(sources.refs))
            ]  # fmt: skip
        for job in kpi_jobs:
            job.result()
        data.charts = [
            or_error(job, lambda e, c=chart: failed_chart(c, e))
            for job, chart in zip(chart_jobs, dash.charts, strict=True)
        ]
        highlight_jobs = [
            pool.submit(chart_highlights, sources, chart_plan, chart, data.period)
            for chart_plan, chart in zip(dash.charts, data.charts, strict=True)
        ]
        if table_job is not None:
            types = {c.name: c for c in dash.inputs[dash.table[0]]}
            columns = [types[name] for name in dash.table[1]]
            data.table = or_error(table_job, lambda e: TableData(columns, [], 0, False, e))
        data.highlights = [h for job in highlight_jobs for h in job.result()]
        if overview:
            data.filter_options = [job.result() for job in option_jobs]
            data.date_range = range_job.result()
            data.quality = [job.result() for job in quality_jobs]
    return data


def or_error(job: Future, failed: Any) -> Any:
    """The job's result; if its query failed, ``failed(message)`` instead."""
    try:
        return job.result()
    except QueryError as exc:
        return failed(str(exc))


def failed_chart(chart: Chart, error: str) -> ChartData:
    m = chart.measure
    return ChartData(m.label, chart.type, chart.x, chart.x_type, m.function, m.column,
                     m.format, error=error)  # fmt: skip


# ---------------------------------------------------------------- periods


def as_date(column: exp.Expression) -> exp.Expression:
    return exp.cast(column, exp.DataType.build("date"))


def date_literal(day: dt.date) -> exp.Expression:
    return exp.cast(exp.Literal.string(day.isoformat()), exp.DataType.build("date"))


def period_start(day: dt.date, period: str) -> dt.date:
    if period == "year":
        return dt.date(day.year, 1, 1)
    if period == "quarter":
        return dt.date(day.year, 3 * ((day.month - 1) // 3) + 1, 1)
    return dt.date(day.year, day.month, 1)


def add_periods(start: dt.date, period: str, n: int) -> dt.date:
    months = {"month": 1, "quarter": 3, "year": 12}[period] * n
    total = start.year * 12 + start.month - 1 + months
    return dt.date(total // 12, total % 12 + 1, 1)


def period_label(start: dt.date, period: str) -> str:
    if period == "year":
        return str(start.year)
    if period == "quarter":
        return f"Q{(start.month - 1) // 3 + 1} {start.year}"
    return start.strftime("%b %Y")


def complete_period(as_of: dt.date, period: str) -> dt.date:
    """Start of the latest period that is complete on ``as_of``."""
    start = period_start(as_of, period)
    if as_of == add_periods(start, period, 1) - dt.timedelta(days=1):
        return start
    return add_periods(start, period, -1)


def latest_period(sources: Sources) -> Period | None:
    dash = sources.dash
    if not dash.date:
        return None
    as_of = sources.filters.date_to
    if as_of is None:
        latest = [
            sources.run_one(sources.query(i, [exp.Max(this=as_date(quoted(column)))]))[0]
            for i, column in dash.date.items()
        ]
        latest = [d for d in latest if d is not None]
        if not latest:
            return None
        as_of = max(latest)
    start = complete_period(as_of, dash.period)
    previous = add_periods(start, dash.period, -1)
    return Period(
        column=next(iter(dash.date.values())),
        period=dash.period,
        start=start,
        end=add_periods(start, dash.period, 1),
        previous_start=previous,
        label=period_label(start, dash.period),
        previous_label=period_label(previous, dash.period),
    )


def in_period(column: str, start: dt.date, end: dt.date) -> exp.Expression:
    day = as_date(quoted(column))
    return exp.and_(day >= date_literal(start), day < date_literal(end))


# ---------------------------------------------------------------- KPIs


def measure_sql(measure: Measure, condition: exp.Expression | None = None) -> exp.Expression:
    value: exp.Expression = quoted(measure.column)
    if condition is not None:
        value = exp.Case(ifs=[exp.If(this=condition, true=value)])
    return _aggregate(measure.function, value)


def change(current: Any, previous: Any) -> float | None:
    if current is None or previous is None or previous == 0:
        return None
    return float((current - previous) / abs(previous))


def kpis(sources: Sources, period: Period | None) -> list[Kpi]:
    """All KPI tiles, one query per input (``dashboard_data`` runs the inputs side by side)."""
    results = [Kpi(m.label, m.function, m.column, m.format) for m in sources.dash.kpis]
    for index in sorted({m.source for m in sources.dash.kpis}):
        kpi_group(sources, period, index, results)
    return results


def kpi_group(sources: Sources, period: Period | None, index: int, results: list[Kpi]) -> None:
    """Fill in the tiles that read from input ``index`` with one query; if it fails, each of
    those tiles gets the error."""
    dash = sources.dash
    mine = [i for i, m in enumerate(dash.kpis) if m.source == index]
    date = dash.date.get(index)
    by_period = period is not None and date is not None
    projections: list[exp.Expression] = []
    for i in mine:
        m = dash.kpis[i]
        projections.append(measure_sql(m))
        if by_period:
            projections.append(measure_sql(m, in_period(date, period.start, period.end)))
            projections.append(measure_sql(m, in_period(date, period.previous_start, period.start)))
    projections.append(exp.Count(this=exp.Star()))
    try:
        row = sources.run_one(sources.query(index, projections))
    except QueryError as exc:
        for i in mine:
            results[i].error = str(exc)
        return
    if row[-1] == 0:
        return  # no rows for these filters: no value (not a count of 0)
    values = iter(row)
    for i in mine:
        kpi = results[i]
        kpi.value = next(values)
        if by_period:
            kpi.current, kpi.previous = next(values), next(values)
            kpi.change = change(kpi.current, kpi.previous)


# ---------------------------------------------------------------- charts


def x_expression(sources: Sources, chart: Chart) -> exp.Expression:
    if chart.x_type in DATES:
        unit = exp.Literal.string(sources.dash.period)
        return as_date(exp.DateTrunc(this=as_date(quoted(chart.x)), unit=unit))
    return quoted(chart.x)


def chart_data(sources: Sources, chart: Chart) -> ChartData:
    m = chart.measure
    data = ChartData(m.label, chart.type, chart.x, chart.x_type, m.function, m.column, m.format)
    x = x_expression(sources, chart)
    by_x = chart.type == "line" or chart.x_type in DATES
    projections = [exp.alias_(x, "_x"), exp.alias_(measure_sql(m), "_y")]
    if by_x:
        rows = sources.run(
            sources.query(
                m.source, projections, skip=chart.x,
                where=[exp.Is(this=quoted(chart.x), expression=exp.Null()).not_()]
                if chart.x_type in DATES else None,
                group=[x.copy()],
                order=[exp.Ordered(this=x.copy(), nulls_first=False)],
                limit=MAX_POINTS,
            ),
            MAX_POINTS,
        )  # fmt: skip
        data.points = [(r[0], r[1]) for r in rows]
        return data
    count = exp.Window(this=exp.Count(this=exp.Star()))
    rows = sources.run(
        sources.query(
            m.source, [*projections, exp.alias_(count, "_n")], skip=chart.x,
            group=[x.copy()],
            order=[exp.Ordered(this=exp.column("_y"), desc=True, nulls_first=False),
                   exp.Ordered(this=x.copy(), nulls_first=False)],
            limit=MAX_BARS,
        ),
        MAX_BARS,
    )  # fmt: skip
    data.points = [(r[0], r[1]) for r in rows]
    data.total_categories = rows[0][2] if rows else 0
    return data


# ---------------------------------------------------------------- table and filters


def table_data(sources: Sources, index: int, columns: list[str], *, max_rows: int) -> TableData:
    query = sources.query(index, [quoted(c) for c in columns], limit=max_rows + 1)
    result = sources.target.execute(
        query.sql(dialect=sources.target.dialect), max_rows + 1, sources.timeout_s
    )
    (count,) = sources.run_one(sources.query(index, [exp.Count(this=exp.Star())]))
    return TableData(result.columns, result.rows[:max_rows], count, len(result.rows) > max_rows)


def filter_options(sources: Sources, name: str) -> FilterOptions:
    values: set[Any] = set()
    more = False
    for index in range(len(sources.refs)):
        column = sources.column(index, name)
        if column is None:
            continue
        rows = sources.run(
            sources.query(
                index, [quoted(column)], filtered=False, group=[quoted(column)],
                order=[exp.Ordered(this=quoted(column), nulls_first=False)],
                limit=MAX_FILTER_VALUES + 1,
            ),
            MAX_FILTER_VALUES + 1,
        )  # fmt: skip
        more = more or len(rows) > MAX_FILTER_VALUES
        values.update(r[0] for r in rows[:MAX_FILTER_VALUES])
    known = sorted((v for v in values if v is not None), key=lambda v: (str(type(v)), v))
    ordered = known[:MAX_FILTER_VALUES] + ([None] if None in values else [])
    return FilterOptions(name, ordered, more or len(known) > MAX_FILTER_VALUES)


def date_range(sources: Sources) -> tuple[Any, Any] | None:
    lows, highs = [], []
    for index, column in sources.dash.date.items():
        day = as_date(quoted(column))
        low, high = sources.run_one(
            sources.query(index, [exp.Min(this=day), exp.Max(this=day.copy())], filtered=False)
        )
        if low is not None:
            lows.append(low)
            highs.append(high)
    return (min(lows), max(highs)) if lows else None
