import { expect, test } from 'vitest'

import type { ChartOut } from './api.ts'
import { chartOption, THEMES } from './chartOptions.ts'
import {
  clearColumn,
  hasFilters,
  measureOf,
  NO_FILTERS,
  readHash,
  suggestDashboard,
  toggleValue,
  withField,
  withMeasure,
  writeHash,
  xLabel,
} from './dashboard.ts'
import { filterKey } from './useDashboard.ts'

const COLUMNS = [
  { name: 'order_id', type: 'integer' },
  { name: 'order_date', type: 'date' },
  { name: 'quantity', type: 'integer' },
  { name: 'revenue', type: 'decimal' },
  { name: 'name', type: 'string' },
  { name: 'region', type: 'string' },
  { name: 'segment', type: 'string' },
  { name: 'status', type: 'string' },
]

test('suggests tiles, charts and filters from the column types', () => {
  const next = suggestDashboard({ tool: 'dashboard', inputs: ['x'] }, COLUMNS)
  expect(next).toEqual({
    tool: 'dashboard',
    inputs: ['x'],
    kpis: [
      { measure: { sum: 'revenue' } }, // money-like names first
      { measure: { sum: 'quantity' } },
      { measure: { count_distinct: 'order_id' } },
    ],
    charts: [
      { x: 'order_date', measure: { sum: 'revenue' } }, // a date → a line (auto)
      { x: 'region', measure: { sum: 'revenue' } }, // categories → bars, never a pie
      { x: 'segment', measure: { sum: 'revenue' } },
    ],
    date: { column: 'order_date', period: 'month' },
    filters: ['region', 'segment', 'status'], // `name` doesn't look like a category
  })
})

test('suggestion without numbers or dates counts rows', () => {
  const next = suggestDashboard({ tool: 'dashboard' }, [
    { name: 'id', type: 'integer' },
    { name: 'city', type: 'string' },
  ])
  expect(next.kpis).toEqual([{ measure: { count_distinct: 'id' } }])
  expect(next.charts).toEqual([{ x: 'city', measure: { count: 'id' } }])
  expect(next.date).toBeUndefined()
})

test('widget edits', () => {
  const widget = { label: 'Revenue', measure: { sum: 'revenue' } }
  expect(measureOf(widget)).toEqual(['sum', 'revenue'])
  expect(withMeasure(widget, 'avg', 'revenue').measure).toEqual({ avg: 'revenue' })
  expect(withField(widget, 'label', '')).toEqual({ measure: { sum: 'revenue' } })
  expect(withField(widget, 'format', 'currency')).toEqual({ ...widget, format: 'currency' })
})

test('filters: toggle values, clear a column, keys ignore order', () => {
  let filters = toggleValue(NO_FILTERS, 'region', 'North')
  filters = toggleValue(filters, 'region', null)
  expect(filters.values).toEqual({ region: ['North', null] })
  expect(hasFilters(filters)).toBe(true)
  expect(toggleValue(toggleValue(filters, 'region', 'North'), 'region', null).values).toEqual({})
  expect(clearColumn(filters, 'region').values).toEqual({})
  const a = { values: { a: [1], b: [2] }, dateFrom: null, dateTo: null }
  const b = { values: { b: [2], a: [1] }, dateFrom: null, dateTo: null }
  expect(filterKey(a)).toBe(filterKey(b))
  expect(filterKey(a)).not.toBe(filterKey({ ...a, dateTo: '2026-01-31' }))
})

test('x labels per period', () => {
  expect(xLabel('2026-04-01', 'month')).toBe('Apr 2026')
  expect(xLabel('2026-04-01', 'quarter')).toBe('Q2 2026')
  expect(xLabel('2026-04-01', 'year')).toBe('2026')
  expect(xLabel(null, 'month')).toBe('(empty)')
  expect(xLabel('North', null)).toBe('North')
})

test('URL hash round trip', () => {
  const state = { workflow: 'revenue-dashboard', view: 'dashboard' as const, step: 'board' }
  expect(writeHash(state)).toBe('#workflow=revenue-dashboard&view=dashboard&step=board')
  expect(readHash(writeHash(state))).toEqual(state)
  expect(readHash('')).toEqual({ workflow: null, view: 'workflow', step: null })
  expect(writeHash({ workflow: 'a', view: 'workflow', step: 'board' })).toBe('#workflow=a')
})

const BARS: ChartOut = {
  label: 'Revenue',
  type: 'bar',
  x: 'region',
  x_type: 'string',
  function: 'sum',
  column: 'revenue',
  format: 'currency',
  points: [
    ['North', 1_200_000],
    [null, 50_000],
  ],
  total_categories: 2,
}

test('bar options: one colour, labels in the locale, ✓ marks the filtered bar', () => {
  const option = chartOption(BARS, 'month', ['North'], 'nl-NL') as {
    yAxis: { data: string[] }
    series: {
      data: { itemStyle: { color: string; opacity: number } }[]
      barMaxWidth: number
      label: { formatter: (p: { value: unknown }) => string }
    }[]
  }
  expect(option.yAxis.data).toEqual(['✓ North', '(empty)'])
  const [series] = option.series
  expect(series.barMaxWidth).toBe(24)
  expect(series.data.map((d) => d.itemStyle.color)).toEqual([
    THEMES.light.series,
    THEMES.light.series,
  ])
  expect(series.data.map((d) => d.itemStyle.opacity)).toEqual([1, 0.35])
  expect(series.label.formatter({ value: 1_200_000 })).toBe('€ 1,2M')
})

test('line options use the dark theme in dark mode and period labels on the axis', () => {
  const line: ChartOut = { ...BARS, type: 'line', x: 'day', x_type: 'date',
    points: [['2026-01-01', 1], ['2026-02-01', 2]] } // prettier-ignore
  const option = chartOption(line, 'month', [], 'en-GB', true) as {
    xAxis: { data: string[] }
    series: { lineStyle: { color: string; width: number } }[]
  }
  expect(option.xAxis.data).toEqual(['Jan 2026', 'Feb 2026'])
  expect(option.series[0].lineStyle).toEqual({ width: 2, color: THEMES.dark.series })
})
