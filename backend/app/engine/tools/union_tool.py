"""Union: stack the rows of two or more inputs.

``by_name`` matches columns by name (ignoring case); a column missing from an input is empty
(NULL) there, and new columns are added in order of first appearance. ``by_position`` matches
by position, takes the names of the first input and needs the same number of columns.
Numbers of different kinds are widened (integer → decimal → double); other type differences
are an error.
"""

from __future__ import annotations

from sqlglot import exp

from app.engine.columns import CAST_SQL_TYPES, quoted
from app.engine.tools.base import CompiledPort, PlanContext, Planned, ToolError
from app.engine.workflow import UnionStep
from app.targets.base import Column, LogicalType

_WIDTH = {"integer": 1, "decimal": 2, "double": 3}


def plan(step: UnionStep, inputs: list[list[Column]], ctx: PlanContext) -> Planned:
    if step.mode == "by_position":
        width = len(inputs[0])
        for i, columns in enumerate(inputs[1:], start=2):
            if len(columns) != width:
                raise ToolError(
                    f"input {i} has {len(columns)} columns but input 1 has {width}: "
                    "by_position needs the same number",
                    "inputs",
                )
        sources = [[cols[p].name for cols in inputs] for p in range(width)]  # per output column
        outputs = []
        for p, first in enumerate(inputs[0]):
            types = [cols[p].type for cols in inputs]
            outputs.append(Column(first.name, _common_type(first.name, types)))
        fields = [[sources[p][i] for p in range(width)] for i in range(len(inputs))]
    else:
        outputs = []
        index: dict[str, int] = {}
        for columns in inputs:
            for column in columns:
                key = column.name.lower()
                if key not in index:
                    index[key] = len(outputs)
                    outputs.append(column)
        for p, column in enumerate(outputs):
            types = [
                c.type for cols in inputs for c in cols if c.name.lower() == column.name.lower()
            ]
            outputs[p] = Column(column.name, _common_type(column.name, types))
        fields = []
        for columns in inputs:
            by_key = {c.name.lower(): c.name for c in columns}
            fields.append([by_key.get(c.name.lower()) for c in outputs])
    # fields[i][p]: column of input i that feeds output column p (None = empty)
    input_types = [{c.name: c.type for c in cols} for cols in inputs]
    return Planned({"out": outputs}, {"fields": fields, "input_types": input_types})


def compile(step: UnionStep, planned: Planned, sources: list) -> dict[str, CompiledPort]:
    outputs = planned.outputs["out"]
    selects = []
    for source, fields, types in zip(
        sources, planned.state["fields"], planned.state["input_types"], strict=True
    ):
        projections = []
        for out, src in zip(outputs, fields, strict=True):
            value: exp.Expression
            if src is None:
                value = exp.Null()
                if out.type != "unknown":
                    value = exp.cast(value, CAST_SQL_TYPES[out.type])
            else:
                value = quoted(src)
                if types[src] != out.type and out.type != "unknown":
                    value = exp.cast(value, CAST_SQL_TYPES[out.type])
            projections.append(exp.alias_(value, out.name, quoted=True))
        selects.append(exp.select(*projections).from_(source.copy()))
    union: exp.Expression = selects[0]
    for select in selects[1:]:
        union = exp.union(union, select, distinct=False)
    query = exp.select("*").from_(union.subquery("_union"))
    return {"out": CompiledPort(query)}


def _common_type(name: str, types: list[LogicalType]) -> LogicalType:
    known = {t for t in types if t != "unknown"}
    if not known:
        return "unknown"
    if len(known) == 1:
        return known.pop()
    if known <= set(_WIDTH):
        return max(known, key=lambda t: _WIDTH[t])
    listed = ", ".join(sorted(known))
    raise ToolError(
        f"column '{name}' has different types in the inputs ({listed}): make them the same "
        "with a Select step first",
        "inputs",
    )
