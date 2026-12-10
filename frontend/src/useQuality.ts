// The data quality of a dashboard's inputs (POST /api/quality), cached in the browser per
// upstream chain of the dashboard step, and the rows behind an issue or heat-map cell
// (POST /api/quality/rows). Quality doesn't depend on the dashboard's filters.

import { useEffect, useState } from 'react'

import {
  api,
  ApiError,
  type DataQualityOut,
  type QualityRowsOut,
  type QualityRowsRequest,
} from './api.ts'
import { chainKey, type Workflow } from './workflow.ts'

const CACHE_SIZE = 20
export const ROW_LIMIT = 200

export interface QualityState {
  /** The report; while a new one loads, the last one shown (`stale`). */
  data: DataQualityOut | null
  stale: boolean
  loading: boolean
  error: string | null
}

function message(error: unknown): string {
  return error instanceof ApiError ? error.message : String(error)
}

export function useQuality(workflow: Workflow, step: string): QualityState {
  const key = chainKey(workflow, step)
  const [cache] = useState(() => new Map<string, DataQualityOut>())
  const [answer, setAnswer] = useState<{ key: string; error: string } | null>(null)
  const [lastShown, setLastShown] = useState<DataQualityOut | null>(null)

  const cached = cache.get(key) ?? null
  useEffect(() => {
    if (cache.has(key)) return
    const controller = new AbortController()
    api
      .quality(workflow, step, controller.signal)
      .then((data) => {
        cache.set(key, data)
        if (cache.size > CACHE_SIZE) cache.delete(cache.keys().next().value as string)
        setLastShown(data)
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setAnswer({ key, error: message(error) })
      })
    return () => controller.abort()
  }, [key, cache, workflow, step])

  const error = !cached && answer?.key === key ? answer.error : null
  return {
    data: cached ?? (error ? null : lastShown),
    stale: !cached && !error && lastShown !== null,
    loading: !cached && !error,
    error,
  }
}

export interface RowsState {
  rows: QualityRowsOut | null
  loading: boolean
  error: string | null
}

/** The affected rows for `request` (null: none asked for). */
export function useQualityRows(
  request: Omit<QualityRowsRequest, 'workflow' | 'step'> | null,
  workflow: Workflow,
  step: string,
): RowsState {
  const key = request ? JSON.stringify([chainKey(workflow, step), request]) : null
  const [answer, setAnswer] = useState<{
    key: string
    rows: QualityRowsOut | null
    error: string | null
  } | null>(null)

  useEffect(() => {
    if (key === null || request === null) return
    const controller = new AbortController()
    api
      .qualityRows({ workflow, step, limit: ROW_LIMIT, ...request }, controller.signal)
      .then((rows) => setAnswer({ key, rows, error: null }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setAnswer({ key, rows: null, error: message(error) })
      })
    return () => controller.abort()
  }, [key, request, workflow, step])

  const current = answer && answer.key === key ? answer : null
  return {
    rows: current?.rows ?? null,
    loading: key !== null && current === null,
    error: current?.error ?? null,
  }
}
