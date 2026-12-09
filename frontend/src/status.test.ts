import { expect, test } from 'vitest'

import type { PlanOut, StepStatus } from './api.ts'
import { readiness, runTooltip } from './status.ts'
import { emptyWorkflow, type Workflow } from './workflow.ts'

const workflow: Workflow = {
  ...emptyWorkflow(),
  steps: {
    a: { tool: 'input', table: 'demo.sales.orders' },
    f: { tool: 'filter', input: 'a', where: 'stats = 1' },
    s: { tool: 'sort', input: 'f.true' },
    t: { tool: 'sort', input: 's' },
  },
}

function plan(statuses: Record<string, StepStatus>): PlanOut {
  const steps = Object.fromEntries(
    Object.entries(statuses).map(([name, status]) => [
      name,
      {
        tool: 'x',
        status,
        issues: status === 'error' ? [{ step: name, message: "unknown column 'stats'" }] : [],
        outputs: {},
      },
    ]),
  )
  return { ok: false, issues: [], steps }
}

test('readiness and the Run tooltip', () => {
  const p = plan({ a: 'ok', f: 'error', s: 'blocked', t: 'blocked' })
  expect(readiness(workflow, p, null)).toEqual({ kind: 'none' })
  expect(readiness(workflow, null, 'a')).toEqual({ kind: 'checking' })
  expect(readiness(workflow, p, 'a')).toEqual({ kind: 'ready' })
  expect(readiness(workflow, p, 'f')).toEqual({ kind: 'error', issues: ["unknown column 'stats'"] })
  // The nearest broken step, also two steps up.
  expect(readiness(workflow, p, 't')).toEqual({ kind: 'blocked', culprit: 'f' })

  expect(runTooltip({ kind: 'none' }, null, false)).toBe('Select a step on the canvas first')
  expect(runTooltip(readiness(workflow, p, 'f'), 'f', false)).toBe(
    `"f" can’t run: unknown column 'stats'`,
  )
  expect(runTooltip({ kind: 'blocked', culprit: 'f' }, 't', false)).toBe('Fix "f" first')
  expect(runTooltip({ kind: 'ready' }, 'a', false)).toBe(
    'Run the selected step again and refresh its data',
  )
  expect(runTooltip({ kind: 'ready' }, 'a', true)).toBe('Running…')
})
