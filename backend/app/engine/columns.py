"""Column helpers shared by the expression validator, the tools and the planner."""

from __future__ import annotations

import difflib
from collections.abc import Iterable, Sequence

from sqlglot import exp
from sqlglot.optimizer.annotate_types import annotate_types
from sqlglot.schema import MappingSchema

from app.targets.base import Column, LogicalType

# SQL type used when a Select step casts to a logical type (TRY_CAST: bad values become NULL).
CAST_SQL_TYPES: dict[str, str] = {
    "string": "VARCHAR",
    "integer": "BIGINT",
    "decimal": "DECIMAL(38, 9)",
    "double": "DOUBLE",
    "boolean": "BOOLEAN",
    "date": "DATE",
    "timestamp": "TIMESTAMP",
}
_SCHEMA_TYPES: dict[str, str] = {**CAST_SQL_TYPES, "decimal": "DECIMAL", "unknown": "UNKNOWN"}
_TYPE_TABLE = "_t"


class ColumnError(ValueError):
    """A column name is unknown, ambiguous or duplicated."""


def resolve_name(name: str, names: Sequence[str]) -> str:
    """Find ``name`` among ``names``: exact match first, then ignoring case (as DuckDB and
    Databricks do). Raises ColumnError with a suggestion for likely typos."""
    if name in names:
        return name
    matches = [n for n in names if n.lower() == name.lower()]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        options = ", ".join(f'"{m}"' for m in matches)
        raise ColumnError(f"column '{name}' is ambiguous: write one of {options} exactly")
    message = f"unknown column '{name}'"
    close = difflib.get_close_matches(name.lower(), [n.lower() for n in names], n=1)
    if close:
        suggestion = next(n for n in names if n.lower() == close[0])
        message += f" (did you mean '{suggestion}'?)"
    raise ColumnError(message)


def resolve(name: str, columns: Sequence[Column]) -> Column:
    found = resolve_name(name, [c.name for c in columns])
    return next(c for c in columns if c.name == found)


def check_unique(names: Iterable[str]) -> None:
    """Column names in one step's output must differ, ignoring case."""
    seen: dict[str, str] = {}
    for name in names:
        if name.lower() in seen:
            raise ColumnError(f"two columns would be named '{seen[name.lower()]}' and '{name}'")
        seen[name.lower()] = name


def quoted(name: str) -> exp.Column:
    return exp.column(name, quoted=True)


def from_sqlglot_type(data_type: exp.DataType | None) -> LogicalType:
    if data_type is None:
        return "unknown"
    t = exp.DataType.Type
    if data_type.is_type(*exp.DataType.TEXT_TYPES):
        return "string"
    if data_type.is_type(*exp.DataType.INTEGER_TYPES):
        return "integer"
    if data_type.is_type(t.DECIMAL, t.BIGDECIMAL):
        return "decimal"
    if data_type.is_type(*exp.DataType.REAL_TYPES):
        return "double"
    if data_type.is_type(t.BOOLEAN):
        return "boolean"
    if data_type.is_type(t.DATE):
        return "date"
    if data_type.is_type(*exp.DataType.TEMPORAL_TYPES):
        return "timestamp"
    return "unknown"


def expression_type(tree: exp.Expression, columns: Sequence[Column]) -> LogicalType:
    """Work out an expression's type from its input column types (D20); "unknown" if SQLGlot
    can't tell. The real type comes back with the run preview."""
    probe = tree.copy()
    for column in list(probe.find_all(exp.Column)):
        column.set("table", exp.to_identifier(_TYPE_TABLE))
    select = exp.select(probe.as_("_out")).from_(exp.to_table(_TYPE_TABLE))
    schema = MappingSchema(
        {_TYPE_TABLE: {c.name: _SCHEMA_TYPES[c.type] for c in columns}},
        dialect="duckdb",
        normalize=False,
    )
    annotate_types(select, schema=schema, dialect="duckdb")
    return from_sqlglot_type(select.selects[0].type)
