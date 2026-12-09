import type { PlanOut } from './api.ts'
import { DataGrid } from './DataGrid.tsx'
import type { Preview } from './usePreviews.ts'
import { PORT_LABELS, toolInfo, type Workflow } from './workflow.ts'

interface ResultPanelProps {
  workflow: Workflow
  plan: PlanOut | null
  step: string | null
  port: string | null
  ports: string[]
  preview: Preview
  onPort: (port: string) => void
}

/** Below the canvas: the selected step's problems and its run result. */
export function ResultPanel({
  workflow,
  plan,
  step,
  port,
  ports,
  preview,
  onPort,
}: ResultPanelProps) {
  if (!step || !(step in workflow.steps)) {
    return (
      <section className="results empty" aria-label="Results">
        Select a step to see its data.
      </section>
    )
  }
  const info = toolInfo(workflow.steps[step].tool)
  const stepPlan = plan?.steps[step]
  const result = preview.result
  return (
    <section className="results" aria-label="Results">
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
        {result && result.row_count !== null && (
          <span className="muted">
            {result.row_count.toLocaleString()} rows
            {result.truncated && ` · showing the first ${result.rows.length.toLocaleString()}`}
            {` · ${result.columns.length} columns`}
          </span>
        )}
        {result?.sql && (
          <details className="sql">
            <summary>SQL</summary>
            <pre>{result.sql}</pre>
          </details>
        )}
      </header>
      {stepPlan && stepPlan.status !== 'ok' && (
        <ul className="issues">
          {stepPlan.status === 'blocked' && (
            <li>Waiting for a step before this one to be fixed.</li>
          )}
          {stepPlan.issues.map((issue, i) => (
            <li key={i}>
              {issue.field ? <code>{issue.field}</code> : null} {issue.message}
            </li>
          ))}
        </ul>
      )}
      {preview.state === 'running' && <p className="muted">Running…</p>}
      {preview.state === 'failed' && <p className="error">{preview.message}</p>}
      {result?.error && <p className="error">{result.error}</p>}
      {result?.warnings.map((w, i) => (
        <p key={i} className="warning">
          {w}
        </p>
      ))}
      {result && !result.error && <DataGrid result={result} />}
    </section>
  )
}
