import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'

import type { ResultOut } from './api.ts'
import { ResultPanel } from './ResultPanel.tsx'
import type { Readiness } from './status.ts'
import type { Preview } from './usePreviews.ts'
import { emptyWorkflow } from './workflow.ts'

afterEach(cleanup)

const workflow = {
  ...emptyWorkflow(),
  steps: { f: { tool: 'filter', input: 'a' }, a: { tool: 'input' } },
}
const result: ResultOut = {
  sql: 'SELECT 1',
  columns: [{ name: 'x', type: 'integer' }],
  rows: [[1]],
  row_count: 1,
  truncated: false,
  profile: [],
  warnings: [],
  error: null,
}

function show(step: string | null, preview: Preview, state: Readiness) {
  const onSelect = vi.fn()
  render(
    <ResultPanel
      workflow={workflow}
      step={step}
      port="true"
      ports={['true', 'false']}
      preview={preview}
      state={state}
      onPort={vi.fn()}
      onSelect={onSelect}
    />,
  )
  return onSelect
}

test('nothing selected', () => {
  show(null, { state: 'idle' }, { kind: 'none' })
  expect(screen.getByText('Click a step on the canvas to see its data.')).toBeTruthy()
})

test('loading shows a spinner; old data stays, dimmed', () => {
  show('f', { state: 'running', result, stale: true }, { kind: 'ready' })
  expect(screen.getByRole('status').textContent).toBe('Running f…')
  expect(document.querySelector('.results-data.stale')).toBeTruthy()
  expect(screen.queryByText(/1 rows/)).toBeNull()
})

test('problems in plain words', () => {
  show('f', { state: 'idle' }, { kind: 'error', issues: ["unknown column 'stats'"] })
  expect(screen.getByRole('alert').textContent).toContain('This step can’t run yet.')
  expect(screen.getByRole('alert').textContent).toContain("unknown column 'stats'")
})

test('blocked: the broken step is one click away', () => {
  const onSelect = show('f', { state: 'idle' }, { kind: 'blocked', culprit: 'a' })
  fireEvent.click(screen.getByRole('button', { name: 'a' }))
  expect(onSelect).toHaveBeenCalledWith('a')
})

test('failed runs and query errors', () => {
  show('f', { state: 'failed', message: 'Can’t reach the Flowbench server.' }, { kind: 'ready' })
  expect(screen.getByRole('alert').textContent).toBe('Can’t reach the Flowbench server.')
  cleanup()
  show(
    'f',
    { state: 'done', result: { ...result, error: 'took longer than 30 s' } },
    { kind: 'ready' },
  )
  expect(screen.getByRole('alert').textContent).toBe('The query failed: took longer than 30 s')
})
