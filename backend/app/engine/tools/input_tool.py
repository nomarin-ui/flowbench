"""Input: read a table, e.g. ``demo.sales.orders``."""

from __future__ import annotations

from sqlglot import exp

from app.engine.tools.base import CompiledPort, PlanContext, Planned, ToolError, select_all
from app.engine.workflow import InputStep
from app.targets.base import TableNotFoundError


def plan(step: InputStep, inputs: list, ctx: PlanContext) -> Planned:
    try:
        info = ctx.describe_table(step.table)
    except TableNotFoundError as exc:
        raise ToolError(str(exc), "table") from exc
    return Planned({"out": list(info.columns)}, {"table": info.name})


def compile(step: InputStep, planned: Planned, sources: list) -> dict[str, CompiledPort]:
    catalog, schema, table = planned.state["table"].split(".")
    source = exp.Table(
        this=exp.to_identifier(table, quoted=True),
        db=exp.to_identifier(schema, quoted=True),
        catalog=exp.to_identifier(catalog, quoted=True),
    )
    return {"out": CompiledPort(select_all(planned.outputs["out"], source))}
