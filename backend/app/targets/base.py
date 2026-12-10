"""The execution target interface.

The planner and compiler only see ``TableInfo``, ``Column`` and ``ExecutionTarget.dialect``;
the run service calls ``ExecutionTarget.execute``. A new target (e.g. Databricks in Phase 3)
implements this protocol without touching the planner or compiler.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol

LogicalType = Literal[
    "string", "integer", "decimal", "double", "boolean", "date", "timestamp", "unknown"
]


@dataclass(frozen=True)
class Column:
    name: str
    type: LogicalType  # each target maps its native types to these


@dataclass(frozen=True)
class TableInfo:
    name: str  # fully qualified, e.g. "demo.sales.orders"
    columns: list[Column]


@dataclass(frozen=True)
class QueryResult:
    columns: list[Column]
    rows: list[tuple[Any, ...]]


class TargetError(Exception):
    """Base class for errors raised by an execution target."""


class TableNotFoundError(TargetError):
    """The requested table does not exist (or is not visible) on the target."""


class QueryError(TargetError):
    """The target rejected or failed to run a query."""


class QueryTimeoutError(QueryError):
    """The query ran longer than the allowed time and was stopped."""


class ExecutionTarget(Protocol):
    name: str  # connection name, e.g. "local"
    dialect: str  # SQLGlot dialect the compiler writes for: "duckdb" (later "databricks")
    max_parallel: int  # how many queries may run at the same time (``execute`` from threads)

    def list_tables(self) -> list[TableInfo]: ...

    def describe_table(self, table: str) -> TableInfo:
        """Return the table's columns. Raises TableNotFoundError."""
        ...

    def execute(self, sql: str, max_rows: int, timeout_s: float) -> QueryResult:
        """Run one read-only query and return at most ``max_rows`` rows.

        Raises QueryTimeoutError after ``timeout_s`` seconds and QueryError on failure.
        """
        ...
