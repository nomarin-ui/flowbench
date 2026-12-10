"""Join, Union and Summarize, checked by running the SQL in DuckDB."""

from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import pytest

from app.demo_data import generate, write_duckdb
from app.engine.compiler import compile_query
from app.engine.planner import Plan, plan_workflow
from app.engine.tools.base import PlanContext
from app.engine.workflow import load_workflow_text, workflow_from_data
from app.targets.duckdb_target import DuckDBTarget


@pytest.fixture(scope="module")
def target(tmp_path_factory: pytest.TempPathFactory) -> DuckDBTarget:
    db = tmp_path_factory.mktemp("fx") / "fx.duckdb"
    con = duckdb.connect(str(db))
    con.execute("CREATE SCHEMA s")
    con.execute(
        """CREATE TABLE s.people AS SELECT * FROM (VALUES
            (1, 'Ann', 'North', 34, 7.50::DECIMAL(6,2)),
            (2, 'Bob', 'South', NULL, NULL),
            (3, 'Cid', NULL, 51, 9.25),
            (4, 'Dee', 'North', 28, 6.00),
            (5, 'Eve', 'East', 40, 8.10)
        ) t(id, name, region, age, score)"""
    )
    con.execute(
        """CREATE TABLE s.regions AS SELECT * FROM (VALUES
            ('North', 'Nora', 'North office', 10),
            ('South', 'Sam', 'South office', 20),
            ('West', 'Wes', 'West office', 30)
        ) t(region, manager, name, id)"""
    )
    con.execute(
        """CREATE TABLE s.areas AS SELECT * FROM (VALUES
            ('North', 1.5::DOUBLE), ('North', 2.5), (NULL, 9.0)
        ) t(area, weight)"""
    )
    con.execute("CREATE TABLE s.extra AS SELECT 6 AS id, 'Fay' AS name, 'West' AS city")
    con.close()
    return DuckDBTarget({"fx": db})


INPUTS = {
    "p": {"tool": "input", "table": "fx.s.people"},
    "r": {"tool": "input", "table": "fx.s.regions"},
    "a": {"tool": "input", "table": "fx.s.areas"},
    "x": {"tool": "input", "table": "fx.s.extra"},
}


def make_plan(target: DuckDBTarget, steps: dict[str, Any]) -> Plan:
    workflow = workflow_from_data(
        {"name": "t", "version": 1, "connection": "local", "steps": INPUTS | steps}
    )
    return plan_workflow(workflow, PlanContext(target.describe_table))


def run(target: DuckDBTarget, steps: dict[str, Any], ref: str) -> list[dict[str, Any]]:
    plan = make_plan(target, steps)
    assert plan.ok, plan.issues
    result = target.execute(compile_query(plan, ref, "duckdb"), 1000, 10)
    names = [c.name for c in result.columns]
    return [dict(zip(names, row, strict=True)) for row in result.rows]


def names_of(plan: Plan, step: str, port: str = "out") -> list[str]:
    return [c.name for c in plan.steps[step].outputs[port]]


def issue_of(plan: Plan, step: str) -> tuple[str, str | None]:
    issues = plan.steps[step].issues
    assert plan.steps[step].status == "error" and len(issues) == 1, issues
    return issues[0].message, issues[0].field


JOIN = {"j": {"tool": "join", "left": "p", "right": "r", "keys": ["region"]}}


# ---------------------------------------------------------------- join


def test_join_ports_cover_every_row_once(target: DuckDBTarget) -> None:
    inner = run(target, JOIN, "j")
    left = run(target, JOIN, "j.left_unmatched")
    right = run(target, JOIN, "j.right_unmatched")
    assert sorted(r["id"] for r in inner) == [1, 2, 4]
    assert sorted(r["id"] for r in left) == [3, 5]  # Cid has no region (NULL never matches)
    assert [r["region"] for r in right] == ["West"]
    assert run(target, JOIN, "j.inner") == inner


def test_join_columns_shared_key_once_and_clashes_renamed(target: DuckDBTarget) -> None:
    plan = make_plan(target, JOIN)
    assert names_of(plan, "j", "inner") == [
        "id", "name", "region", "age", "score", "manager", "name_right", "id_right",
    ]  # fmt: skip
    assert names_of(plan, "j", "left_unmatched") == ["id", "name", "region", "age", "score"]
    assert names_of(plan, "j", "right_unmatched") == ["region", "manager", "name", "id"]
    ann = next(r for r in run(target, JOIN, "j") if r["id"] == 1)
    assert ann == {"id": 1, "name": "Ann", "region": "North", "age": 34,
                   "score": Decimal("7.50"), "manager": "Nora", "name_right": "North office",
                   "id_right": 10}  # fmt: skip


def test_two_joins_in_a_row_number_the_clashes(target: DuckDBTarget) -> None:
    steps = JOIN | {"j2": {"tool": "join", "left": "j", "right": "r", "keys": ["region"]}}
    plan = make_plan(target, steps)
    assert names_of(plan, "j2", "inner") == [
        "id", "name", "region", "age", "score", "manager", "name_right", "id_right",
        "manager_right", "name_right_2", "id_right_2",
    ]  # fmt: skip
    ann = next(r for r in run(target, steps, "j2") if r["id"] == 1)
    assert (ann["name_right"], ann["name_right_2"], ann["id_right_2"]) == (
        "North office", "North office", 10,
    )  # fmt: skip


def test_join_on_differently_named_keys_keeps_both(target: DuckDBTarget) -> None:
    steps = {"j": {"tool": "join", "left": "p", "right": "a",
                   "keys": [{"left": "region", "right": "area"}]}}  # fmt: skip
    plan = make_plan(target, steps)
    assert names_of(plan, "j", "inner")[-2:] == ["area", "weight"]
    rows = run(target, steps, "j")
    assert sorted((r["name"], r["weight"]) for r in rows) == [
        ("Ann", 1.5),
        ("Ann", 2.5),
        ("Dee", 1.5),
        ("Dee", 2.5),
    ]  # duplicates on the right give one row per match
    assert sorted(r["name"] for r in run(target, steps, "j.left_unmatched")) == [
        "Bob",
        "Cid",
        "Eve",
    ]
    assert [r["weight"] for r in run(target, steps, "j.right_unmatched")] == [9.0]


def test_join_with_itself(target: DuckDBTarget) -> None:
    steps = {"j": {"tool": "join", "left": "p", "right": "p", "keys": ["region"]}}
    rows = run(target, steps, "j")
    assert len(rows) == 6  # North 2x2 + South + East
    assert "name_right" in rows[0]


@pytest.mark.parametrize(
    ("keys", "message"),
    [
        (["regoin"], "left side: unknown column 'regoin' (did you mean 'region'?)"),
        ([{"left": "region", "right": "nope"}], "right side: unknown column 'nope'"),
        ([{"left": "id", "right": "region"}], "key 'id' is integer but 'region' is string"),
        (["region", "REGION"], "key 'region' is listed twice"),
    ],
)
def test_join_errors(target: DuckDBTarget, keys: list, message: str) -> None:
    plan = make_plan(target, {"j": {"tool": "join", "left": "p", "right": "r", "keys": keys}})
    got, field = issue_of(plan, "j")
    assert message in got and field == "keys"


def test_join_number_keys_of_different_kinds_are_fine(target: DuckDBTarget) -> None:
    steps = {
        "d": {"tool": "formula", "input": "r", "set": {"id": "cast(id AS DOUBLE) / 10"}},
        "j": {"tool": "join", "left": "p", "right": "d", "keys": ["id"]},
    }
    assert sorted(r["id"] for r in run(target, steps, "j")) == [1, 2, 3]  # 10/10, 20/10, 30/10


# ---------------------------------------------------------------- union


def test_union_by_name_fills_missing_columns(target: DuckDBTarget) -> None:
    steps = {"u": {"tool": "union", "inputs": ["p", "x"]}}
    plan = make_plan(target, steps)
    assert names_of(plan, "u") == ["id", "name", "region", "age", "score", "city"]
    rows = run(target, steps, "u")
    assert len(rows) == 6
    assert rows[-1] == {"id": 6, "name": "Fay", "region": None, "age": None, "score": None,
                        "city": "West"}  # fmt: skip
    assert rows[0]["city"] is None


def test_union_widens_number_types(target: DuckDBTarget) -> None:
    steps = {
        "half": {"tool": "formula", "input": "x", "set": {"id": "id / 2"}},  # double
        "u": {"tool": "union", "inputs": ["p", "half", "p.out"], "mode": "by_name"},
    }
    plan = make_plan(target, steps)
    assert plan.steps["u"].outputs["out"][0].type == "double"
    rows = run(target, steps, "u")
    assert len(rows) == 11 and rows[5]["id"] == 3.0


def test_union_by_position_uses_first_names(target: DuckDBTarget) -> None:
    steps = {
        "pick": {"tool": "select", "input": "r", "keep": ["id", "manager"]},
        "mine": {"tool": "select", "input": "p", "keep": ["id", "name"]},
        "u": {"tool": "union", "inputs": ["mine", "pick"], "mode": "by_position"},
    }
    plan = make_plan(target, steps)
    assert names_of(plan, "u") == ["id", "name"]
    assert [r["name"] for r in run(target, steps, "u")][-3:] == ["Nora", "Sam", "Wes"]


def test_union_errors(target: DuckDBTarget) -> None:
    plan = make_plan(target, {"u": {"tool": "union", "inputs": ["p", "r"], "mode": "by_position"}})
    assert "input 2 has 4 columns but input 1 has 5" in issue_of(plan, "u")[0]
    plan = make_plan(target, {
        "s": {"tool": "select", "input": "x", "cast": {"id": "string"}},
        "u": {"tool": "union", "inputs": ["p", "s"]},
    })  # fmt: skip
    message, field = issue_of(plan, "u")
    assert "column 'id' has different types in the inputs (integer, string)" in message
    assert field == "inputs"


# ---------------------------------------------------------------- summarize


def test_summarize_per_group_with_every_function(target: DuckDBTarget) -> None:
    steps = {"s": {"tool": "summarize", "input": "p", "group_by": ["REGION"], "measures": {
        "people": {"count": "id"}, "ages": {"count": "age"}, "total": {"sum": "score"},
        "mean": {"avg": "age"}, "youngest": {"min": "age"}, "last": {"max": "name"},
        "kinds": {"count_distinct": "region"},
    }}}  # fmt: skip
    plan = make_plan(target, steps)
    assert [(c.name, c.type) for c in plan.steps["s"].outputs["out"]] == [
        ("region", "string"), ("people", "integer"), ("ages", "integer"), ("total", "decimal"),
        ("mean", "double"), ("youngest", "integer"), ("last", "string"), ("kinds", "integer"),
    ]  # fmt: skip
    rows = {r["region"]: r for r in run(target, steps, "s")}
    assert set(rows) == {"North", "South", "East", None}  # empty region is its own group
    north = rows["North"]
    assert (north["people"], north["total"], north["mean"], north["youngest"], north["last"]) == (
        2, Decimal("13.50"), 31.0, 28, "Dee",
    )  # fmt: skip
    assert rows["South"]["ages"] == 0  # count skips empty values
    assert rows[None]["kinds"] == 0


def test_summarize_without_groups_gives_one_row(target: DuckDBTarget) -> None:
    steps = {"s": {"tool": "summarize", "input": "p", "measures": {"n": {"count": "id"}}}}
    assert run(target, steps, "s") == [{"n": 5}]


def test_summarize_groups_only_gives_distinct_values(target: DuckDBTarget) -> None:
    steps = {"s": {"tool": "summarize", "input": "r", "group_by": ["region"]}}
    assert sorted(r["region"] for r in run(target, steps, "s")) == ["North", "South", "West"]


@pytest.mark.parametrize(
    ("config", "message", "field"),
    [
        ({"measures": {"t": {"sum": "name"}}}, "sum needs a number column, but 'name' is string",
         "measures.t"),
        ({"measures": {"t": {"avg": "nope"}}}, "unknown column 'nope'", "measures.t"),
        ({"group_by": ["region", "Region"]}, "'region' is listed twice", "group_by"),
        ({"group_by": ["region"], "measures": {"REGION": {"count": "id"}}},
         "two columns would be named 'region' and 'REGION'", "measures"),
    ],
)  # fmt: skip
def test_summarize_errors(target: DuckDBTarget, config: dict, message: str, field: str) -> None:
    plan = make_plan(target, {"s": {"tool": "summarize", "input": "p", **config}})
    got, got_field = issue_of(plan, "s")
    assert message in got and got_field == field


# ---------------------------------------------------------------- end to end


def test_format_doc_example_runs_on_demo_data(tmp_path: Path) -> None:
    demo = tmp_path / "demo.duckdb"
    write_duckdb(generate(seed=42, scale=0.02), demo)
    target = DuckDBTarget({"demo": demo})
    doc = (Path(__file__).resolve().parents[2] / "docs" / "workflow-format.md").read_text(
        encoding="utf-8"
    )
    workflow = load_workflow_text(doc.split("```yaml\n", 1)[1].split("```", 1)[0])
    plan = plan_workflow(workflow, PlanContext(target.describe_table))
    assert plan.ok, plan.issues
    result = target.execute(compile_query(plan, "ranked", "duckdb"), 100, 30)
    assert [c.name for c in result.columns] == ["region", "revenue", "orders"]
    regions = [row[0] for row in result.rows]
    assert set(regions) == {"North", "South", "East", "West", "Central", None}
    revenues = [row[1] for row in result.rows]
    assert revenues == sorted(revenues, reverse=True)


# ---------------------------------------------------------------- unique


def ids(rows: list[dict[str, Any]]) -> list[int]:
    return sorted(r["id"] for r in rows)


@pytest.mark.parametrize(
    ("config", "unique", "duplicates"),
    [
        # One row per region; empty is a region too. Default order: all columns, so Ann (1).
        ({"keys": ["region"]}, [1, 2, 3, 5], [4]),
        ({"keys": ["region"], "keep": "last"}, [2, 3, 4, 5], [1]),
        ({"keys": ["region"], "order_by": {"age": "desc"}}, [1, 2, 3, 5], [4]),
        ({"keys": ["region"], "order_by": {"age": "asc"}}, [2, 3, 4, 5], [1]),
        ({"keys": ["REGION", "name"]}, [1, 2, 3, 4, 5], []),  # names match ignoring case
    ],
)
def test_unique_keeps_one_row_per_key(
    target: DuckDBTarget, config: dict, unique: list[int], duplicates: list[int]
) -> None:
    steps = {"u": {"tool": "unique", "input": "p", **config}}
    assert ids(run(target, steps, "u")) == unique
    assert ids(run(target, steps, "u.duplicates")) == duplicates
    plan = make_plan(target, steps)
    assert names_of(plan, "u", "unique") == names_of(plan, "u", "duplicates") == names_of(plan, "p")


@pytest.mark.parametrize(
    ("config", "message", "field"),
    [
        ({"keys": ["nope"]}, "unknown column 'nope'", "keys.0"),
        ({"keys": ["region", "Region"]}, "column 'region' is listed twice", "keys"),
        ({"keys": ["region"], "order_by": {"nope": "asc"}}, "unknown column 'nope'",
         "order_by.nope"),
    ],
)  # fmt: skip
def test_unique_errors(target: DuckDBTarget, config: dict, message: str, field: str) -> None:
    plan = make_plan(target, {"u": {"tool": "unique", "input": "p", **config}})
    got, got_field = issue_of(plan, "u")
    assert message in got and got_field == field


def test_unique_needs_keys() -> None:
    from app.engine.workflow import parse_step

    _, issues = parse_step("u", {"tool": "unique", "input": "p", "keys": []})
    assert issues and issues[0].field == "keys"


def test_unique_sql_works_on_databricks_too(target: DuckDBTarget) -> None:
    plan = make_plan(target, {"u": {"tool": "unique", "input": "p", "keys": ["region"]}})
    sql = compile_query(plan, "u", "databricks")
    assert "ROW_NUMBER() OVER" in sql and "PARTITION BY `region`" in sql
