from pathlib import Path

import duckdb
import pytest

from app.demo_data import SCHEMA, generate, write_duckdb
from app.targets.base import (
    Column,
    ExecutionTarget,
    QueryError,
    QueryTimeoutError,
    TableNotFoundError,
)
from app.targets.duckdb_target import DuckDBTarget, to_logical_type


@pytest.fixture(scope="module")
def db_files(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    folder = tmp_path_factory.mktemp("dbs")
    demo = folder / "demo.duckdb"
    write_duckdb(generate(seed=1, scale=0.01), demo)
    uploads = folder / "uploads.duckdb"
    con = duckdb.connect(str(uploads))
    con.execute("CREATE TABLE main.sales_targets AS SELECT 'North' AS region, 100.5 AS target")
    con.close()
    return {"demo": demo, "uploads": uploads}


@pytest.fixture
def target(db_files: dict[str, Path]) -> DuckDBTarget:
    return DuckDBTarget(db_files)


def test_implements_the_interface(target: DuckDBTarget) -> None:
    t: ExecutionTarget = target  # checked by the type annotation, kept for readability
    assert t.name == "local"
    assert t.dialect == "duckdb"


def test_list_tables_covers_all_attached_databases(target: DuckDBTarget) -> None:
    tables = {t.name: t for t in target.list_tables()}
    assert {f"demo.sales.{name}" for name in SCHEMA} <= set(tables)
    assert "uploads.main.sales_targets" in tables
    orders = tables["demo.sales.orders"]
    assert [c.name for c in orders.columns] == [name for name, _ in SCHEMA["orders"]]


def test_describe_table_maps_types(target: DuckDBTarget) -> None:
    info = target.describe_table("demo.sales.order_lines")
    assert info.columns == [
        Column("order_line_id", "integer"),
        Column("order_id", "integer"),
        Column("product_id", "integer"),
        Column("quantity", "integer"),
        Column("unit_price", "decimal"),
        Column("discount", "decimal"),
    ]
    assert target.describe_table("demo.sales.orders").columns[3] == Column("order_date", "date")


@pytest.mark.parametrize(
    "name", ["demo.sales.nope", "orders", "demo..orders", "x.y.z", "demo.sales.orders.extra"]
)
def test_describe_unknown_table_raises(target: DuckDBTarget, name: str) -> None:
    with pytest.raises(TableNotFoundError):
        target.describe_table(name)


def test_execute_returns_columns_and_limited_rows(target: DuckDBTarget) -> None:
    result = target.execute(
        "SELECT order_id, order_date FROM demo.sales.orders ORDER BY order_id",
        max_rows=5,
        timeout_s=10,
    )
    assert result.columns == [Column("order_id", "integer"), Column("order_date", "date")]
    assert [r[0] for r in result.rows] == [1, 2, 3, 4, 5]


def test_execute_reports_sql_errors(target: DuckDBTarget) -> None:
    with pytest.raises(QueryError, match="no_such_column"):
        target.execute("SELECT no_such_column FROM demo.sales.orders", 10, 10)


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE TABLE demo.sales.hack AS SELECT 1",
        "INSERT INTO demo.sales.stores VALUES (99, 'X', 'North', 'store')",
        "DELETE FROM demo.sales.orders",
        "DROP TABLE uploads.main.sales_targets",
    ],
)
def test_attached_databases_are_read_only(target: DuckDBTarget, sql: str) -> None:
    with pytest.raises(QueryError):
        target.execute(sql, 10, 10)
    assert target.execute("SELECT count(*) FROM demo.sales.stores", 1, 10).rows == [(40,)]


def test_queries_cannot_read_or_write_files(target: DuckDBTarget, tmp_path: Path) -> None:
    secret = tmp_path / "secret.csv"
    secret.write_text("a,b\n1,2\n", encoding="utf-8")
    path = str(secret).replace("\\", "/")
    for sql in [
        f"SELECT * FROM read_csv('{path}')",
        f"COPY (SELECT 1) TO '{tmp_path.as_posix()}/out.csv'",
        f"ATTACH '{tmp_path.as_posix()}/new.duckdb' AS other",
    ]:
        with pytest.raises(QueryError):
            target.execute(sql, 10, 10)
    assert not (tmp_path / "out.csv").exists()
    assert not (tmp_path / "new.duckdb").exists()


def test_configuration_cannot_be_unlocked(target: DuckDBTarget) -> None:
    with pytest.raises(QueryError):
        target.execute("SET enable_external_access = true", 10, 10)


def test_long_query_times_out(target: DuckDBTarget) -> None:
    slow = "SELECT count(*) FROM range(1000000000) a, range(1000000000) b"
    with pytest.raises(QueryTimeoutError):
        target.execute(slow, 1, timeout_s=0.3)


def test_missing_database_file_is_skipped(db_files: dict[str, Path], tmp_path: Path) -> None:
    target = DuckDBTarget({"demo": db_files["demo"], "uploads": tmp_path / "none.duckdb"})
    names = {t.name for t in target.list_tables()}
    assert "demo.sales.orders" in names
    assert not any(n.startswith("uploads.") for n in names)


def test_invalid_catalog_name_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        DuckDBTarget({"bad name; DROP": tmp_path / "x.duckdb"})


@pytest.mark.parametrize(
    ("native", "logical"),
    [
        ("VARCHAR", "string"),
        ("BIGINT", "integer"),
        ("UTINYINT", "integer"),
        ("DECIMAL(10,2)", "decimal"),
        ("DOUBLE", "double"),
        ("BOOLEAN", "boolean"),
        ("DATE", "date"),
        ("TIMESTAMP WITH TIME ZONE", "timestamp"),
        ("INTEGER[]", "unknown"),
        ("STRUCT(a INTEGER)", "unknown"),
    ],
)
def test_to_logical_type(native: str, logical: str) -> None:
    assert to_logical_type(native) == logical
