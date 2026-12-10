"""Dashboard tool: format, checks and (further down) its queries, highlights and data quality."""

from __future__ import annotations

import datetime as dt
import threading
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml

from app.engine.compiler import CompileError
from app.engine.dashboard import (
    ChartData,
    DashboardData,
    DashboardError,
    Filters,
    Sources,
    complete_period,
    dashboard_data,
)
from app.engine.graph import check_workflow
from app.engine.insights import quality, stand_out_periods, top_and_bottom
from app.engine.numbers import format_value
from app.engine.planner import Plan, plan_workflow
from app.engine.runner import parse_refs
from app.engine.tools.base import PlanContext
from app.engine.workflow import (
    DashboardStep,
    dump_workflow,
    load_workflow_text,
    parse_step,
    workflow_from_data,
)
from app.targets.base import QueryError
from app.targets.duckdb_target import DuckDBTarget


@pytest.fixture(scope="module")
def target(tmp_path_factory: pytest.TempPathFactory) -> DuckDBTarget:
    """Sales over Oct–Dec 2025 plus Jan–Mar 2026 (six full months), with a few data problems."""
    db = tmp_path_factory.mktemp("dash") / "dash.duckdb"
    con = duckdb.connect(str(db))
    con.execute("CREATE SCHEMA s")
    con.execute(
        """CREATE TABLE s.sales AS
        SELECT i AS sale_id,
               DATE '2025-10-01' + (i % 182)::INTEGER AS day,
               CASE WHEN i % 10 = 0 THEN NULL
                    WHEN i % 4 = 0 THEN 'North' WHEN i % 4 = 1 THEN 'South'
                    WHEN i % 4 = 2 THEN 'East' ELSE 'West' END AS region,
               (10 + i % 7)::DECIMAL(10, 2) AS amount,
               CASE WHEN i % 97 = 0 THEN -1 WHEN i = 500 THEN 1000 ELSE 1 + i % 3 END AS qty
        FROM range(1, 1821) t(i)"""
    )
    # 40 people; #12 has #1's e-mail, #13's e-mail starts with a space, #40 is in twice,
    # #7 signed up in 2099, #9 has a negative and #10 a huge score.
    con.execute(
        """CREATE TABLE s.people AS
        SELECT i AS person_id,
               CASE WHEN i = 12 THEN 'p1@x.org' WHEN i = 13 THEN ' p13@x.org'
                    ELSE 'p' || i || '@x.org' END AS email,
               'Person ' || i AS name,
               CASE WHEN i = 7 THEN DATE '2099-01-01' ELSE DATE '2020-01-01' + i::INT END AS signup,
               CASE WHEN i = 9 THEN -3 WHEN i = 10 THEN 5000 ELSE 50 + i % 9 END AS score,
               CASE WHEN i % 8 = 0 THEN NULL ELSE 'x' END AS note
        FROM range(1, 41) t(i)
        UNION ALL
        SELECT 40, 'p40@x.org', 'Person 40', DATE '2020-01-01' + 40, 50 + 40 % 9, NULL"""
    )
    con.close()
    return DuckDBTarget({"d": db})


INPUTS = {
    "sales": {"tool": "input", "table": "d.s.sales"},
    "people": {"tool": "input", "table": "d.s.people"},
}


def make_plan(target: DuckDBTarget, steps: dict[str, Any]) -> Plan:
    workflow = workflow_from_data(
        {"name": "t", "version": 1, "connection": "local", "steps": INPUTS | steps}
    )
    return plan_workflow(workflow, PlanContext(target.describe_table))


def board(**config: Any) -> dict[str, Any]:
    return {"board": {"tool": "dashboard", "inputs": ["sales"], **config}}


def issue_of(plan: Plan, step: str = "board") -> tuple[str, str | None]:
    issues = plan.steps[step].issues
    assert plan.steps[step].status == "error" and len(issues) == 1, issues
    return issues[0].message, issues[0].field


FULL = {
    "tool": "dashboard",
    "inputs": ["sales", "people"],
    "title": "Sales",
    "locale": "en-GB",
    "date": {"column": "day", "period": "month"},
    "filters": ["region"],
    "kpis": [
        {"label": "Revenue", "measure": {"sum": "amount"}, "format": "currency"},
        {"measure": {"count_distinct": "email"}, "source": "people"},
    ],
    "charts": [
        {"type": "bar", "x": "region", "measure": {"sum": "amount"}},
        {"x": "day", "measure": {"sum": "amount"}, "label": "Revenue over time"},
    ],
    "table": {"source": "people", "columns": ["name", "email"]},
}


# ---------------------------------------------------------------- format


def test_full_config_parses() -> None:
    step, issues = parse_step("board", FULL)
    assert not issues
    assert isinstance(step, DashboardStep)
    assert step.charts[1].type == "auto"
    assert step.date is not None and step.date.period == "month"


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"tool": "dashboard"}, "'inputs' is required"),
        ({"tool": "dashboard", "inputs": []}, "at least 1 item"),
        ({"tool": "dashboard", "inputs": ["a", "a"]}, "same step twice"),
        ({"tool": "dashboard", "inputs": ["a"], "kpis": [{"measure": {}}]}, "exactly one function"),
        (
            {"tool": "dashboard", "inputs": ["a"], "kpis": [{"measure": {"sum": "x", "max": "x"}}]},
            "exactly one function",
        ),
        (
            {"tool": "dashboard", "inputs": ["a"], "kpis": [{"measure": {"median": "x"}}]},
            "'kpis.0.measure.median'",
        ),
        (
            {"tool": "dashboard", "inputs": ["a"], "charts": [{"measure": {"sum": "x"}}]},
            "'charts.0.x' is required",
        ),
        (
            {"tool": "dashboard", "inputs": ["a"],
             "charts": [{"x": "y", "type": "pie", "measure": {"sum": "x"}}]},
            "'charts.0.type'",
        ),
        (
            {"tool": "dashboard", "inputs": ["a"], "date": {"column": "d", "period": "week"}},
            "'date.period'",
        ),
        (
            {"tool": "dashboard", "inputs": ["a"],
             "kpis": [{"measure": {"sum": "x"}, "source": "b"}]},
            "'kpis.0.source' must be one of the inputs",
        ),
        ({"tool": "dashboard", "inputs": ["a"], "colour": "red"}, "unknown field 'colour'"),
        ({"tool": "dashboard", "inputs": ["a"], "locale": "fr-FR"}, "'locale'"),
        (
            {"tool": "dashboard", "inputs": ["a"],
             "kpis": [{"measure": {"sum": "x"}, "format": "yen"}]},
            "'kpis.0.format'",
        ),
    ],
)  # fmt: skip
def test_invalid_configs_give_readable_issues(config: dict, message: str) -> None:
    step, issues = parse_step("board", config)
    assert step is None
    assert any(message in i.message for i in issues), issues


def test_yaml_round_trip_one_line_per_widget() -> None:
    workflow = workflow_from_data(
        {"name": "t", "version": 1, "connection": "local", "steps": INPUTS | {"board": FULL}}
    )
    text = dump_workflow(workflow)
    assert "  board:\n    tool: dashboard\n    inputs: [sales, people]\n" in text
    assert "    kpis:\n    - {label: Revenue, measure: {sum: amount}, format: currency}\n" in text
    assert "    date: {column: day, period: month}\n" in text
    assert load_workflow_text(text) == workflow
    assert yaml.safe_load(text)["steps"] == workflow.steps


def test_nothing_can_read_from_a_dashboard() -> None:
    workflow = workflow_from_data(
        {"name": "t", "version": 1, "connection": "local", "steps": INPUTS | {
            "board": FULL,
            "after": {"tool": "filter", "input": "board", "where": "true"},
        }}
    )  # fmt: skip
    checked = check_workflow(workflow)
    assert [i.message for i in checked.issues] == [
        "step 'board' is a dashboard: no step can read from it"
    ]


def test_inputs_are_dependencies_and_the_dashboard_has_no_outputs(target: DuckDBTarget) -> None:
    plan = make_plan(target, {"board": FULL})
    assert plan.ok, plan.issues
    assert plan.order.index("board") > plan.order.index("people")
    assert plan.steps["board"].outputs == {}
    with pytest.raises(CompileError, match="is a dashboard"):
        parse_refs(plan, ["board"])


def test_columns_are_resolved_ignoring_case(target: DuckDBTarget) -> None:
    plan = make_plan(target, board(
        date={"column": "DAY"}, filters=["Region"], kpis=[{"measure": {"sum": "Amount"}}],
        charts=[{"x": "region", "measure": {"count": "sale_id"}},
                {"x": "day", "measure": {"sum": "amount"}}],
    ))  # fmt: skip
    assert plan.ok, plan.issues
    dash = plan.steps["board"].planned.state["dashboard"]
    assert dash.date == {0: "day"}
    assert dash.filters == {"Region": {0: "region"}}
    assert (dash.kpis[0].column, dash.kpis[0].label) == ("amount", "total amount")
    assert [c.type for c in dash.charts] == ["bar", "line"]  # auto: dates → line


@pytest.mark.parametrize(
    ("config", "message", "field"),
    [
        ({"kpis": [{"measure": {"sum": "amout"}}]},
         "unknown column 'amout' (did you mean 'amount'?)", "kpis.0.measure"),
        ({"kpis": [{"measure": {"sum": "region"}}]},
         "sum needs a number column, but 'region' is string", "kpis.0.measure"),
        ({"charts": [{"x": "regoin", "measure": {"sum": "amount"}}]},
         "unknown column 'regoin' (did you mean 'region'?)", "charts.0.x"),
        ({"date": {"column": "region"}}, "the date column 'region' is string, not a date",
         "date.column"),
        ({"date": {"column": "dya"}}, "unknown column 'dya' (did you mean 'day'?)", "date.column"),
        ({"filters": ["nope"]}, "unknown column 'nope'", "filters.0"),
        ({"filters": ["region", "REGION"]}, "filter 'REGION' is listed twice", "filters.1"),
        ({"table": {"columns": ["amount", "nope"]}}, "unknown column 'nope'", "table.columns"),
    ],
)  # fmt: skip
def test_config_is_checked_against_the_input_columns(
    target: DuckDBTarget, config: dict, message: str, field: str
) -> None:
    assert issue_of(make_plan(target, board(**config))) == (message, field)


def test_with_several_inputs_errors_name_the_input(target: DuckDBTarget) -> None:
    plan = make_plan(target, {"board": {
        "tool": "dashboard", "inputs": ["sales", "people"],
        "kpis": [{"measure": {"count": "amount"}, "source": "people"}],
    }})  # fmt: skip
    message, _ = issue_of(plan)
    assert message == "unknown column 'amount' in input 'people'"


def test_filters_and_date_may_exist_in_only_some_inputs(target: DuckDBTarget) -> None:
    plan = make_plan(target, {"board": FULL})
    dash = plan.steps["board"].planned.state["dashboard"]
    assert dash.date == {0: "day"}
    assert dash.filters == {"region": {0: "region"}}
    assert dash.table == (1, ["name", "email"])


def test_example_in_format_doc_is_valid() -> None:
    doc = (Path(__file__).resolve().parents[2] / "docs" / "workflow-format.md").read_text(
        encoding="utf-8"
    )
    example = next(b for b in doc.split("```yaml\n")[1:] if "tool: dashboard" in b)
    steps = yaml.safe_load("steps:\n" + example.split("```", 1)[0])["steps"]
    step, issues = parse_step("board", steps["board"])
    assert step is not None, issues


# ---------------------------------------------------------------- dashboard data

SALES = [
    {
        "sale_id": i,
        "day": dt.date(2025, 10, 1) + dt.timedelta(days=i % 182),
        "region": None if i % 10 == 0 else ["North", "South", "East", "West"][i % 4],
        "amount": Decimal(10 + i % 7),
    }
    for i in range(1, 1821)
]


def total(rows: list[dict]) -> Decimal:
    return sum((r["amount"] for r in rows), Decimal(0))


def in_month(rows: list[dict], year: int, month: int) -> list[dict]:
    return [r for r in rows if (r["day"].year, r["day"].month) == (year, month)]


def data_for(
    target: DuckDBTarget, config: dict, filters: Filters | None = None, **kw: Any
) -> DashboardData:
    plan = make_plan(target, board(**config))
    assert plan.ok, plan.issues
    return dashboard_data(
        plan, "board", target, filters or Filters(),
        overview=kw.pop("overview", True), max_rows=kw.pop("max_rows", 100), timeout_s=10,
    )  # fmt: skip


REVENUE = {"label": "Revenue", "measure": {"sum": "amount"}}


@pytest.mark.parametrize(
    ("as_of", "period", "start"),
    [
        (dt.date(2026, 3, 31), "month", dt.date(2026, 3, 1)),  # last day: March is complete
        (dt.date(2026, 3, 30), "month", dt.date(2026, 2, 1)),
        (dt.date(2026, 1, 1), "month", dt.date(2025, 12, 1)),
        (dt.date(2026, 3, 31), "quarter", dt.date(2026, 1, 1)),
        (dt.date(2026, 5, 2), "quarter", dt.date(2026, 1, 1)),
        (dt.date(2026, 12, 31), "year", dt.date(2026, 1, 1)),
        (dt.date(2026, 12, 30), "year", dt.date(2025, 1, 1)),
    ],
)
def test_latest_complete_period(as_of: dt.date, period: str, start: dt.date) -> None:
    assert complete_period(as_of, period) == start


def test_kpis_without_a_date_show_only_the_total(target: DuckDBTarget) -> None:
    data = data_for(target, {"kpis": [REVENUE, {"measure": {"count": "region"}}]})
    assert data.period is None
    revenue, regions = data.kpis
    assert (revenue.label, revenue.value, revenue.current, revenue.change) == (
        "Revenue",
        total(SALES),
        None,
        None,
    )
    assert (regions.label, regions.value) == ("count of region", 1638)  # empty not counted


def test_kpis_compare_the_latest_complete_period_with_the_one_before(
    target: DuckDBTarget,
) -> None:
    data = data_for(target, {"date": {"column": "day"}, "kpis": [REVENUE]})
    assert data.period is not None
    assert (data.period.label, data.period.previous_label) == ("Mar 2026", "Feb 2026")
    (kpi,) = data.kpis
    march, february = total(in_month(SALES, 2026, 3)), total(in_month(SALES, 2026, 2))
    assert (kpi.value, kpi.current, kpi.previous) == (total(SALES), march, february)
    assert kpi.change == pytest.approx(float((march - february) / february))


def test_date_range_filter_moves_the_period_and_limits_the_rows(target: DuckDBTarget) -> None:
    filters = Filters(date_from=dt.date(2025, 12, 1), date_to=dt.date(2026, 3, 15))
    data = data_for(target, {"date": {"column": "day", "period": "month"}, "kpis": [REVENUE]},
                    filters)  # fmt: skip
    assert data.period is not None and data.period.label == "Feb 2026"  # March isn't complete
    kept = [r for r in SALES if filters.date_from <= r["day"] <= filters.date_to]
    assert data.kpis[0].value == total(kept)
    assert data.kpis[0].previous == total(in_month(SALES, 2026, 1))


def test_quarters(target: DuckDBTarget) -> None:
    data = data_for(target, {"date": {"column": "day", "period": "quarter"}, "kpis": [REVENUE]})
    assert data.period is not None
    assert (data.period.label, data.period.previous_label) == ("Q1 2026", "Q4 2025")


def test_value_filters_with_empty_values(target: DuckDBTarget) -> None:
    north = data_for(target, {"kpis": [REVENUE]}, Filters({"REGION": ["North"]}))
    assert north.kpis[0].value == total([r for r in SALES if r["region"] == "North"])
    empty = data_for(target, {"kpis": [REVENUE]}, Filters({"region": [None, "East"]}))
    assert empty.kpis[0].value == total([r for r in SALES if r["region"] in (None, "East")])
    nothing = data_for(target, {"kpis": [REVENUE]}, Filters({"region": []}))
    assert nothing.kpis[0].value is None


def test_filter_on_an_unknown_column_is_refused(target: DuckDBTarget) -> None:
    with pytest.raises(DashboardError, match="no input has that column"):
        data_for(target, {"kpis": [REVENUE]}, Filters({"colour": ["red"]}))


def test_bar_chart_shows_the_largest_values_first(target: DuckDBTarget) -> None:
    data = data_for(target, {"charts": [{"x": "region", "measure": {"sum": "amount"}}]})
    (chart,) = data.charts
    expected = {}
    for r in SALES:
        expected[r["region"]] = expected.get(r["region"], 0) + r["amount"]
    assert chart.type == "bar" and chart.total_categories == 5
    assert chart.points == sorted(expected.items(), key=lambda p: -p[1])


def test_bars_are_limited_to_the_top_20(target: DuckDBTarget) -> None:
    data = data_for(target, {"charts": [{"x": "sale_id", "measure": {"sum": "amount"}}]})
    assert len(data.charts[0].points) == 20 and data.charts[0].total_categories == 1820


def test_line_over_a_date_is_grouped_per_period(target: DuckDBTarget) -> None:
    data = data_for(target, {"date": {"column": "day"},
                             "charts": [{"x": "day", "measure": {"sum": "amount"}}]})  # fmt: skip
    (chart,) = data.charts
    assert chart.type == "line"
    assert [p[0] for p in chart.points] == [
        dt.date(2025, 10, 1), dt.date(2025, 11, 1), dt.date(2025, 12, 1),
        dt.date(2026, 1, 1), dt.date(2026, 2, 1), dt.date(2026, 3, 1),
    ]  # fmt: skip
    assert chart.points[-1][1] == total(in_month(SALES, 2026, 3))


def test_table_and_overview(target: DuckDBTarget) -> None:
    data = data_for(
        target,
        {"date": {"column": "day"}, "filters": ["region"],
         "table": {"columns": ["sale_id", "region"]}},
        Filters({"region": ["North"]}),
        max_rows=10,
    )  # fmt: skip
    assert data.table is not None
    assert [c.name for c in data.table.columns] == ["sale_id", "region"]
    assert len(data.table.rows) == 10 and data.table.truncated
    assert data.table.row_count == len([r for r in SALES if r["region"] == "North"])
    (options,) = data.filter_options  # not filtered: every value, empty last
    assert options.values == ["East", "North", "South", "West", None] and not options.more
    assert data.date_range == (dt.date(2025, 10, 1), dt.date(2026, 3, 31))
    assert data_for(target, {"filters": ["region"]}, overview=False).filter_options == []


def test_a_dashboard_with_problems_is_refused(target: DuckDBTarget) -> None:
    plan = make_plan(target, board(kpis=[{"measure": {"sum": "nope"}}]))
    with pytest.raises(DashboardError, match="fix the problems in 'board' first"):
        dashboard_data(plan, "board", target, Filters(), overview=True, max_rows=1, timeout_s=1)
    with pytest.raises(DashboardError, match="not a dashboard"):
        dashboard_data(plan, "sales", target, Filters(), overview=True, max_rows=1, timeout_s=1)


# ---------------------------------------------------------------- highlights


def bars(points: list, function: str = "sum", total: int | None = None) -> ChartData:
    return ChartData("total amount", "bar", "region", "string", function, "amount", "number",
                     points, total if total is not None else len(points))  # fmt: skip


def test_top_and_bottom_with_share() -> None:
    chart = bars([("North", 50), ("South", 30), (None, 15), ("East", 5)])
    top, bottom = top_and_bottom(chart)
    assert (top.rule, top.text) == (
        "top",
        "North has the highest total amount: 50 (50% of the total).",
    )
    assert top.why == "Highest bar of “total amount by region” (charts with 3 or more named bars)."
    assert (bottom.rule, bottom.text) == ("bottom", "East has the lowest total amount: 5.")


def test_top_and_bottom_rules() -> None:
    assert top_and_bottom(bars([("a", 2), ("b", 1)])) == []  # fewer than 3 categories
    shown_only = bars([("a", 3), ("b", 2), ("c", 1)], total=30)  # lowest isn't shown
    assert [h.text for h in top_and_bottom(shown_only)] == ["a has the highest total amount: 3."]
    averages = bars([("a", 3.5), ("b", 2.25), ("c", 1)], function="avg")  # no share
    assert top_and_bottom(averages, "en-US")[0].text == "a has the highest total amount: 3.50."
    assert top_and_bottom(averages)[0].text == "a has the highest total amount: 3,50."  # nl-NL


def test_stand_out_periods() -> None:
    months = [dt.date(2025, m, 1) for m in range(1, 9)]
    values = [100, 104, 98, 101, 250, 99, 103, 20]
    chart = ChartData("revenue", "line", "day", "date", "sum", "amount", "currency",
                      list(zip(months, values, strict=True)))  # fmt: skip
    assert [h.text for h in stand_out_periods(chart, "month")] == [
        "May 2025 stands out: revenue € 250, +149% vs the usual € 101 per month.",
        "Aug 2025 stands out: revenue € 20, -80% vs the usual € 101 per month.",
    ]
    assert {h.rule for h in stand_out_periods(chart, "month")} == {"stand_out"}
    small = [100, 104, 98, 101, 115, 99, 103, 100]  # a clear z-score, but only 15% off
    chart.points = list(zip(months, small, strict=True))
    assert stand_out_periods(chart, "month") == []


def test_biggest_mover_and_highlights_in_the_response(target: DuckDBTarget) -> None:
    by_region = [{"x": "region", "measure": {"sum": "amount"}}]
    data = data_for(target, {"date": {"column": "day"}, "charts": by_region})
    changes = {}
    for region in ("North", "South", "East", "West"):
        march = total([r for r in in_month(SALES, 2026, 3) if r["region"] == region])
        february = total([r for r in in_month(SALES, 2026, 2) if r["region"] == region])
        changes[region] = float((march - february) / february)
    order = [p[0] for p in data.charts[0].points if p[0] is not None]
    region = max(order, key=lambda r: abs(changes[r]))  # max keeps the first of a tie
    moved = changes[region]
    top = order[0]
    assert data.highlights[0].text.startswith(f"{top} has the highest total amount")
    march = total([r for r in in_month(SALES, 2026, 3) if r["region"] == region])
    february = total([r for r in in_month(SALES, 2026, 2) if r["region"] == region])
    mover = data.highlights[-1]
    assert mover.rule == "mover" and "latest complete month" in mover.why
    assert mover.text == (
        f"{region}: total amount {format_value(march)} in Mar 2026, +{moved * 100:.0f}% vs "
        f"Feb 2026 ({format_value(february)}); the biggest change by region."
    )


# ---------------------------------------------------------------- data quality


def test_quality_finds_each_kind_of_problem(target: DuckDBTarget) -> None:
    plan = make_plan(target, {"board": {"tool": "dashboard", "inputs": ["people", "sales"]}})
    dash = plan.steps["board"].planned.state["dashboard"]
    sources = Sources(plan, "board", dash, target, Filters({"region": ["North"]}), 10)
    people, sales = quality(sources, today=dt.date(2026, 12, 9))
    assert (people.source, people.row_count, people.duplicate_rows) == ("people", 41, 1)
    found = {c.column: (c.empty, c.problems) for c in people.columns}
    assert found["email"] == (0, [
        "2 values repeat an earlier one in a column that is otherwise unique (e.g. 'p1@x.org')",
        "1 value starts or ends with a space (e.g. ' p13@x.org')",
    ])  # fmt: skip
    assert found["person_id"] == (0, [
        "1 value repeats an earlier one in a column that is otherwise unique (e.g. '40')",
    ])  # fmt: skip
    assert found["signup"] == (0, ["1 date in the future (latest 2099-01-01)"])
    assert (
        found["score"][1][0]
        == "1 negative value (lowest -3) in a column that is otherwise 0 or more"
    )  # noqa: E501
    assert len(found["score"][1]) == 1  # 5000 is far out, but 1 of 41 isn't rare
    assert found["note"] == (6, [])
    # Not filtered: the region filter doesn't apply to the data-quality panel.
    assert sales.row_count == 1820
    qty = next(c for c in sales.columns if c.column == "qty")
    assert qty.problems == [
        "18 negative values (lowest -1) in a column that is otherwise 0 or more",
        "1 value far outside the usual range (below -5 or above 9)",
    ]


def test_far_values_are_reported_only_when_rare(target: DuckDBTarget) -> None:
    plan = make_plan(target, {"board": {"tool": "dashboard", "inputs": ["sales"]}})
    dash = plan.steps["board"].planned.state["dashboard"]
    (report,) = quality(Sources(plan, "board", dash, target, Filters(), 10))
    assert [c.problems for c in report.columns if c.column in ("amount", "day")] == [[], []]


class Watched:
    """Wraps a target: counts the queries running at once and fails those that select ``fail``."""

    def __init__(self, inner: DuckDBTarget, max_parallel: int, fail: str | None = None) -> None:
        self.inner, self.max_parallel, self.fail = inner, max_parallel, fail
        self.name, self.dialect = inner.name, inner.dialect
        self.running = self.most = 0
        self.lock = threading.Lock()

    def describe_table(self, table: str) -> Any:
        return self.inner.describe_table(table)

    def execute(self, sql: str, max_rows: int, timeout_s: float) -> Any:
        with self.lock:
            self.running += 1
            self.most = max(self.most, self.running)
        try:
            time.sleep(0.02)
            if self.fail and self.fail in sql.split(" FROM (", 1)[0]:  # not in the input's SQL
                raise QueryError(f"no access to {self.fail}")
            return self.inner.execute(sql, max_rows, timeout_s)
        finally:
            with self.lock:
                self.running -= 1


TILES = {
    "date": {"column": "day", "period": "month"},
    "filters": ["region"],
    "kpis": [REVENUE],
    "charts": [{"x": "region", "measure": {"sum": "amount"}},
               {"x": "region", "measure": {"sum": "qty"}},
               {"x": "day", "measure": {"sum": "amount"}}],
}  # fmt: skip


@pytest.mark.parametrize("max_parallel", [1, 4])
def test_queries_run_side_by_side_up_to_the_targets_limit(
    target: DuckDBTarget, max_parallel: int
) -> None:
    watched = Watched(target, max_parallel)
    plan = make_plan(target, board(**TILES))
    data = dashboard_data(plan, "board", watched, Filters(), overview=True, max_rows=10,
                          timeout_s=10)  # fmt: skip
    assert watched.most == max_parallel
    # Same answer as one query at a time.
    assert data == data_for(target, TILES)


def test_a_failing_tile_shows_its_error_and_the_others_still_load(target: DuckDBTarget) -> None:
    watched = Watched(target, 4, fail='"qty"')
    plan = make_plan(target, board(**TILES, table={"columns": ["qty"]}))
    data = dashboard_data(plan, "board", watched, Filters(), overview=False, max_rows=10,
                          timeout_s=10)  # fmt: skip
    amount, qty, line = data.charts
    assert qty.error == 'no access to "qty"' and qty.points == []
    assert amount.error is None and len(amount.points) == 5 and line.points
    assert data.kpis[0].error is None and data.kpis[0].value is not None
    assert data.table is not None and data.table.error == 'no access to "qty"'
    assert data.table.columns[0].name == "qty"
    # Highlights still come from the charts that loaded.
    assert any("amount" in h.why or "Revenue" in h.text for h in data.highlights)
    assert all("qty" not in h.why for h in data.highlights)


def test_tiles_have_no_value_when_the_filters_leave_no_rows(target: DuckDBTarget) -> None:
    config = {"date": {"column": "day"}, "kpis": [REVENUE, {"measure": {"count": "sale_id"}}]}
    data = data_for(target, config, Filters(date_from=dt.date(2030, 1, 1)), overview=False)
    assert [k.value for k in data.kpis] == [None, None]
    assert data_for(target, config, overview=False).kpis[1].value == 1820
