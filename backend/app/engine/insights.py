"""Automatic highlights and the data-quality panel of a dashboard. Both are rule-based (no AI):
fixed rules, so the same data always gives the same sentences.

Highlights (from the chart data, for the current filters):

Each highlight carries its rule (``rule``, ``why``) and the numbers it is based on.

- **Top and bottom**: per bar chart with at least 3 named categories, the highest and (when
  every category is shown) the lowest value; the share of the total is added for sums and
  counts of non-negative values.
- **Biggest mover**: per bar chart, when the dashboard has a date column, the category whose
  value changed most (at least 10 %) in the latest complete period against the one before.
- **Stand-out periods**: per chart over dates with at least 6 points, up to 2 points whose
  robust z-score (distance to the median in median absolute deviations, × 0.6745) is above 3.5
  and that are at least 25 % away from the median.

Data quality (per input, not filtered):

- empty values per column, and empty texts (``''``)
- duplicate rows: rows that repeat another row exactly
- repeated values in a column that is otherwise unique: at least 90 % of its (20 or more)
  non-empty values are different, but some appear more than once (e.g. the same e-mail twice)
- negative numbers in a column where at least 95 % of the values are 0 or more
- numbers far outside the usual range: below Q1 − 3 × IQR or above Q3 + 3 × IQR, reported
  only when they are rare (at most 1 % of the values; otherwise the column is just skewed)
- dates in the future or before 1900
- texts that start or end with a space

Id columns (named ``id`` or ending in ``_id``) are not checked for negative or far-out numbers.
"""

from __future__ import annotations

import datetime as dt
import statistics
from dataclasses import dataclass, field
from typing import Any

from sqlglot import exp

from app.engine.columns import quoted
from app.engine.dashboard import (
    ChartData,
    DashboardData,
    Period,
    Sources,
    date_literal,
    in_period,
    measure_sql,
    period_label,
    x_expression,
)
from app.engine.numbers import digits, format_change, format_value
from app.engine.tools.dashboard_tool import DATES, NUMBERS
from app.targets.base import Column, QueryError

MIN_MOVE = 0.10
ROBUST_Z = 3.5
MIN_STAND_OUT = 0.25
RARE = 0.01
UNIQUE_SHARE = 0.9
POSITIVE_SHARE = 0.95
FAR = 3.0


@dataclass
class ColumnQuality:
    column: str
    type: str
    empty: int
    problems: list[str] = field(default_factory=list)


@dataclass
class QualityReport:
    source: str
    row_count: int
    duplicate_rows: int
    columns: list[ColumnQuality]

    @property
    def problem_count(self) -> int:
        return sum(1 for c in self.columns if c.problems or c.empty) + bool(self.duplicate_rows)


# ---------------------------------------------------------------- formatting


def number(value: Any, locale: str, fmt: str = "number") -> str:
    return "empty" if value is None else format_value(value, fmt, locale)


def name(value: Any) -> str:
    if value is None:
        return "(empty)"
    if isinstance(value, dt.date):
        return value.isoformat()
    return str(value)


def plural(n: int, word: str, locale: str) -> str:
    count = digits(n, 0, locale)
    return f"{count} {word}" if n == 1 else f"{count} {word}s"


# ---------------------------------------------------------------- highlights

RULES = {
    "top": "Highest bar of “{chart}” (charts with 3 or more named bars).",
    "bottom": "Lowest bar of “{chart}”, shown when every bar fits in the chart.",
    "mover": "Bar of “{chart}” whose value changed most between the latest complete {period} "
    "and the one before (at least 10%).",
    "stand_out": "Point of “{chart}” more than 3.5 robust standard deviations (median "
    "absolute deviation) and at least 25% away from the median.",
}


@dataclass
class Highlight:
    rule: str  # top, bottom, mover, stand_out
    why: str  # the rule, in words
    text: str  # the sentence, with the numbers it is based on


def highlights(sources: Sources, data: DashboardData) -> list[Highlight]:
    return [
        h
        for chart_plan, chart in zip(sources.dash.charts, data.charts, strict=True)
        for h in chart_highlights(sources, chart_plan, chart, data.period)
    ]


def chart_highlights(  # noqa: ANN001 (chart_plan: a dashboard_tool.Chart)
    sources: Sources, chart_plan, chart: ChartData, period: Period | None
) -> list[Highlight]:
    """The highlights of one chart; none if its query failed."""
    locale = sources.dash.locale
    if chart.error is not None:
        return []
    if chart.type == "bar" and chart.x_type not in DATES:
        found = top_and_bottom(chart, locale)
        try:
            mover = biggest_mover(sources, chart_plan, chart, period)
        except QueryError:
            mover = None  # the chart itself is fine; just leave the mover out
        return [*found, mover] if mover else found
    if chart.x_type in DATES:
        return stand_out_periods(chart, sources.dash.period, locale)
    return []


def chart_name(chart: ChartData) -> str:
    return f"{chart.label} by {chart.x}"


def highlight(rule: str, chart: ChartData, text: str, period: str = "period") -> Highlight:
    return Highlight(rule, RULES[rule].format(chart=chart_name(chart), period=period), text)


def top_and_bottom(chart: ChartData, locale: str = "nl-NL") -> list[Highlight]:
    named = [(x, y) for x, y in chart.points if x is not None and y is not None]
    if len(named) < 3:
        return []
    complete = chart.total_categories is not None and chart.total_categories <= len(chart.points)
    shares = complete and chart.function in ("sum", "count") and all(y >= 0 for _, y in named)
    total = sum(y for _, y in chart.points if y is not None)
    (top_x, top_y), (low_x, low_y) = named[0], named[-1]
    share = (
        f" ({format_value(float(top_y / total), 'percent', locale)} of the total)"
        if shares and total else ""
    )  # fmt: skip
    value = lambda y: number(y, locale, chart.format)  # noqa: E731
    found = [highlight(
        "top", chart, f"{name(top_x)} has the highest {chart.label}: {value(top_y)}{share}."
    )]  # fmt: skip
    if complete:
        found.append(highlight(
            "bottom", chart, f"{name(low_x)} has the lowest {chart.label}: {value(low_y)}."
        ))  # fmt: skip
    return found


def biggest_mover(  # noqa: ANN001 (chart_plan: a dashboard_tool.Chart)
    sources: Sources, chart_plan, chart: ChartData, period: Period | None
) -> Highlight | None:
    m = chart_plan.measure
    date = sources.dash.date.get(m.source)
    if period is None or date is None:
        return None
    x = x_expression(sources, chart_plan)
    shown = [p[0] for p in chart.points if p[0] is not None]
    if len(shown) < 2:
        return None
    query = sources.query(
        m.source,
        [x, measure_sql(m, in_period(date, period.start, period.end)),
         measure_sql(m, in_period(date, period.previous_start, period.start))],
        where=[quoted(chart.x).isin(*(exp.convert(v) for v in shown))],
        skip=chart.x,
        group=[x.copy()],
    )  # fmt: skip
    best: tuple[float, Any, Any, Any] | None = None
    rows = sorted(sources.run(query, len(shown)), key=lambda r: shown.index(r[0]))
    for category, current, previous in rows:  # in chart order: a tie goes to the first
        if current is None or not previous:
            continue
        moved = float((current - previous) / abs(previous))
        if abs(moved) >= MIN_MOVE and (best is None or abs(moved) > abs(best[0])):
            best = (moved, category, current, previous)
    if best is None:
        return None
    moved, category, current, previous = best
    locale = sources.dash.locale
    value = lambda y: number(y, locale, chart.format)  # noqa: E731
    text = (
        f"{name(category)}: {chart.label} {value(current)} in {period.label}, "
        f"{format_change(moved, locale)} vs {period.previous_label} ({value(previous)}); "
        f"the biggest change by {chart.x}."
    )
    return highlight("mover", chart, text, period.period)


def stand_out_periods(chart: ChartData, period: str, locale: str = "nl-NL") -> list[Highlight]:
    points = [(x, float(y)) for x, y in chart.points if y is not None]
    if len(points) < 6:
        return []
    values = [y for _, y in points]
    median = statistics.median(values)
    mad = statistics.median(abs(v - median) for v in values)
    if mad == 0:
        return []
    scored = [(0.6745 * (y - median) / mad, x, y) for x, y in points]
    outliers = sorted(
        (s for s in scored
         if abs(s[0]) > ROBUST_Z and abs(s[2] - median) >= MIN_STAND_OUT * abs(median)),
        key=lambda s: -abs(s[0]),
    )  # fmt: skip
    found = []
    value = lambda y: number(y, locale, chart.format)  # noqa: E731
    for _, x, y in outliers[:2]:
        when = period_label(x, period) if isinstance(x, dt.date) else name(x)
        moved = format_change((y - median) / abs(median), locale)
        found.append(highlight("stand_out", chart, (
            f"{when} stands out: {chart.label} {value(y)}, {moved} vs the usual "
            f"{value(median)} per {period}."
        ), period))  # fmt: skip
    return found


# ---------------------------------------------------------------- data quality


def is_id(column: str) -> bool:
    lowered = column.lower()
    return lowered == "id" or lowered.endswith("_id")


def quality(sources: Sources, today: dt.date | None = None) -> list[QualityReport]:
    """The data-quality report per input (``dashboard_data`` runs the inputs side by side)."""
    today = today or dt.date.today()
    return [
        quality_of(sources, index, today) for index in range(len(sources.refs))
    ]  # fmt: skip


def quality_of(sources: Sources, index: int, today: dt.date) -> QualityReport:
    locale = sources.dash.locale
    columns = [c for c in sources.dash.inputs[index] if c.type != "unknown"]
    q = lambda *p: sources.run_one(sources.query(index, list(p), filtered=False))  # noqa: E731

    projections: list[exp.Expression] = [exp.Count(this=exp.Star())]
    slots: dict[tuple[str, str], int] = {}

    def add(column: Column, key: str, expression: exp.Expression) -> None:
        slots[(column.name, key)] = len(projections)
        projections.append(expression)

    for column in columns:
        c = quoted(column.name)
        add(column, "non_empty", exp.Count(this=c.copy()))
        add(column, "distinct", exp.Count(this=exp.Distinct(expressions=[c.copy()])))
        if column.type in NUMBERS and not is_id(column.name):
            add(column, "negative", count_if(c < 0))
            add(column, "lowest", exp.Min(this=c.copy()))
            add(column, "q1", exp.PercentileCont(this=c.copy(), expression=exp.convert(0.25)))
            add(column, "q3", exp.PercentileCont(this=c.copy(), expression=exp.convert(0.75)))
        if column.type in DATES:
            day = exp.cast(c.copy(), exp.DataType.build("date"))
            add(column, "future", count_if(day > date_literal(today)))
            add(column, "ancient", count_if(day.copy() < date_literal(dt.date(1900, 1, 1))))
            add(column, "latest", exp.Max(this=day.copy()))
        if column.type == "string":
            spaced = c.copy().neq(exp.func("trim", c.copy()))
            add(column, "spaced", count_if(spaced))
            add(
                column,
                "spaced_example",
                exp.Min(this=exp.Case(ifs=[exp.If(this=spaced.copy(), true=c.copy())])),
            )  # noqa: E501
            add(column, "blank", count_if(c.copy().eq(exp.Literal.string(""))))
    row = q(*projections)
    value = lambda column, key: row[slots[(column, key)]]  # noqa: E731
    rows = row[0]

    report = QualityReport(sources.names[index], rows, 0, [])
    far_checks: list[tuple[Column, float, float]] = []
    for column in columns:
        non_empty = value(column.name, "non_empty")
        result = ColumnQuality(column.name, column.type, rows - non_empty)
        report.columns.append(result)
        distinct = value(column.name, "distinct")
        repeats = non_empty - distinct
        if (column.type in ("string", "integer") and non_empty >= 20 and repeats > 0
                and distinct / non_empty >= UNIQUE_SHARE):  # fmt: skip
            example = repeated_example(sources, index, column.name)
            result.problems.append(
                f"{plural(repeats, 'value', locale)} repeat{'s' if repeats == 1 else ''} "
                f"an earlier one in a column that is otherwise unique (e.g. '{name(example)}')"
            )
        if (column.name, "negative") in slots:
            negative = value(column.name, "negative")
            if negative and negative <= (1 - POSITIVE_SHARE) * non_empty:
                result.problems.append(
                    f"{plural(negative, 'negative value', locale)} (lowest "
                    f"{number(value(column.name, 'lowest'), locale)}) in a column that is "
                    "otherwise 0 or more"
                )
            q1, q3 = value(column.name, "q1"), value(column.name, "q3")
            if q1 is not None and q3 is not None and q3 > q1:
                spread = float(q3 - q1)
                far_checks.append((column, float(q1) - FAR * spread, float(q3) + FAR * spread))
        if (column.name, "future") in slots:
            future, ancient = value(column.name, "future"), value(column.name, "ancient")
            if future:
                result.problems.append(
                    f"{plural(future, 'date', locale)} in the future (latest "
                    f"{name(value(column.name, 'latest'))})"
                )
            if ancient:
                result.problems.append(f"{plural(ancient, 'date', locale)} before 1900")
        if (column.name, "spaced") in slots:
            spaced, blank = value(column.name, "spaced"), value(column.name, "blank")
            if spaced:
                example = value(column.name, "spaced_example")
                result.problems.append(
                    f"{plural(spaced, 'value', locale)} start{'s' if spaced == 1 else ''} or "
                    f"end{'s' if spaced == 1 else ''} with a space (e.g. '{example}')"
                )
            if blank:
                result.problems.append(f"{plural(blank, 'empty text', locale)} ('')")

    if far_checks:
        counts = q(*(
            count_if(exp.or_(quoted(c.name) < exp.convert(low), quoted(c.name) > exp.convert(high)))
            for c, low, high in far_checks
        ))  # fmt: skip
        for (column, low, high), far in zip(far_checks, counts, strict=True):
            entry = next(c for c in report.columns if c.column == column.name)
            if far and far <= RARE * (rows - entry.empty):
                entry.problems.append(
                    f"{plural(far, 'value', locale)} far outside the usual range "
                    f"(below {number(low, locale)} or above {number(high, locale)})"
                )
    report.duplicate_rows = duplicate_rows(sources, index, columns)
    return report


def count_if(condition: exp.Expression) -> exp.Expression:
    return exp.Count(this=exp.Case(ifs=[exp.If(this=condition, true=exp.convert(1))]))


def repeated_example(sources: Sources, index: int, column: str) -> Any:
    c = quoted(column)
    rows = sources.run(
        sources.query(
            index, [c], filtered=False,
            where=[exp.Is(this=c.copy(), expression=exp.Null()).not_()],
            group=[c.copy()],
            order=[exp.Ordered(this=exp.Count(this=exp.Star()), desc=True),
                   exp.Ordered(this=c.copy())],
            limit=1,
        )
    )  # fmt: skip
    return rows[0][0] if rows else None


def duplicate_rows(sources: Sources, index: int, columns: list[Column]) -> int:
    if not columns:
        return 0
    groups = sources.query(
        index, [exp.alias_(exp.Count(this=exp.Star()), "_n")], filtered=False,
        group=[quoted(c.name) for c in columns],
    )  # fmt: skip
    ctes = groups.args.get("with")
    groups.set("with", None)
    query = exp.select(exp.func("coalesce", exp.Sum(this=exp.column("_n") - 1), exp.convert(0)))
    query = query.from_(groups.subquery("_g")).where(exp.column("_n") > 1)
    query.set("with", ctes)
    (count,) = sources.run_one(query)
    return int(count)
