// One settings form per tool (Input is in ConfigPanel.tsx, it needs the table list), plus the
// small building blocks they share. Forms edit a step's config and hand back a new one.

import { useRef, useState, type ReactNode } from 'react'

import type { ColumnOut, IssueOut } from './api.ts'
import {
  CAST_TYPES,
  columnInExpression,
  entryIssues,
  FUNCTIONS,
  issuesFor,
  joinKeys,
  keyPairs,
  measureList,
  measureMap,
  measureName,
  moveItem,
  moveKey,
  renameKey,
  sameName,
  setField,
  textList,
  textMap,
  uniqueName,
  type Measure,
} from './config.ts'
import {
  dateOf,
  isDate,
  isNumber,
  measureOf,
  PERIODS,
  suggestDashboard,
  widgets,
  withField,
  withMeasure,
  type Widget,
} from './dashboard.ts'
import { FORMATS, LOCALES } from './numbers.ts'
import type { StepConfig } from './workflow.ts'

export interface FormProps {
  config: StepConfig
  issues: IssueOut[]
  /** Columns arriving in an input slot, or null if not known (not connected or broken). */
  columns: (slot: string, index?: number) => ColumnOut[] | null
  onChange: (config: StepConfig) => void
}

// ------------------------------------------------------------------ building blocks

export function Section({
  title,
  issues = [],
  hint,
  children,
}: {
  title: string
  issues?: IssueOut[]
  hint?: ReactNode
  children?: ReactNode
}) {
  return (
    <section className="config-section">
      <h3>{title}</h3>
      {hint && <p className="hint">{hint}</p>}
      {children}
      <FieldIssues issues={issues} />
    </section>
  )
}

export function FieldIssues({ issues }: { issues: IssueOut[] }) {
  if (issues.length === 0) return null
  return (
    <ul className="field-issues">
      {issues.map((issue, i) => (
        <li key={i}>{issue.message}</li>
      ))}
    </ul>
  )
}

/** A text input that only hands its value over on Enter or blur, after a check. */
export function CommitInput({
  value,
  label,
  placeholder,
  check,
  onCommit,
}: {
  value: string
  label: string
  placeholder?: string
  check: (value: string) => string | null
  onCommit: (value: string) => void
}) {
  const [draft, setDraft] = useState(value)
  const [error, setError] = useState<string | null>(null)
  const commit = () => {
    const next = draft.trim()
    if (next === value) {
      setDraft(value)
      setError(null)
      return
    }
    const problem = check(next)
    setError(problem)
    if (!problem) onCommit(next)
  }
  return (
    <span className="commit-input">
      <input
        aria-label={label}
        value={draft}
        placeholder={placeholder}
        aria-invalid={error ? true : undefined}
        spellCheck={false}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === 'Enter') commit()
          if (e.key === 'Escape') {
            setDraft(value)
            setError(null)
          }
        }}
      />
      {error && <span className="field-error">{error}</span>}
    </span>
  )
}

/** Pick a column of an input; falls back to typing a name when the columns aren't known. */
export function ColumnPicker({
  value,
  columns,
  label,
  exclude = [],
  onChange,
}: {
  value: string
  columns: ColumnOut[] | null
  label: string
  exclude?: string[]
  onChange: (name: string) => void
}) {
  if (!columns) {
    return (
      <input
        aria-label={label}
        value={value}
        placeholder="column"
        spellCheck={false}
        onChange={(e) => onChange(e.target.value)}
      />
    )
  }
  const match = columns.find((c) => sameName(c.name, value))
  const choices = columns.filter(
    (c) => c === match || !exclude.some((name) => sameName(name, c.name)),
  )
  return (
    <select
      aria-label={label}
      value={match?.name ?? value}
      onChange={(e) => onChange(e.target.value)}
    >
      {!value && <option value="">Choose…</option>}
      {value && !match && <option value={value}>{value} (not found)</option>}
      {choices.map((c) => (
        <option key={c.name} value={c.name}>
          {c.name}
        </option>
      ))}
    </select>
  )
}

function RowButtons({
  index,
  count,
  label,
  onMove,
  onRemove,
}: {
  index: number
  count: number
  label: string
  onMove?: (by: -1 | 1) => void
  onRemove: () => void
}) {
  return (
    <span className="row-buttons">
      {onMove && (
        <>
          <button
            type="button"
            aria-label={`Move ${label} up`}
            disabled={index === 0}
            onClick={() => onMove(-1)}
          >
            ↑
          </button>
          <button
            type="button"
            aria-label={`Move ${label} down`}
            disabled={index === count - 1}
            onClick={() => onMove(1)}
          >
            ↓
          </button>
        </>
      )}
      <button type="button" aria-label={`Remove ${label}`} onClick={onRemove}>
        ✕
      </button>
    </span>
  )
}

const NOT_CONNECTED =
  'Columns to pick from appear once this step’s input is connected and the steps before it work.'

/** Check for a new name in an ordered map (formula columns, measure names). */
function nameCheck(others: string[]) {
  return (name: string) => {
    if (!name) return 'enter a name'
    if (others.some((o) => sameName(o, name))) return 'already used in this step'
    return null
  }
}

// ------------------------------------------------------------------ select

function SelectForm({ config, issues, columns, onChange }: FormProps) {
  const cols = columns('input')
  const fieldIssues = ['keep', 'drop', 'rename', 'cast'].flatMap((f) => issuesFor(issues, f))
  if (!cols) {
    return <Section title="Columns" issues={fieldIssues} hint={NOT_CONNECTED} />
  }
  const keepMode = Array.isArray(config.keep)
  const keep = textList(config.keep)
  const drop = textList(config.drop)
  const rename = textMap(config.rename)
  const cast = textMap(config.cast)
  const keyOf = (map: Record<string, string>, name: string) =>
    Object.keys(map).find((k) => sameName(k, name))
  const isKept = (name: string) =>
    keepMode ? keep.some((k) => sameName(k, name)) : !drop.some((d) => sameName(d, name))

  // Set or clear a column's entry in the rename or cast map, keeping the map's order.
  const setEntry = (map: Record<string, string>, name: string, value: string) => {
    const key = keyOf(map, name) ?? name
    if (!value) return Object.fromEntries(Object.entries(map).filter(([k]) => k !== key))
    return { ...map, [key]: value }
  }

  const toggle = (name: string, on: boolean) => {
    let next = config
    if (keepMode) {
      next = { ...next, keep: on ? [...keep, name] : keep.filter((k) => !sameName(k, name)) }
    } else {
      next = setField(next, 'drop', on ? drop.filter((d) => !sameName(d, name)) : [...drop, name])
    }
    if (!on) {
      // A dropped column can't be renamed or cast.
      next = setField(next, 'rename', setEntry(rename, name, ''))
      next = setField(next, 'cast', setEntry(cast, name, ''))
    }
    onChange(next)
  }

  const setMode = (toKeep: boolean) => {
    if (toKeep === keepMode) return
    const kept = cols.filter((c) => isKept(c.name)).map((c) => c.name)
    const dropped = cols.filter((c) => !isKept(c.name)).map((c) => c.name)
    const next = setField(setField(config, 'keep', undefined), 'drop', toKeep ? [] : dropped)
    onChange(toKeep ? { ...next, keep: kept } : next)
  }

  return (
    <Section title="Columns" issues={fieldIssues}>
      <table className="select-table">
        <thead>
          <tr>
            <th>Keep</th>
            <th>Column</th>
            <th>Rename to</th>
            <th>Type</th>
          </tr>
        </thead>
        <tbody>
          {cols.map((c) => {
            const kept = isKept(c.name)
            return (
              <tr key={c.name} className={kept ? '' : 'dropped'}>
                <td>
                  <input
                    type="checkbox"
                    aria-label={`Keep ${c.name}`}
                    checked={kept}
                    onChange={(e) => toggle(c.name, e.target.checked)}
                  />
                </td>
                <td title={c.type}>{c.name}</td>
                <td>
                  <input
                    aria-label={`Rename ${c.name}`}
                    value={rename[keyOf(rename, c.name) ?? ''] ?? ''}
                    disabled={!kept}
                    spellCheck={false}
                    onChange={(e) =>
                      onChange(setField(config, 'rename', setEntry(rename, c.name, e.target.value)))
                    }
                  />
                </td>
                <td>
                  <select
                    aria-label={`Type of ${c.name}`}
                    value={cast[keyOf(cast, c.name) ?? ''] ?? ''}
                    disabled={!kept}
                    onChange={(e) =>
                      onChange(setField(config, 'cast', setEntry(cast, c.name, e.target.value)))
                    }
                  >
                    <option value="">{c.type}</option>
                    {CAST_TYPES.map((t) => (
                      <option key={t} value={t}>
                        → {t}
                      </option>
                    ))}
                  </select>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <fieldset className="choice">
        <legend>Columns added before this step later on</legend>
        <label>
          <input type="radio" checked={!keepMode} onChange={() => setMode(false)} /> are kept
        </label>
        <label>
          <input type="radio" checked={keepMode} onChange={() => setMode(true)} /> are left out
        </label>
      </fieldset>
    </Section>
  )
}

// ------------------------------------------------------------------ filter

function FilterForm({ config, issues, columns, onChange }: FormProps) {
  const cols = columns('input')
  const where = typeof config.where === 'string' ? config.where : ''
  const box = useRef<HTMLTextAreaElement>(null)
  const insert = (name: string) => {
    const text = columnInExpression(name)
    const el = box.current
    const [start, end] = el ? [el.selectionStart, el.selectionEnd] : [where.length, where.length]
    onChange({ ...config, where: where.slice(0, start) + text + where.slice(end) })
    requestAnimationFrame(() => {
      el?.focus()
      el?.setSelectionRange(start + text.length, start + text.length)
    })
  }
  return (
    <Section
      title="Condition"
      issues={issuesFor(issues, 'where')}
      hint={
        <>
          A SQL condition, e.g. <code>status = 'completed' AND amount &gt; 100</code>. Matching rows
          go to <b>T</b>, the rest to <b>F</b>.
        </>
      }
    >
      <textarea
        ref={box}
        aria-label="Condition"
        rows={4}
        value={where}
        spellCheck={false}
        onChange={(e) => onChange({ ...config, where: e.target.value })}
      />
      <ColumnChips columns={cols} onPick={insert} />
    </Section>
  )
}

function ColumnChips({
  columns,
  onPick,
}: {
  columns: ColumnOut[] | null
  onPick?: (name: string) => void
}) {
  if (!columns) return <p className="hint">{NOT_CONNECTED}</p>
  return (
    <div className="chips" aria-label="Columns">
      {columns.map((c) =>
        onPick ? (
          <button key={c.name} type="button" title={c.type} onClick={() => onPick(c.name)}>
            {c.name}
          </button>
        ) : (
          <span key={c.name} title={c.type}>
            {c.name}
          </span>
        ),
      )}
    </div>
  )
}

// ------------------------------------------------------------------ formula

function FormulaForm({ config, issues, columns, onChange }: FormProps) {
  const cols = columns('input')
  const set = textMap(config.set)
  const names = Object.keys(set)
  const { own, rest } = entryIssues(issues, 'set', names)
  const update = (next: Record<string, string>) => onChange(setField(config, 'set', next))
  const add = () => {
    const taken = [...names, ...(cols ?? []).map((c) => c.name)]
    update({ ...set, [uniqueName('new_column', taken)]: '' })
  }
  return (
    <Section
      title="Columns to add or change"
      issues={rest}
      hint="Each line sets a column to a SQL expression. Lines run in order, so a line can use columns set above it. An existing name replaces that column."
    >
      {names.map((name, i) => (
        <div key={name} className="config-row formula-row">
          <CommitInput
            key={name}
            value={name}
            label={`Column name ${i + 1}`}
            check={nameCheck(names.filter((n) => n !== name))}
            onCommit={(to) => update(renameKey(set, name, to))}
          />
          <span className="equals">=</span>
          <input
            aria-label={`Expression for ${name}`}
            aria-invalid={own(name).length > 0 ? true : undefined}
            value={set[name]}
            spellCheck={false}
            onChange={(e) => update({ ...set, [name]: e.target.value })}
          />
          <RowButtons
            index={i}
            count={names.length}
            label={name}
            onMove={(by) => update(moveKey(set, name, by))}
            onRemove={() =>
              update(Object.fromEntries(Object.entries(set).filter(([k]) => k !== name)))
            }
          />
          <FieldIssues issues={own(name)} />
        </div>
      ))}
      <button type="button" onClick={add}>
        + Add column
      </button>
      <ColumnChips columns={cols} />
    </Section>
  )
}

// ------------------------------------------------------------------ sort

function SortForm({ config, issues, columns, onChange }: FormProps) {
  return (
    <OrderSection
      config={config}
      issues={issues}
      columns={columns('input')}
      field="by"
      title="Order by"
      onChange={onChange}
    />
  )
}

/** Columns with a direction, in order (Sort's `by`, Unique's `order_by`). */
function OrderSection({
  config,
  issues,
  columns: cols,
  field,
  title,
  hint,
  onChange,
}: {
  config: StepConfig
  issues: IssueOut[]
  columns: ColumnOut[] | null
  field: string
  title: string
  hint?: string
  onChange: (config: StepConfig) => void
}) {
  const by = textMap(config[field])
  const names = Object.keys(by)
  const { own, rest } = entryIssues(issues, field, names)
  const update = (next: Record<string, string>) => onChange(setField(config, field, next))
  const free = (cols ?? []).find((c) => !names.some((n) => sameName(n, c.name)))
  return (
    <Section title={title} issues={rest} hint={cols ? hint : NOT_CONNECTED}>
      {names.map((name, i) => (
        <div key={i} className="config-row">
          <ColumnPicker
            value={name}
            columns={cols}
            label={`Sort column ${i + 1}`}
            exclude={names}
            onChange={(to) => to && !names.includes(to) && update(renameKey(by, name, to))}
          />
          <select
            aria-label={`Direction for ${name}`}
            value={by[name] === 'desc' ? 'desc' : 'asc'}
            onChange={(e) => update({ ...by, [name]: e.target.value })}
          >
            <option value="asc">ascending</option>
            <option value="desc">descending</option>
          </select>
          <RowButtons
            index={i}
            count={names.length}
            label={name}
            onMove={(step) => update(moveKey(by, name, step))}
            onRemove={() =>
              update(Object.fromEntries(Object.entries(by).filter(([k]) => k !== name)))
            }
          />
          <FieldIssues issues={own(name)} />
        </div>
      ))}
      <button
        type="button"
        disabled={Boolean(cols) && !free}
        onClick={() => update({ ...by, [free?.name ?? uniqueName('column', names)]: 'asc' })}
      >
        + Add sort column
      </button>
    </Section>
  )
}

// ------------------------------------------------------------------ unique

function UniqueForm({ config, issues, columns, onChange }: FormProps) {
  const cols = columns('input')
  const keys = textList(config.keys)
  const setKeys = (next: string[]) => onChange(setField(config, 'keys', next))
  const free = (cols ?? []).find((c) => !keys.some((k) => sameName(k, c.name)))
  const keep = config.keep === 'last' ? 'last' : 'first'
  return (
    <>
      <Section
        title="One row per"
        issues={issuesFor(issues, 'keys')}
        hint={cols ? 'Rows with the same values in these columns count as repeats.' : NOT_CONNECTED}
      >
        {keys.map((key, i) => (
          <div key={i} className="config-row">
            <ColumnPicker
              value={key}
              columns={cols}
              label={`Key column ${i + 1}`}
              exclude={keys}
              onChange={(name) => setKeys(keys.map((k, n) => (n === i ? name : k)))}
            />
            <RowButtons
              index={i}
              count={keys.length}
              label={key}
              onRemove={() => setKeys(keys.filter((_, n) => n !== i))}
            />
          </div>
        ))}
        <button
          type="button"
          disabled={Boolean(cols) && !free}
          onClick={() => setKeys([...keys, free?.name ?? ''])}
        >
          + Add key column
        </button>
      </Section>
      <Section title="Keep" issues={issuesFor(issues, 'keep')}>
        <div className="config-row">
          <select
            aria-label="Which row to keep"
            value={keep}
            onChange={(e) =>
              onChange(setField(config, 'keep', e.target.value === 'last' ? 'last' : ''))
            }
          >
            <option value="first">the first row</option>
            <option value="last">the last row</option>
          </select>
        </div>
      </Section>
      <OrderSection
        config={config}
        issues={issues}
        columns={cols}
        field="order_by"
        title="In the order of"
        hint="Without columns here, rows are ordered by all their columns."
        onChange={onChange}
      />
    </>
  )
}

// ------------------------------------------------------------------ join

function JoinForm({ config, issues, columns, onChange }: FormProps) {
  const left = columns('left')
  const right = columns('right')
  const pairs = keyPairs(config.keys)
  const update = (next: typeof pairs) => onChange(setField(config, 'keys', joinKeys(next)))
  const add = () => {
    // Prefer an unused left column that has a same-name partner on the right.
    const unused = (left ?? []).filter((c) => !pairs.some((p) => sameName(p.left, c.name)))
    const paired = unused.find((c) => right?.some((r) => sameName(r.name, c.name)))
    const l = (paired ?? unused[0])?.name ?? ''
    const r = right?.find((c) => sameName(c.name, l))?.name ?? right?.[0]?.name ?? l
    update([...pairs, { left: l, right: r }])
  }
  return (
    <Section
      title="Match rows where"
      issues={issuesFor(issues, 'keys')}
      hint={
        left && right
          ? 'All key pairs must match. Keys with the same name appear once in the output.'
          : 'Connect both the left (top) and right (bottom) inputs on the canvas.'
      }
    >
      {pairs.map((pair, i) => (
        <div key={i} className="config-row">
          <ColumnPicker
            value={pair.left}
            columns={left}
            label={`Left key ${i + 1}`}
            onChange={(name) => update(pairs.map((p, k) => (k === i ? { ...p, left: name } : p)))}
          />
          <span className="equals">=</span>
          <ColumnPicker
            value={pair.right}
            columns={right}
            label={`Right key ${i + 1}`}
            onChange={(name) => update(pairs.map((p, k) => (k === i ? { ...p, right: name } : p)))}
          />
          <RowButtons
            index={i}
            count={pairs.length}
            label={`key ${i + 1}`}
            onRemove={() => update(pairs.filter((_, k) => k !== i))}
          />
        </div>
      ))}
      {/* Wait for both sides' columns, so the first key pair isn't a guess. */}
      <button type="button" onClick={add} disabled={!left || !right}>
        + Add key
      </button>
    </Section>
  )
}

// ------------------------------------------------------------------ union

function UnionForm({ config, issues, columns, onChange }: FormProps) {
  const inputs = textList(config.inputs)
  const mode = config.mode === 'by_position' ? 'by_position' : 'by_name'
  return (
    <>
      <Section title="Match columns" issues={issuesFor(issues, 'mode')}>
        <select
          aria-label="Match columns"
          value={mode}
          onChange={(e) =>
            onChange(setField(config, 'mode', e.target.value === 'by_name' ? '' : e.target.value))
          }
        >
          <option value="by_name">by name (missing ones become empty)</option>
          <option value="by_position">by position (names from the first input)</option>
        </select>
      </Section>
      <Section
        title="Inputs, in order"
        issues={issuesFor(issues, 'inputs')}
        hint={inputs.length < 2 ? 'Connect two or more inputs on the canvas.' : undefined}
      >
        {inputs.map((ref, i) => (
          <div key={`${ref}-${i}`} className="config-row">
            <code className="ref">{ref}</code>
            <span className="muted">{columns('inputs', i)?.length ?? '?'} columns</span>
            <RowButtons
              index={i}
              count={inputs.length}
              label={ref}
              onMove={(by) => onChange({ ...config, inputs: moveItem(inputs, i, by) })}
              onRemove={() => onChange({ ...config, inputs: inputs.filter((_, k) => k !== i) })}
            />
          </div>
        ))}
      </Section>
    </>
  )
}

// ------------------------------------------------------------------ summarize

function SummarizeForm({ config, issues, columns, onChange }: FormProps) {
  const cols = columns('input')
  const groups = textList(config.group_by)
  const measures = measureList(config.measures)
  const names = measures.map((m) => m.name)
  const { own, rest } = entryIssues(issues, 'measures', names)
  const setGroups = (next: string[]) => onChange(setField(config, 'group_by', next))
  const setMeasures = (next: Measure[]) => onChange(setField(config, 'measures', measureMap(next)))

  // Changing the function or column also renames a measure that still has its automatic name.
  const editMeasure = (i: number, change: Partial<Measure>) => {
    const old = measures[i]
    const next = { ...old, ...change }
    if (old.name === measureName(old.function, old.column)) {
      const others = names.filter((_, k) => k !== i)
      next.name = uniqueName(measureName(next.function, next.column), others)
    }
    setMeasures(measures.map((m, k) => (k === i ? next : m)))
  }
  const addMeasure = () => {
    const column = cols?.[0]?.name ?? ''
    setMeasures([
      ...measures,
      { name: uniqueName(measureName('count', column), names), function: 'count', column },
    ])
  }
  const autoNamed = measures.some((m) => m.name === measureName(m.function, m.column))
  const freeGroup = (cols ?? []).find((c) => !groups.some((g) => sameName(g, c.name)))

  return (
    <>
      <Section
        title="Group by"
        issues={issuesFor(issues, 'group_by')}
        hint={groups.length === 0 ? 'No groups: the result is one row with the totals.' : undefined}
      >
        {groups.map((group, i) => (
          <div key={i} className="config-row">
            <ColumnPicker
              value={group}
              columns={cols}
              label={`Group column ${i + 1}`}
              exclude={groups}
              onChange={(name) => setGroups(groups.map((g, k) => (k === i ? name : g)))}
            />
            <RowButtons
              index={i}
              count={groups.length}
              label={group}
              onMove={(by) => setGroups(moveItem(groups, i, by))}
              onRemove={() => setGroups(groups.filter((_, k) => k !== i))}
            />
          </div>
        ))}
        <button
          type="button"
          disabled={Boolean(cols) && !freeGroup}
          onClick={() => setGroups([...groups, freeGroup?.name ?? ''])}
        >
          + Add group column
        </button>
      </Section>
      <Section
        title="Calculate"
        issues={rest}
        hint={
          cols
            ? autoNamed
              ? 'An output name follows its function and column until you type your own.'
              : undefined
            : NOT_CONNECTED
        }
      >
        {measures.length > 0 && (
          <div className="measure-row measure-captions" aria-hidden="true">
            <span>Output name</span>
            <span />
            <span>Function</span>
            <span />
            <span>Column</span>
          </div>
        )}
        {measures.map((m, i) => (
          <div key={i} className="measure-row">
            <CommitInput
              key={m.name}
              value={m.name}
              label={`Output name ${i + 1}`}
              placeholder="Output name"
              check={nameCheck([...names.filter((_, k) => k !== i), ...groups])}
              onCommit={(name) =>
                setMeasures(measures.map((x, k) => (k === i ? { ...x, name } : x)))
              }
            />
            <span className="equals">=</span>
            <select
              aria-label={`Function for ${m.name}`}
              title="Function"
              value={m.function}
              onChange={(e) => editMeasure(i, { function: e.target.value })}
            >
              {!FUNCTIONS.includes(m.function as (typeof FUNCTIONS)[number]) && (
                <option value={m.function}>{m.function || 'Function…'}</option>
              )}
              {FUNCTIONS.map((fn) => (
                <option key={fn} value={fn}>
                  {fn.replace('_', ' ')}
                </option>
              ))}
            </select>
            <span className="equals">of</span>
            <ColumnPicker
              value={m.column}
              columns={cols}
              label={`Column for ${m.name}`}
              onChange={(column) => editMeasure(i, { column })}
            />
            <RowButtons
              index={i}
              count={measures.length}
              label={m.name}
              onMove={(by) => setMeasures(moveItem(measures, i, by))}
              onRemove={() => setMeasures(measures.filter((_, k) => k !== i))}
            />
            <FieldIssues issues={own(m.name)} />
          </div>
        ))}
        <button type="button" onClick={addMeasure}>
          + Add calculation
        </button>
      </Section>
    </>
  )
}

// ------------------------------------------------------------------ dashboard

const LOCALE_LABELS: Record<string, string> = {
  'nl-NL': 'Dutch (€ 1.234,50)',
  'en-GB': 'English, UK (€1,234.50)',
  'en-US': 'English, US (€1,234.50)',
  'de-DE': 'German (1.234,50 €)',
}
const FORMAT_LABELS: Record<string, string> = {
  number: 'number',
  currency: 'euro',
  percent: 'percent',
}

function DashboardForm({ config, issues, columns, onChange }: FormProps) {
  const inputs = textList(config.inputs)
  const sourceColumns = (source: string | undefined) =>
    columns('inputs', Math.max(0, source ? inputs.indexOf(source) : 0))
  // Every column of every input, once (filters and the date may come from any input).
  const known = inputs.map((_, i) => columns('inputs', i))
  const all: ColumnOut[] | null = known.every((c) => c === null)
    ? null
    : known
        .flatMap((c) => c ?? [])
        .filter((c, i, list) => list.findIndex((o) => sameName(o.name, c.name)) === i)
  const date = dateOf(config)
  const dates = (all ?? []).filter(isDate)
  const filters = textList(config.filters)
  const kpis = widgets(config.kpis)
  const charts = widgets(config.charts)
  const table = config.table as { source?: string } | undefined
  const set = (field: string, value: unknown) => onChange(withField(config, field, value))
  const first = sourceColumns(undefined)
  const firstNumber = first?.find(isNumber) ?? first?.[0]

  return (
    <>
      <Section
        title="Inputs"
        issues={issuesFor(issues, 'inputs')}
        hint={inputs.length === 0 ? 'Connect one or more steps on the canvas.' : undefined}
      >
        {inputs.map((ref, i) => (
          <div key={`${ref}-${i}`} className="config-row">
            <code className="ref">{ref}</code>
            <span className="muted">{columns('inputs', i)?.length ?? '?'} columns</span>
            <RowButtons
              index={i}
              count={inputs.length}
              label={ref}
              onMove={(by) => set('inputs', moveItem(inputs, i, by))}
              onRemove={() =>
                set(
                  'inputs',
                  inputs.filter((_, k) => k !== i),
                )
              }
            />
          </div>
        ))}
        {first && kpis.length === 0 && charts.length === 0 && (
          <button type="button" onClick={() => onChange(suggestDashboard(config, first))}>
            Suggest tiles and charts from the data
          </button>
        )}
      </Section>
      <Section title="Title" issues={issuesFor(issues, 'title')}>
        <CommitInput
          value={typeof config.title === 'string' ? config.title : ''}
          label="Dashboard title"
          placeholder="Dashboard title (optional)"
          check={() => null}
          onCommit={(title) => set('title', title)}
        />
      </Section>
      <Section title="Numbers" issues={issuesFor(issues, 'locale')}>
        <select
          aria-label="Number format"
          value={typeof config.locale === 'string' ? config.locale : 'nl-NL'}
          onChange={(e) => set('locale', e.target.value === 'nl-NL' ? '' : e.target.value)}
        >
          {LOCALES.map((l) => (
            <option key={l} value={l}>
              {LOCALE_LABELS[l]}
            </option>
          ))}
        </select>
      </Section>
      <Section
        title="Date"
        issues={issuesFor(issues, 'date')}
        hint="For the date filter, charts over time and each tile’s change against the period before."
      >
        <div className="config-row">
          <select
            aria-label="Date column"
            value={date?.column ?? ''}
            onChange={(e) =>
              set(
                'date',
                e.target.value ? { column: e.target.value, period: date?.period ?? 'month' } : '',
              )
            }
          >
            <option value="">No date</option>
            {date && !dates.some((c) => sameName(c.name, date.column)) && (
              <option value={date.column}>{date.column}</option>
            )}
            {dates.map((c) => (
              <option key={c.name} value={c.name}>
                {c.name}
              </option>
            ))}
          </select>
          {date && (
            <select
              aria-label="Period"
              value={date.period ?? 'month'}
              onChange={(e) => set('date', { ...date, period: e.target.value })}
            >
              {PERIODS.map((p) => (
                <option key={p} value={p}>
                  per {p}
                </option>
              ))}
            </select>
          )}
        </div>
      </Section>
      <Section title="Filters" issues={issuesFor(issues, 'filters')}>
        {filters.map((name, i) => (
          <div key={i} className="config-row">
            <ColumnPicker
              value={name}
              columns={all}
              label={`Filter ${i + 1}`}
              exclude={filters}
              onChange={(next) =>
                set(
                  'filters',
                  filters.map((f, k) => (k === i ? next : f)),
                )
              }
            />
            <RowButtons
              index={i}
              count={filters.length}
              label={name}
              onMove={(by) => set('filters', moveItem(filters, i, by))}
              onRemove={() =>
                set(
                  'filters',
                  filters.filter((_, k) => k !== i),
                )
              }
            />
          </div>
        ))}
        <button
          type="button"
          onClick={() => {
            const free = (all ?? []).find(
              (c) => c.type === 'string' && !filters.some((f) => sameName(f, c.name)),
            )
            set('filters', [...filters, free?.name ?? ''])
          }}
        >
          + Add filter
        </button>
      </Section>
      <Section
        title="KPI tiles"
        issues={issuesFor(issues, 'kpis').filter((i) => i.field === 'kpis')}
      >
        {kpis.map((kpi, i) => (
          <WidgetEditor
            key={i}
            kind="tile"
            widget={kpi}
            index={i}
            count={kpis.length}
            inputs={inputs}
            columns={sourceColumns(kpi.source)}
            issues={issuesFor(issues, `kpis.${i}`)}
            onChange={(next) =>
              set(
                'kpis',
                kpis.map((k, n) => (n === i ? next : k)),
              )
            }
            onMove={(by) => set('kpis', moveItem(kpis, i, by))}
            onRemove={() =>
              set(
                'kpis',
                kpis.filter((_, n) => n !== i),
              )
            }
          />
        ))}
        <button
          type="button"
          onClick={() => set('kpis', [...kpis, { measure: { sum: firstNumber?.name ?? '' } }])}
        >
          + Add tile
        </button>
      </Section>
      <Section
        title="Charts"
        issues={issuesFor(issues, 'charts').filter((i) => i.field === 'charts')}
        hint={charts.length > 0 ? 'Auto draws a line over a date and bars otherwise.' : undefined}
      >
        {charts.map((chart, i) => (
          <WidgetEditor
            key={i}
            kind="chart"
            widget={chart}
            index={i}
            count={charts.length}
            inputs={inputs}
            columns={sourceColumns(chart.source)}
            issues={issuesFor(issues, `charts.${i}`)}
            onChange={(next) =>
              set(
                'charts',
                charts.map((c, n) => (n === i ? next : c)),
              )
            }
            onMove={(by) => set('charts', moveItem(charts, i, by))}
            onRemove={() =>
              set(
                'charts',
                charts.filter((_, n) => n !== i),
              )
            }
          />
        ))}
        <button
          type="button"
          onClick={() => {
            const x = first?.find((c) => c.type === 'string') ?? first?.[0]
            set('charts', [
              ...charts,
              { x: x?.name ?? '', measure: { sum: firstNumber?.name ?? '' } },
            ])
          }}
        >
          + Add chart
        </button>
      </Section>
      <Section title="Detail table" issues={issuesFor(issues, 'table')}>
        <label className="config-row">
          <input
            type="checkbox"
            checked={Boolean(table)}
            onChange={(e) => set('table', e.target.checked ? {} : '')}
          />
          Show the rows in a table
        </label>
        {table && inputs.length > 1 && (
          <select
            aria-label="Table input"
            value={table.source ?? inputs[0]}
            onChange={(e) =>
              set(
                'table',
                withField(table, 'source', e.target.value === inputs[0] ? '' : e.target.value),
              )
            }
          >
            {inputs.map((ref) => (
              <option key={ref} value={ref}>
                {ref}
              </option>
            ))}
          </select>
        )}
      </Section>
    </>
  )
}

/** One KPI tile or chart: label, measure, format, and for charts the x column and type. */
function WidgetEditor({
  kind,
  widget,
  index,
  count,
  inputs,
  columns,
  issues,
  onChange,
  onMove,
  onRemove,
}: {
  kind: 'tile' | 'chart'
  widget: Widget
  index: number
  count: number
  inputs: string[]
  columns: ColumnOut[] | null
  issues: IssueOut[]
  onChange: (widget: Widget) => void
  onMove: (by: -1 | 1) => void
  onRemove: () => void
}) {
  const [fn, column] = measureOf(widget)
  const name = `${kind} ${index + 1}`
  const x = columns?.find((c) => sameName(c.name, widget.x ?? ''))
  const auto = x && isDate(x) ? 'line' : 'bars'
  return (
    <div className="widget" role="group" aria-label={name}>
      <div className="widget-row">
        <CommitInput
          key={widget.label ?? ''}
          value={widget.label ?? ''}
          label={`Label of ${name}`}
          placeholder={column ? `${fn.replace('_', ' ')} of ${column}` : 'Label (optional)'}
          check={() => null}
          onCommit={(label) => onChange(withField(widget, 'label', label))}
        />
        <RowButtons index={index} count={count} label={name} onMove={onMove} onRemove={onRemove} />
      </div>
      <div className="widget-row">
        <select
          aria-label={`Function of ${name}`}
          value={fn}
          onChange={(e) => onChange(withMeasure(widget, e.target.value, column))}
        >
          {FUNCTIONS.map((f) => (
            <option key={f} value={f}>
              {f.replace('_', ' ')}
            </option>
          ))}
        </select>
        <span className="equals">of</span>
        <ColumnPicker
          value={column}
          columns={columns}
          label={`Column of ${name}`}
          onChange={(next) => onChange(withMeasure(widget, fn, next))}
        />
        <select
          aria-label={`Format of ${name}`}
          value={widget.format ?? 'number'}
          onChange={(e) =>
            onChange(withField(widget, 'format', e.target.value === 'number' ? '' : e.target.value))
          }
        >
          {FORMATS.map((f) => (
            <option key={f} value={f}>
              {FORMAT_LABELS[f]}
            </option>
          ))}
        </select>
      </div>
      {kind === 'chart' && (
        <div className="widget-row">
          <span className="equals">by</span>
          <ColumnPicker
            value={widget.x ?? ''}
            columns={columns}
            label={`X column of ${name}`}
            onChange={(next) => onChange({ ...widget, x: next })}
          />
          <select
            aria-label={`Chart type of ${name}`}
            value={widget.type ?? 'auto'}
            onChange={(e) =>
              onChange(withField(widget, 'type', e.target.value === 'auto' ? '' : e.target.value))
            }
          >
            <option value="auto">Auto ({auto})</option>
            <option value="bar">Bars</option>
            <option value="line">Line</option>
          </select>
        </div>
      )}
      {inputs.length > 1 && (
        <div className="widget-row">
          <span className="equals">from</span>
          <select
            aria-label={`Input of ${name}`}
            value={widget.source ?? inputs[0]}
            onChange={(e) =>
              onChange(
                withField(widget, 'source', e.target.value === inputs[0] ? '' : e.target.value),
              )
            }
          >
            {inputs.map((ref) => (
              <option key={ref} value={ref}>
                {ref}
              </option>
            ))}
          </select>
        </div>
      )}
      <FieldIssues issues={issues} />
    </div>
  )
}

/** The form for a tool, or null for tools without one here (input) or unknown tools. */
export function ToolForm(props: FormProps) {
  switch (props.config.tool) {
    case 'select':
      return <SelectForm {...props} />
    case 'filter':
      return <FilterForm {...props} />
    case 'formula':
      return <FormulaForm {...props} />
    case 'sort':
      return <SortForm {...props} />
    case 'unique':
      return <UniqueForm {...props} />
    case 'join':
      return <JoinForm {...props} />
    case 'union':
      return <UnionForm {...props} />
    case 'summarize':
      return <SummarizeForm {...props} />
    case 'dashboard':
      return <DashboardForm {...props} />
    default:
      return null
  }
}
