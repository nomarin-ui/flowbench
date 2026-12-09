"""Formula: add or replace columns, in order; later ones may use earlier ones."""

from __future__ import annotations

from sqlglot import exp

from app.engine.columns import expression_type, quoted
from app.engine.expressions import ExpressionError, parse_expression
from app.engine.tools.base import CompiledPort, PlanContext, Planned, wrap
from app.engine.workflow import FormulaStep
from app.targets.base import Column


def plan(step: FormulaStep, inputs: list[list[Column]], ctx: PlanContext) -> Planned:
    columns = list(inputs[0])
    # Assignments are grouped in layers: an expression that uses a column assigned in the
    # current layer starts a new layer (a nested SELECT), so it sees the new value.
    layers: list[list[tuple[str, exp.Expression]]] = [[]]
    for target, text in step.set.items():
        field = f"set.{target}"
        try:
            parsed = parse_expression(text, [c.name for c in columns])
        except ExpressionError as exc:
            raise wrap(exc, field) from exc
        assigned_here = {name for name, _ in layers[-1]}
        if assigned_here & set(parsed.columns):
            layers.append([])
        existing = next((c for c in columns if c.name.lower() == target.lower()), None)
        name = existing.name if existing else target
        new_column = Column(name, expression_type(parsed.tree, columns))
        if existing:
            columns[columns.index(existing)] = new_column
        else:
            columns.append(new_column)
        layers[-1].append((name, parsed.tree))
    return Planned({"out": columns}, {"layers": layers, "input_columns": list(inputs[0])})


def compile(step: FormulaStep, planned: Planned, sources: list) -> dict[str, CompiledPort]:
    names = [c.name for c in planned.state["input_columns"]]
    query: exp.Expression = sources[0].copy()
    for i, layer in enumerate(planned.state["layers"]):
        assigned = dict(layer)
        projections = [
            exp.alias_(assigned[n].copy(), n, quoted=True) if n in assigned else quoted(n)
            for n in names
        ]
        new = [n for n, _ in layer if n not in names]
        projections += [exp.alias_(assigned[n].copy(), n, quoted=True) for n in new]
        names += new
        select = exp.select(*projections).from_(query)
        query = (
            select.subquery(f"_layer{i + 1}") if i + 1 < len(planned.state["layers"]) else select
        )
    assert isinstance(query, exp.Select)
    return {"out": CompiledPort(query)}
