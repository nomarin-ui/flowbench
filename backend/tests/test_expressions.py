import pytest
from sqlglot import exp

from app.engine.expressions import (
    ALLOWED_FUNCTIONS,
    ExpressionError,
    allowed_function_names,
    parse_expression,
)

COLUMNS = ["order_id", "region", "quantity", "unit_price", "discount", "order_date", "ship_date",
           "name", "Order Date", "City"]  # fmt: skip

ACCEPTED = [
    # operators, literals, conditions
    "quantity * unit_price * (1 - discount)",
    "order_date >= DATE '2026-01-01'",
    "region = 'North' AND quantity > 1 OR NOT discount = 0",
    "region IN ('North', 'South')",
    "quantity BETWEEN 1 AND 5",
    "name LIKE 'A%' OR name ILIKE '%b%'",
    "region IS NULL OR region IS NOT NULL",
    "region IS DISTINCT FROM 'East'",
    "-quantity + quantity // 2 + quantity % 3",
    "name || ' / ' || region",
    "order_date + INTERVAL 7 DAY",
    "TRUE", "NULL", "42", "'text with ; and -- inside'",
    '"Order Date" > DATE \'2025-01-01\'',
    "CASE WHEN quantity > 3 THEN 'big' WHEN quantity > 1 THEN 'mid' ELSE 'small' END",
    # one per allowed function
    "upper(name)", "lower(name)", "trim(name)", "ltrim(name)", "length(name)",
    "substring(name, 1, 3)", "substr(name, 1, 3)", "replace(name, 'a', 'b')",
    "concat(name, region)", "concat_ws('-', name, region)", "left(name, 2)", "right(name, 2)",
    "strpos(name, 'a')", "starts_with(name, 'A')", "contains(name, 'x')", "lpad(name, 5, '0')",
    "split_part(name, ' ', 1)", "regexp_matches(name, '^A')", "regexp_replace(name, 'a', 'b')",
    "abs(quantity)", "round(unit_price, 2)", "ceil(unit_price)", "floor(unit_price)",
    "sqrt(quantity)", "power(quantity, 2)", "ln(quantity)", "log10(quantity)", "exp(discount)",
    "sign(discount)", "greatest(quantity, 1)", "least(quantity, 10)",
    "coalesce(region, 'Unknown')", "ifnull(region, 'Unknown')", "nullif(region, '')",
    "current_date", "current_timestamp", "date_trunc('month', order_date)",
    "date_diff('day', order_date, ship_date)", "extract(year FROM order_date)",
    "year(order_date)", "month(order_date)", "day(order_date)", "quarter(order_date)",
    "week(order_date)", "dayofweek(order_date)", "strftime(order_date, '%Y-%m')",
    "make_date(2026, 1, 31)", "cast(quantity AS DECIMAL(10, 2))", "try_cast(name AS DATE)",
    "if(quantity > 1, 'many', 'one')",
]  # fmt: skip


@pytest.mark.parametrize("text", ACCEPTED)
def test_accepted(text: str) -> None:
    parsed = parse_expression(text, COLUMNS)
    assert isinstance(parsed.tree, exp.Expression)


def test_every_allowed_function_has_an_accepted_example() -> None:
    used = set()
    for text in ACCEPTED:
        for node in parse_expression(text, COLUMNS).tree.walk():
            used.add(type(node))
    allowed = {f for group in ALLOWED_FUNCTIONS.values() for f in group}
    # date_trunc parses to TimestampTrunc in DuckDB; DateTrunc is kept for other spellings.
    assert allowed - used <= {exp.DateTrunc}


REJECTED = [
    # D3: statements, SELECT, subqueries, semicolons
    ("SELECT 1", "SELECT queries and subqueries are not allowed"),
    ("SELECT * FROM demo.sales.orders", "SELECT queries"),
    ("(SELECT max(quantity) FROM demo.sales.order_lines)", "SELECT queries"),
    ("region IN (SELECT region FROM demo.sales.stores)", "SELECT queries"),
    ("EXISTS (SELECT 1)", "SELECT queries"),
    ("quantity > 1 UNION SELECT 1", "could not read|SELECT queries"),
    ("DROP TABLE demo.sales.orders", "statements"),
    ("DELETE FROM demo.sales.orders", "statements"),
    ("INSERT INTO t VALUES (1)", "statements"),
    ("UPDATE t SET a = 1", "statements"),
    ("CREATE TABLE t (a INT)", "statements"),
    ("ATTACH 'x.duckdb' AS x", "statements"),
    ("COPY t TO 'x.csv'", "statements"),
    ("SET enable_external_access = true", "statements"),
    ("ALTER TABLE t ADD c INT", "statements"),
    ("DETACH demo", "statements"),
    ("CALL f()", "statements"),
    ("DESCRIBE demo.sales.orders", "statements"),
    ("INSTALL httpfs", "statements"),
    ("PRAGMA version", "statements"),
    ("quantity > 1; DROP TABLE demo.sales.orders", "';' is not allowed"),
    ("quantity > 1;", "';' is not allowed"),
    (";", "';' is not allowed"),
    # comments
    ("quantity > 1 -- and more", "comments"),
    ("quantity /* hidden */ > 1", "comments"),
    # functions outside the allowlist, including ones that reach outside the database
    ("read_csv('C:/secret.csv')", "function READ_CSV is not available"),
    ("getenv('PATH')", "function GETENV is not available"),
    ("read_text('x')", "function READ_TEXT is not available"),
    ("md5(name)", "function MD5 is not available"),
    ("random() > 0.5", "function RAND is not available"),
    ("list_transform([1], x -> x + 1)", "not available|not allowed"),
    # aggregates, windows
    ("sum(quantity)", "aggregate function SUM is not allowed here: use a Summarize step"),
    ("count(*)", "aggregate function COUNT"),
    ("quantity > avg(quantity)", "aggregate function AVG"),
    ("row_number() OVER (ORDER BY order_id)", "window functions|not available"),
    # other shapes
    ("quantity AS q", "aliases"),
    ("quantity q", "aliases"),
    ("[region]", "square brackets are not supported yet"),
    ("$1", "parameters"),
    ("?", "parameters"),
    ("orders.region = 'North'", "table prefixes are not allowed"),
    ("", "empty"),
    ("   ", "empty"),
    ("quantity >", "could not read"),
    ("x" * 5001, "longer than"),
    # columns
    ("regoin = 'North'", r"unknown column 'regoin' \(did you mean 'region'\?\)"),
    ("nothing_like_it > 1", "unknown column 'nothing_like_it'"),
    ('"Order Dates" > 1', r"unknown column 'Order Dates' \(did you mean 'Order Date'\?\)"),
]


@pytest.mark.parametrize(("text", "message"), REJECTED)
def test_rejected(text: str, message: str) -> None:
    with pytest.raises(ExpressionError, match=message):
        parse_expression(text, COLUMNS)


def test_columns_are_resolved_case_insensitively_and_quoted() -> None:
    parsed = parse_expression("QUANTITY * Unit_Price + length(city)", COLUMNS)
    assert parsed.columns == ["quantity", "unit_price", "City"]
    assert parsed.tree.sql("duckdb") == '"quantity" * "unit_price" + LENGTH("City")'


def test_a_lone_column_is_resolved_too() -> None:
    parsed = parse_expression("city", COLUMNS)
    assert parsed.columns == ["City"]
    assert parsed.tree.sql("duckdb") == '"City"'


def test_ambiguous_column_names_must_be_exact() -> None:
    columns = ["Region", "region"]
    assert parse_expression('"Region" = 1', columns).columns == ["Region"]
    assert parse_expression("region = 1", columns).columns == ["region"]
    with pytest.raises(ExpressionError, match="ambiguous"):
        parse_expression("REGION = 1", columns)


def test_columns_listed_once_in_order_of_first_use() -> None:
    parsed = parse_expression("discount + quantity * discount", COLUMNS)
    assert parsed.columns == ["discount", "quantity"]


def test_string_literals_are_never_columns() -> None:
    parsed = parse_expression("region = 'unknown_column'", COLUMNS)
    assert parsed.columns == ["region"]


def test_allowed_function_names_for_help_text() -> None:
    names = allowed_function_names()
    assert "UPPER" in names and "COALESCE" in names
    assert len(names) == len(set(names)) >= 40


@pytest.fixture(scope="module")
def duck():
    import duckdb

    con = duckdb.connect(":memory:")
    con.execute(
        """CREATE TABLE t AS SELECT 1 AS order_id, 'North' AS region, 3 AS quantity,
           9.99::DECIMAL(10,2) AS unit_price, 0.10::DECIMAL(4,2) AS discount,
           DATE '2026-03-01' AS order_date, DATE '2026-03-05' AS ship_date, 'Alice' AS name,
           DATE '2026-03-01' AS "Order Date", 'Paris' AS "City" """
    )
    yield con
    con.close()


@pytest.mark.parametrize("text", ACCEPTED)
def test_accepted_expressions_run_in_duckdb(duck, text: str) -> None:
    sql = parse_expression(text, COLUMNS).tree.sql("duckdb")
    duck.execute(f"SELECT {sql} FROM t").fetchall()
