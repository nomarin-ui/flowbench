import { expect, test } from 'vitest'

import type { InputQualityOut, QualityCellOut, QualityIssueOut, QualityReportOut } from './api.ts'
import {
  cellIssues,
  cellText,
  cellTooltip,
  HEAT,
  heatColumns,
  heatmapOption,
  pickInput,
  shareText,
  sortedIssues,
} from './quality.ts'

const cell = (change: Partial<QualityCellOut>): QualityCellOut => ({
  column: 'region',
  dimension: 'completeness',
  checked: true,
  affected: 0,
  share: 0,
  severity: null,
  accepted: false,
  ...change,
})

const issue = (change: Partial<QualityIssueOut>): QualityIssueOut => ({
  id: 'empty:region',
  kind: 'empty',
  dimension: 'completeness',
  columns: ['region'],
  severity: 'medium',
  affected: 5,
  rows: 100,
  share: 0.05,
  impact: 10,
  title: 'Empty values',
  explanation: '',
  fix: null,
  fix_note: '',
  source_advice: '',
  accepted: null,
  ...change,
})

function report(cells: QualityCellOut[], issues: QualityIssueOut[] = []): QualityReportOut {
  return {
    step: 's',
    source: 's',
    rows: 100,
    score: 90,
    band: 'good',
    dimensions: [],
    issues,
    checks: [],
    cells,
    unused_accepted: [],
  }
}

test('shares show as a percentage in the locale; tiny shares as "<0,1%"', () => {
  expect(shareText(0.05, 5, 'nl-NL')).toBe('5%')
  expect(shareText(0.0206, 104, 'nl-NL')).toBe('2,1%')
  expect(shareText(0.0206, 104, 'en-GB')).toBe('2.1%')
  expect(shareText(0.00003, 12, 'nl-NL')).toBe('<0,1%')
  expect(shareText(0, 0, 'nl-NL')).toBe('0%')
})

test('a cell always has text: the %, "–" when not checked, "accepted"', () => {
  expect(cellText(cell({ affected: 5, share: 0.05, severity: 'medium' }), 'nl-NL')).toBe('5%')
  expect(cellText(cell({}), 'nl-NL')).toBe('0%')
  expect(cellText(cell({ checked: false }), 'nl-NL')).toBe('–')
  expect(cellText(cell({ accepted: true }), 'nl-NL')).toBe('accepted')
  expect(cellTooltip(cell({ affected: 5, share: 0.05, severity: 'high' }), 100, 'nl-NL')).toBe(
    'region · Completeness: 5 of 100 rows (5%) have a problem · severity high',
  )
  expect(cellTooltip(cell({ column: '*', checked: false }), 100, 'nl-NL')).toContain(
    '(whole row) · Completeness: not checked',
  )
})

test('a cell stands for the counted issues of its column and area, else the accepted ones', () => {
  const accepted = issue({ id: 'spaces:region', dimension: 'validity', accepted: { issue: 'spaces:region', reason: 'ok' } })
  const both = issue({ id: 'date_order:a,b', dimension: 'consistency', columns: ['a', 'b'] })
  const r = report([], [issue({}), accepted, both])
  expect(cellIssues(r, 'region', 'completeness').map((i) => i.id)).toEqual(['empty:region'])
  expect(cellIssues(r, 'region', 'validity').map((i) => i.id)).toEqual(['spaces:region'])
  expect(cellIssues(r, 'b', 'consistency').map((i) => i.id)).toEqual(['date_order:a,b'])
  expect(cellIssues(r, 'region', 'uniqueness')).toEqual([])
}) // prettier-ignore

test('issues are sorted by impact, accepted ones last', () => {
  const r = report([], [
    issue({ id: 'a', impact: 5 }),
    issue({ id: 'b', impact: 50, accepted: { issue: 'b', reason: 'ok' } }),
    issue({ id: 'c', impact: 30 }),
  ]) // prettier-ignore
  expect(sortedIssues(r).map((i) => i.id)).toEqual(['c', 'a', 'b'])
})

test('the heat map colours cells by severity, with readable text, in light and dark', () => {
  const cells = [
    cell({ affected: 5, share: 0.05, severity: 'high' }),
    cell({ dimension: 'validity' }),
    cell({ dimension: 'consistency', checked: false }),
    cell({ column: '*', dimension: 'uniqueness', affected: 2, share: 0.02, severity: 'low' }),
  ]
  const r = report(cells)
  expect(heatColumns(r)).toEqual(['region', '*'])
  for (const dark of [false, true]) {
    const theme = HEAT[dark ? 'dark' : 'light']
    const option = heatmapOption(r, 'nl-NL', dark, { column: 'region', dimension: 'completeness' })
    const series = (option.series as { data: { value: number[]; itemStyle: { borderWidth: number }; label: { color: string } }[]; label: { formatter: (p: { dataIndex: number }) => string } }[])[0] // prettier-ignore
    const pieces = (option.visualMap as { pieces: { value: number; color: string }[] }).pieces
    const fill = (item: { value: number[] }) => pieces.find((p) => p.value === item.value[2])?.color
    const [high, clean, unchecked, low] = series.data
    expect(high.value).toEqual([0, 0, 4])
    expect(low.value).toEqual([1, 1, 2])
    expect([fill(high), high.label.color]).toEqual([theme.fill.high, theme.ink.high])
    expect([fill(low), low.label.color]).toEqual([theme.fill.low, theme.ink.low])
    expect(fill(clean)).toBe(theme.none)
    expect([fill(unchecked), unchecked.label.color]).toEqual([theme.surface, theme.muted])
    expect(high.itemStyle.borderWidth).toBe(3) // selected
    expect(series.label.formatter({ dataIndex: 0 })).toBe('5%')
    expect((option.yAxis as { data: string[] }).data).toEqual(['region', '(whole row)'])
  }
})

test('tooltips escape column names', () => {
  const option = heatmapOption(report([cell({ column: '<b>x</b>' })]), 'nl-NL', false)
  const tooltip = option.tooltip as { formatter: (p: { dataIndex: number }) => string }
  expect(tooltip.formatter({ dataIndex: 0 })).toContain('&lt;b&gt;x&lt;/b&gt;')
})

test('pickInput keeps the chosen input while the report after a fix (or undo) still loads', () => {
  const input = (name: string, root: string | null = null, fixes: string[] = []) =>
    ({
      input: name,
      after: report([]),
      before: root ? { ...report([]), step: root } : null,
      fixes,
    }) as InputQualityOut
  // The workflow after the edit: customers_fix_1 and _2 fix customers.
  const rootOf = (ref: string) => (ref.startsWith('customers_fix') ? 'customers' : ref)

  const old = [input('revenue'), input('customers')]
  expect(pickInput(old, null, rootOf)?.input).toBe('revenue')
  expect(pickInput(old, 'customers', rootOf)?.input).toBe('customers')
  // Just added customers_fix_1; the last report doesn't know it yet: stay on customers.
  expect(pickInput(old, 'customers_fix_1', rootOf)?.input).toBe('customers')
  // Undo or Remove: back to customers while the report still shows the fix chain.
  const fixed = [
    input('revenue'),
    input('customers_fix_2', 'customers', ['customers_fix_1', 'customers_fix_2']),
  ]
  expect(pickInput(fixed, 'customers', rootOf)?.input).toBe('customers_fix_2')
  expect(pickInput(fixed, 'customers_fix_1', rootOf)?.input).toBe('customers_fix_2')
  expect(pickInput(fixed, 'gone', rootOf)?.input).toBe('revenue')
  expect(pickInput([], 'customers', rootOf)).toBeNull()
})
