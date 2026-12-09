// Can the selected step run, and if not, why? Shared by the data area and the Run button.

import type { PlanOut } from './api.ts'
import { upstreamOf, type Workflow } from './workflow.ts'

export type Readiness =
  | { kind: 'none' }
  | { kind: 'checking' }
  | { kind: 'error'; issues: string[] }
  | { kind: 'blocked'; culprit: string | null }
  | { kind: 'ready' }

export function readiness(
  workflow: Workflow,
  plan: PlanOut | null,
  step: string | null,
): Readiness {
  if (!step || !(step in workflow.steps)) return { kind: 'none' }
  const stepPlan = plan?.steps[step]
  if (!stepPlan) return { kind: 'checking' }
  if (stepPlan.status === 'error') {
    return { kind: 'error', issues: stepPlan.issues.map((i) => i.message) }
  }
  if (stepPlan.status === 'blocked')
    return { kind: 'blocked', culprit: brokenUpstream(workflow, plan, step) }
  return { kind: 'ready' }
}

/** The nearest step before `step` that has a problem of its own. */
export function brokenUpstream(
  workflow: Workflow,
  plan: PlanOut | null,
  step: string,
): string | null {
  const seen = new Set<string>()
  let queue = upstreamOf(workflow, step)
  while (queue.length > 0) {
    const next: string[] = []
    for (const name of queue) {
      if (seen.has(name)) continue
      seen.add(name)
      if (plan?.steps[name]?.status === 'error') return name
      next.push(...upstreamOf(workflow, name))
    }
    queue = next
  }
  return null
}

/** The Run button's tooltip: what it does, or why it can't. */
export function runTooltip(state: Readiness, step: string | null, running: boolean): string {
  switch (state.kind) {
    case 'none':
      return 'Select a step on the canvas first'
    case 'checking':
      return 'Checking the workflow…'
    case 'error':
      return `"${step}" can’t run: ${state.issues[0] ?? 'it has a problem'}`
    case 'blocked':
      return state.culprit ? `Fix "${state.culprit}" first` : 'Fix the step before this one first'
    case 'ready':
      return running ? 'Running…' : 'Run the selected step again and refresh its data'
  }
}
