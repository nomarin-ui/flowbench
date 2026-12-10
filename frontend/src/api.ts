// Typed client for the Flowbench API (see backend/app/api/schemas.py).

import type { Workflow } from './workflow.ts'

export interface ColumnOut {
  name: string
  type: string
}

export interface IssueOut {
  step: string | null
  message: string
  field?: string | null
}

export interface ProfileOut {
  column: string
  non_empty: number
  empty: number
  distinct: number
  min: unknown
  max: unknown
}

export interface ResultOut {
  sql: string
  columns: ColumnOut[]
  rows: unknown[][]
  row_count: number | null
  truncated: boolean
  profile: ProfileOut[]
  warnings: string[]
  error: string | null
}

export interface OutputOut {
  columns: ColumnOut[]
  result: ResultOut | null
}

export type StepStatus = 'ok' | 'error' | 'blocked'

export interface StepOut {
  tool: string | null
  status: StepStatus
  issues: IssueOut[]
  outputs: Record<string, OutputOut>
}

export interface PlanOut {
  ok: boolean
  issues: IssueOut[]
  steps: Record<string, StepOut>
}

export interface TableOut {
  name: string
  columns: ColumnOut[]
}

export interface WorkflowSummary {
  name: string
  description?: string | null
  error?: string | null
}

export interface PeriodOut {
  column: string
  period: 'month' | 'quarter' | 'year'
  start: string
  end: string
  previous_start: string
  label: string
  previous_label: string
}

export interface KpiOut {
  label: string
  function: string
  column: string
  format: string
  value: unknown
  current: unknown
  previous: unknown
  change: number | null
  /** This tile's query failed (the others may be fine). */
  error?: string | null
}

export interface ChartOut {
  label: string
  type: 'bar' | 'line'
  x: string
  x_type: string
  function: string
  column: string
  format: string
  points: [unknown, unknown][]
  total_categories: number | null
  error?: string | null
}

export interface HighlightOut {
  rule: 'top' | 'bottom' | 'mover' | 'stand_out'
  /** The rule that produced it, in words. */
  why: string
  text: string
}

export interface QualityOut {
  source: string
  row_count: number
  duplicate_rows: number
  columns: { column: string; type: string; empty: number; problems: string[] }[]
}

export interface DashboardOut {
  step: string
  title: string | null
  inputs: string[]
  locale: string
  period: PeriodOut | null
  kpis: KpiOut[]
  charts: ChartOut[]
  table: {
    columns: ColumnOut[]
    rows: unknown[][]
    row_count: number
    truncated: boolean
    error?: string | null
  } | null
  filter_options: { column: string; values: unknown[]; more: boolean }[]
  date_range: [string, string] | null
  highlights: HighlightOut[]
  quality: QualityOut[]
}

export interface DashboardRequest {
  workflow: Workflow
  step: string
  filters: Record<string, unknown[]>
  date_from: string | null
  date_to: string | null
  overview: boolean
}

/** An error from the API, with readable messages. */
export class ApiError extends Error {
  readonly status: number
  readonly issues: IssueOut[]

  constructor(status: number, message: string, issues: IssueOut[] = []) {
    super(message)
    this.status = status
    this.issues = issues
  }
}

/** How long the browser waits for an answer (the server stops queries after 30 s). */
const REQUEST_TIMEOUT_MS = 60_000

export const SERVER_DOWN = 'Can’t reach the Flowbench server. Is `npm run dev` running?'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    const timeout = AbortSignal.timeout(REQUEST_TIMEOUT_MS)
    const signal = init?.signal ? AbortSignal.any([init.signal, timeout]) : timeout
    response = await fetch(path, { ...init, signal })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    if (error instanceof DOMException && error.name === 'TimeoutError') {
      throw new ApiError(0, 'The server didn’t answer within 60 seconds. Try Run again.')
    }
    throw new ApiError(0, SERVER_DOWN)
  }
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    // The dev proxy answers 5xx without a JSON body when the backend isn't running.
    if (body === null && response.status >= 500) throw new ApiError(response.status, SERVER_DOWN)
    throw toApiError(response.status, body)
  }
  return body as T
}

function toApiError(status: number, body: unknown): ApiError {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (typeof detail === 'string') return new ApiError(status, detail)
  const issues = (detail as { issues?: IssueOut[] } | undefined)?.issues
  if (Array.isArray(issues) && issues.length > 0) {
    return new ApiError(status, issues.map((i) => i.message).join('; '), issues)
  }
  return new ApiError(status, `Request failed (${status})`)
}

function json(method: string, body: unknown): RequestInit {
  return { method, headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) }
}

export const api = {
  tables: () => request<TableOut[]>('/api/tables'),
  validate: (workflow: Workflow) => request<PlanOut>('/api/validate', json('POST', workflow)),
  run: (workflow: Workflow, steps?: string[]) =>
    request<PlanOut>('/api/run', json('POST', { workflow, steps })),
  dashboard: (body: DashboardRequest, signal?: AbortSignal) =>
    request<DashboardOut>('/api/dashboard', { ...json('POST', body), signal }),
  listWorkflows: () => request<WorkflowSummary[]>('/api/workflows'),
  loadWorkflow: (name: string) => request<Workflow>(`/api/workflows/${encodeURIComponent(name)}`),
  saveWorkflow: (workflow: Workflow) =>
    request<{ name: string; file: string }>(
      `/api/workflows/${encodeURIComponent(workflow.name)}`,
      json('PUT', workflow),
    ),
  upload: (file: File) =>
    request<TableOut>(`/api/uploads?filename=${encodeURIComponent(file.name)}`, {
      method: 'POST',
      headers: { 'content-type': 'text/csv' },
      body: file,
    }),
}
