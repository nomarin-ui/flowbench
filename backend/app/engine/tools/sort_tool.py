"""Sort: order rows by one or more columns; NULLs last."""

from __future__ import annotations

from sqlglot import exp

from app.engine.columns import ColumnError, quoted, resolve
from app.engine.tools.base import CompiledPort, PlanContext, Planned, ToolError, select_all, wrap
from app.engine.workflow import SortStep
from app.targets.base import Column


def plan(step: SortStep, inputs: list[list[Column]], ctx: PlanContext) -> Planned:
    columns = inputs[0]
    order = []
    for name, direction in step.by.items():
        try:
            found = resolve(name, columns).name
        except ColumnError as exc:
            raise wrap(exc, f"by.{name}") from exc
        if any(found == o for o, _ in order):
            raise ToolError(f"column '{found}' is listed twice", "by")
        order.append((found, direction))
    return Planned({"out": list(columns)}, {"order": order})


def compile(step: SortStep, planned: Planned, sources: list) -> dict[str, CompiledPort]:
    ordered = [
        exp.Ordered(this=quoted(name), desc=direction == "desc", nulls_first=False)
        for name, direction in planned.state["order"]
    ]
    query = select_all(planned.outputs["out"], sources[0]).order_by(*ordered)
    return {"out": CompiledPort(query, order=ordered)}
