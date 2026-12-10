"""Automatic highlights of a dashboard. They are rule-based (no AI): fixed rules, so the same
data always gives the same sentences.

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
"""

from __future__ import annotations

import datetime as dt
import statistics
from dataclasses import dataclass
from typing import Any

from sqlglot import exp

from app.engine.columns import quoted
from app.engine.dashboard import (
    ChartData,
    DashboardData,
    Period,
    Sources,
    in_period,
    measure_sql,
    period_label,
    x_expression,
)
from app.engine.numbers import digits, format_change, format_value
from app.engine.tools.dashboard_tool import DATES
from app.targets.base import QueryError

MIN_MOVE = 0.10
ROBUST_Z = 3.5
MIN_STAND_OUT = 0.25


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
