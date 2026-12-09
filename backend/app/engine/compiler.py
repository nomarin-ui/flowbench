"""SQL compiler: one query for one step's output, as a chain of CTEs (one per step output
it depends on), written in the target's SQL dialect with SQLGlot."""

from __future__ import annotations

from sqlglot import exp

from app.engine.planner import Plan, resolve_ref
from app.engine.tools import TOOLS
from app.engine.tools.base import CompiledPort


class CompileError(ValueError):
    """The requested step can't be compiled (unknown, or not ``ok``)."""


def compile_query(plan: Plan, ref: str, dialect: str, *, pretty: bool = True) -> str:
    """SQL that returns the rows of ``ref`` (``step`` or ``step.port``)."""
    return build_query(plan, ref).sql(dialect=dialect, pretty=pretty)


def build_query(plan: Plan, ref: str) -> exp.Select:
    step_name = ref.partition(".")[0]
    if step_name not in plan.steps:
        raise CompileError(f"unknown step {step_name!r}")
    target = plan.steps[step_name]
    if target.status != "ok":
        raise CompileError(f"step {step_name!r} can't run: it is {target.status}")
    tools = {n: s.tool for n, s in plan.steps.items() if s.tool}
    wanted = resolve_ref(ref, tools)
    if wanted[1] not in target.outputs:
        raise CompileError(f"step {step_name!r} has no output {wanted[1]!r}")

    needed = _needed(plan, wanted)
    names = _cte_names(plan, needed)
    compiled: dict[tuple[str, str], CompiledPort] = {}
    for name in plan.order:
        ports = [p for s, p in needed if s == name]
        if not ports:
            continue
        step_plan = plan.steps[name]
        sources = [_table(names[i]) for i in step_plan.inputs]
        result = TOOLS[step_plan.tool].compile(plan.checked.steps[name], step_plan.planned, sources)
        for port in ports:
            compiled[(name, port)] = result[port]

    query = exp.select("*").from_(_table(names[wanted]))
    for key in [k for n in plan.order for k in needed if k[0] == n]:
        query = query.with_(exp.to_identifier(names[key], quoted=True), as_=compiled[key].query)
    if compiled[wanted].order:
        query = query.order_by(*(o.copy() for o in compiled[wanted].order))
    return query


def _table(name: str) -> exp.Table:
    return exp.Table(this=exp.to_identifier(name, quoted=True))


def _needed(plan: Plan, wanted: tuple[str, str]) -> set[tuple[str, str]]:
    needed: set[tuple[str, str]] = set()
    stack = [wanted]
    while stack:
        key = stack.pop()
        if key in needed:
            continue
        needed.add(key)
        stack.extend(plan.steps[key[0]].inputs)
    return needed


def _cte_names(plan: Plan, keys: set[tuple[str, str]]) -> dict[tuple[str, str], str]:
    """Readable, unique CTE names: the step name for its default port, ``step_port``
    otherwise (with a number added if that clashes with another name)."""
    taken = set(plan.steps)
    names: dict[tuple[str, str], str] = {}
    for step, port in sorted(keys, key=lambda k: (plan.order.index(k[0]), k[1])):
        default = plan.steps[step].tool and port == _default_port(plan, step)
        if default:
            names[(step, port)] = step
            continue
        candidate, n = f"{step}_{port}", 2
        while candidate in taken:
            candidate, n = f"{step}_{port}_{n}", n + 1
        taken.add(candidate)
        names[(step, port)] = candidate
    return names


def _default_port(plan: Plan, step: str) -> str:
    return next(iter(plan.steps[step].outputs))
