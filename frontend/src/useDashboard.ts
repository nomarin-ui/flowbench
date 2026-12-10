// The numbers of a dashboard, fetched from POST /api/dashboard and cached in the browser per
// (the dashboard's upstream chain, the filters): going back to an earlier filter is instant.
// A filter change waits FILTER_DELAY_MS, so clicking through several values sends one request.
// The overview (filter lists, date range, data quality) doesn't depend on the filters; it is
// asked for once per upstream chain.

import { useEffect, useState } from 'react'

import { api, ApiError, type DashboardOut } from './api.ts'
import type { DashboardFilters } from './dashboard.ts'
import { chainKey, type Workflow } from './workflow.ts'

export const FILTER_DELAY_MS = 300
const CACHE_SIZE = 50

export interface DashboardState {
  /** The numbers for these filters; while they load, the last ones shown (`stale`). */
  data: DashboardOut | null
  stale: boolean
  loading: boolean
  error: string | null
  /** Filter lists, date range and data quality (same for every filter). */
  overview: DashboardOut | null
}

export function filterKey(filters: DashboardFilters): string {
  const values = Object.keys(filters.values)
    .sort()
    .map((column) => [column, filters.values[column]])
  return JSON.stringify([values, filters.dateFrom, filters.dateTo])
}

export function useDashboard(
  workflow: Workflow,
  step: string,
  filters: DashboardFilters,
): DashboardState {
  const upstream = chainKey(workflow, step)
  const key = `${upstream}|${filterKey(filters)}`
  const [cache] = useState(() => new Map<string, DashboardOut>())
  const [overviews] = useState(() => new Map<string, DashboardOut>())
  const [answer, setAnswer] = useState<{ key: string; error: string } | null>(null)
  const [, setVersion] = useState(0) // bumped when the cache gets a new entry
  const [lastShown, setLastShown] = useState<DashboardOut | null>(null)

  const cached = cache.get(key) ?? null
  useEffect(() => {
    if (cache.has(key)) return
    const controller = new AbortController()
    const overview = !overviews.has(upstream)
    const timer = setTimeout(
      () => {
        api
          .dashboard(
            {
              workflow,
              step,
              filters: filters.values,
              date_from: filters.dateFrom,
              date_to: filters.dateTo,
              overview,
            },
            controller.signal,
          )
          .then((data) => {
            cache.set(key, data)
            if (cache.size > CACHE_SIZE) cache.delete(cache.keys().next().value as string)
            if (overview) overviews.set(upstream, data)
            setLastShown(data)
            setVersion((n) => n + 1)
          })
          .catch((error: unknown) => {
            if (controller.signal.aborted) return
            setAnswer({ key, error: error instanceof ApiError ? error.message : String(error) })
          })
      },
      overview ? 0 : FILTER_DELAY_MS,
    )
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [key, upstream, cache, overviews, workflow, step, filters])

  const error = !cached && answer?.key === key ? answer.error : null
  const previous = lastShown
  return {
    data: cached ?? previous,
    stale: !cached && previous !== null,
    loading: !cached && !error,
    error,
    overview: overviews.get(upstream) ?? null,
  }
}
