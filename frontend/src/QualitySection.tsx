// The data-quality section of the dashboard: per input a score (overall and per area, each
// explained on request), a heat map of problems per column and area, the issues by impact,
// and the rows behind an issue or a heat-map cell. All rows, the dashboard's filters don't
// apply. Data from POST /api/quality (useQuality.ts).
//
// Actions change the workflow (not saved until the user saves): add a fix step after the input
// (and take it out again), accept an issue as expected (`quality.accept` on the step the fixes
// fix), remove an acceptance that no longer matches; "Copy for the data owner" puts a short
// message with a few example rows on the clipboard.

import { useState } from 'react'

import { api, ApiError } from './api.ts'

import type {
  AcceptOut,
  DataQualityOut,
  Dimension,
  DimensionOut,
  InputQualityOut,
  QualityCellOut,
  QualityIssueOut,
  QualityReportOut,
  ResultOut,
} from './api.ts'
import { DataGrid } from './DataGrid.tsx'
import { Heatmap } from './Heatmap.tsx'
import { formatValue } from './numbers.ts'
import {
  BANDS,
  cellIssues,
  columnLabel,
  DIMENSION_NAMES,
  DIMENSION_QUESTIONS,
  formatScore,
  pickInput,
  SEVERITY_NAMES,
  shareText,
  sortedIssues,
  sourceMessage,
  today,
} from './quality.ts'
import { useQuality, useQualityRows, ROW_LIMIT } from './useQuality.ts'
import {
  acceptIssue,
  addFixStep,
  fixedStep,
  removeAcceptance,
  removeFixStep,
  type Workflow,
} from './workflow.ts'

/** Remembered for the next acceptance (it is written in the workflow as `by`). */
const NAME_KEY = 'flowbench.quality.by'

interface Selection {
  /** What the rows are, in words. */
  label: string
  cell: { column: string; dimension: Dimension } | null
  request: { input: string; before: boolean; issues: string[] }
}

interface QualitySectionProps {
  workflow: Workflow
  step: string
  locale: string
  dark: boolean
  /** Change the workflow; without it the section only shows. */
  onChange?: (workflow: Workflow) => void
  /** Show this step on the canvas. */
  onReview?: (step: string) => void
}

/** What the last action did, with a way back. */
interface Notice {
  text: string
  step: string | null
  undo: ((workflow: Workflow) => Workflow) | null
  input: string
  /** The input to show again after Undo. */
  back: string
}

export interface IssueActions {
  addFix?: (issue: QualityIssueOut) => void
  accept?: (issue: QualityIssueOut, reason: string, by: string) => void
  unaccept?: (issue: QualityIssueOut) => void
  copy: (issue: QualityIssueOut) => Promise<string>
}

export function QualitySection({
  workflow,
  step,
  locale,
  dark,
  onChange,
  onReview,
}: QualitySectionProps) {
  const { data, stale, loading, error } = useQuality(workflow, step)
  const [chosen, setChosen] = useState<string | null>(null)
  const [selection, setSelection] = useState<Selection | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)
  const current = data ? pickInput(data.inputs, chosen, (ref) => fixedStep(workflow, ref)) : null
  const shown = selection && current && selection.request.input === current.input ? selection : null
  // The steps of this input's chain: the step its fixes fix, the fix steps, the input itself.
  const root = current ? fixedStep(workflow, current.input) : null
  const chain = current ? [...new Set([root as string, ...current.fixes, current.after.step])] : []

  const edit = onChange
    ? (next: Workflow, note: Notice) => {
        onChange(next)
        setNotice(note)
        setChosen(note.input)
        setSelection(null)
      }
    : null

  const actions: IssueActions = {
    copy: async (issue) => {
      if (!current) return ''
      const rows = await api.qualityRows({
        workflow,
        step,
        input: current.input,
        issues: [issue.id],
        limit: 5,
      })
      return sourceMessage(issue, current.after, rows, locale)
    },
  }
  if (edit && current && root) {
    actions.addFix = (issue) => {
      if (!issue.fix) return
      const added = addFixStep(workflow, current.input, issue.fix)
      edit(added.workflow, {
        text: `Added the fix step ${added.name} (${String(issue.fix.tool)}) after ${current.input}. The scores update in a moment.`,
        step: added.name,
        undo: (w) => removeFixStep(w, added.name),
        input: added.name,
        back: current.input,
      })
    }
    actions.accept = (issue, reason, by) => {
      const next = acceptIssue(workflow, root, { issue: issue.id, reason, by, date: today() })
      edit(next, {
        text: `Accepted “${issue.title.toLowerCase()}” in ${root} as expected; it no longer counts in the score.`,
        step: null,
        undo: (w) => removeAcceptance(w, [root], issue.id),
        input: current.input,
        back: current.input,
      })
    }
    actions.unaccept = (issue) => {
      edit(removeAcceptance(workflow, chain, issue.id), {
        text: `“${issue.title}” counts in the score again.`,
        step: null,
        undo: null,
        input: current.input,
        back: current.input,
      })
    }
  }

  return (
    <section className="dash-card quality" aria-label="Data quality" aria-busy={loading}>
      <header>
        <h2>Data quality</h2>
        <span className="muted">All rows, filters not applied</span>
      </header>
      {error && <p className="tile-error">Couldn’t load: {error}</p>}
      {!error && !data && (
        <p className="tile-loading">
          <span className="spinner" /> Checking the data…
        </p>
      )}
      {data && current && (
        <div className={stale ? 'q-body stale' : 'q-body'}>
          {data.inputs.length > 1 && (
            <div className="q-inputs" role="group" aria-label="Input to check">
              {data.inputs.map((input) => (
                <button
                  key={input.input}
                  type="button"
                  aria-pressed={input === current}
                  onClick={() => setChosen(input.input)}
                >
                  {input.input}
                  <span className={`q-band band-${input.after.band}`}>
                    {BANDS[input.after.band].icon} {formatScore(input.after.score, locale)}
                  </span>
                </button>
              ))}
            </div>
          )}
          {notice && (
            <div className="q-notice" role="status" aria-label="Last change">
              <span>{notice.text}</span>
              {notice.step && onReview && (
                <button type="button" onClick={() => onReview(notice.step as string)}>
                  Review on canvas
                </button>
              )}
              {notice.undo && edit && (
                <button
                  type="button"
                  onClick={() => {
                    const undo = notice.undo as (w: Workflow) => Workflow
                    onChange?.(undo(workflow))
                    setNotice(null)
                    setChosen(notice.back)
                  }}
                >
                  Undo
                </button>
              )}
              <button
                type="button"
                className="link"
                aria-label="Dismiss"
                onClick={() => setNotice(null)}
              >
                ✕
              </button>
            </div>
          )}
          {/* Disabled while a new report loads: actions would apply to the last one. */}
          <fieldset className="q-lock" disabled={stale}>
            <div className="q-top">
              <ScorePanel
                input={current}
                locale={locale}
                onReview={onReview}
                onRemove={
                  edit
                    ? (fix) => {
                        const config = workflow.steps[fix]
                        const back =
                          typeof config?.input === 'string' ? config.input : current.input
                        edit(removeFixStep(workflow, fix), {
                          text: `Removed the fix step ${fix}.`,
                          step: null,
                          undo: null,
                          input: current.input === fix ? back : current.input,
                          back: current.input,
                        })
                      }
                    : undefined
                }
              />
              <div className="q-dims">
                {current.after.dimensions.map((d) => (
                  <DimensionCard
                    key={d.name}
                    dimension={d}
                    report={current.after}
                    quality={data}
                    locale={locale}
                  />
                ))}
              </div>
            </div>
            <Unused
              accepts={current.after.unused_accepted}
              step={root ?? current.after.step}
              onRemove={
                edit
                  ? (issue) =>
                      edit(removeAcceptance(workflow, chain, issue), {
                        text: `Removed the unused acceptance ${issue}.`,
                        step: null,
                        undo: null,
                        input: current.input,
                        back: current.input,
                      })
                  : undefined
              }
            />
            <div className="q-main">
              <div className="q-heat">
                <h3>Problems per column</h3>
                <Legend />
                <div className="q-heat-scroll">
                  <Heatmap
                    report={current.after}
                    locale={locale}
                    dark={dark}
                    selected={shown?.cell ?? null}
                    onPick={(cell) => {
                      const picked = cellSelection(current, cell)
                      if (picked) setSelection(picked)
                    }}
                  />
                </div>
              </div>
              <IssueList
                report={current.after}
                locale={locale}
                actions={actions}
                onShow={(issue) => setSelection(issueSelection(current, issue))}
              />
            </div>
          </fieldset>
          {shown && (
            <AffectedRows
              selection={shown}
              workflow={workflow}
              step={step}
              locale={locale}
              onClose={() => setSelection(null)}
            />
          )}
        </div>
      )}
    </section>
  )
}

function cellSelection(input: InputQualityOut, cell: QualityCellOut): Selection | null {
  const issues = cellIssues(input.after, cell.column, cell.dimension)
  if (issues.length === 0) return null
  return {
    label: `${DIMENSION_NAMES[cell.dimension].toLowerCase()} problems in ${columnLabel(cell.column)}`,
    cell: { column: cell.column, dimension: cell.dimension },
    request: { input: input.input, before: false, issues: issues.map((i) => i.id) },
  }
}

function issueSelection(input: InputQualityOut, issue: QualityIssueOut): Selection {
  return {
    label: `${issue.title.toLowerCase()} (${issue.columns.map(columnLabel).join(', ')})`,
    cell: null,
    request: { input: input.input, before: false, issues: [issue.id] },
  }
}

function Meter({ score, label }: { score: number | null; label: string }) {
  return (
    <div
      className="q-meter"
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={score ?? undefined}
    >
      <div style={{ width: `${Math.max(0, Math.min(100, score ?? 0))}%` }} />
      <span className="q-mark" style={{ left: '70%' }} />
      <span className="q-mark" style={{ left: '90%' }} />
    </div>
  )
}

function BandLabel({ band }: { band: DimensionOut['band'] }) {
  if (!band) return <span className="q-band">Not checked</span>
  return (
    <span className={`q-band band-${band}`}>
      <span aria-hidden="true">{BANDS[band].icon}</span> {BANDS[band].label}
    </span>
  )
}

function ScorePanel({
  input,
  locale,
  onReview,
  onRemove,
}: {
  input: InputQualityOut
  locale: string
  onReview?: (step: string) => void
  onRemove?: (step: string) => void
}) {
  const { after, before } = input
  const n = (v: number) => formatValue(v, 'number', locale)
  const gain = before ? after.score - before.score : 0
  return (
    <section className={`q-score band-${after.band}`} aria-label="Quality score">
      <p className="q-score-value">
        {formatScore(after.score, locale)}
        <span className="muted"> / 100</span>
      </p>
      <Meter score={after.score} label={`Quality score of ${input.input}`} />
      <p>
        <BandLabel band={after.band} />
      </p>
      {before && (
        <p className="q-progress">
          Before the fix steps {formatScore(before.score, locale)} → now{' '}
          {formatScore(after.score, locale)}
          {gain !== 0 && ` (${gain > 0 ? '+' : '−'}${formatScore(Math.abs(gain), locale)})`}
        </p>
      )}
      {input.fixes.length > 0 && (
        <ul className="q-fixes" aria-label="Fix steps">
          {input.fixes.map((fix) => (
            <li key={fix}>
              <code>{fix}</code>
              {onReview && (
                <button type="button" className="link" onClick={() => onReview(fix)}>
                  Review
                </button>
              )}
              {onRemove && (
                <button
                  type="button"
                  className="link"
                  aria-label={`Remove the fix step ${fix}`}
                  onClick={() => onRemove(fix)}
                >
                  Remove
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      <p className="muted">
        {n(after.rows)} rows · {after.checks.length} checks · the score is the weakest area
      </p>
    </section>
  )
}

function DimensionCard({
  dimension,
  report,
  quality,
  locale,
}: {
  dimension: DimensionOut
  report: QualityReportOut
  quality: DataQualityOut
  locale: string
}) {
  const name = DIMENSION_NAMES[dimension.name]
  const worst = report.issues.find((i) => i.id === dimension.worst)
  const checks = report.checks.filter((c) => c.dimension === dimension.name)
  const n = (v: number) => formatValue(v, 'number', locale)
  const percent = dimension.checked_values
    ? (100 * dimension.affected_values) / dimension.checked_values
    : 0
  return (
    <section className="q-dim" aria-label={name}>
      <h3>{name}</h3>
      <p className="q-dim-score">
        {formatScore(dimension.score, locale)} <BandLabel band={dimension.band} />
      </p>
      <Meter score={dimension.score} label={`${name} score`} />
      <p className="q-dim-note">
        {!dimension.checked
          ? 'Nothing to check in this data.'
          : worst
            ? `Worst: ${worst.title.toLowerCase()} in ${worst.columns.map(columnLabel).join(', ')}`
            : 'No problems found.'}
      </p>
      <details className="q-how">
        <summary>How is this calculated?</summary>
        <p>{quality.explanation}</p>
        <p className="muted">{DIMENSION_QUESTIONS[dimension.name]}</p>
        {dimension.checked && (
          <p className="q-sum">
            100 − {formatScore(dimension.points, locale)} points (
            {worst
              ? `worst problem: ${SEVERITY_NAMES[worst.severity].toLowerCase()} severity`
              : 'no problem'}
            ) − {formatScore(percent, locale)} ({n(dimension.affected_values)} of{' '}
            {n(dimension.checked_values)} checked values have a problem) ={' '}
            <strong>{formatScore(dimension.score, locale)}</strong>
          </p>
        )}
        <p className="muted">
          Points per severity: high {quality.points.high}, medium {quality.points.medium}, low{' '}
          {quality.points.low}. Good from {quality.bands.good}, needs attention from{' '}
          {quality.bands.attention}.
        </p>
        {checks.length > 0 && (
          <ul className="q-checks">
            {checks.map((check) => (
              <li key={check.id}>
                <span className={`q-check q-check-${check.status}`} aria-hidden="true">
                  {check.status === 'issue' ? '!' : check.status === 'passed' ? '✓' : '–'}
                </span>
                {check.title} in {check.columns.map(columnLabel).join(', ')}:{' '}
                {check.status === 'passed'
                  ? 'passed'
                  : check.status === 'issue'
                    ? `${n(check.affected)} rows`
                    : `not reported${check.note ? ` (${check.note})` : ''}`}
              </li>
            ))}
          </ul>
        )}
      </details>
    </section>
  )
}

function Legend() {
  return (
    <p className="q-legend" aria-label="Legend">
      <span className="muted">Worst severity:</span>
      <span className="q-swatch none">none</span>
      <span className="q-swatch low">low</span>
      <span className="q-swatch medium">medium</span>
      <span className="q-swatch high">high</span>
      <span className="muted">· % = rows with a problem · – = not checked</span>
    </p>
  )
}

function Unused({
  accepts,
  step,
  onRemove,
}: {
  accepts: AcceptOut[]
  step: string
  onRemove?: (issue: string) => void
}) {
  if (accepts.length === 0) return null
  return (
    <div className="q-warning" role="status" aria-label="Unused acceptances">
      <strong>
        ⚠ {accepts.length === 1 ? 'An acceptance' : `${accepts.length} acceptances`} in {step} no
        longer {accepts.length === 1 ? 'matches' : 'match'} any check
      </strong>{' '}
      (the column may have been renamed or removed):
      <ul>
        {accepts.map((a) => (
          <li key={a.issue}>
            <code>{a.issue}</code> — “{a.reason}”
            {onRemove && (
              <button
                type="button"
                className="link"
                aria-label={`Remove the acceptance of ${a.issue}`}
                onClick={() => onRemove(a.issue)}
              >
                Remove
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}

function IssueList({
  report,
  locale,
  actions,
  onShow,
}: {
  report: QualityReportOut
  locale: string
  actions: IssueActions
  onShow: (issue: QualityIssueOut) => void
}) {
  const issues = sortedIssues(report)
  const n = (v: number) => formatValue(v, 'number', locale)
  return (
    <div className="q-issues">
      <h3>
        Issues <span className="muted">by impact (rows × severity)</span>
      </h3>
      {issues.length === 0 && <p className="muted">No problems found. ✓</p>}
      <ul>
        {issues.map((issue) => (
          <li
            key={issue.id}
            className={issue.accepted ? 'q-issue accepted' : 'q-issue'}
            aria-label={`${issue.title} (${issue.columns.map(columnLabel).join(', ')})`}
          >
            <div className="q-issue-head">
              <span className={`q-sev q-sev-${issue.severity}`}>
                {SEVERITY_NAMES[issue.severity]}
              </span>
              <strong>{issue.title}</strong>
              <code>{issue.columns.map(columnLabel).join(', ')}</code>
              <span className="muted">
                {n(issue.affected)} rows ({shareText(issue.share, issue.affected, locale)})
              </span>
            </div>
            <p>{issue.explanation}</p>
            {issue.accepted && (
              <p className="q-accepted">
                Accepted as expected: “{issue.accepted.reason}”
                {issue.accepted.by && ` — ${issue.accepted.by}`}
                {issue.accepted.date && `, ${issue.accepted.date}`}. Not counted in the score.
              </p>
            )}
            <details className="q-fix">
              <summary>How to fix</summary>
              <p>
                <strong>In the workflow:</strong> {issue.fix_note}
              </p>
              <p>
                <strong>At the source:</strong> {issue.source_advice}
              </p>
            </details>
            <div className="q-actions">
              <button type="button" onClick={() => onShow(issue)}>
                Show rows
              </button>
              {actions.addFix && issue.fix && !issue.accepted && (
                <button
                  type="button"
                  className="primary"
                  title={issue.fix_note}
                  onClick={() => actions.addFix?.(issue)}
                >
                  Add fix step
                </button>
              )}
              <CopyButton issue={issue} copy={actions.copy} />
              {actions.unaccept && issue.accepted && (
                <button type="button" onClick={() => actions.unaccept?.(issue)}>
                  Count it again
                </button>
              )}
            </div>
            {actions.accept && !issue.accepted && (
              <AcceptForm issue={issue} accept={actions.accept} />
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}

function AffectedRows({
  selection,
  workflow,
  step,
  locale,
  onClose,
}: {
  selection: Selection
  workflow: Workflow
  step: string
  locale: string
  onClose: () => void
}) {
  const { rows, loading, error } = useQualityRows(selection.request, workflow, step)
  const n = (v: number) => formatValue(v, 'number', locale)
  return (
    <section className="q-rows" aria-label="Affected rows">
      <header>
        <h3>
          Rows with {selection.label}
          {rows &&
            ` · ${n(rows.row_count)} rows${rows.truncated ? `, first ${n(ROW_LIMIT)} shown` : ''}`}
        </h3>
        <button type="button" className="link" onClick={onClose}>
          Close
        </button>
      </header>
      {error && <p className="tile-error">Couldn’t load: {error}</p>}
      {loading && (
        <p className="tile-loading">
          <span className="spinner" /> Loading…
        </p>
      )}
      {rows && <DataGrid result={asResult(rows)} />}
    </section>
  )
}

function asResult(rows: NonNullable<ReturnType<typeof useQualityRows>['rows']>): ResultOut {
  return { sql: '', profile: [], warnings: [], error: null, ...rows }
}

/** "Copy for the data owner": fetches a few example rows, then copies the message. If the
 * clipboard refuses, the message is shown to copy by hand. */
function CopyButton({
  issue,
  copy,
}: {
  issue: QualityIssueOut
  copy: (issue: QualityIssueOut) => Promise<string>
}) {
  const [state, setState] = useState<
    | { kind: 'idle' }
    | { kind: 'busy' }
    | { kind: 'done' }
    | { kind: 'manual'; text: string; why: string }
  >({ kind: 'idle' })
  const run = async () => {
    setState({ kind: 'busy' })
    let text = ''
    try {
      text = await copy(issue)
      await navigator.clipboard.writeText(text)
      setState({ kind: 'done' })
    } catch (error) {
      const why = error instanceof ApiError ? error.message : 'the browser didn’t allow copying'
      if (text) setState({ kind: 'manual', text, why })
      else setState({ kind: 'manual', text: issue.source_advice, why })
    }
  }
  return (
    <>
      <button type="button" onClick={() => void run()} disabled={state.kind === 'busy'}>
        {state.kind === 'done' ? 'Copied ✓' : 'Copy for the data owner'}
      </button>
      {state.kind === 'manual' && (
        <div className="q-manual">
          <p className="muted">Couldn’t copy ({state.why}). Select the text and copy it:</p>
          <textarea readOnly value={state.text} rows={6} aria-label="Message for the data owner" />
        </div>
      )}
    </>
  )
}

function rememberedName(): string {
  try {
    return localStorage.getItem(NAME_KEY) ?? ''
  } catch {
    return ''
  }
}

/** "Accept as expected": asks why (required) and who (remembered). */
function AcceptForm({
  issue,
  accept,
}: {
  issue: QualityIssueOut
  accept: (issue: QualityIssueOut, reason: string, by: string) => void
}) {
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')
  const [by, setBy] = useState(rememberedName)
  if (!open)
    return (
      <button type="button" className="link q-accept-open" onClick={() => setOpen(true)}>
        Accept as expected…
      </button>
    )
  const save = () => {
    if (!reason.trim()) return
    try {
      localStorage.setItem(NAME_KEY, by.trim())
    } catch {
      // Storage off: the name is just not remembered.
    }
    accept(issue, reason.trim(), by.trim())
    setOpen(false)
  }
  return (
    <form
      className="q-accept"
      aria-label={`Accept ${issue.title.toLowerCase()} as expected`}
      onSubmit={(e) => {
        e.preventDefault()
        save()
      }}
    >
      <label>
        Why is this expected?
        <input
          value={reason}
          required
          autoFocus
          placeholder="e.g. Region is optional for web customers"
          onChange={(e) => setReason(e.target.value)}
        />
      </label>
      <label>
        Your name
        <input value={by} onChange={(e) => setBy(e.target.value)} />
      </label>
      <div className="q-actions">
        <button type="submit" className="primary" disabled={!reason.trim()}>
          Accept
        </button>
        <button type="button" onClick={() => setOpen(false)}>
          Cancel
        </button>
      </div>
      <p className="muted">
        Written in the workflow (<code>quality.accept</code>) with today’s date; it no longer counts
        in the score. Save the workflow to keep it.
      </p>
    </form>
  )
}
