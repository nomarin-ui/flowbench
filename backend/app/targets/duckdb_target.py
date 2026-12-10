"""DuckDB execution target for the demo data and uploaded CSVs.

Every call opens a fresh in-memory connection, attaches the configured database files
**read-only**, then turns off external (file) access and locks the configuration, so a query
can neither change data nor read or write files. Long queries are interrupted after a timeout.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Mapping
from pathlib import Path

import duckdb

from app.targets.base import (
    Column,
    LogicalType,
    QueryError,
    QueryResult,
    QueryTimeoutError,
    TableInfo,
    TableNotFoundError,
)

_IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]*$")

_INTEGER_TYPES = {
    "TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT",
    "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT", "UHUGEINT",
}  # fmt: skip

_COLUMNS_SQL = """
    SELECT table_catalog, table_schema, table_name, column_name, data_type
    FROM information_schema.columns
    WHERE table_catalog NOT IN ('memory', 'system', 'temp')
"""
_ORDER_BY = " ORDER BY table_catalog, table_schema, table_name, ordinal_position"


def to_logical_type(duckdb_type: str) -> LogicalType:
    """Map a DuckDB type name (e.g. ``DECIMAL(10,2)``) to a Flowbench logical type."""
    t = duckdb_type.upper()
    if t in ("VARCHAR", "TEXT", "STRING") or t.startswith("VARCHAR("):
        return "string"
    if t in _INTEGER_TYPES:
        return "integer"
    if t.startswith("DECIMAL") or t.startswith("NUMERIC"):
        return "decimal"
    if t in ("DOUBLE", "FLOAT", "REAL"):
        return "double"
    if t == "BOOLEAN":
        return "boolean"
    if t == "DATE":
        return "date"
    if t.startswith("TIMESTAMP"):
        return "timestamp"
    return "unknown"


class DuckDBTarget:
    """Runs queries in DuckDB against read-only attached database files."""

    dialect = "duckdb"
    max_parallel = 4  # each call has its own connection; read-only files can be shared

    def __init__(self, databases: Mapping[str, Path], name: str = "local") -> None:
        """``databases`` maps a catalog name (e.g. ``demo``) to a DuckDB file.

        Files that don't exist yet (e.g. no uploads so far) are skipped.
        """
        for alias in databases:
            if not _IDENTIFIER.match(alias):
                raise ValueError(f"Invalid catalog name: {alias!r}")
        self.name = name
        self._databases = dict(databases)

    def _connect(self) -> duckdb.DuckDBPyConnection:
        con = duckdb.connect(":memory:")
        try:
            for alias, path in self._databases.items():
                if Path(path).exists():
                    literal = str(path).replace("'", "''")
                    con.execute(f"ATTACH '{literal}' AS {alias} (READ_ONLY)")
            con.execute("SET enable_external_access = false")
            con.execute("SET lock_configuration = true")
        except Exception:
            con.close()
            raise
        return con

    def list_tables(self) -> list[TableInfo]:
        con = self._connect()
        try:
            rows = con.execute(_COLUMNS_SQL + _ORDER_BY).fetchall()
        finally:
            con.close()
        tables: dict[str, list[Column]] = {}
        for catalog, schema, table, column, data_type in rows:
            name = f"{catalog}.{schema}.{table}"
            tables.setdefault(name, []).append(Column(column, to_logical_type(data_type)))
        return [TableInfo(name, columns) for name, columns in tables.items()]

    def describe_table(self, table: str) -> TableInfo:
        parts = table.split(".")
        if len(parts) != 3 or not all(parts):
            raise TableNotFoundError(
                f"Table {table!r} not found: use a full name like demo.sales.orders"
            )
        con = self._connect()
        try:
            rows = con.execute(
                _COLUMNS_SQL
                + " AND table_catalog = ? AND table_schema = ? AND table_name = ?"
                + _ORDER_BY,
                parts,
            ).fetchall()
        finally:
            con.close()
        if not rows:
            raise TableNotFoundError(f"Table {table!r} not found")
        return TableInfo(table, [Column(r[3], to_logical_type(r[4])) for r in rows])

    def execute(self, sql: str, max_rows: int, timeout_s: float) -> QueryResult:
        con = self._connect()
        timed_out = threading.Event()

        def stop() -> None:
            timed_out.set()
            con.interrupt()

        timer = threading.Timer(timeout_s, stop)
        timer.start()
        try:
            cursor = con.execute(sql)
            columns = [
                Column(name, to_logical_type(str(type_code)))
                for name, type_code, *_ in cursor.description or []
            ]
            rows = cursor.fetchmany(max_rows)
            return QueryResult(columns, rows)
        except duckdb.Error as exc:
            if timed_out.is_set():
                raise QueryTimeoutError(f"Query stopped after {timeout_s:g} s") from exc
            raise QueryError(str(exc)) from exc
        finally:
            timer.cancel()
            con.close()
