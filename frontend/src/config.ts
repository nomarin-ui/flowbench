// Pure helpers for the config panel: which columns feed a step, which issues belong to which
// field, and small edits on the ordered maps and lists that step configs are made of.

import type { ColumnOut, IssueOut, PlanOut } from './api.ts'
import { splitRef, type Workflow } from './workflow.ts'

/**
 * The columns arriving in one input slot of a step (`index` for union inputs), from the last
 * validation. `null` if the slot isn't connected or the step feeding it has problems.
 */
export function inputColumns(
  workflow: Workflow,
  plan: PlanOut | null,
  step: string,
  slot: string,
  index = 0,
): ColumnOut[] | null {
  const value = workflow.steps[step]?.[slot]
  const ref = Array.isArray(value) ? value[index] : value
  if (typeof ref !== 'string' || !plan) return null
  const [source, port] = splitRef(workflow, ref)
  return plan.steps[source]?.outputs[port]?.columns ?? null
}

/** Config fields each tool's form shows issues next to; other issues go at the top. */
export const FORM_FIELDS: Record<string, string[]> = {
  input: ['table'],
  select: ['keep', 'drop', 'rename', 'cast'],
  filter: ['where'],
  formula: ['set'],
  sort: ['by'],
  unique: ['keys', 'keep', 'order_by'],
  join: ['keys'],
  union: ['mode', 'inputs'],
  summarize: ['group_by', 'measures'],
  dashboard: ['inputs', 'title', 'date', 'filters', 'kpis', 'charts', 'table'],
}

/** Issues for a field, including its parts: `set` also matches `set.total`. */
export function issuesFor(issues: IssueOut[], field: string): IssueOut[] {
  return issues.filter((i) => i.field === field || i.field?.startsWith(`${field}.`))
}

/** Issues that no form section shows: no field, or a field the tool's form doesn't have. */
export function generalIssues(issues: IssueOut[], tool: string): IssueOut[] {
  const fields = FORM_FIELDS[tool] ?? []
  return issues.filter((i) => !i.field || !fields.includes(i.field.split('.')[0]))
}

export function sameName(a: string, b: string): boolean {
  return a.toLowerCase() === b.toLowerCase()
}

/** `base`, or `base_2`, `base_3`… whichever isn't taken (ignoring case). */
export function uniqueName(base: string, taken: string[]): string {
  const used = new Set(taken.map((t) => t.toLowerCase()))
  if (!used.has(base.toLowerCase())) return base
  let n = 2
  while (used.has(`${base}_${n}`.toLowerCase())) n++
  return `${base}_${n}`
}

/** Rename a key of an ordered map, keeping its place. */
export function renameKey<V>(map: Record<string, V>, from: string, to: string): Record<string, V> {
  return Object.fromEntries(Object.entries(map).map(([k, v]) => [k === from ? to : k, v]))
}

/** Move a list item one place up (-1) or down (+1). */
export function moveItem<T>(list: T[], index: number, by: -1 | 1): T[] {
  const target = index + by
  if (target < 0 || target >= list.length) return list
  const next = [...list]
  ;[next[index], next[target]] = [next[target], next[index]]
  return next
}

/** Move a key of an ordered map one place up or down. */
export function moveKey<V>(map: Record<string, V>, key: string, by: -1 | 1): Record<string, V> {
  const entries = Object.entries(map)
  return Object.fromEntries(
    moveItem(
      entries,
      entries.findIndex(([k]) => k === key),
      by,
    ),
  )
}

/** Set a config field, or remove it when the value is empty (`''`, `[]`, `{}`). */
export function setField<C extends object>(config: C, field: string, value: unknown): C {
  const next = { ...config } as Record<string, unknown>
  const empty =
    value === undefined ||
    value === '' ||
    (Array.isArray(value) && value.length === 0) ||
    (typeof value === 'object' && value !== null && Object.keys(value).length === 0)
  if (empty) delete next[field]
  else next[field] = value
  return next as C
}

/** Write a name for use in an expression, quoting it when it isn't a plain identifier. */
export function columnInExpression(name: string): string {
  return /^[A-Za-z_][A-Za-z0-9_]*$/.test(name) ? name : `"${name.replace(/"/g, '""')}"`
}

// ------------------------------------------------------------------ join keys

export interface KeyPair {
  left: string
  right: string
}

/** Join `keys` from the file (`col` or `{left, right}`) as pairs. */
export function keyPairs(keys: unknown): KeyPair[] {
  if (!Array.isArray(keys)) return []
  return keys.map((k) =>
    typeof k === 'string'
      ? { left: k, right: k }
      : {
          left: String((k as KeyPair | null)?.left ?? ''),
          right: String((k as KeyPair | null)?.right ?? ''),
        },
  )
}

/** Pairs back to `keys`: the short form when both sides have the same name. */
export function joinKeys(pairs: KeyPair[]): (string | KeyPair)[] {
  return pairs.map((p) => (p.left === p.right ? p.left : { left: p.left, right: p.right }))
}

// ------------------------------------------------------------------ summarize

export const FUNCTIONS = ['sum', 'avg', 'min', 'max', 'count', 'count_distinct'] as const

export interface Measure {
  name: string
  function: string
  column: string
}

/** Summarize `measures` (`name: {function: column}`) as a list. */
export function measureList(measures: unknown): Measure[] {
  if (!measures || typeof measures !== 'object') return []
  return Object.entries(measures as Record<string, unknown>).map(([name, spec]) => {
    const [fn, column] = Object.entries((spec ?? {}) as Record<string, unknown>)[0] ?? ['', '']
    return { name, function: fn, column: String(column ?? '') }
  })
}

export function measureMap(list: Measure[]): Record<string, Record<string, string>> {
  return Object.fromEntries(list.map((m) => [m.name, { [m.function]: m.column }]))
}

/** The name a measure gets automatically, e.g. `sum_amount`. */
export function measureName(fn: string, column: string): string {
  return `${fn}_${column}`.toLowerCase().replace(/[^a-z0-9_]+/g, '_')
}

export const CAST_TYPES = [
  'string',
  'integer',
  'decimal',
  'double',
  'boolean',
  'date',
  'timestamp',
] as const

/** A config value as a list of text (anything else becomes an empty list). */
export function textList(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string') : []
}

/** A config value as an ordered map of text (anything else becomes an empty map). */
export function textMap(value: unknown): Record<string, string> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {}
  return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, String(v ?? '')]))
}

/** Issues for an ordered map field, split into per-entry ones and the rest. */
export function entryIssues(issues: IssueOut[], field: string, keys: string[]) {
  const all = issuesFor(issues, field)
  const own = (key: string) => all.filter((i) => i.field === `${field}.${key}`)
  const rest = all.filter((i) => !keys.some((k) => i.field === `${field}.${k}`))
  return { own, rest }
}
