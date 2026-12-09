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
    response = await fetch(path, { ...init, signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS) })
  } catch (error) {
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
