// The data-quality section of the dashboard: per input a score (overall and per area, each
// explained on request), a heat map of problems per column and area, the issues by impact,
// and the rows behind an issue or a heat-map cell. All rows, the dashboard's filters don't
// apply. Data from POST /api/quality (useQuality.ts).

import { useState } from 'react'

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
  SEVERITY_NAMES,
  shareText,
  sortedIssues,
} from './quality.ts'
import { useQuality, useQualityRows, ROW_LIMIT } from './useQuality.ts'
import type { Workflow } from './workflow.ts'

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
}

export function QualitySection({ workflow, step, locale, dark }: QualitySectionProps) {
  const { data, stale, loading, error } = useQuality(workflow, step)
  const [chosen, setChosen] = useState<string | null>(null)
  const [selection, setSelection] = useState<Selection | null>(null)
  const current = data?.inputs.find((i) => i.input === chosen) ?? data?.inputs[0] ?? null
  const shown = selection && current && selection.request.input === current.input ? selection : null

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
          <div className="q-top">
            <ScorePanel input={current} locale={locale} />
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
          <Unused accepts={current.after.unused_accepted} step={current.after.step} />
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
              onShow={(issue) => setSelection(issueSelection(current, issue))}
            />
          </div>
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

function ScorePanel({ input, locale }: { input: InputQualityOut; locale: string }) {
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

function Unused({ accepts, step }: { accepts: AcceptOut[]; step: string }) {
  if (accepts.length === 0) return null
  return (
    <div className="q-warning" role="status">
      <strong>
        ⚠ {accepts.length === 1 ? 'An acceptance' : `${accepts.length} acceptances`} in {step} no
        longer {accepts.length === 1 ? 'matches' : 'match'} any check
      </strong>{' '}
      (the column may have been renamed or removed):
      <ul>
        {accepts.map((a) => (
          <li key={a.issue}>
            <code>{a.issue}</code> — “{a.reason}”
          </li>
        ))}
      </ul>
    </div>
  )
}

function IssueList({
  report,
  locale,
  onShow,
}: {
  report: QualityReportOut
  locale: string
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
            aria-label={issue.title}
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
            </div>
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
