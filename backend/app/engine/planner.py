"""Planner: work out every step's output columns (per port) and status, before running.

A step is ``ok``, ``error`` (its own problem, with issues) or ``blocked`` (an input step has a
problem). The canvas shows this live; only ``ok`` steps can be compiled and run.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.engine.graph import CheckedWorkflow, check_workflow
from app.engine.tools import TOOLS
from app.engine.tools.base import PlanContext, Planned, ToolError
from app.engine.workflow import TOOL_PORTS, Issue, Workflow, split_ref, step_inputs
from app.targets.base import Column, TableInfo

Status = Literal["ok", "error", "blocked"]


@dataclass
class StepPlan:
    name: str
    tool: str | None
    status: Status
    outputs: dict[str, list[Column]] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)
    inputs: list[tuple[str, str]] = field(default_factory=list)  # (step, port) per input
    planned: Planned | None = None


@dataclass
class Plan:
    checked: CheckedWorkflow
    steps: dict[str, StepPlan]  # in file order
    order: list[str]  # ok steps, inputs first

    @property
    def issues(self) -> list[Issue]:
        workflow_level = [i for i in self.checked.issues if i.step is None]
        return workflow_level + [i for s in self.steps.values() for i in s.issues]

    @property
    def ok(self) -> bool:
        return all(s.status == "ok" for s in self.steps.values())


def resolve_ref(ref: str, tools: dict[str, str]) -> tuple[str, str]:
    """``step`` or ``step.port`` → (step, port), filling in the default port."""
    step, port = split_ref(ref)
    return step, port or TOOL_PORTS[tools[step]][0]


def plan_workflow(workflow: Workflow, ctx: PlanContext) -> Plan:
    checked = check_workflow(workflow)
    tables: dict[str, TableInfo] = {}

    def describe_once(name: str) -> TableInfo:
        if name not in tables:
            tables[name] = ctx.describe_table(name)
        return tables[name]

    cached = PlanContext(describe_table=describe_once)
    tools = {name: step.tool for name, step in checked.steps.items()}
    steps: dict[str, StepPlan] = {}
    for name, config in workflow.steps.items():
        tool = config.get("tool") if isinstance(config.get("tool"), str) else None
        issues = [i for i in checked.issues if i.step == name]
        status: Status = "error" if issues else "blocked"
        steps[name] = StepPlan(name, tool, status, issues=issues)

    order: list[str] = []
    for name in checked.order:
        step = checked.steps[name]
        plan = steps[name]
        plan.inputs = [resolve_ref(ref, tools) for ref in step_inputs(step)]
        if any(steps[s].status != "ok" for s, _ in plan.inputs):
            plan.status = "blocked"
            continue
        inputs = [steps[s].outputs[port] for s, port in plan.inputs]
        try:
            planned = TOOLS[step.tool].plan(step, inputs, cached)
        except ToolError as exc:
            plan.status = "error"
            plan.issues.append(Issue(name, exc.message, exc.field))
            continue
        plan.status = "ok"
        plan.planned = planned
        plan.outputs = planned.outputs
        order.append(name)
    return Plan(checked, steps, order)
