"""Data-quality checks, scores and fixes (app/engine/quality.py)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import duckdb
import pytest
from sqlglot import exp

from app.engine.planner import Plan, plan_workflow
from app.engine.quality import (
    ALL_COLUMNS,
    Cell,
    Issue,
    Profiled,
    QualityReport,
    Step,
    band,
    quality_reports,
    score,
)
from app.engine.tools.base import PlanContext
from app.engine.workflow import workflow_from_data
from app.targets.duckdb_target import DuckDBTarget

TODAY = dt.date(2026, 12, 10)


@pytest.fixture(scope="module")
def target(tmp_path_factory: pytest.TempPathFactory) -> DuckDBTarget:
    """Three tables with planted problems; the counts are worked out in the comments."""
    db = tmp_path_factory.mktemp("quality") / "q.duckdb"
    con = duckdb.connect(str(db))
    con.execute("CREATE SCHEMA s")
    # 200 people, person_id unique. Rows 191-193 repeat the e-mail of 1-3. Region: empty for
    # i % 20 = 0 (10 rows) and blank for 21, 22; 'north' (31-33) and ' South' (34) are other
    # spellings. Signup: #7 in the future, #8 before 1900.
    con.execute("""CREATE TABLE s.people AS SELECT i AS person_id,
        CASE WHEN i IN (191, 192, 193) THEN 'p' || (i - 190) || '@x.org'
             ELSE 'p' || i || '@x.org' END
            AS email,
        CASE WHEN i % 20 = 0 THEN NULL WHEN i IN (21, 22) THEN ''
             WHEN i IN (31, 32, 33) THEN 'north' WHEN i = 34 THEN ' South'
             WHEN i % 4 = 0 THEN 'North' WHEN i % 4 = 1 THEN 'South'
             WHEN i % 4 = 2 THEN 'East' ELSE 'West' END AS region,
        CASE WHEN i = 7 THEN DATE '2099-01-01' WHEN i = 8 THEN DATE '1850-01-01'
             ELSE DATE '2020-01-01' + i::INT END AS signup_date
        FROM range(1, 201) t(i)""")
    # 300 orders of people 10-189. Orders 1-4 refer to person 500 (missing). Orders 10-12 are
    # dated before their person's signup (so is their ship date). Orders 50, 51 ship before
    # they are ordered. Amount negative for 60, 61; discount 150% for 70, 71.
    con.execute("""CREATE TABLE s.orders AS SELECT j AS order_id,
        CASE WHEN j <= 4 THEN 500 ELSE 10 + j % 180 END AS person_id,
        CASE WHEN j IN (10, 11, 12) THEN DATE '2019-01-01' ELSE DATE '2021-01-01' + j::INT END
            AS order_date,
        CASE WHEN j IN (10, 11, 12) THEN DATE '2019-01-03'
             WHEN j IN (50, 51) THEN DATE '2021-01-01' + j::INT - 5
             ELSE DATE '2021-01-01' + j::INT + 2 END AS ship_date,
        CASE WHEN j IN (60, 61) THEN -3 ELSE 10 + j % 7 END::DECIMAL(10, 2) AS amount,
        CASE WHEN j IN (70, 71) THEN 1.5 ELSE (j % 5) / 10 END::DECIMAL(4, 2) AS discount
        FROM range(1, 301) t(j)""")
    # 300 log rows plus a copy of row 50: log_id 50 twice, and row 300 has id 299. x is 0-9
    # with one 1000 (far out, 1 of 301 values is rare); y has 15 big values (5%: not rare).
    con.execute("""CREATE TABLE s.log AS
        SELECT CASE WHEN i = 300 THEN 299 ELSE i END AS log_id,
               CASE WHEN i = 77 THEN 1000 ELSE i % 10 END AS x,
               CASE WHEN i % 20 = 0 THEN 5000 ELSE i % 10 END AS y
        FROM range(1, 301) t(i)""")
    con.execute("INSERT INTO s.log SELECT * FROM s.log WHERE log_id = 50")
    # Empty values at 0.5 %, 5 % and 20 %, and one empty id: low, medium, high, high.
    con.execute("""CREATE TABLE s.empties AS SELECT
        CASE WHEN i = 1 THEN NULL ELSE i END AS thing_id,
        CASE WHEN i <= 5 THEN NULL ELSE 'a' END AS rare,
        CASE WHEN i <= 50 THEN NULL ELSE 'a' END AS some,
        CASE WHEN i <= 200 THEN NULL ELSE 'a' END AS many
        FROM range(1, 1001) t(i)""")
    con.close()
    return DuckDBTarget({"d": db})


def plan_for(target: Any, steps: dict[str, Any]) -> Plan:
    workflow = workflow_from_data({"name": "q", "version": 1, "connection": "local",
                                   "steps": steps})  # fmt: skip
    plan = plan_workflow(workflow, PlanContext(target.describe_table))
    assert plan.ok, plan.issues
    return plan


def inputs(*tables: str) -> dict[str, Any]:
    return {t: {"tool": "input", "table": f"d.s.{t}"} for t in tables}


def reports(target: Any, steps: dict[str, Any], refs: list[str], **kw: Any) -> list[QualityReport]:
    plan = plan_for(target, steps)
    return quality_reports(plan, refs, target, timeout_s=10, today=TODAY, **kw)


def found(report: QualityReport) -> dict[str, int]:
    return {i.id: i.affected for i in report.issues}


@pytest.fixture(scope="module")
def three(target: DuckDBTarget) -> dict[str, QualityReport]:
    names = ["people", "orders", "log"]
    return {r.step: r for r in reports(target, inputs(*names), names)}


def test_finds_every_planted_problem_with_exact_counts(three: dict[str, QualityReport]) -> None:
    assert found(three["people"]) == {
        "empty:region": 12,
        "repeated_identifier:email": 3,
        "date_range:signup_date": 2,
        "spaces:region": 1,
        "spelling:region": 4,
    }
    assert found(three["orders"]) == {
        "missing_reference:person_id": 4,
        "reference_date_order:order_date,person_id": 3,
        "reference_date_order:ship_date,person_id": 3,
        "date_order:order_date,ship_date": 2,
        "negative:amount": 2,
        "percent_range:discount": 2,
    }
    assert found(three["log"]) == {
        "repeated_id:log_id": 2,
        "duplicate_rows:*": 1,
        "far_out:x": 1,
    }
    assert three["orders"].source == "d.s.orders" and three["orders"].rows == 300


def test_checks_that_found_nothing_or_too_much_are_listed(three: dict[str, QualityReport]) -> None:
    log = {c.id: c for c in three["log"].checks}
    assert log["far_out:y"].status == "not_reported" and log["far_out:y"].affected == 15
    assert "normal spread" in log["far_out:y"].note
    orders = {c.id: c for c in three["orders"].checks}
    assert orders["repeated_id:order_id"].status == "passed"
    assert orders["empty:amount"].status == "passed"
    # A 150% discount counts once: as a percentage, not also as far out (or negative).
    assert orders["far_out:discount"].affected == 0
    assert orders["far_out:amount"].affected == 0  # the -3s are negatives, not far out
    assert "negative:discount" not in orders


def test_the_explanations_carry_the_numbers(three: dict[str, QualityReport]) -> None:
    text = {i.id: i.explanation for i in three["people"].issues + three["orders"].issues}
    assert text["empty:region"] == "12 rows of 200 (6%) have no region."
    assert text["repeated_identifier:email"] == (
        "3 rows repeat an email that an earlier row has (200 values, 197 different)."
    )
    assert text["date_range:signup_date"] == (
        "2 rows have an odd signup_date: 1 in the future (latest 2099-01-01) and 1 before 1900 "
        "(earliest 1850-01-01)."
    )
    assert text["spelling:region"].startswith(
        "4 rows write region differently from its most common spelling ("
    )
    assert "'north' for 'North'" in text["spelling:region"]
    assert text["percent_range:discount"] == (
        "2 rows have a discount outside 0–100% (lowest 0%, highest 150%)."
    )
    assert text["reference_date_order:order_date,person_id"] == (
        "3 rows have order_date before the signup_date of their person_id in people; 99% of the "
        "rows have it on or after."
    )
    assert text["missing_reference:person_id"] == (
        "4 rows have a person_id that isn't in people; 98,7% of the person_id values are found."
    )


@pytest.mark.parametrize(
    ("column", "severity"),
    [("rare", "low"), ("some", "medium"), ("many", "high"), ("thing_id", "high")],
)
def test_severity_of_empty_values_follows_the_share(
    target: DuckDBTarget, column: str, severity: str
) -> None:
    (report,) = reports(target, inputs("empties"), ["empties"])
    issue = next(i for i in report.issues if i.id == f"empty:{column}")
    assert issue.severity == severity


def test_issues_are_sorted_by_impact(three: dict[str, QualityReport]) -> None:
    impacts = [i.impact for i in three["people"].issues]
    assert impacts == sorted(impacts, reverse=True)
    # region empty: 12 rows × medium (2) = 24; spelling: 4 × medium = 8; email: 3 × high = 9.
    assert [i.id for i in three["people"].issues][:3] == [
        "empty:region", "repeated_identifier:email", "spelling:region",
    ]  # fmt: skip


def issue(kind: str, dimension: str, severity: str, affected: int, rows: int = 1000) -> Issue:
    return Issue(f"{kind}:c", kind, dimension, ["c"], severity, affected, rows, "", "", None, "",
                 "", exp.true())  # fmt: skip


def test_score_formula_worked_example() -> None:
    # 1,000 rows. Completeness: 3 columns checked, 21 empty values (medium):
    #   100 - 5 - 21 / 3,000 = 94.3. Validity: 2 columns, 12 negatives (high) and 4 values with
    #   spaces (low): 100 - 15 - 16 / 2,000 = 84.2. Uniqueness: checked, no problem: 100.
    #   Consistency: not checked. Overall: the weakest, 84.2.
    issues = [
        issue("empty", "completeness", "medium", 21),
        issue("negative", "validity", "high", 12),
        issue("spaces", "validity", "low", 4),
    ]
    grid = [Cell(c, "completeness", True) for c in "abc"] + [
        Cell("a", "validity", True), Cell("b", "validity", True), Cell("*", "uniqueness", True),
    ]  # fmt: skip
    grid[0].affected, grid[3].affected, grid[4].affected = 21, 12, 4
    overall, dims = score(issues, grid, 1000)
    by_name = {d.name: d for d in dims}
    assert by_name["completeness"].score == 94.3 and by_name["completeness"].points == 5
    assert by_name["validity"].score == 84.2 and by_name["validity"].band == "attention"
    assert by_name["validity"].worst == "negative:c"
    assert (by_name["validity"].affected_values, by_name["validity"].checked_values) == (16, 2000)
    assert by_name["uniqueness"].score == 100
    assert by_name["consistency"].score is None and not by_name["consistency"].checked
    assert overall == 84.2
    # Never below 0.
    grid[0].affected = 3000
    assert score(issues, grid, 1000)[0] == 0


@pytest.mark.parametrize(("value", "name"), [(90, "good"), (89.9, "attention"), (70, "attention"),
                                             (69.9, "poor")])  # fmt: skip
def test_bands(value: float, name: str) -> None:
    assert band(value) == name


def test_report_score_is_the_weakest_dimension(three: dict[str, QualityReport]) -> None:
    for report in three.values():
        assert report.score == min(d.score for d in report.dimensions if d.score is not None)
    people = {d.name: d for d in three["people"].dimensions}
    # Uniqueness: repeated emails (high), 3 of 200 rows × 4 checked cells.
    # Uniqueness: repeated emails (high), 3 of 200 rows × 3 checked cells (person_id, email,
    # whole rows).
    assert people["uniqueness"].score == round(100 - 15 - 100 * 3 / 600, 1)


def test_accepted_issues_dont_count_but_stay_visible(target: DuckDBTarget) -> None:
    accept = frozenset({"empty:region", "spelling:region", "empty:gone"})
    (report,) = reports(target, inputs("people"), ["people"], accepted=accept)
    assert report.accepted == ["empty:region", "spelling:region"]
    assert report.unused_accepted == ["empty:gone"]  # no such check: shown, not ignored
    assert "empty:region" in {i.id for i in report.issues}
    completeness = next(d for d in report.dimensions if d.name == "completeness")
    assert completeness.score == 100 and completeness.issues == []
    cell = next(c for c in report.cells if (c.column, c.dimension) == ("region", "completeness"))
    assert (cell.affected, cell.accepted, cell.severity) == (0, True, None)


def test_heat_map_cells(three: dict[str, QualityReport]) -> None:
    def cell(report: str, column: str, dimension: str) -> tuple[int, str | None, bool]:
        c = next(c for c in three[report].cells if (c.column, c.dimension) == (column, dimension))
        return c.affected, c.severity, c.checked

    assert cell("people", "region", "completeness") == (12, "medium", True)
    assert cell("people", "region", "consistency") == (4, "medium", True)
    assert cell("people", "email", "consistency") == (0, None, False)
    # order_date has two consistency problems (2 + 3 rows): one extra query counts the union.
    assert cell("orders", "order_date", "consistency") == (5, "high", True)
    assert cell("log", ALL_COLUMNS, "uniqueness") == (1, "high", True)


class Counting:
    """Counts the queries a target runs."""

    def __init__(self, inner: DuckDBTarget) -> None:
        self.inner, self.name, self.dialect = inner, inner.name, inner.dialect
        self.max_parallel, self.sql = 1, []

    def describe_table(self, table: str) -> Any:
        return self.inner.describe_table(table)

    def execute(self, sql: str, max_rows: int, timeout_s: float) -> Any:
        self.sql.append(sql)
        return self.inner.execute(sql, max_rows, timeout_s)


@pytest.mark.parametrize(
    ("table", "queries"),
    [
        ("orders", 2),  # profile + detail (far out); no window: order_id is unique
        ("log", 2),  # profile + detail (repeated ids, duplicate rows, far out)
        ("people", 3),  # profile + detail (repeated emails) + the spellings of region
        ("empties", 2),  # profile + detail (duplicate rows: no column is a unique key)
    ],
)
def test_few_queries_per_table(target: DuckDBTarget, table: str, queries: int) -> None:
    counting = Counting(target)
    reports(counting, inputs(table), [table])
    assert len(counting.sql) == queries


def test_profile_query_uses_approximate_quantiles_and_works_on_databricks(
    target: DuckDBTarget,
) -> None:
    plan = plan_for(target, inputs("orders"))
    profiled = Profiled(Step(plan, "orders", target, 10), TODAY)
    profiled.profile()
    query = profiled.step.select(profiled.p.expressions)
    assert "APPROX_QUANTILE(" in query.sql(dialect="duckdb")
    databricks = query.sql(dialect="databricks")
    assert "PERCENTILE_APPROX(" in databricks and "PERCENTILE_CONT" not in databricks


def apply_fixes(steps: dict[str, Any], step: str, report: QualityReport) -> tuple[dict, str]:
    """Chain every fix step after ``step``; returns the steps and the last one."""
    steps = dict(steps)
    last = step
    for i, found_issue in enumerate(report.issues):
        if found_issue.fix:
            name = f"fix_{i}"
            steps[name] = {**found_issue.fix, "input": last, "fixes": step}
            last = name
    return steps, last


@pytest.mark.parametrize("table", ["people", "orders", "log"])
def test_workflow_fixes_run_and_remove_their_issue(
    target: DuckDBTarget, three: dict[str, QualityReport], table: str
) -> None:
    steps, last = apply_fixes(inputs("people", "orders", "log"), table, three[table])
    others = ["people", "orders", "log"]
    others[others.index(table)] = last
    after = {r.step: r for r in reports(target, steps, others)}[last]
    fixed = {i.id for i in three[table].issues if i.fix}
    assert fixed and not fixed & set(found(after))
    # Every dimension whose issues were all fixed is now 100; the overall score never drops
    # (orders keep the problems that can only be fixed at the source).
    before = {d.name: d for d in three[table].dimensions}
    for dimension in after.dimensions:
        if before[dimension.name].issues and set(before[dimension.name].issues) <= fixed:
            assert dimension.score in (100, None), dimension.name  # None: nothing left to check
    assert after.score >= three[table].score
    if table == "people":  # every people issue has a fix step
        assert after.issues == [] and after.score == 100


def test_fixes_that_need_other_tools_or_the_source(three: dict[str, QualityReport]) -> None:
    fixes = {i.id: (i.fix, i.fix_note) for i in three["log"].issues + three["orders"].issues}
    assert fixes["repeated_id:log_id"][0] == {
        "tool": "unique", "keys": ["log_id"], "keep": "first", "order_by": {"log_id": "asc"},
    }  # fmt: skip
    assert fixes["duplicate_rows:*"][0] == {"tool": "unique", "keys": ["log_id", "x", "y"],
                                            "keep": "first"}  # fmt: skip
    assert fixes["far_out:x"][0] is None and "may be real" in fixes["far_out:x"][1]
    assert fixes["missing_reference:person_id"][0] is None
    advice = {i.id: i.source_advice for i in three["orders"].issues}
    assert advice["missing_reference:person_id"] == (
        "Add the missing person_id values to people, or correct the references."
    )
    assert advice["reference_date_order:order_date,person_id"] == (
        "Correct the dates: order_date should not come before signup_date of the person_id it "
        "refers to."
    )


def test_links_need_an_id_that_is_unique_in_the_other_step(target: DuckDBTarget) -> None:
    # log_id repeats in log, so nothing can refer to it; alone, orders has no links.
    (orders,) = reports(target, inputs("orders"), ["orders"])
    assert not any(i.kind in ("missing_reference", "reference_date_order")
                   for i in orders.issues)  # fmt: skip


# ---------------------------------------------------------------- the demo data


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> DuckDBTarget:
    from app.demo_data import generate, write_duckdb

    db = tmp_path_factory.mktemp("demo") / "demo.duckdb"
    write_duckdb(generate(seed=42, scale=0.2), db)
    return DuckDBTarget({"demo": db})


def test_demo_inputs_show_exactly_the_deliberate_problems(demo: DuckDBTarget) -> None:
    tables = ["customers", "orders", "order_lines", "products", "stores", "returns", "campaigns"]
    steps = {t: {"tool": "input", "table": f"demo.sales.{t}"} for t in tables}
    by_step = {r.step: r for r in reports(demo, steps, tables)}
    assert set(found(by_step["customers"])) == {"empty:region", "repeated_identifier:email"}
    assert set(found(by_step["orders"])) == {"reference_date_order:order_date,customer_id"}
    assert found(by_step["orders"])["reference_date_order:order_date,customer_id"] == 3
    assert set(found(by_step["order_lines"])) == {"negative:quantity", "percent_range:discount"}
    for clean in ("products", "stores", "returns", "campaigns"):
        assert by_step[clean].issues == [] and by_step[clean].score == 100, clean


# ---------------------------------------------------------------- a wide, realistic table


def write_wide(path: Path) -> None:
    """5,000 customers with 60 columns: 35 optional columns that are 30–90 % empty (normal for
    e.g. fax, second address line), and a few real problems: 25 repeated e-mails, 50 empty
    values in a required column and 5 negative amounts."""
    con = duckdb.connect(str(path))
    con.execute("CREATE SCHEMA s")
    columns = [
        "i AS customer_id",
        "'c' || CASE WHEN i > 4975 THEN i - 4975 ELSE i END || '@x.org' AS email",
        "CASE WHEN i % 100 = 0 THEN NULL ELSE 'r' || i % 13 END AS required_1",
    ]
    columns += [f"'r' || (i * {k}) % 17 AS required_{k}" for k in range(2, 9)]
    columns.append("CASE WHEN i % 1000 = 0 THEN -5 ELSE (i * 7) % 1000 END AS amount_1")
    columns += [f"(i * {k + 3}) % 1000 AS amount_{k}" for k in range(2, 11)]
    columns += [f"DATE '2020-01-01' + ((i * {k + 7}) % 1500)::INT AS date_{k}" for k in range(1, 6)]
    for k in range(1, 36):
        empty = 30 + (k - 1) * 60 // 34  # 30 % … 90 % empty
        columns.append(f"CASE WHEN (i * 37 + {k}) % 100 < {empty} THEN NULL ELSE 'o' || i % 7 "
                       f"END AS optional_{k}")  # fmt: skip
    con.execute(f"CREATE TABLE s.wide AS SELECT {', '.join(columns)} FROM range(1, 5001) t(i)")
    con.close()


def test_wide_table_score_with_and_without_accepted_issues(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_wide(tmp_path / "wide.duckdb")
    wide = DuckDBTarget({"d": tmp_path / "wide.duckdb"})
    steps = {"wide": {"tool": "input", "table": "d.s.wide"}}
    (report,) = reports(wide, steps, ["wide"])
    assert len(report.checks) and report.rows == 5000
    optional = {i.id for i in report.issues if i.columns[0].startswith("optional_")}
    real = {i.id: i.affected for i in report.issues if i.id not in optional}
    assert len(optional) == 35
    assert real == {"repeated_identifier:email": 25, "empty:required_1": 50,
                    "negative:amount_1": 5}  # fmt: skip
    (accepted,) = reports(wide, steps, ["wide"], accepted=frozenset(optional))
    with capsys.disabled():
        for name, r in (("all issues", report), ("optional empties accepted", accepted)):
            dims = ", ".join(f"{d.name} {d.score}" for d in r.dimensions)
            print(f"\nwide table, {name}: score {r.score} ({r.band}); {dims}")
    # Regression (approved formula): the 35 optional columns cost completeness a lot, but the
    # score doesn't collapse; with them accepted, the 3 real problems decide it.
    assert {d.name: d.score for d in report.dimensions if d.checked} == {
        "completeness": 50.2, "uniqueness": 84.8, "validity": 85.0,
    }  # fmt: skip
    assert (report.score, report.band) == (50.2, "poor")
    assert (accepted.score, accepted.band) == (84.8, "attention")
    assert next(d for d in accepted.dimensions if d.name == "completeness").score == 95.0


def test_acceptances_come_from_the_steps_quality_settings(target: DuckDBTarget) -> None:
    steps = inputs("people")
    steps["people"]["quality"] = {"accept": [{"issue": "empty:region", "reason": "optional"}]}
    (report,) = reports(target, steps, ["people"])
    assert report.accepted == ["empty:region"] and report.unused_accepted == []
