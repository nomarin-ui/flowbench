"""Unique: keep one row per key (the first or last in an order); the repeats go to
``duplicates``. Without ``order_by`` the rows are ordered by all columns, so the result is the
same on every run."""

from __future__ import annotations

from sqlglot import exp

from app.engine.columns import ColumnError, quoted, resolve
from app.engine.tools.base import CompiledPort, PlanContext, Planned, ToolError, select_all, wrap
from app.engine.workflow import UniqueStep
from app.targets.base import Column

ROW_NUMBER = "_flowbench_row"


def plan(step: UniqueStep, inputs: list[list[Column]], ctx: PlanContext) -> Planned:
    columns = inputs[0]
    keys: list[str] = []
    for i, name in enumerate(step.keys):
        try:
            found = resolve(name, columns).name
        except ColumnError as exc:
            raise wrap(exc, f"keys.{i}") from exc
        if found in keys:
            raise ToolError(f"column '{found}' is listed twice", "keys")
        keys.append(found)
    order: list[tuple[str, str]] = []
    for name, direction in step.order_by.items():
        try:
            found = resolve(name, columns).name
        except ColumnError as exc:
            raise wrap(exc, f"order_by.{name}") from exc
        if any(found == o for o, _ in order):
            raise ToolError(f"column '{found}' is listed twice", "order_by")
        order.append((found, direction))
    if not order:
        order = [(c.name, "asc") for c in columns]
    outputs = {"unique": list(columns), "duplicates": list(columns)}
    return Planned(outputs, {"keys": keys, "order": order, "keep": step.keep})


def compile(step: UniqueStep, planned: Planned, sources: list) -> dict[str, CompiledPort]:
    columns = planned.outputs["unique"]
    last = planned.state["keep"] == "last"
    ordered = [
        # "last" is the first row in the reversed order (empty values then come first).
        exp.Ordered(this=quoted(name), desc=(direction == "desc") != last, nulls_first=last)
        for name, direction in planned.state["order"]
    ]
    numbered = exp.Window(
        this=exp.RowNumber(),
        partition_by=[quoted(k) for k in planned.state["keys"]],
        order=exp.Order(expressions=ordered),
    )
    inner = select_all(columns, sources[0]).select(exp.alias_(numbered, ROW_NUMBER), append=True)

    def port(condition: exp.Expression) -> CompiledPort:
        query = exp.select(*(quoted(c.name) for c in columns)).from_(inner.subquery("_numbered"))
        return CompiledPort(query.where(condition))

    row = exp.column(ROW_NUMBER)
    return {"unique": port(row.eq(1)), "duplicates": port(row.copy() > 1)}
