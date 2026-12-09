import './App.css'

import { ReactFlowProvider } from '@xyflow/react'
import { useCallback, useEffect, useRef, useState } from 'react'

import { api, ApiError, type PlanOut, type TableOut, type WorkflowSummary } from './api.ts'
import { Canvas } from './Canvas.tsx'
import { ConfigPanel } from './ConfigPanel.tsx'
import { Palette } from './Palette.tsx'
import { ResultPanel } from './ResultPanel.tsx'
import { usePreviews } from './usePreviews.ts'
import {
  addStep,
  deleteStep,
  emptyWorkflow,
  renameStep,
  toolInfo,
  WORKFLOW_NAME,
  type ToolName,
  type Workflow,
} from './workflow.ts'

const VALIDATE_DELAY_MS = 250

function App() {
  const [workflow, setWorkflow] = useState<Workflow>(() => emptyWorkflow())
  const [dirty, setDirty] = useState(false)
  const [plan, setPlan] = useState<PlanOut | null>(null)
  const [planError, setPlanError] = useState<string | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [port, setPort] = useState<string | null>(null)
  const [saved, setSaved] = useState<WorkflowSummary[]>([])
  const [notice, setNotice] = useState<string | null>(null)
  const [tables, setTables] = useState<TableOut[] | null>(null)
  const previews = usePreviews()

  const change = useCallback((next: Workflow) => {
    setWorkflow(next)
    setDirty(true)
  }, [])

  // Validate after every change (debounced); ignore answers to older requests.
  const latest = useRef(0)
  useEffect(() => {
    const id = ++latest.current
    const timer = setTimeout(() => {
      api
        .validate(workflow)
        .then((result) => {
          if (id !== latest.current) return
          setPlan(result)
          setPlanError(null)
        })
        .catch((error: unknown) => {
          if (id !== latest.current) return
          setPlanError(error instanceof ApiError ? error.message : String(error))
        })
    }, VALIDATE_DELAY_MS)
    return () => clearTimeout(timer)
  }, [workflow])

  const refreshList = useCallback(() => {
    api.listWorkflows().then(setSaved, () => setSaved([]))
  }, [])
  useEffect(refreshList, [refreshList])

  useEffect(() => {
    api.tables().then(
      (list) => setTables(Array.isArray(list) ? list : []),
      () => setTables([]),
    )
  }, [])

  const addTable = (table: TableOut) =>
    setTables((list) =>
      [...(list ?? []).filter((t) => t.name !== table.name), table].sort((a, b) =>
        a.name.localeCompare(b.name),
      ),
    )

  const selectedTool = selected ? workflow.steps[selected]?.tool : undefined
  const ports = toolInfo(selectedTool ?? '')?.ports ?? []
  const activePort = port && ports.includes(port) ? port : (ports[0] ?? null)
  const stepStatus = selected ? plan?.steps[selected]?.status : undefined
  const preview =
    selected && activePort
      ? previews.get(workflow, selected, activePort)
      : { state: 'idle' as const }

  // Selecting a step that can run previews it on demand (cached per upstream chain). Only when
  // the selection or the step's readiness changes, not on every edit.
  const { run: runPreview, forget: forgetPreview } = previews
  const autoRan = useRef('')
  const previewState = preview.state
  useEffect(() => {
    const trigger = `${selected}|${activePort}|${stepStatus}`
    if (trigger === autoRan.current) return
    autoRan.current = trigger
    if (selected && activePort && stepStatus === 'ok' && previewState === 'idle') {
      void runPreview(workflow, selected, activePort)
    }
  }, [selected, activePort, stepStatus, previewState, workflow, runPreview])

  const runSelected = () => {
    if (!selected || !activePort) return
    forgetPreview(workflow, selected, activePort)
    void runPreview(workflow, selected, activePort)
  }

  const select = useCallback((step: string | null) => {
    setSelected(step)
    setPort(null)
  }, [])

  const addFromPalette = (tool: ToolName) => {
    const count = Object.keys(workflow.steps).length
    const added = addStep(workflow, tool, [
      80 + (count % 4) * 220,
      80 + Math.floor(count / 4) * 140,
    ])
    change(added.workflow)
    select(added.name)
  }

  const rename = (from: string, to: string) => {
    const next = renameStep(workflow, from, to)
    if (next === workflow) return
    change(next)
    setSelected(to)
  }

  const removeStep = (step: string) => {
    change(deleteStep(workflow, step))
    select(null)
  }

  const confirmDiscard = () => !dirty || window.confirm('Discard unsaved changes?')

  const newWorkflow = () => {
    if (!confirmDiscard()) return
    setWorkflow(emptyWorkflow())
    setDirty(false)
    select(null)
  }

  const open = async (name: string) => {
    if (!name || !confirmDiscard()) return
    try {
      const loaded = await api.loadWorkflow(name)
      setWorkflow({ ...loaded, layout: loaded.layout ?? {} })
      setDirty(false)
      select(null)
      setNotice(`Opened ${name}`)
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : String(error))
    }
  }

  const save = async () => {
    if (!WORKFLOW_NAME.test(workflow.name)) {
      setNotice('Name: use lowercase letters, digits and dashes, e.g. revenue-by-region')
      return
    }
    try {
      const result = await api.saveWorkflow(workflow)
      setDirty(false)
      setNotice(`Saved ${result.file}`)
      refreshList()
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : String(error))
    }
  }

  return (
    <div className="app">
      <header className="topbar">
        <span className="brand">Flowbench</span>
        <label className="name-field">
          <span className="visually-hidden">Workflow name</span>
          <input
            value={workflow.name}
            onChange={(e) => change({ ...workflow, name: e.target.value })}
            aria-invalid={!WORKFLOW_NAME.test(workflow.name)}
            spellCheck={false}
          />
          {dirty && <span title="Unsaved changes">●</span>}
        </label>
        <button type="button" onClick={newWorkflow}>
          New
        </button>
        <select aria-label="Open workflow" value="" onChange={(e) => void open(e.target.value)}>
          <option value="">Open…</option>
          {saved.map((w) => (
            <option key={w.name} value={w.name} disabled={Boolean(w.error)}>
              {w.name}
              {w.error ? ' (unreadable)' : ''}
            </option>
          ))}
        </select>
        <button type="button" onClick={() => void save()}>
          Save
        </button>
        <button
          type="button"
          className="primary"
          onClick={runSelected}
          disabled={!selected || stepStatus !== 'ok'}
          title={selected ? 'Run the selected step' : 'Select a step to run it'}
        >
          Run
        </button>
        <span className="notice" role="status">
          {planError ?? notice}
        </span>
      </header>
      <Palette onAdd={addFromPalette} />
      <main className="workspace">
        <ReactFlowProvider>
          <Canvas
            workflow={workflow}
            plan={plan}
            selected={selected}
            onChange={change}
            onSelect={select}
          />
        </ReactFlowProvider>
        <ResultPanel
          workflow={workflow}
          plan={plan}
          step={selected}
          port={activePort}
          ports={ports}
          preview={preview}
          onPort={setPort}
        />
      </main>
      {selected && selected in workflow.steps && (
        <ConfigPanel
          key={selected}
          workflow={workflow}
          plan={plan}
          step={selected}
          tables={tables}
          onChange={change}
          onRename={rename}
          onDelete={removeStep}
          onUploaded={addTable}
        />
      )}
    </div>
  )
}

export default App
