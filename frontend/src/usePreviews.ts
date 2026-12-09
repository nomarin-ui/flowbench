// Run step outputs on demand and cache the results in the browser (D33). A result is keyed on
// the step's own upstream chain, so editing a later step doesn't throw earlier previews away.

import { useCallback, useRef, useState } from 'react'

import { api, ApiError, type ResultOut } from './api.ts'
import { chainKey, makeRef, type Workflow } from './workflow.ts'

export interface Preview {
  state: 'idle' | 'running' | 'done' | 'failed'
  result?: ResultOut
  message?: string
}

export function previewKey(workflow: Workflow, step: string, port: string): string {
  return `${chainKey(workflow, step)}::${port}`
}

export function usePreviews() {
  const cache = useRef(new Map<string, ResultOut>())
  const running = useRef(new Map<string, Promise<void>>())
  const [, setVersion] = useState(0)
  const [failures, setFailures] = useState(new Map<string, string>())
  const bump = () => setVersion((v) => v + 1)

  const get = useCallback(
    (workflow: Workflow, step: string, port: string): Preview => {
      const key = previewKey(workflow, step, port)
      const result = cache.current.get(key)
      if (result) return { state: 'done', result }
      if (running.current.has(key)) return { state: 'running' }
      const message = failures.get(key)
      return message ? { state: 'failed', message } : { state: 'idle' }
    },
    [failures],
  )

  const run = useCallback(async (workflow: Workflow, step: string, port: string) => {
    const key = previewKey(workflow, step, port)
    if (running.current.has(key)) return
    const job = (async () => {
      try {
        const plan = await api.run(workflow, [makeRef(workflow, step, port)])
        const result = plan.steps[step]?.outputs[port]?.result
        if (result) {
          cache.current.set(key, result)
          setFailures((f) => without(f, key))
        } else {
          const why = plan.steps[step]?.issues[0]?.message ?? 'this step can’t run yet'
          setFailures((f) => new Map(f).set(key, why))
        }
      } catch (error) {
        const message = error instanceof ApiError ? error.message : String(error)
        setFailures((f) => new Map(f).set(key, message))
      } finally {
        running.current.delete(key)
        bump()
      }
    })()
    running.current.set(key, job)
    bump()
    await job
  }, [])

  const forget = useCallback((workflow: Workflow, step: string, port: string) => {
    cache.current.delete(previewKey(workflow, step, port))
  }, [])

  return { get, run, forget }
}

function without<K, V>(map: Map<K, V>, key: K): Map<K, V> {
  if (!map.has(key)) return map
  const next = new Map(map)
  next.delete(key)
  return next
}
