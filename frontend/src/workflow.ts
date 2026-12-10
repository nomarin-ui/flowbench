// The workflow document (same shape as the YAML file, docs/workflow-format.md) and pure
// functions that edit it. The canvas is drawn from this; every edit goes through here.

export type ToolName =
  | 'input'
  | 'select'
  | 'filter'
  | 'formula'
  | 'join'
  | 'union'
  | 'summarize'
  | 'sort'
  | 'unique'
  | 'dashboard'

export interface StepConfig {
  tool: string
  [field: string]: unknown
}

export interface Workflow {
  name: string
  version: 1
  connection: string
  description?: string
  steps: Record<string, StepConfig>
  layout?: Record<string, [number, number]>
}

export interface ToolInfo {
  label: string
  group: 'In / out' | 'Prepare' | 'Combine' | 'Transform' | 'Output'
  glyph: string
  description: string
  /** Input slots: the config field each one fills. `inputs` (union) takes many. */
  slots: string[]
  /** Output ports, default first. None for a dashboard (an end point). */
  ports: string[]
}

export const TOOLS: Record<ToolName, ToolInfo> = {
  input: {
    label: 'Input',
    group: 'In / out',
    glyph: '⇥',
    description: 'Read a table',
    slots: [],
    ports: ['out'],
  },
  select: {
    label: 'Select',
    group: 'Prepare',
    glyph: '☰',
    description: 'Keep, drop, rename or retype columns',
    slots: ['input'],
    ports: ['out'],
  },
  filter: {
    label: 'Filter',
    group: 'Prepare',
    glyph: '⋔',
    description: 'Split rows by a condition',
    slots: ['input'],
    ports: ['true', 'false'],
  },
  formula: {
    label: 'Formula',
    group: 'Prepare',
    glyph: 'ƒ',
    description: 'Add or change columns with expressions',
    slots: ['input'],
    ports: ['out'],
  },
  sort: {
    label: 'Sort',
    group: 'Prepare',
    glyph: '⇅',
    description: 'Order rows',
    slots: ['input'],
    ports: ['out'],
  },
  unique: {
    label: 'Unique',
    group: 'Prepare',
    glyph: '①',
    description: 'Keep one row per key; the repeats go to a second output',
    slots: ['input'],
    ports: ['unique', 'duplicates'],
  },
  join: {
    label: 'Join',
    group: 'Combine',
    glyph: '⋈',
    description: 'Match rows of two inputs on key columns',
    slots: ['left', 'right'],
    ports: ['inner', 'left_unmatched', 'right_unmatched'],
  },
  union: {
    label: 'Union',
    group: 'Combine',
    glyph: '∪',
    description: 'Stack the rows of several inputs',
    slots: ['inputs'],
    ports: ['out'],
  },
  summarize: {
    label: 'Summarize',
    group: 'Transform',
    glyph: 'Σ',
    description: 'Group rows and calculate totals',
    slots: ['input'],
    ports: ['out'],
  },
  dashboard: {
    label: 'Dashboard',
    group: 'Output',
    glyph: '▦',
    description: 'Show KPIs, charts, highlights and data quality',
    slots: ['inputs'],
    ports: [],
  },
}

export const PORT_LABELS: Record<string, string> = {
  out: '',
  true: 'T',
  false: 'F',
  inner: '=',
  left_unmatched: 'L',
  right_unmatched: 'R',
  unique: 'U',
  duplicates: 'D',
}

export function toolInfo(tool: string): ToolInfo | undefined {
  return (TOOLS as Record<string, ToolInfo>)[tool]
}

/** CSS class for a tool group's colour, e.g. `group-prepare`. */
export function groupClass(group: string | undefined): string {
  return `group-${(group ?? 'other').toLowerCase().replace(/[^a-z]+/g, '-')}`
}

export function emptyWorkflow(name = 'untitled'): Workflow {
  return { name, version: 1, connection: 'local', steps: {}, layout: {} }
}

// ------------------------------------------------------------------ references

/** `"joined.left_unmatched"` → `["joined", "left_unmatched"]`; no port → default port. */
export function splitRef(workflow: Workflow, ref: string): [string, string] {
  const [step, port] = ref.split('.', 2)
  return [step, port ?? defaultPort(workflow, step)]
}

export function defaultPort(workflow: Workflow, step: string): string {
  const info = toolInfo(workflow.steps[step]?.tool ?? '')
  return info?.ports[0] ?? 'out'
}

export function makeRef(workflow: Workflow, step: string, port: string): string {
  return port === defaultPort(workflow, step) ? step : `${step}.${port}`
}

export interface Link {
  source: string
  port: string
  target: string
  slot: string
  index: number
}

/** Every connection in the workflow, read from the steps' input fields. */
export function links(workflow: Workflow): Link[] {
  const result: Link[] = []
  for (const [target, config] of Object.entries(workflow.steps)) {
    for (const slot of toolInfo(config.tool)?.slots ?? []) {
      refsIn(config[slot]).forEach((ref, index) => {
        const [source, port] = splitRef(workflow, ref)
        if (source in workflow.steps) result.push({ source, port, target, slot, index })
      })
    }
  }
  return result
}

function refsIn(value: unknown): string[] {
  if (typeof value === 'string' && value) return [value]
  if (Array.isArray(value)) return value.filter((v): v is string => typeof v === 'string')
  return []
}

/** Steps a step reads from, directly. */
export function upstreamOf(workflow: Workflow, step: string): string[] {
  return links(workflow)
    .filter((l) => l.target === step)
    .map((l) => l.source)
}

// ------------------------------------------------------------------ edits

export function addStep(
  workflow: Workflow,
  tool: ToolName,
  position: [number, number],
): { workflow: Workflow; name: string } {
  let n = 1
  while (`${tool}_${n}` in workflow.steps) n += 1
  const name = `${tool}_${n}`
  return {
    name,
    workflow: {
      ...workflow,
      steps: { ...workflow.steps, [name]: { tool } },
      layout: { ...workflow.layout, [name]: round(position) },
    },
  }
}

export function moveStep(workflow: Workflow, step: string, position: [number, number]): Workflow {
  return { ...workflow, layout: { ...workflow.layout, [step]: round(position) } }
}

function round([x, y]: [number, number]): [number, number] {
  return [Math.round(x), Math.round(y)]
}

/** Would connecting `source` into `target` create a loop? */
export function createsLoop(workflow: Workflow, source: string, target: string): boolean {
  const seen = new Set<string>()
  const stack = [source]
  while (stack.length > 0) {
    const step = stack.pop() as string
    if (step === target) return true
    if (seen.has(step)) continue
    seen.add(step)
    stack.push(...upstreamOf(workflow, step))
  }
  return false
}

/** Connect `source.port` into `target`'s slot. Single slots are replaced; `inputs` grows. */
export function connect(
  workflow: Workflow,
  source: string,
  port: string,
  target: string,
  slot: string,
): Workflow {
  const config = workflow.steps[target]
  if (!config || source === target || createsLoop(workflow, source, target)) return workflow
  const ref = makeRef(workflow, source, port)
  let value: unknown = ref
  if (slot === 'inputs') {
    const current = refsIn(config.inputs)
    if (current.includes(ref)) return workflow
    value = [...current, ref]
  }
  return withStep(workflow, target, { ...config, [slot]: value })
}

/** Remove one connection (the `index`-th ref in the slot). */
export function disconnect(workflow: Workflow, target: string, slot: string, index = 0): Workflow {
  const config = workflow.steps[target]
  if (!config) return workflow
  const next = { ...config }
  if (slot === 'inputs') {
    next.inputs = refsIn(config.inputs).filter((_, i) => i !== index)
  } else {
    delete next[slot]
  }
  return withStep(workflow, target, next)
}

export function deleteStep(workflow: Workflow, step: string): Workflow {
  const steps: Record<string, StepConfig> = {}
  for (const [name, config] of Object.entries(workflow.steps)) {
    if (name !== step) steps[name] = dropRefsTo(workflow, config, step)
  }
  const layout = { ...workflow.layout }
  delete layout[step]
  return { ...workflow, steps, layout }
}

function dropRefsTo(workflow: Workflow, config: StepConfig, step: string): StepConfig {
  const next = { ...config }
  for (const slot of toolInfo(config.tool)?.slots ?? []) {
    const refs = refsIn(config[slot])
    const kept = refs.filter((ref) => splitRef(workflow, ref)[0] !== step)
    if (kept.length === refs.length) continue
    if (slot === 'inputs') next.inputs = kept
    else delete next[slot]
  }
  return next
}

/** Rename a step, updating every reference to it and its canvas position. */
export function renameStep(workflow: Workflow, from: string, to: string): Workflow {
  if (from === to || !(from in workflow.steps) || to in workflow.steps) return workflow
  const rename = (ref: string) => {
    const [step, port] = ref.split('.', 2)
    if (step !== from) return ref
    return port === undefined ? to : `${to}.${port}`
  }
  const steps: Record<string, StepConfig> = {}
  for (const [name, config] of Object.entries(workflow.steps)) {
    const next = { ...config }
    for (const slot of toolInfo(config.tool)?.slots ?? []) {
      const value = config[slot]
      if (typeof value === 'string') next[slot] = rename(value)
      else if (Array.isArray(value))
        next[slot] = value.map((v) => (typeof v === 'string' ? rename(v) : v))
    }
    if (config.fixes === from) next.fixes = to // the step a fix step fixes
    steps[name === from ? to : name] = next
  }
  const layout: Record<string, [number, number]> = {}
  for (const [name, xy] of Object.entries(workflow.layout ?? {}))
    layout[name === from ? to : name] = xy
  return { ...workflow, steps, layout }
}

export function updateStep(workflow: Workflow, step: string, config: StepConfig): Workflow {
  return withStep(workflow, step, config)
}

function withStep(workflow: Workflow, step: string, config: StepConfig): Workflow {
  return { ...workflow, steps: { ...workflow.steps, [step]: config } }
}

export const STEP_NAME = /^[a-z][a-z0-9_]*$/
export const WORKFLOW_NAME = /^[a-z0-9]+(-[a-z0-9]+)*$/

// ------------------------------------------------------------------ data quality

export interface Acceptance {
  issue: string
  reason: string
  by?: string
  date?: string
}

/** The step whose data a dashboard input is: the one its fix steps fix, else its own step. */
export function fixedStep(workflow: Workflow, ref: string): string {
  const [step] = splitRef(workflow, ref)
  const fixes = workflow.steps[step]?.fixes
  return typeof fixes === 'string' && fixes in workflow.steps ? fixes : step
}

/** Every reference to `step.port` in `config`'s input slots replaced by `to`. */
function rewired(
  workflow: Workflow,
  config: StepConfig,
  step: string,
  port: string,
  to: string,
): StepConfig {
  const next = { ...config }
  const swap = (ref: string) => {
    const [s, p] = splitRef(workflow, ref)
    return s === step && p === port ? to : ref
  }
  for (const slot of toolInfo(config.tool)?.slots ?? []) {
    const value = config[slot]
    if (typeof value === 'string') next[slot] = swap(value)
    else if (Array.isArray(value))
      next[slot] = value.map((v) => (typeof v === 'string' ? swap(v) : v))
  }
  return next
}

/**
 * Insert a fix step right after `ref` (a dashboard input): it reads `ref`, says which step it
 * fixes (`fixes`, the start of the chain), and every step that read `ref` reads it instead.
 * `fix` is the step config the data-quality check suggested (without `input`).
 */
export function addFixStep(
  workflow: Workflow,
  ref: string,
  fix: Record<string, unknown>,
): { workflow: Workflow; name: string } {
  const [source, port] = splitRef(workflow, ref)
  const root = fixedStep(workflow, ref)
  let n = 1
  while (`${root}_fix_${n}` in workflow.steps) n += 1
  const name = `${root}_fix_${n}`
  const { tool, ...settings } = fix
  const steps: Record<string, StepConfig> = {}
  for (const [other, config] of Object.entries(workflow.steps))
    steps[other] = rewired(workflow, config, source, port, name)
  steps[name] = { tool: String(tool), input: ref, ...settings, fixes: root }
  // Below the step it reads from, in the first free spot.
  const layout = { ...workflow.layout }
  const [x, y] = layout[source] ?? [80, 80]
  let position: [number, number] = [x + 40, y + 110]
  const taken = Object.values(layout)
  while (taken.some(([a, b]) => Math.abs(a - position[0]) < 180 && Math.abs(b - position[1]) < 70))
    position = [position[0], position[1] + 90]
  layout[name] = position
  return { name, workflow: { ...workflow, steps, layout } }
}

/** Take a fix step out again: the steps that read it read its input instead. */
export function removeFixStep(workflow: Workflow, step: string): Workflow {
  const config = workflow.steps[step]
  if (!config || typeof config.input !== 'string') return deleteStep(workflow, step)
  const port = defaultPort(workflow, step)
  const steps: Record<string, StepConfig> = {}
  for (const [other, c] of Object.entries(workflow.steps))
    steps[other] = other === step ? c : rewired(workflow, c, step, port, config.input)
  return deleteStep({ ...workflow, steps }, step)
}

function accepts(config: StepConfig | undefined): Acceptance[] {
  const quality = config?.quality as { accept?: Acceptance[] } | undefined
  return Array.isArray(quality?.accept) ? quality.accept : []
}

/** Accept an issue as expected on `step` (it is no longer counted in the score). */
export function acceptIssue(workflow: Workflow, step: string, acceptance: Acceptance): Workflow {
  const config = workflow.steps[step]
  if (!config) return workflow
  const entry: Acceptance = { issue: acceptance.issue, reason: acceptance.reason }
  if (acceptance.by) entry.by = acceptance.by
  if (acceptance.date) entry.date = acceptance.date
  const accept = [...accepts(config).filter((a) => a.issue !== acceptance.issue), entry]
  const quality = { ...(config.quality as object | undefined), accept }
  return withStep(workflow, step, { ...config, quality })
}

/** Remove the acceptance of `issue` from each of `steps` that has one. */
export function removeAcceptance(workflow: Workflow, steps: string[], issue: string): Workflow {
  let next = workflow
  for (const step of steps) {
    const config = next.steps[step]
    const current = accepts(config)
    if (!config || !current.some((a) => a.issue === issue)) continue
    const accept = current.filter((a) => a.issue !== issue)
    const { quality, ...rest } = config
    const kept: Record<string, unknown> = { ...(quality as object), accept }
    if (accept.length === 0) delete kept.accept
    next = withStep(next, step, Object.keys(kept).length > 0 ? { ...rest, quality: kept } : rest)
  }
  return next
}

// ------------------------------------------------------------------ preview cache key

/**
 * A key for a step's result that changes only when the step's own config, or the config of
 * anything feeding it, changes (D33). Editing a step further downstream keeps the key.
 */
export function chainKey(workflow: Workflow, step: string): string {
  const chain: Record<string, StepConfig> = {}
  const stack = [step]
  while (stack.length > 0) {
    const name = stack.pop() as string
    if (name in chain || !(name in workflow.steps)) continue
    chain[name] = workflow.steps[name]
    stack.push(...upstreamOf(workflow, name))
  }
  // Steps are sorted by name; configs keep their own key order (it matters in `set`, `by`, …).
  const steps = Object.keys(chain)
    .sort()
    .map((name) => [name, chain[name]])
  return JSON.stringify({ connection: workflow.connection, step, steps })
}
