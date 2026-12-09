import { useState } from 'react'

import { api, ApiError, type IssueOut, type PlanOut, type TableOut } from './api.ts'
import { generalIssues, inputColumns, issuesFor, sameName } from './config.ts'
import { CommitInput, FieldIssues, Section, ToolForm } from './ToolForms.tsx'
import {
  groupClass,
  STEP_NAME,
  toolInfo,
  updateStep,
  type StepConfig,
  type Workflow,
} from './workflow.ts'

interface ConfigPanelProps {
  workflow: Workflow
  plan: PlanOut | null
  step: string
  /** Tables for Input steps; null while loading. */
  tables: TableOut[] | null
  onChange: (workflow: Workflow) => void
  onRename: (from: string, to: string) => void
  onDelete: (step: string) => void
  onUploaded: (table: TableOut) => void
}

/** Right of the canvas: the selected step's name and settings. */
export function ConfigPanel({
  workflow,
  plan,
  step,
  tables,
  onChange,
  onRename,
  onDelete,
  onUploaded,
}: ConfigPanelProps) {
  const config = workflow.steps[step]
  const info = toolInfo(config.tool)
  const stepPlan = plan?.steps[step]
  const issues = stepPlan?.issues ?? []
  const update = (next: StepConfig) => onChange(updateStep(workflow, step, next))
  const others = Object.keys(workflow.steps).filter((name) => name !== step)
  const checkName = (name: string) => {
    if (!STEP_NAME.test(name)) return 'lowercase letters, digits and _, starting with a letter'
    if (others.includes(name)) return 'another step has this name'
    return null
  }

  return (
    <aside className="config" aria-label="Step settings">
      <header className={`config-header ${groupClass(info?.group)}`}>
        <span className="step-glyph" aria-hidden>
          {info?.glyph ?? '?'}
        </span>
        <div>
          <strong>{info?.label ?? config.tool}</strong>
          <div className="muted">{info?.description ?? 'Unknown tool'}</div>
        </div>
      </header>
      <label className="config-name">
        <span>Step name</span>
        <CommitInput
          key={step}
          value={step}
          label="Step name"
          check={checkName}
          onCommit={(to) => onRename(step, to)}
        />
      </label>
      {stepPlan?.status === 'blocked' && (
        <p className="hint">A step before this one has a problem; fix that first.</p>
      )}
      <FieldIssues issues={generalIssues(issues, config.tool)} />
      {config.tool === 'input' ? (
        <InputForm
          config={config}
          issues={issues}
          tables={tables}
          onChange={update}
          onUploaded={onUploaded}
        />
      ) : (
        <ToolForm
          config={config}
          issues={issues}
          columns={(slot, index) => inputColumns(workflow, plan, step, slot, index)}
          onChange={update}
        />
      )}
      <footer className="config-footer">
        <button type="button" className="danger" onClick={() => onDelete(step)}>
          Delete step
        </button>
      </footer>
    </aside>
  )
}

function InputForm({
  config,
  issues,
  tables,
  onChange,
  onUploaded,
}: {
  config: StepConfig
  issues: IssueOut[]
  tables: TableOut[] | null
  onChange: (config: StepConfig) => void
  onUploaded: (table: TableOut) => void
}) {
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const table = typeof config.table === 'string' ? config.table : ''
  const known = (tables ?? []).some((t) => sameName(t.name, table))

  // Group tables by catalog.schema, e.g. demo.sales and uploads.main.
  const groups = new Map<string, TableOut[]>()
  for (const t of tables ?? []) {
    const group = t.name.split('.').slice(0, 2).join('.')
    groups.set(group, [...(groups.get(group) ?? []), t])
  }

  const upload = async (file: File) => {
    setUploading(true)
    setError(null)
    try {
      const added = await api.upload(file)
      onUploaded(added)
      onChange({ ...config, table: added.name })
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e))
    } finally {
      setUploading(false)
    }
  }

  const chosen = (tables ?? []).find((t) => sameName(t.name, table))
  return (
    <Section title="Table" issues={issuesFor(issues, 'table')}>
      <select
        aria-label="Table"
        value={chosen?.name ?? table}
        onChange={(e) => onChange({ ...config, table: e.target.value })}
      >
        {!table && <option value="">Choose a table…</option>}
        {table && !known && <option value={table}>{table} (not found)</option>}
        {[...groups].map(([group, list]) => (
          <optgroup key={group} label={group}>
            {list.map((t) => (
              <option key={t.name} value={t.name}>
                {t.name.split('.').at(-1)}
              </option>
            ))}
          </optgroup>
        ))}
      </select>
      {tables === null && <p className="hint">Loading tables…</p>}
      {chosen && (
        <p className="hint">
          {chosen.columns.length} columns: {chosen.columns.map((c) => c.name).join(', ')}
        </p>
      )}
      <label className="button upload">
        {uploading ? 'Uploading…' : 'Upload CSV…'}
        <input
          type="file"
          accept=".csv,text/csv"
          className="visually-hidden"
          disabled={uploading}
          onChange={(e) => {
            const file = e.target.files?.[0]
            e.target.value = ''
            if (file) void upload(file)
          }}
        />
      </label>
      {error && <p className="error">{error}</p>}
      <p className="hint">A CSV (up to 100 MB) becomes a new table under uploads.main.</p>
    </Section>
  )
}
