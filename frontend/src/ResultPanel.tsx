import { Component, useState, type ReactNode } from 'react'

import { DataGrid } from './DataGrid.tsx'
import type { Readiness } from './status.ts'
import type { Preview } from './usePreviews.ts'
import { PORT_LABELS, toolInfo, type Workflow } from './workflow.ts'

interface ResultPanelProps {
  workflow: Workflow
  step: string | null
  port: string | null
  ports: string[]
  preview: Preview
  state: Readiness
  onPort: (port: string) => void
  onSelect: (step: string) => void
  onOpenDashboard?: (step: string) => void
}

/** Below the canvas: the selected step's data, or why there is none. */
export function ResultPanel({
  workflow,
  step,
  port,
  ports,
  preview,
  state,
  onPort,
  onSelect,
  onOpenDashboard,
}: ResultPanelProps) {
  const [sqlOpen, setSqlOpen] = useState(false)
  if (!step || !(step in workflow.steps)) {
    const empty = Object.keys(workflow.steps).length === 0
    return (
      <section className="results" aria-label="Data">
        <p className="results-message">
          {empty
            ? 'Drag a tool from the left onto the canvas, or open a workflow, to get started.'
            : 'Click a step on the canvas to see its data.'}
        </p>
      </section>
    )
  }
  const info = toolInfo(workflow.steps[step].tool)
  if (workflow.steps[step].tool === 'dashboard') {
    return (
      <section className="results" aria-label="Data">
        <p className="results-message">
          {state.kind === 'ready'
            ? `"${step}" is a dashboard: its tiles and charts show on the Dashboard screen.`
            : state.kind === 'error'
              ? `"${step}" can’t show yet: ${state.issues[0] ?? 'it has a problem'}`
              : `"${step}" is a dashboard. Connect a step to it and set it up on the right.`}
        </p>
        {onOpenDashboard && (
          <p className="results-message">
            <button type="button" className="primary" onClick={() => onOpenDashboard(step)}>
              Open dashboard
            </button>
          </p>
        )}
      </section>
    )
  }
  const result = preview.result
  const loading =
    state.kind === 'ready' && (preview.state === 'running' || preview.state === 'idle')
  const sql = state.kind === 'ready' && !preview.stale ? result?.sql : undefined
  return (
    <section className="results" aria-label="Data" aria-busy={loading}>
      <header className="results-header">
        <strong>{step}</strong>
        <span className="muted">{info?.label}</span>
        {ports.length > 1 && (
          <div className="port-tabs" role="tablist">
            {ports.map((p) => (
              <button
                key={p}
                type="button"
                role="tab"
                aria-selected={p === port}
                className={p === port ? 'active' : ''}
                onClick={() => onPort(p)}
              >
                {PORT_LABELS[p] ? `${PORT_LABELS[p]} · ` : ''}
                {p.replace('_', ' ')}
              </button>
            ))}
          </div>
        )}
        {state.kind === 'ready' && result && result.row_count !== null && !preview.stale && (
          <span className="muted">
            {result.row_count.toLocaleString()} rows
            {result.truncated && ` · showing the first ${result.rows.length.toLocaleString()}`}
            {` · ${result.columns.length} columns`}
          </span>
        )}
        {sql && (
          <button
            type="button"
            className="sql-toggle"
            aria-expanded={sqlOpen}
            onClick={() => setSqlOpen((open) => !open)}
          >
            {sqlOpen ? '▼' : '▶'} SQL
          </button>
        )}
      </header>
      {sql && sqlOpen && <SqlBox sql={sql} />}
      <ShowErrors key={`${step}|${port}`}>
        <Body step={step} preview={preview} state={state} loading={loading} onSelect={onSelect} />
      </ShowErrors>
    </section>
  )
}

function Body({
  step,
  preview,
  state,
  loading,
  onSelect,
}: {
  step: string
  preview: Preview
  state: Readiness
  loading: boolean
  onSelect: (step: string) => void
}) {
  switch (state.kind) {
    case 'none':
      return null
    case 'checking':
      return <Spinner text="Checking the workflow…" />
    case 'error':
      return (
        <div className="results-error" role="alert">
          <p>This step can’t run yet. Fix it in the settings on the right:</p>
          <ul>
            {state.issues.map((issue, i) => (
              <li key={i}>{issue}</li>
            ))}
          </ul>
        </div>
      )
    case 'blocked':
      return (
        <div className="results-error" role="alert">
          {state.culprit ? (
            <p>
              A step before this one (
              <button type="button" className="link" onClick={() => onSelect(state.culprit!)}>
                {state.culprit}
              </button>
              ) has a problem. Click it to fix it.
            </p>
          ) : (
            <p>A step before this one has a problem. Fix that step first.</p>
          )}
        </div>
      )
  }
  if (preview.state === 'failed') {
    return (
      <div className="results-error" role="alert">
        <p>{preview.message}</p>
      </div>
    )
  }
  const result = preview.result
  return (
    <>
      {result?.error && !preview.stale && (
        <div className="results-error" role="alert">
          <p>The query failed: {result.error}</p>
        </div>
      )}
      {!preview.stale &&
        result?.warnings.map((w, i) => (
          <p key={i} className="warning">
            ⚠ {w}
          </p>
        ))}
      <div className={`results-data${preview.stale ? ' stale' : ''}`}>
        {result && !result.error && <DataGrid result={result} />}
        {loading && <Spinner text={`Running ${step}…`} overlay={Boolean(result)} />}
      </div>
    </>
  )
}

/** The step's SQL, below the header: scrolls on its own, with a Copy button. */
function SqlBox({ sql }: { sql: string }) {
  const [copied, setCopied] = useState(false)
  const copy = () =>
    navigator.clipboard.writeText(sql).then(
      () => setCopied(true),
      () => setCopied(false),
    )
  return (
    <div className="sql-box" role="region" aria-label="SQL">
      <pre>{sql}</pre>
      <button type="button" className="copy" onClick={() => void copy()}>
        {copied ? 'Copied' : 'Copy'}
      </button>
    </div>
  )
}

function Spinner({ text, overlay = false }: { text: string; overlay?: boolean }) {
  return (
    <div className={`spinner-box${overlay ? ' overlay' : ''}`} role="status">
      <span className="spinner" aria-hidden="true" />
      {text}
    </div>
  )
}

/** If showing the data ever fails, say so here instead of blanking the whole page. */
class ShowErrors extends Component<{ children: ReactNode }, { error: string | null }> {
  state = { error: null as string | null }

  static getDerivedStateFromError(error: unknown) {
    return { error: error instanceof Error ? error.message : String(error) }
  }

  render() {
    if (this.state.error) {
      return (
        <div className="results-error" role="alert">
          <p>Something went wrong showing this data: {this.state.error}</p>
        </div>
      )
    }
    return this.props.children
  }
}
