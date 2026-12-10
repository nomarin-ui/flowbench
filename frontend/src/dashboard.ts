// Pure helpers for dashboard steps: reading and editing their config, a first suggestion from
// the input's columns, filters, number formatting and the URL hash (#workflow=…&view=…).

import type { ColumnOut } from './api.ts'
import type { StepConfig } from './workflow.ts'

export type Period = 'month' | 'quarter' | 'year'
export const PERIODS: Period[] = ['month', 'quarter', 'year']
export const CHART_TYPES = ['auto', 'bar', 'line'] as const

/** A KPI tile or chart in the config: `{label?, measure: {function: column}, source?, …}`. */
export interface Widget {
  label?: string
  measure: Record<string, string>
  source?: string
  type?: string
  x?: string
  format?: string
}

export interface DashboardDate {
  column: string
  period?: Period
}

export function widgets(value: unknown): Widget[] {
  if (!Array.isArray(value)) return []
  return value.filter(
    (w): w is Widget => typeof w === 'object' && w !== null && 'measure' in (w as object),
  )
}

/** `[function, column]` of a widget's measure (empty strings if it has none). */
export function measureOf(widget: Widget): [string, string] {
  const [entry] = Object.entries(widget.measure ?? {})
  return entry ? [entry[0], String(entry[1])] : ['', '']
}

export function withMeasure(widget: Widget, fn: string, column: string): Widget {
  return { ...widget, measure: { [fn]: column } }
}

/** Set or clear (on empty) an optional field, keeping the other fields in order. */
export function withField<T extends object>(item: T, field: string, value: unknown): T {
  const next = { ...item } as Record<string, unknown>
  if (value === '' || value === undefined || value === null) delete next[field]
  else next[field] = value
  return next as T
}

export function dateOf(config: StepConfig): DashboardDate | null {
  const date = config.date as DashboardDate | undefined
  return date && typeof date.column === 'string' ? date : null
}

const NUMBER_TYPES = new Set(['integer', 'decimal', 'double'])
const DATE_TYPES = new Set(['date', 'timestamp'])
const MONEY = /revenue|amount|sales|total|value|cost|profit|price/i
const NOT_A_CATEGORY = /name|email|mail|address|phone|description|comment|note|url/i

export const isId = (name: string) => /^id$|_id$/i.test(name)
export const isNumber = (c: ColumnOut) => NUMBER_TYPES.has(c.type) && !isId(c.name)
export const isDate = (c: ColumnOut) => DATE_TYPES.has(c.type)

/**
 * A first dashboard from an input's columns, to edit from there: the date column, up to two
 * sums (money-like names first) and a distinct count of the first id, a line over time and
 * bars by the first two text columns that look like categories, which also become filters.
 */
export function suggestDashboard(config: StepConfig, columns: ColumnOut[]): StepConfig {
  const date = columns.find(isDate)
  const numbers = [...columns.filter(isNumber)].sort(
    (a, b) => Number(MONEY.test(b.name)) - Number(MONEY.test(a.name)),
  )
  const id = columns.find((c) => isId(c.name))
  const categories = columns.filter(
    (c) => c.type === 'string' && !isId(c.name) && !NOT_A_CATEGORY.test(c.name),
  )
  const kpis: Widget[] = numbers.slice(0, 2).map((c) => ({ measure: { sum: c.name } }))
  if (id) kpis.push({ measure: { count_distinct: id.name } })
  const main: Record<string, string> = numbers[0]
    ? { sum: numbers[0].name }
    : { count: (id ?? columns[0])?.name ?? '' }
  const charts: Widget[] = []
  if (date) charts.push({ x: date.name, measure: main })
  for (const c of categories.slice(0, 2)) charts.push({ x: c.name, measure: main })
  let next: StepConfig = { ...config, kpis, charts }
  if (date) next = { ...next, date: { column: date.name, period: 'month' } }
  if (categories.length > 0) next = { ...next, filters: categories.slice(0, 3).map((c) => c.name) }
  return next
}

// ------------------------------------------------------------------ filters

export interface DashboardFilters {
  values: Record<string, unknown[]>
  dateFrom: string | null
  dateTo: string | null
}

export const NO_FILTERS: DashboardFilters = { values: {}, dateFrom: null, dateTo: null }

/** Add `value` to a column's filter, or take it out (dropping the filter when empty). */
export function toggleValue(
  filters: DashboardFilters,
  column: string,
  value: unknown,
): DashboardFilters {
  const current = filters.values[column] ?? []
  const next = current.includes(value) ? current.filter((v) => v !== value) : [...current, value]
  const values = { ...filters.values }
  if (next.length === 0) delete values[column]
  else values[column] = next
  return { ...filters, values }
}

export function clearColumn(filters: DashboardFilters, column: string): DashboardFilters {
  const values = { ...filters.values }
  delete values[column]
  return { ...filters, values }
}

export function hasFilters(filters: DashboardFilters): boolean {
  return Object.keys(filters.values).length > 0 || Boolean(filters.dateFrom || filters.dateTo)
}

// ------------------------------------------------------------------ labels

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** "2026-04-01" → "Apr 2026" / "Q2 2026" / "2026"; other values as text, empty as "(empty)". */
export function xLabel(value: unknown, period: Period | null): string {
  if (value === null || value === undefined) return '(empty)'
  const match = typeof value === 'string' ? /^(\d{4})-(\d{2})-\d{2}/.exec(value) : null
  if (!match || !period) return String(value)
  const [year, month] = [match[1], Number(match[2])]
  if (period === 'year') return year
  if (period === 'quarter') return `Q${Math.floor((month - 1) / 3) + 1} ${year}`
  return `${MONTHS[month - 1]} ${year}`
}

// ------------------------------------------------------------------ URL hash

export interface HashState {
  workflow: string | null
  view: 'workflow' | 'dashboard'
  step: string | null
}

export function readHash(hash: string): HashState {
  const params = new URLSearchParams(hash.replace(/^#/, ''))
  return {
    workflow: params.get('workflow'),
    view: params.get('view') === 'dashboard' ? 'dashboard' : 'workflow',
    step: params.get('step'),
  }
}

export function writeHash(state: HashState): string {
  const params = new URLSearchParams()
  if (state.workflow) params.set('workflow', state.workflow)
  if (state.view === 'dashboard') {
    params.set('view', 'dashboard')
    if (state.step) params.set('step', state.step)
  }
  const text = params.toString()
  return text ? `#${text}` : ''
}
