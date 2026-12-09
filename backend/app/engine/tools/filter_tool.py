"""Filter: split rows into ``true`` (condition holds) and ``false`` (false or NULL)."""

from __future__ import annotations

from sqlglot import exp

from app.engine.columns import expression_type
from app.engine.expressions import ExpressionError, parse_expression
from app.engine.tools.base import CompiledPort, PlanContext, Planned, ToolError, select_all, wrap
from app.engine.workflow import FilterStep
from app.targets.base import Column


def plan(step: FilterStep, inputs: list[list[Column]], ctx: PlanContext) -> Planned:
    columns = inputs[0]
    try:
        parsed = parse_expression(step.where, [c.name for c in columns])
    except ExpressionError as exc:
        raise wrap(exc, "where") from exc
    kind = expression_type(parsed.tree, columns)
    if kind not in ("boolean", "unknown"):
        raise ToolError(f"the condition must give true or false, but gives a {kind}", "where")
    return Planned({"true": list(columns), "false": list(columns)}, {"condition": parsed.tree})


def compile(step: FilterStep, planned: Planned, sources: list) -> dict[str, CompiledPort]:
    condition: exp.Expression = planned.state["condition"]
    columns = planned.outputs["true"]
    # Rows where the condition is NULL go to "false", so no row is lost.
    not_true = exp.not_(exp.func("COALESCE", exp.paren(condition.copy()), exp.false()))
    return {
        "true": CompiledPort(select_all(columns, sources[0]).where(condition.copy())),
        "false": CompiledPort(select_all(columns, sources[0]).where(not_true)),
    }
