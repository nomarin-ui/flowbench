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
  const cols = columns('input')
  const by = textMap(config.by)
  const names = Object.keys(by)
  const { own, rest } = entryIssues(issues, 'by', names)
  const update = (next: Record<string, string>) => onChange(setField(config, 'by', next))
  const free = (cols ?? []).find((c) => !names.some((n) => sameName(n, c.name)))
  return (
    <Section title="Order by" issues={rest} hint={cols ? undefined : NOT_CONNECTED}>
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
    case 'join':
      return <JoinForm {...props} />
    case 'union':
      return <UnionForm {...props} />
    case 'summarize':
      return <SummarizeForm {...props} />
    default:
      return null
  }
}
