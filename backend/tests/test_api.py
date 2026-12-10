"""API tests, against a temporary data folder with small generated demo data."""

import copy
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.routes import EXAMPLE_WORKFLOW, DashboardCache
from app.api.schemas import DashboardOut
from app.demo_data import generate, write_duckdb
from app.engine.workflow import load_workflow_file
from app.main import create_app
from app.settings import Settings
from app.targets.duckdb_target import DuckDBTarget


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("demo") / "demo.duckdb"
    write_duckdb(generate(seed=42, scale=0.02), path)
    return path


@pytest.fixture
def settings(tmp_path: Path, demo_db: Path) -> Settings:
    data = tmp_path / "data"
    data.mkdir()
    (data / "demo.duckdb").write_bytes(demo_db.read_bytes())
    return Settings(data_dir=data, workflows_dir=tmp_path / "workflows", preview_rows=5,
                    max_upload_bytes=10_000)  # fmt: skip


@pytest.fixture
def client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings))


def example() -> dict[str, Any]:
    return copy.deepcopy(EXAMPLE_WORKFLOW)


def upload(client: TestClient, filename: str, body: bytes):
    return client.post("/api/uploads", params={"filename": filename}, content=body,
                       headers={"content-type": "text/csv"})  # fmt: skip


# ---------------------------------------------------------------- tables


def test_tables_lists_demo_tables_with_columns(client: TestClient) -> None:
    tables = {t["name"]: t for t in client.get("/api/tables").json()}
    assert "demo.sales.orders" in tables
    assert tables["demo.sales.orders"]["columns"][3] == {"name": "order_date", "type": "date"}


# ---------------------------------------------------------------- uploads

CSV = b"Store Name,Target 2026,Opened\nNorth Mall,1500.5,2024-03-01\nWeb,900,2025-01-15\n"


def test_upload_creates_a_table_usable_in_a_workflow(client: TestClient) -> None:
    response = upload(client, "Sales Targets (2026).csv", CSV)
    assert response.status_code == 201, response.text
    table = response.json()
    assert table == {"name": "uploads.main.sales_targets_2026", "columns": [
        {"name": "Store Name", "type": "string"},
        {"name": "Target 2026", "type": "double"},
        {"name": "Opened", "type": "date"},
    ]}  # fmt: skip
    assert table["name"] in {t["name"] for t in client.get("/api/tables").json()}

    workflow = {"name": "t", "version": 1, "connection": "local", "steps": {
        "u": {"tool": "input", "table": table["name"]},
        "f": {"tool": "filter", "input": "u", "where": '"target 2026" > 1000'},
    }}  # fmt: skip
    result = client.post("/api/run", json={"workflow": workflow}).json()
    assert result["ok"], result["issues"]
    assert result["steps"]["f"]["outputs"]["true"]["result"]["rows"] == [
        ["North Mall", 1500.5, "2024-03-01"]
    ]


@pytest.mark.parametrize(
    ("filename", "table"),
    [("sales.csv", "sales"), ("SALES.CSV", "sales"), ("2026 data.csv", "t_2026_data"),
     ("my-file.v2.csv", "my_file_v2"), ("C:\\Users\\x\\Q1 report.csv", "q1_report"),
     ("café menu.csv", "caf_menu")],
)  # fmt: skip
def test_upload_makes_safe_table_names(client: TestClient, filename: str, table: str) -> None:
    response = upload(client, filename, CSV)
    assert response.status_code == 201, response.text
    assert response.json()["name"] == f"uploads.main.{table}"


@pytest.mark.parametrize("filename", ["....csv", "€€€.csv", ".csv", "___"])
def test_upload_rejects_names_without_letters_or_digits(client: TestClient, filename: str) -> None:
    response = upload(client, filename, CSV)
    assert response.status_code == 400
    assert "can't make a table name" in response.json()["detail"]


def test_upload_never_overwrites_an_existing_table(client: TestClient) -> None:
    assert upload(client, "sales.csv", CSV).status_code == 201
    response = upload(client, "Sales.csv", b"other,columns\n1,2\n")
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "a table named uploads.main.sales already exists: rename the file and upload it again"
    )
    tables = {t["name"]: t for t in client.get("/api/tables").json()}
    assert tables["uploads.main.sales"]["columns"][0]["name"] == "Store Name"


def test_upload_rejects_files_over_the_limit(client: TestClient, settings: Settings) -> None:
    big = CSV + b"x,1,2024-01-01\n" * 1000  # > 10,000 bytes (the test limit)
    response = upload(client, "big.csv", big)
    assert response.status_code == 413
    assert "larger than" in response.json()["detail"]
    assert not any(t["name"].endswith(".big") for t in client.get("/api/tables").json())
    assert list(settings.data_dir.glob("tmp*")) == []  # temporary file cleaned up


def test_upload_rejects_empty_and_unreadable_files(client: TestClient) -> None:
    assert upload(client, "empty.csv", b"").status_code == 400
    response = upload(client, "bad.csv", b"\x00\x01\x02\xff\xfe" * 50)
    assert response.status_code in (201, 400)  # DuckDB is lenient; it must not crash


def test_default_upload_limit_is_100_mb() -> None:
    assert Settings(Path("d"), Path("w")).max_upload_bytes == 100 * 1024 * 1024


# ---------------------------------------------------------------- validate


def test_validate_example(client: TestClient) -> None:
    body = client.post("/api/validate", json=example()).json()
    assert body["ok"] and body["issues"] == []
    by_region = body["steps"]["by_region"]
    assert by_region["status"] == "ok"
    assert by_region["outputs"]["out"]["columns"] == [
        {"name": "region", "type": "string"},
        {"name": "revenue", "type": "decimal"},
        {"name": "orders", "type": "integer"},
    ]
    assert by_region["outputs"]["out"]["result"] is None
    assert set(body["steps"]["with_order"]["outputs"]) == {
        "inner",
        "left_unmatched",
        "right_unmatched",
    }


def test_validate_reports_step_issues_and_blocked_steps(client: TestClient) -> None:
    workflow = example()
    workflow["steps"]["this_year"]["where"] = "order_dat >= DATE '2026-01-01'"
    body = client.post("/api/validate", json=workflow).json()
    assert not body["ok"]
    step = body["steps"]["this_year"]
    assert step["status"] == "error"
    message = "unknown column 'order_dat' (did you mean 'order_date'?)"
    assert step["issues"] == [{"step": "this_year", "field": "where", "message": message}]
    assert body["steps"]["by_region"]["status"] == "blocked"
    assert body["steps"]["revenue"]["status"] == "ok"


def test_validate_unknown_connection(client: TestClient) -> None:
    workflow = example() | {"connection": "databricks-sandbox"}
    body = client.post("/api/validate", json=workflow).json()
    assert not body["ok"]
    assert (
        "unknown connection 'databricks-sandbox' (available: local)" in body["issues"][0]["message"]
    )


def test_validate_rejects_a_broken_workflow_shape(client: TestClient) -> None:
    response = client.post("/api/validate", json={"name": "Bad Name", "version": 1})
    assert response.status_code == 422
    messages = [i["message"] for i in response.json()["detail"]["issues"]]
    assert any("'connection' is required" in m for m in messages)


# ---------------------------------------------------------------- run


def test_run_everything(client: TestClient) -> None:
    body = client.post("/api/run", json={"workflow": example()}).json()
    assert body["ok"], body["issues"]
    for name, step in body["steps"].items():
        for port, output in step["outputs"].items():
            assert output["result"] is not None, (name, port)
            assert output["result"]["error"] is None
    ranked = body["steps"]["ranked"]["outputs"]["out"]["result"]
    assert ranked["row_count"] == 6  # 5 regions + customers without a region
    assert len(ranked["rows"]) == 5 and ranked["truncated"]  # preview limit is 5 in tests
    revenues = [row[1] for row in ranked["rows"]]
    assert revenues == sorted(revenues, reverse=True)
    assert "WITH" in ranked["sql"]


def test_run_limits_rows_and_profiles_every_column(client: TestClient) -> None:
    body = client.post("/api/run", json={"workflow": example(), "steps": ["customers"]}).json()
    result = body["steps"]["customers"]["outputs"]["out"]["result"]
    assert len(result["rows"]) == 5 and result["truncated"]  # preview limit is 5 in tests
    assert result["row_count"] > 5
    profile = {p["column"]: p for p in result["profile"]}
    assert list(profile) == ["customer_id", "name", "email", "segment", "region", "signup_date"]
    assert profile["region"]["empty"] > 0  # deliberate data-quality problem
    assert profile["email"]["distinct"] < result["row_count"]  # duplicate customers
    assert profile["customer_id"]["min"] == 1
    assert profile["signup_date"]["min"] < profile["signup_date"]["max"]
    assert result["columns"][5] == {"name": "signup_date", "type": "date"}


def test_run_selected_steps_keeps_the_same_shape(client: TestClient) -> None:
    everything = client.post("/api/run", json={"workflow": example()}).json()
    some = client.post(
        "/api/run", json={"workflow": example(), "steps": ["by_region", "this_year.false"]}
    ).json()
    assert some.keys() == everything.keys()
    assert some["steps"].keys() == everything["steps"].keys()
    ran = {(n, p) for n, s in some["steps"].items() for p, o in s["outputs"].items()
           if o["result"] is not None}  # fmt: skip
    assert ran == {("by_region", "out"), ("this_year", "false")}
    assert (
        some["steps"]["by_region"]["outputs"]["out"]["result"]
        == everything["steps"]["by_region"]["outputs"]["out"]["result"]
    )


@pytest.mark.parametrize("ref", ["nope", "this_year.maybe", "orders.false"])
def test_run_rejects_unknown_outputs(client: TestClient, ref: str) -> None:
    response = client.post("/api/run", json={"workflow": example(), "steps": [ref]})
    assert response.status_code == 422


def test_run_refuses_a_workflow_with_problems(client: TestClient) -> None:
    workflow = example()
    workflow["steps"]["broken"] = {"tool": "filter", "input": "orders"}
    body = client.post("/api/run", json={"workflow": workflow}).json()
    assert not body["ok"]
    assert body["issues"][0]["message"] == "fix the problems in the workflow before running it"
    assert all(o["result"] is None for s in body["steps"].values() for o in s["outputs"].values())


def test_partial_run_previews_steps_whose_own_chain_is_fine(client: TestClient) -> None:
    workflow = example()
    workflow["steps"]["broken"] = {"tool": "filter", "input": "orders"}  # unrelated, half done
    workflow["steps"]["after_broken"] = {"tool": "sort", "input": "broken", "by": {"x": "asc"}}
    body = client.post(
        "/api/run", json={"workflow": workflow, "steps": ["ranked", "broken", "after_broken"]}
    ).json()
    assert not body["ok"]  # the workflow as a whole still has a problem
    assert body["steps"]["ranked"]["outputs"]["out"]["result"]["row_count"] == 6
    assert body["steps"]["broken"]["status"] == "error"
    assert body["steps"]["after_broken"]["status"] == "blocked"
    assert body["steps"]["broken"]["outputs"] == {}  # no columns: it couldn't be planned
    assert not any("fix the problems" in i["message"] for i in body["issues"])


def test_partial_run_reports_outputs_that_cannot_run(client: TestClient) -> None:
    workflow = example()
    workflow["steps"]["this_year"]["where"] = "nope > 1"
    body = client.post("/api/run", json={"workflow": workflow, "steps": ["ranked", "revenue"]})
    steps = body.json()["steps"]
    assert steps["revenue"]["outputs"]["out"]["result"]["error"] is None
    assert steps["ranked"]["status"] == "blocked"
    assert steps["ranked"]["outputs"] == {}


def test_run_returns_cast_warnings(client: TestClient) -> None:
    assert upload(client, "amounts.csv", b"id,amount\n1,12.5\n2,abc\n3,\n4,7\n").status_code == 201
    workflow = {"name": "t", "version": 1, "connection": "local", "steps": {
        "a": {"tool": "input", "table": "uploads.main.amounts"},
        "s": {"tool": "select", "input": "a", "cast": {"amount": "decimal"}},
    }}  # fmt: skip
    body = client.post("/api/run", json={"workflow": workflow, "steps": ["s"]}).json()
    result = body["steps"]["s"]["outputs"]["out"]["result"]
    assert result["warnings"] == [
        "1 value in `amount` couldn't be converted to decimal and is now empty"
    ]
    assert result["error"] is None
    assert [row[1] for row in result["rows"]] == [12.5, None, None, 7.0]


def test_run_reports_query_errors_per_output(client: TestClient) -> None:
    workflow = {"name": "t", "version": 1, "connection": "local", "steps": {
        "o": {"tool": "input", "table": "demo.sales.orders"},
        "m": {"tool": "formula", "input": "o", "set": {"bad": "cast(status AS INTEGER)"}},
    }}  # fmt: skip
    body = client.post("/api/run", json={"workflow": workflow}).json()
    assert body["steps"]["o"]["outputs"]["out"]["result"]["error"] is None
    error = body["steps"]["m"]["outputs"]["out"]["result"]["error"]
    assert error and "Conversion" in error


# ---------------------------------------------------------------- workflow files


def test_save_list_and_load(client: TestClient, settings: Settings) -> None:
    workflow = example() | {"description": "Revenue per region", "layout": {"lines": [40, 60]}}
    response = client.put("/api/workflows/revenue-by-region", json=workflow)
    assert response.status_code == 200, response.text
    assert response.json() == {"name": "revenue-by-region", "file": "revenue-by-region.yaml"}
    text = (settings.workflows_dir / "revenue-by-region.yaml").read_text(encoding="utf-8")
    assert "lines: {tool: input, table: demo.sales.order_lines}" in text

    assert client.get("/api/workflows").json() == [
        {"name": "revenue-by-region", "description": "Revenue per region", "error": None}
    ]
    loaded = client.get("/api/workflows/revenue-by-region").json()
    assert loaded == workflow


def test_save_keeps_broken_steps(client: TestClient) -> None:
    workflow = example()
    workflow["steps"]["half_done"] = {"tool": "filter", "input": "orders"}
    assert client.put("/api/workflows/revenue-by-region", json=workflow).status_code == 200
    loaded = client.get("/api/workflows/revenue-by-region").json()
    assert loaded["steps"]["half_done"] == {"tool": "filter", "input": "orders"}


def test_save_name_must_match(client: TestClient) -> None:
    response = client.put("/api/workflows/other-name", json=example())
    assert response.status_code == 422


@pytest.mark.parametrize("name", ["..%2F..%2Fevil", "Bad Name", "a.b", "x" * 65])
def test_invalid_workflow_names(client: TestClient, name: str) -> None:
    assert client.get(f"/api/workflows/{name}").status_code in (404, 422)


def test_missing_workflow_is_404(client: TestClient) -> None:
    assert client.get("/api/workflows/nothing-here").status_code == 404


def test_listing_shows_unreadable_files(client: TestClient, settings: Settings) -> None:
    settings.workflows_dir.mkdir()
    (settings.workflows_dir / "broken.yaml").write_text("name: [", encoding="utf-8")
    listed = client.get("/api/workflows").json()
    assert listed[0]["name"] == "broken" and "invalid YAML" in listed[0]["error"]
    response = client.get("/api/workflows/broken")
    assert response.status_code == 422
    assert "invalid YAML" in response.json()["detail"]["issues"][0]["message"]


def test_demo_workflow_in_repo_runs(client: TestClient) -> None:
    """workflows/revenue-by-region.yaml (the roadmap demo) loads, is valid and runs."""
    repo_workflows = Path(__file__).resolve().parents[2] / "workflows"
    workflow = load_workflow_file(repo_workflows, "revenue-by-region")
    body = workflow.model_dump(mode="json", exclude_none=True)
    response = client.post("/api/run", json={"workflow": body})
    assert response.status_code == 200
    plan = response.json()
    assert plan["ok"], plan["issues"]
    ranked = plan["steps"]["ranked"]["outputs"]["out"]["result"]
    assert ranked["error"] is None
    assert [c["name"] for c in ranked["columns"]] == ["region", "revenue", "orders"]
    revenue = [row[1] for row in ranked["rows"]]
    assert revenue == sorted(revenue, reverse=True)


# ---------------------------------------------------------------- dashboard


def with_board(**config: Any) -> dict[str, Any]:
    workflow = example()
    workflow["steps"]["board"] = {"tool": "dashboard", "inputs": ["this_year"], **config}
    return workflow


def test_dashboard_returns_kpis_charts_table_and_overview(client: TestClient) -> None:
    workflow = with_board(
        date={"column": "order_date", "period": "month"},
        filters=["region"],
        kpis=[{"label": "Revenue", "measure": {"sum": "revenue"}}],
        charts=[{"x": "region", "measure": {"sum": "revenue"}},
                {"x": "order_date", "measure": {"sum": "revenue"}}],
        table={"columns": ["order_id", "region", "revenue"]},
    )  # fmt: skip
    response = client.post("/api/dashboard", json={"workflow": workflow, "step": "board"})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["period"]["label"] == "Nov 2026" and data["period"]["start"] == "2026-11-01"
    (kpi,) = data["kpis"]
    assert kpi["label"] == "Revenue" and isinstance(kpi["value"], float)
    assert kpi["change"] == pytest.approx((kpi["current"] - kpi["previous"]) / kpi["previous"])
    bars, line = data["charts"]
    assert bars["type"] == "bar" and bars["points"][0][1] >= bars["points"][-1][1]
    assert line["type"] == "line" and line["points"][0][0] == "2026-01-01"
    assert data["table"]["row_count"] > 5 and len(data["table"]["rows"]) == 5
    assert data["filter_options"][0]["column"] == "region"
    assert data["date_range"][0] >= "2026-01-01"
    assert "has the highest total revenue" in data["highlights"][0]["text"]
    assert data["highlights"][0]["rule"] == "top" and data["locale"] == "nl-NL"
    assert "quality" not in data  # see /api/quality

    filtered = client.post("/api/dashboard", json={
        "workflow": workflow, "step": "board", "overview": False,
        "filters": {"region": ["North"]}, "date_to": "2026-06-30",
    }).json()  # fmt: skip
    assert filtered["period"]["label"] == "Jun 2026"
    # The region chart keeps every region (the filter is on its own column) ...
    assert {"North", "South"} <= {p[0] for p in filtered["charts"][0]["points"]}
    # ... while the other charts and the tiles show North only.
    north_total = sum(p[1] for p in filtered["charts"][1]["points"])
    assert north_total == pytest.approx(filtered["kpis"][0]["value"])
    assert filtered["filter_options"] == [] and filtered["date_range"] is None


@pytest.mark.parametrize(
    ("step", "config", "message"),
    [
        ("this_year", {}, "step 'this_year' is not a dashboard"),
        ("nope", {}, "unknown step 'nope'"),
        ("board", {"kpis": [{"measure": {"sum": "nope"}}]}, "fix the problems in 'board' first"),
    ],
)
def test_dashboard_problems_are_422(
    client: TestClient, step: str, config: dict, message: str
) -> None:
    response = client.post("/api/dashboard", json={"workflow": with_board(**config), "step": step})
    assert response.status_code == 422
    assert response.json()["detail"]["issues"][0]["message"] == message


def test_dashboard_bad_filter_column_is_422(client: TestClient) -> None:
    response = client.post("/api/dashboard", json={
        "workflow": with_board(), "step": "board", "filters": {"colour": ["red"]},
    })  # fmt: skip
    assert response.status_code == 422
    assert "no input has that column" in response.json()["detail"]["issues"][0]["message"]


def test_run_skips_dashboards_and_refuses_to_run_one(client: TestClient) -> None:
    workflow = with_board(kpis=[{"measure": {"sum": "revenue"}}])
    response = client.post("/api/run", json={"workflow": workflow})
    assert response.status_code == 200 and response.json()["ok"]
    assert response.json()["steps"]["board"]["outputs"] == {}
    response = client.post("/api/run", json={"workflow": workflow, "steps": ["board"]})
    assert response.status_code == 422


def test_dashboard_answers_are_cached_per_upstream_chain_and_filters(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    execute = DuckDBTarget.execute

    def counted(self: DuckDBTarget, sql: str, max_rows: int, timeout_s: float) -> Any:
        calls.append(sql)
        return execute(self, sql, max_rows, timeout_s)

    monkeypatch.setattr(DuckDBTarget, "execute", counted)
    workflow = with_board(kpis=[{"measure": {"sum": "revenue"}}], filters=["region"])

    def ask(workflow: dict[str, Any], **body: Any) -> tuple[dict, int]:
        before = len(calls)
        response = client.post(
            "/api/dashboard",
            json={"workflow": workflow, "step": "board", "overview": False, **body},
        )
        assert response.status_code == 200, response.text
        return response.json(), len(calls) - before  # fmt: skip

    everything, queries = ask(workflow)
    assert queries > 0
    north, queries = ask(workflow, filters={"region": ["North"]})
    assert queries > 0 and north["kpis"][0]["value"] < everything["kpis"][0]["value"]
    # Back to an earlier filter: no queries.
    assert ask(workflow) == (everything, 0)
    # Moving steps, or editing a step the dashboard doesn't read from, keeps the cache ...
    moved = copy.deepcopy(workflow)
    moved["layout"] = {"board": [10, 20]}
    moved["steps"]["ranked"]["by"] = {"orders": "desc"}
    assert ask(moved) == (everything, 0)
    # ... editing one it reads from does not.
    edited = copy.deepcopy(workflow)
    edited["steps"]["this_year"]["where"] = "order_date >= DATE '2026-06-01'"
    _, queries = ask(edited)
    assert queries > 0


def test_dashboard_cache_forgets_old_answers() -> None:
    cache = DashboardCache(size=2, ttl_s=60)
    a, b, c = (DashboardOut.model_construct(step=s) for s in "abc")
    cache.put("a", a)
    cache.put("b", b)
    assert cache.get("a") is a  # now the most recent
    cache.put("c", c)
    assert (cache.get("a"), cache.get("b"), cache.get("c")) == (a, None, c)
    expired = DashboardCache(ttl_s=0)
    expired.put("a", a)
    assert expired.get("a") is None


# ---------------------------------------------------------------- data quality


def quality_workflow() -> dict[str, Any]:
    """The example workflow with a dashboard on its three inputs."""
    workflow = example()
    workflow["steps"]["board"] = {"tool": "dashboard", "inputs": ["lines", "orders", "customers"]}
    return workflow


def test_quality_of_the_dashboards_inputs_finds_the_demo_problems(client: TestClient) -> None:
    response = client.post("/api/quality", json={"workflow": quality_workflow(), "step": "board"})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["explanation"].startswith("The score is the weakest of the four areas")
    assert data["points"] == {"high": 15, "medium": 5, "low": 1}
    by_input = {i["input"]: i for i in data["inputs"]}
    assert list(by_input) == ["lines", "orders", "customers"]
    ids = {name: {i["id"] for i in q["after"]["issues"]} for name, q in by_input.items()}
    assert ids == {
        "lines": {"negative:quantity", "percent_range:discount"},
        "orders": {"reference_date_order:order_date,customer_id"},
        "customers": {"empty:region", "repeated_identifier:email"},
    }
    lines = by_input["lines"]["after"]
    assert lines["source"] == "demo.sales.order_lines" and by_input["lines"]["before"] is None
    assert lines["score"] == min(d["score"] for d in lines["dimensions"] if d["checked"])
    negative = next(i for i in lines["issues"] if i["id"] == "negative:quantity")
    assert negative["severity"] == "high" and negative["fix"]["tool"] == "filter"
    cell = next(c for c in lines["cells"]
                if (c["column"], c["dimension"]) == ("quantity", "validity"))  # fmt: skip
    assert cell["affected"] == negative["affected"] and cell["severity"] == "high"
    check = next(c for c in lines["checks"] if c["id"] == "negative:quantity")
    assert check["title"] == "Negative numbers" and check["status"] == "issue"


def test_quality_shows_before_and_after_fix_steps(client: TestClient) -> None:
    workflow = quality_workflow()
    workflow["steps"]["fix_1"] = {"tool": "filter", "input": "lines", "fixes": "lines",
                                  "where": "quantity >= 0 OR quantity IS NULL"}  # fmt: skip
    workflow["steps"]["fix_2"] = {
        "tool": "filter",
        "input": "fix_1",
        "fixes": "lines",
        "where": "discount BETWEEN 0 AND 1 OR discount IS NULL",
    }
    workflow["steps"]["board"]["inputs"][0] = "fix_2"
    data = client.post("/api/quality", json={"workflow": workflow, "step": "board"}).json()
    fixed = data["inputs"][0]
    assert (fixed["input"], fixed["fixes"]) == ("fix_2", ["fix_1", "fix_2"])
    assert fixed["before"]["step"] == "lines" and fixed["before"]["score"] < 100
    assert fixed["after"]["issues"] == [] and fixed["after"]["score"] == 100


def test_accepted_and_unused_acceptances_are_reported(client: TestClient) -> None:
    workflow = quality_workflow()
    workflow["steps"]["customers"]["quality"] = {"accept": [
        {"issue": "empty:region", "reason": "Region is optional", "by": "Nick",
         "date": "2026-12-10"},
        {"issue": "empty:fax", "reason": "No such column any more"},
    ]}  # fmt: skip
    data = client.post("/api/quality", json={"workflow": workflow, "step": "board"}).json()
    customers = data["inputs"][2]["after"]
    region = next(i for i in customers["issues"] if i["id"] == "empty:region")
    assert region["accepted"] == {"issue": "empty:region", "reason": "Region is optional",
                                  "by": "Nick", "date": "2026-12-10"}  # fmt: skip
    assert next(d for d in customers["dimensions"] if d["name"] == "completeness")["score"] == 100
    assert customers["unused_accepted"] == [
        {"issue": "empty:fax", "reason": "No such column any more", "by": None, "date": None}
    ]


def test_acceptances_of_the_fixed_step_count_after_its_fix_steps(client: TestClient) -> None:
    workflow = quality_workflow()
    workflow["steps"]["customers"]["quality"] = {
        "accept": [{"issue": "empty:region", "reason": "Region is optional"}]
    }
    workflow["steps"]["customers_fix_1"] = {
        "tool": "unique", "input": "customers", "keys": ["email"],
        "order_by": {"customer_id": "asc"}, "fixes": "customers",
    }  # fmt: skip
    workflow["steps"]["board"]["inputs"][2] = "customers_fix_1"
    data = client.post("/api/quality", json={"workflow": workflow, "step": "board"}).json()
    fixed = data["inputs"][2]
    for report in (fixed["after"], fixed["before"]):
        region = next(i for i in report["issues"] if i["id"] == "empty:region")
        assert region["accepted"]["reason"] == "Region is optional"
        assert report["unused_accepted"] == []
    assert fixed["after"]["score"] == 100 and fixed["before"]["score"] < 100


def test_quality_rows_are_the_affected_rows(client: TestClient) -> None:
    workflow = quality_workflow()

    def rows(**body: Any) -> Any:
        return client.post("/api/quality/rows",
                           json={"workflow": workflow, "step": "board", **body})  # fmt: skip

    response = rows(input="lines", issues=["negative:quantity"])
    assert response.status_code == 200, response.text
    data = response.json()
    quantity = [c["name"] for c in data["columns"]].index("quantity")
    assert data["rows"] and all(row[quantity] < 0 for row in data["rows"])
    assert data["row_count"] == len(data["rows"]) and not data["truncated"]
    both = rows(input="lines", issues=["negative:quantity", "percent_range:discount"]).json()
    assert both["row_count"] > data["row_count"]
    limited = rows(input="lines", issues=["negative:quantity", "percent_range:discount"], limit=1)
    assert limited.json()["truncated"] and len(limited.json()["rows"]) == 1
    # Duplicates: the repeat, not the first one.
    emails = rows(input="customers", issues=["repeated_identifier:email"]).json()
    assert emails["row_count"] == next(
        i["affected"] for i in client.post("/api/quality", json={
            "workflow": workflow, "step": "board"}).json()["inputs"][2]["after"]["issues"]
        if i["id"] == "repeated_identifier:email"
    )  # fmt: skip


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"input": "nope", "issues": ["empty:x"]}, "'nope' is not an input of 'board'"),
        ({"input": "lines", "issues": ["empty:nope"]}, "no such issue: empty:nope"),
        ({"input": "lines", "issues": ["negative:quantity"], "before": True},
         "'lines' has no fix steps"),
    ],
)  # fmt: skip
def test_quality_rows_rejects_unknown_inputs_and_issues(
    client: TestClient, body: dict, message: str
) -> None:
    response = client.post(
        "/api/quality/rows", json={"workflow": quality_workflow(), "step": "board", **body}
    )
    assert response.status_code == 422
    assert response.json()["detail"]["issues"][0]["message"] == message


def test_quality_needs_a_dashboard_step(client: TestClient) -> None:
    response = client.post("/api/quality", json={"workflow": quality_workflow(), "step": "lines"})
    assert response.status_code == 422
    assert "is not a dashboard" in response.json()["detail"]["issues"][0]["message"]


def test_quality_is_cached(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    execute = DuckDBTarget.execute

    def counted(self: DuckDBTarget, sql: str, max_rows: int, timeout_s: float) -> Any:
        calls.append(sql)
        return execute(self, sql, max_rows, timeout_s)

    monkeypatch.setattr(DuckDBTarget, "execute", counted)
    body = {"workflow": quality_workflow(), "step": "board"}
    first = client.post("/api/quality", json=body).json()
    queries = len(calls)
    assert queries > 0
    assert client.post("/api/quality", json=body).json() == first and len(calls) == queries
    # The rows of an issue reuse the cached profile: one query.
    client.post("/api/quality/rows", json={**body, "input": "lines",
                                           "issues": ["negative:quantity"]})  # fmt: skip
    assert len(calls) == queries + 1
