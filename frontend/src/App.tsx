import './App.css'

import { ReactFlowProvider } from '@xyflow/react'
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'

import { api, ApiError, type PlanOut, type TableOut, type WorkflowSummary } from './api.ts'
import { Canvas } from './Canvas.tsx'
import { ConfigPanel } from './ConfigPanel.tsx'
import { readHash, writeHash } from './dashboard.ts'
import { GettingStarted } from './GettingStarted.tsx'
import { Palette } from './Palette.tsx'
import { ResultPanel } from './ResultPanel.tsx'
import { readiness, runTooltip } from './status.ts'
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
/** After an edit, the selected step's data refreshes this long after validation (≈ 1 s in all). */
const REFRESH_DELAY_MS = 750
const DEMO = 'revenue-by-region'
const HINT_KEY = 'flowbench.gettingStarted.dismissed'

function hintDismissed(): boolean {
  try {
    return localStorage.getItem(HINT_KEY) === '1'
  } catch {
    return false
  }
}

// The dashboard (and ECharts) loads only when it is first opened.
const Dashboard = lazy(() => import('./Dashboard.tsx').then((m) => ({ default: m.Dashboard })))

function App() {
  const [workflow, setWorkflow] = useState<Workflow>(() => emptyWorkflow())
  const [dirty, setDirty] = useState(false)
  // The last validation, and the workflow it was for (to know whether it is up to date).
  const [checked, setChecked] = useState<{ plan: PlanOut; workflow: Workflow } | null>(null)
  const plan = checked?.plan ?? null
  const planIsCurrent = checked?.workflow === workflow
  const [planError, setPlanError] = useState<string | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [port, setPort] = useState<string | null>(null)
  const [saved, setSaved] = useState<WorkflowSummary[]>([])
  const [notice, setNotice] = useState<string | null>(null)
  const [tables, setTables] = useState<TableOut[] | null>(null)
  const [showHint, setShowHint] = useState(() => !hintDismissed())
  const [fitRequest, setFitRequest] = useState(0)
  // The URL hash says which saved workflow is open and which view (and dashboard) is shown,
  // so a reload or a shared link comes back to the same place.
  const [fromHash] = useState(() => readHash(window.location.hash))
  const [fileName, setFileName] = useState<string | null>(fromHash.workflow) // the saved file shown
  const [view, setView] = useState<'workflow' | 'dashboard'>(fromHash.view)
  const [dashboardStep, setDashboardStep] = useState<string | null>(fromHash.step)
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
          setChecked({ plan: result, workflow })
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

  const dashboards = Object.keys(workflow.steps).filter(
    (name) => workflow.steps[name].tool === 'dashboard',
  )
  // The dashboard to show: the one asked for, else the selected one, else the first.
  const shownDashboard =
    dashboardStep && dashboards.includes(dashboardStep)
      ? dashboardStep
      : selected && dashboards.includes(selected)
        ? selected
        : (dashboards[0] ?? null)
  const openDashboard = (step: string | null = null) => {
    if (dashboards.length === 0) return
    setDashboardStep(step ?? shownDashboard)
    setView('dashboard')
  }

  useEffect(() => {
    const hash = writeHash({
      workflow: fileName,
      view,
      step: view === 'dashboard' ? (shownDashboard ?? dashboardStep) : null,
    })
    if (hash !== window.location.hash) {
      window.history.replaceState(
        null,
        '',
        hash || window.location.pathname + window.location.search,
      )
    }
  }, [fileName, view, shownDashboard, dashboardStep])

  const selectedTool = selected ? workflow.steps[selected]?.tool : undefined
  const ports = toolInfo(selectedTool ?? '')?.ports ?? []
  const activePort = port && ports.includes(port) ? port : (ports[0] ?? null)
  const stepState = readiness(workflow, plan, selected)
  const preview =
    selected && activePort
      ? previews.get(workflow, selected, activePort)
      : { state: 'idle' as const }
  const running = stepState.kind === 'ready' && preview.state === 'running'
  const canRun = stepState.kind === 'ready' && !running && activePort !== null

  // The selected step's data shows by itself: at once when a step is selected, and about a
  // second after an edit (once validation is up to date). Results are cached per upstream
  // chain (D33), so going back to a step shows its data without running again.
  const { run: runPreview, forget: forgetPreview } = previews
  const lastTarget = useRef('')
  const previewState = preview.state
  const stepReady = stepState.kind === 'ready'
  useEffect(() => {
    if (!selected || !activePort || !planIsCurrent || !stepReady || previewState !== 'idle') return
    const target = `${selected}|${activePort}`
    const delay = target === lastTarget.current ? REFRESH_DELAY_MS : 0
    const timer = setTimeout(() => {
      lastTarget.current = target
      void runPreview(workflow, selected, activePort)
    }, delay)
    return () => clearTimeout(timer)
  }, [selected, activePort, planIsCurrent, stepReady, previewState, workflow, runPreview])

  const runSelected = () => {
    if (!canRun || !selected || !activePort) return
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
    setFileName(null)
    setView('workflow')
    setDirty(false)
    select(null)
    setFitRequest((n) => n + 1)
  }

  const open = async (name: string) => {
    if (!name || !confirmDiscard()) return
    await load(name)
  }
  const load = async (name: string) => {
    try {
      const loaded = await api.loadWorkflow(name)
      setWorkflow({ ...loaded, layout: loaded.layout ?? {} })
      setFileName(name)
      if (!Object.values(loaded.steps).some((step) => step.tool === 'dashboard')) {
        setView('workflow')
      }
      setDirty(false)
      select(null)
      setFitRequest((n) => n + 1)
      setNotice(`Opened ${name}`)
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : String(error))
      setFileName(null)
      setView('workflow')
    }
  }
  // Open the workflow named in the URL, once (a ref, so StrictMode's second run doesn't).
  const loadedFromHash = useRef(false)
  useEffect(() => {
    if (loadedFromHash.current || !fromHash.workflow) return
    loadedFromHash.current = true
    void load(fromHash.workflow)
  })

  const dismissHint = () => {
    setShowHint(false)
    try {
      localStorage.setItem(HINT_KEY, '1')
    } catch {
      // Private mode or storage off: the hint just comes back next time.
    }
  }

  const save = async () => {
    if (!WORKFLOW_NAME.test(workflow.name)) {
      setNotice('Name: use lowercase letters, digits and dashes, e.g. revenue-by-region')
      return
    }
    try {
      const result = await api.saveWorkflow(workflow)
      setFileName(workflow.name)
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
        <div className="view-switch" role="group" aria-label="View">
          <button
            type="button"
            aria-pressed={view === 'workflow'}
            onClick={() => setView('workflow')}
          >
            Workflow
          </button>
          {/* aria-disabled, not disabled: browsers hide tooltips on disabled buttons. */}
          <button
            type="button"
            aria-pressed={view === 'dashboard'}
            aria-disabled={dashboards.length === 0}
            title={
              dashboards.length === 0
                ? 'Add a Dashboard step (Output) to the workflow first'
                : 'Show the dashboard'
            }
            onClick={() => openDashboard()}
          >
            Dashboard
          </button>
        </div>
        {view === 'workflow' && (
          <button
            type="button"
            className="primary"
            onClick={runSelected}
            aria-disabled={!canRun}
            title={
              selectedTool === 'dashboard'
                ? 'A dashboard has no rows to run: open it with Dashboard'
                : runTooltip(stepState, selected, running)
            }
          >
            {running ? 'Running…' : 'Run'}
          </button>
        )}
        <span className="notice" role="status">
          {planError ?? notice}
        </span>
        <button
          type="button"
          className="help"
          aria-label="Getting started"
          title="Show the getting started hint"
          aria-pressed={showHint}
          onClick={() => (showHint ? dismissHint() : setShowHint(true))}
        >
          ?
        </button>
      </header>
      {view === 'dashboard' && shownDashboard ? (
        <Suspense
          fallback={
            <main className="dashboard-loading">
              <span className="spinner" /> Loading the dashboard…
            </main>
          }
        >
          <Dashboard
            key={shownDashboard}
            workflow={workflow}
            step={shownDashboard}
            dashboards={dashboards}
            onStep={setDashboardStep}
            onChange={change}
            onReview={(step) => {
              select(step)
              setView('workflow')
            }}
          />
        </Suspense>
      ) : (
        <>
          <Palette onAdd={addFromPalette} />
          <main className="workspace">
            <div className="canvas-area">
              {showHint && (
                <GettingStarted
                  demoAvailable={saved.some((w) => w.name === DEMO && !w.error)}
                  onOpenDemo={() => void open(DEMO)}
                  onClose={dismissHint}
                />
              )}
              <ReactFlowProvider>
                <Canvas
                  workflow={workflow}
                  plan={plan}
                  selected={selected}
                  fitRequest={fitRequest}
                  onChange={change}
                  onSelect={select}
                />
              </ReactFlowProvider>
            </div>
            <ResultPanel
              workflow={workflow}
              step={selected}
              port={activePort}
              ports={ports}
              preview={preview}
              state={stepState}
              onPort={setPort}
              onSelect={select}
              onOpenDashboard={openDashboard}
            />
          </main>
          {/* Always there, at a fixed width, so the canvas never changes size. */}
          {selected && selected in workflow.steps ? (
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
          ) : (
            <aside className="config config-empty" aria-label="Step settings">
              <p className="hint">Select a step to see its settings.</p>
            </aside>
          )}
        </>
      )}
    </div>
  )
}

export default App
