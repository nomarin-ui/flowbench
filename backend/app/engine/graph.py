"""Graph checks: parse every step, check references and ports, find cycles, order the steps.

Problems are reported as issues on the step where they occur. Valid steps that depend on a
broken step are listed as ``blocked``: they are not wrong themselves, but they can't be
planned or run until the upstream problem is fixed.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.engine.workflow import (
    TOOL_PORTS,
    Issue,
    Step,
    Workflow,
    parse_step,
    split_ref,
    step_inputs,
)


@dataclass
class CheckedWorkflow:
    workflow: Workflow
    steps: dict[str, Step]  # every step that parsed, in file order
    order: list[str]  # runnable steps (valid, not blocked), inputs before the steps using them
    blocked: set[str] = field(default_factory=set)
    issues: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.issues


def check_workflow(workflow: Workflow) -> CheckedWorkflow:
    issues: list[Issue] = []
    steps: dict[str, Step] = {}
    tools: dict[str, str] = {}  # tool of every step whose tool is known, valid or not

    for name, config in workflow.steps.items():
        step, step_issues = parse_step(name, config)
        issues.extend(step_issues)
        if isinstance(config.get("tool"), str) and config["tool"] in TOOL_PORTS:
            tools[name] = config["tool"]
        if step is not None:
            steps[name] = step

    # References and ports.
    broken = {name for name in workflow.steps if name not in steps}
    deps: dict[str, list[str]] = {}
    for name, step in steps.items():
        deps[name] = []
        for ref in step_inputs(step):
            target, port = split_ref(ref)
            if target not in workflow.steps:
                issues.append(Issue(name, f"unknown input step {target!r}"))
                broken.add(name)
                continue
            if target in tools and not TOOL_PORTS[tools[target]]:
                issues.append(
                    Issue(name, f"step {target!r} is a {tools[target]}: no step can read from it")
                )
                broken.add(name)
                continue
            if port is not None and target in tools and port not in TOOL_PORTS[tools[target]]:
                ports = ", ".join(TOOL_PORTS[tools[target]])
                issues.append(
                    Issue(name, f"step {target!r} has no output {port!r} (outputs: {ports})")
                )
                broken.add(name)
                continue
            deps[name].append(target)

    # Order: repeatedly take the first step (in file order) whose inputs are all placed.
    order: list[str] = []
    placed: set[str] = set()
    remaining = [n for n in steps if n not in broken]
    blocked: set[str] = set()
    progress = True
    while remaining and progress:
        progress = False
        for name in remaining:
            if any(d in broken or d in blocked for d in deps[name]):
                blocked.add(name)
            elif all(d in placed for d in deps[name]):
                order.append(name)
                placed.add(name)
            else:
                continue
            remaining.remove(name)
            progress = True
            break

    # Whatever is left waits on itself: a cycle.
    for name in remaining:
        cycle = _find_cycle(name, deps)
        if cycle:
            issues.append(Issue(name, "steps form a loop: " + " → ".join(cycle)))
        else:
            blocked.add(name)

    return CheckedWorkflow(workflow, steps, order, blocked, issues)


def _find_cycle(start: str, deps: dict[str, list[str]]) -> list[str] | None:
    """The loop through ``start`` (e.g. ``[a, b, a]``), or None if ``start`` is not on one."""
    stack: list[tuple[str, list[str]]] = [(start, [start])]
    seen: set[str] = set()
    while stack:
        node, path = stack.pop()
        for dep in deps.get(node, []):
            if dep == start:
                return [*path, start]
            if dep not in seen:
                seen.add(dep)
                stack.append((dep, [*path, dep]))
    return None
