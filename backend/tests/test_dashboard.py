"""Dashboard tool: format, checks and (further down) its queries, highlights and data quality."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml

from app.engine.compiler import CompileError
from app.engine.graph import check_workflow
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
               CASE WHEN i % 97 = 0 THEN -1 ELSE 1 + i % 3 END AS qty
        FROM range(1, 1821) t(i)"""
    )
    con.execute(
        """CREATE TABLE s.people AS SELECT * FROM (VALUES
            (1, 'ann@x.org', 'Ann'), (2, 'bob@x.org', 'Bob'), (3, 'cid@x.org', 'Cid'),
            (4, 'dee@x.org', 'Dee'), (5, 'eve@x.org', 'Eve'), (6, 'fay@x.org', 'Fay'),
            (7, 'gus@x.org', 'Gus'), (8, 'hal@x.org', 'Hal'), (9, 'ivy@x.org', 'Ivy'),
            (10, 'jo@x.org', 'Jo'), (11, 'kim@x.org', 'Kim'), (12, 'ann@x.org', 'Ann'),
            (13, ' lee@x.org', 'Lee'), (12, 'ann@x.org', 'Ann')
        ) t(person_id, email, name)"""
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
    "date": {"column": "day", "period": "month"},
    "filters": ["region"],
    "kpis": [
        {"label": "Revenue", "measure": {"sum": "amount"}},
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
    assert "    kpis:\n    - {label: Revenue, measure: {sum: amount}}\n" in text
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
