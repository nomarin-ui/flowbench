"""What every tool provides, and helpers they share.

A tool module has two functions:

- ``plan(step, inputs, ctx) -> Planned``: check the step's config against its input columns
  and work out the output columns of every port. Raises ToolError.
- ``compile(step, planned, sources) -> dict[port, CompiledPort]``: one SQL query per port,
  reading from ``sources`` (one table reference per input, in the order of ``step_inputs``).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlglot import exp

from app.engine.columns import quoted
from app.targets.base import Column, TableInfo


class ToolError(Exception):
    """A step's config doesn't fit its inputs. ``field`` points at the config field."""

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.field = field


@dataclass
class PlanContext:
    describe_table: Callable[[str], TableInfo]


@dataclass
class Planned:
    outputs: dict[str, list[Column]]  # port → columns, every port of the tool
    state: dict[str, Any] = field(default_factory=dict)  # whatever compile() needs


@dataclass
class CompiledPort:
    query: exp.Select
    # Sort order of this port. The compiler repeats it on the outer query when this port is
    # the one being previewed, because SQL doesn't guarantee a CTE keeps its order.
    order: list[exp.Ordered] | None = None


@dataclass
class WarningCheck:
    """An aggregate over the step's (first) input rows; when it is above 0, ``message``
    becomes a warning on the step, with ``{n}`` → "1 value" / "312 values" and ``{verb}`` →
    "is" / "are"."""

    count: exp.Expression
    message: str


def select_all(columns: Sequence[Column], source: exp.Expression) -> exp.Select:
    """``SELECT "a", "b", ... FROM source`` with every column listed explicitly."""
    return exp.select(*(quoted(c.name) for c in columns)).from_(source.copy())


def wrap(error: Exception, field: str | None) -> ToolError:
    return ToolError(str(error), field)
