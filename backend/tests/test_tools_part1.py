"""Planner + compiler + the first five tools, checked by running the SQL in DuckDB."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import pytest

from app.engine.compiler import CompileError, compile_query
from app.engine.planner import Plan, plan_workflow
from app.engine.runner import run_outputs
from app.engine.tools.base import PlanContext
from app.engine.workflow import workflow_from_data
from app.targets.duckdb_target import DuckDBTarget

PEOPLE = [
    (1, "Ann", "North", 34, date(2024, 1, 5), Decimal("7.50")),
    (2, "Bob", "South", None, date(2025, 3, 1), None),
    (3, "Cid", None, 51, date(2023, 7, 15), Decimal("9.25")),
    (4, "Dee", "North", 28, None, Decimal("6.00")),
    (5, "Eve", "East", 40, date(2026, 2, 2), Decimal("8.10")),
]
PEOPLE_COLUMNS = ["id", "name", "region", "age", "joined", "score"]


@pytest.fixture(scope="module")
def target(tmp_path_factory: pytest.TempPathFactory) -> DuckDBTarget:
    db = tmp_path_factory.mktemp("fx") / "fx.duckdb"
    con = duckdb.connect(str(db))
    con.execute("CREATE SCHEMA s")
    con.execute(
        "CREATE TABLE s.people (id INTEGER, name VARCHAR, region VARCHAR, age INTEGER, "
        "joined DATE, score DECIMAL(6, 2))"
    )
    con.executemany("INSERT INTO s.people VALUES (?, ?, ?, ?, ?, ?)", PEOPLE)
    con.execute("CREATE TABLE s.codes (code VARCHAR)")
    con.executemany("INSERT INTO s.codes VALUES (?)", [("12",), ("abc",), (None,)])
    con.close()
    return DuckDBTarget({"fx": db})


def make_plan(target: DuckDBTarget, steps: dict[str, Any]) -> Plan:
    workflow = workflow_from_data(
        {"name": "t", "version": 1, "connection": "local", "steps": steps}
    )
    return plan_workflow(workflow, PlanContext(target.describe_table))


def run(target: DuckDBTarget, steps: dict[str, Any], ref: str) -> list[dict[str, Any]]:
    plan = make_plan(target, steps)
    assert plan.ok, plan.issues
    result = target.execute(compile_query(plan, ref, "duckdb"), 1000, 10)
    names = [c.name for c in result.columns]
    return [dict(zip(names, row, strict=True)) for row in result.rows]


def columns_of(plan: Plan, step: str, port: str = "out") -> list[tuple[str, str]]:
    return [(c.name, c.type) for c in plan.steps[step].outputs[port]]


def issue_of(plan: Plan, step: str) -> tuple[str, str | None]:
    issues = plan.steps[step].issues
    assert plan.steps[step].status == "error" and len(issues) == 1, issues
    return issues[0].message, issues[0].field


PEOPLE_INPUT = {"p": {"tool": "input", "table": "fx.s.people"}}


# ---------------------------------------------------------------- input


def test_input_columns_and_rows(target: DuckDBTarget) -> None:
    plan = make_plan(target, PEOPLE_INPUT)
    assert columns_of(plan, "p") == [
        ("id", "integer"), ("name", "string"), ("region", "string"), ("age", "integer"),
        ("joined", "date"), ("score", "decimal"),
    ]  # fmt: skip
    rows = run(target, PEOPLE_INPUT, "p")
    assert [tuple(r.values()) for r in rows] == PEOPLE


def test_input_unknown_table(target: DuckDBTarget) -> None:
    plan = make_plan(target, {"p": {"tool": "input", "table": "fx.s.nobody"}})
    message, field = issue_of(plan, "p")
    assert "not found" in message and field == "table"


# ---------------------------------------------------------------- select


def test_select_keep_rename_cast(target: DuckDBTarget) -> None:
    steps = PEOPLE_INPUT | {
        "s": {"tool": "select", "input": "p", "keep": ["NAME", "id", "age"],
              "rename": {"name": "Full Name"}, "cast": {"age": "string"}},
    }  # fmt: skip
    plan = make_plan(target, steps)
    assert columns_of(plan, "s") == [("Full Name", "string"), ("id", "integer"), ("age", "string")]
    rows = run(target, steps, "s")
    assert rows[0] == {"Full Name": "Ann", "id": 1, "age": "34"}
    assert rows[1]["age"] is None


def test_select_drop_keeps_original_order(target: DuckDBTarget) -> None:
    steps = PEOPLE_INPUT | {"s": {"tool": "select", "input": "p", "drop": ["score", "region"]}}
    plan = make_plan(target, steps)
    assert [n for n, _ in columns_of(plan, "s")] == ["id", "name", "age", "joined"]


def test_select_cast_turns_bad_values_into_null(target: DuckDBTarget) -> None:
    steps = {
        "c": {"tool": "input", "table": "fx.s.codes"},
        "s": {"tool": "select", "input": "c", "cast": {"code": "integer"}},
    }
    assert [r["code"] for r in run(target, steps, "s")] == [12, None, None]


def test_select_cast_warns_about_values_that_became_empty(target: DuckDBTarget) -> None:
    steps = {
        "c": {"tool": "input", "table": "fx.s.codes"},  # '12', 'abc', NULL
        "s": {"tool": "select", "input": "c", "rename": {"code": "Code"},
              "cast": {"code": "integer"}},
        "ok": {"tool": "select", "input": "c", "cast": {"code": "string"}},
        "p": {"tool": "input", "table": "fx.s.people"},
        "many": {"tool": "select", "input": "p", "cast": {"name": "integer", "region": "date"}},
    }  # fmt: skip
    plan = make_plan(target, steps)
    outputs = [("s", "out"), ("ok", "out"), ("many", "out"), ("c", "out")]
    results = run_outputs(plan, target, outputs, max_rows=10, timeout_s=10)
    assert results[("s", "out")].warnings == [
        "1 value in `code` couldn't be converted to integer and is now empty"
    ]
    assert results[("s", "out")].error is None
    assert results[("ok", "out")].warnings == []
    assert results[("c", "out")].warnings == []
    assert results[("many", "out")].warnings == [
        "5 values in `name` couldn't be converted to integer and are now empty",
        "4 values in `region` couldn't be converted to date and are now empty",
    ]


@pytest.mark.parametrize(
    ("config", "message", "field"),
    [
        ({"keep": ["nme"]}, "unknown column 'nme' (did you mean 'name'?)", "keep"),
        ({"keep": ["id", "ID"]}, "column 'id' is listed twice", "keep"),
        ({"drop": ["nope"]}, "unknown column 'nope'", "drop"),
        ({"keep": ["id"], "rename": {"name": "n"}}, "'name' is dropped, so it can't be renamed",
         "rename"),
        ({"drop": ["age"], "cast": {"age": "string"}}, "can't be cast", "cast"),
        ({"rename": {"name": "REGION"}}, "two columns would be named 'REGION' and 'region'",
         "rename"),
        ({"drop": PEOPLE_COLUMNS}, "no columns left", "drop"),
    ],
)  # fmt: skip
def test_select_errors(target: DuckDBTarget, config: dict, message: str, field: str) -> None:
    plan = make_plan(target, PEOPLE_INPUT | {"s": {"tool": "select", "input": "p", **config}})
    got_message, got_field = issue_of(plan, "s")
    assert message in got_message and got_field == field


# ---------------------------------------------------------------- filter


def test_filter_splits_rows_and_null_goes_to_false(target: DuckDBTarget) -> None:
    steps = PEOPLE_INPUT | {"f": {"tool": "filter", "input": "p", "where": "age > 30"}}
    kept = [r["name"] for r in run(target, steps, "f")]
    rest = [r["name"] for r in run(target, steps, "f.false")]
    assert kept == ["Ann", "Cid", "Eve"]
    assert rest == ["Bob", "Dee"]  # Bob's age is NULL
    assert run(target, steps, "f.true") == run(target, steps, "f")


def test_filter_on_a_boolean_column(target: DuckDBTarget) -> None:
    steps = PEOPLE_INPUT | {
        "m": {"tool": "formula", "input": "p", "set": {"Senior": "age >= 40"}},
        "f": {"tool": "filter", "input": "m", "where": "senior"},
    }
    assert [r["name"] for r in run(target, steps, "f")] == ["Cid", "Eve"]
    assert [r["name"] for r in run(target, steps, "f.false")] == ["Ann", "Bob", "Dee"]


@pytest.mark.parametrize(
    ("where", "message"),
    [
        ("age + 1", "must give true or false, but gives a integer"),
        ("upper(name)", "must give true or false, but gives a string"),
        ("agee > 1", "unknown column 'agee' (did you mean 'age'?)"),
        ("sum(age) > 1", "use a Summarize step"),
        ("age > 1; DROP TABLE x", "';' is not allowed"),
    ],
)
def test_filter_errors(target: DuckDBTarget, where: str, message: str) -> None:
    plan = make_plan(target, PEOPLE_INPUT | {"f": {"tool": "filter", "input": "p", "where": where}})
    got_message, field = issue_of(plan, "f")
    assert message in got_message and field == "where"


# ---------------------------------------------------------------- formula


def test_formula_adds_and_replaces_columns_in_order(target: DuckDBTarget) -> None:
    steps = PEOPLE_INPUT | {
        "m": {"tool": "formula", "input": "p", "set": {
            "AGE": "coalesce(age, 0) + 1",   # replaces age in place (name matched ignoring case)
            "age_next": "age + 1",           # uses the new age
            "label": "upper(name) || '-' || coalesce(region, '?')",
            "Score": "score * 2",
        }},
    }  # fmt: skip
    plan = make_plan(target, steps)
    assert columns_of(plan, "m") == [
        ("id", "integer"), ("name", "string"), ("region", "string"), ("age", "integer"),
        ("joined", "date"), ("score", "decimal"), ("age_next", "integer"), ("label", "string"),
    ]  # fmt: skip
    rows = run(target, steps, "m")
    assert [(r["age"], r["age_next"]) for r in rows] == [
        (35, 36),
        (1, 2),
        (52, 53),
        (29, 30),
        (41, 42),
    ]
    assert rows[2]["label"] == "CID-?"
    assert rows[0]["score"] == Decimal("15.00")


def test_formula_type_unknown_is_allowed(target: DuckDBTarget) -> None:
    steps = PEOPLE_INPUT | {"m": {"tool": "formula", "input": "p", "set": {"nothing": "NULL"}}}
    plan = make_plan(target, steps)
    assert columns_of(plan, "m")[-1] == ("nothing", "unknown")
    assert run(target, steps, "m")[0]["nothing"] is None


def test_formula_cannot_use_a_column_defined_later(target: DuckDBTarget) -> None:
    steps = PEOPLE_INPUT | {
        "m": {"tool": "formula", "input": "p", "set": {"a": "b + 1", "b": "1"}},
    }
    message, field = issue_of(make_plan(target, steps), "m")
    assert "unknown column 'b'" in message and field == "set.a"


# ---------------------------------------------------------------- sort


def test_sort_desc_with_nulls_last_and_several_keys(target: DuckDBTarget) -> None:
    steps = PEOPLE_INPUT | {
        "s": {"tool": "sort", "input": "p", "by": {"region": "asc", "age": "desc"}}
    }
    assert [r["name"] for r in run(target, steps, "s")] == ["Eve", "Ann", "Dee", "Bob", "Cid"]
    steps["s"]["by"] = {"age": "desc"}
    assert [r["age"] for r in run(target, steps, "s")] == [51, 40, 34, 28, None]


def test_sort_errors(target: DuckDBTarget) -> None:
    plan = make_plan(
        target, PEOPLE_INPUT | {"s": {"tool": "sort", "input": "p", "by": {"x": "asc"}}}
    )
    message, field = issue_of(plan, "s")
    assert "unknown column 'x'" in message and field == "by.x"


# ---------------------------------------------------------------- planner


def test_steps_after_an_error_are_blocked(target: DuckDBTarget) -> None:
    plan = make_plan(target, PEOPLE_INPUT | {
        "bad": {"tool": "filter", "input": "p", "where": "nope > 1"},
        "after": {"tool": "sort", "input": "bad", "by": {"age": "asc"}},
        "after_after": {"tool": "sort", "input": "after.out", "by": {"age": "asc"}},
        "fine": {"tool": "sort", "input": "p", "by": {"age": "asc"}},
        "broken": {"tool": "filter", "input": "p"},
    })  # fmt: skip
    status = {name: s.status for name, s in plan.steps.items()}
    assert status == {"p": "ok", "bad": "error", "after": "blocked", "after_after": "blocked",
                      "fine": "ok", "broken": "error"}  # fmt: skip
    assert not plan.ok
    assert [i.step for i in plan.issues] == ["bad", "broken"]
    assert plan.order == ["p", "fine"]


def test_reserved_words_as_step_and_column_names(target: DuckDBTarget) -> None:
    steps = {
        "select": {"tool": "input", "table": "fx.s.people"},
        "order": {"tool": "formula", "input": "select", "set": {"from": "id * 10"}},
        "true": {"tool": "filter", "input": "order", "where": '"from" > 20'},
        "where": {"tool": "sort", "input": "true.false", "by": {"from": "desc"}},
    }
    assert [r["from"] for r in run(target, steps, "where")] == [20, 10]


# ---------------------------------------------------------------- compiler


def test_query_contains_only_the_steps_it_needs(target: DuckDBTarget) -> None:
    plan = make_plan(target, PEOPLE_INPUT | {
        "f": {"tool": "filter", "input": "p", "where": "age > 30"},
        "other": {"tool": "sort", "input": "p", "by": {"age": "asc"}},
    })  # fmt: skip
    sql = compile_query(plan, "f.false", "duckdb")
    assert '"p" AS' in sql and '"f_false" AS' in sql
    assert '"other"' not in sql and '"f" AS' not in sql


def test_cte_names_never_clash_with_step_names(target: DuckDBTarget) -> None:
    steps = PEOPLE_INPUT | {
        "f": {"tool": "filter", "input": "p", "where": "age > 30"},
        "f_false": {"tool": "sort", "input": "f.false", "by": {"id": "desc"}},
    }
    assert [r["id"] for r in run(target, steps, "f_false")] == [4, 2]


def test_compile_refuses_steps_that_are_not_ok(target: DuckDBTarget) -> None:
    plan = make_plan(target, PEOPLE_INPUT | {"bad": {"tool": "filter", "input": "p", "where": "x"}})
    with pytest.raises(CompileError, match="can't run: it is error"):
        compile_query(plan, "bad", "duckdb")
    with pytest.raises(CompileError, match="unknown step"):
        compile_query(plan, "missing", "duckdb")
    with pytest.raises(CompileError, match="no output 'false'"):
        compile_query(plan, "p.false", "duckdb")


def test_same_plan_compiles_for_databricks(target: DuckDBTarget) -> None:
    plan = make_plan(target, PEOPLE_INPUT | {
        "m": {"tool": "formula", "input": "p", "set": {"Big Score": "score * 2"}},
        "f": {"tool": "filter", "input": "m", "where": "region IN ('North') AND age > 30"},
        "s": {"tool": "select", "input": "f.false", "cast": {"age": "string"}},
    })  # fmt: skip
    sql = compile_query(plan, "s", "databricks")
    assert "`fx`.`s`.`people`" in sql and "`Big Score`" in sql and "TRY_CAST" in sql


def test_compiled_sql_cannot_be_hijacked_by_names(target: DuckDBTarget, tmp_path: Path) -> None:
    # Column and output names are always quoted, so odd names stay names.
    steps = PEOPLE_INPUT | {
        "m": {"tool": "formula", "input": "p", "set": {'x"; DROP TABLE t; --': "1"}},
    }
    rows = run(target, steps, "m")
    assert rows[0]['x"; DROP TABLE t; --'] == 1
