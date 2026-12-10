// The Dashboard screen: filters, KPI tiles, charts, highlights, data quality and the detail
// table of one dashboard step. Every tile has its own loading, empty and error state.

import { useState, type ReactNode } from 'react'

import type { ChartOut, DashboardOut, KpiOut, ResultOut } from './api.ts'
import { Chart } from './Chart.tsx'
import {
  clearColumn,
  hasFilters,
  NO_FILTERS,
  toggleValue,
  xLabel,
  type DashboardFilters,
  type Period,
} from './dashboard.ts'
import { DataGrid } from './DataGrid.tsx'
import { formatChange, formatValue } from './numbers.ts'
import { useDarkMode } from './useDarkMode.ts'
import { useDashboard } from './useDashboard.ts'
import type { Workflow } from './workflow.ts'

const NO_DATA = 'No data for this filter'
const RULE_NAMES: Record<string, string> = {
  top: 'Top',
  bottom: 'Bottom',
  mover: 'Mover',
  stand_out: 'Stands out',
}

interface DashboardProps {
  workflow: Workflow
  step: string
  dashboards: string[]
  onStep: (step: string) => void
}

export function Dashboard({ workflow, step, dashboards, onStep }: DashboardProps) {
  const dark = useDarkMode()
  const [filters, setFilters] = useState<DashboardFilters>(NO_FILTERS)
  const { data, stale, loading, error, overview } = useDashboard(workflow, step, filters)
  const locale = data?.locale ?? 'nl-NL'
  const period = (data?.period?.period ?? dateFormatPeriod(workflow, step)) as Period
  const title = data?.title ?? (workflow.steps[step]?.title as string | undefined) ?? step

  return (
    <main className={`dashboard${dark ? ' dark' : ''}`} aria-label="Dashboard" aria-busy={loading}>
      <header className="dash-header">
        <div>
          <h1>{title}</h1>
          <p className="muted">
            {data ? `From ${data.inputs.join(', ')}` : `Dashboard step ${step}`}
            {data?.period &&
              ` · changes: latest complete ${data.period.period} (${data.period.label}) vs ${data.period.previous_label}`}
          </p>
        </div>
        {dashboards.length > 1 && (
          <select aria-label="Dashboard" value={step} onChange={(e) => onStep(e.target.value)}>
            {dashboards.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        )}
        {loading && <span className="spinner" aria-label="Loading" />}
      </header>

      <FilterBar overview={overview} filters={filters} onChange={setFilters} />

      {error && (
        <p className="dash-error" role="alert">
          The dashboard couldn’t be loaded: {error}
        </p>
      )}

      <div className={stale ? 'dash-body stale' : 'dash-body'}>
        {kpiCount(workflow, step) > 0 && (
          <section className="kpi-grid" aria-label="KPI tiles">
            {Array.from({ length: kpiCount(workflow, step) }, (_, i) => (
              <KpiTile key={i} kpi={data?.kpis[i]} data={data} error={error} locale={locale} />
            ))}
          </section>
        )}

        {chartCount(workflow, step) > 0 && (
          <section className="chart-grid" aria-label="Charts">
            {Array.from({ length: chartCount(workflow, step) }, (_, i) => {
              const chart = data?.charts[i]
              return (
                <Card
                  key={i}
                  title={chart ? `${chart.label} by ${chart.x}` : 'Chart'}
                  note={barNote(chart, locale)}
                  className="chart-card"
                >
                  <TileState
                    loading={!chart && !error}
                    error={chart?.error ?? (chart ? null : error)}
                    empty={chart !== undefined && chart.points.length === 0}
                  >
                    {chart && (
                      <Chart
                        chart={chart}
                        period={period}
                        locale={locale}
                        dark={dark}
                        selected={filters.values[chart.x] ?? []}
                        onPick={
                          chart.type === 'bar'
                            ? (value) => setFilters((f) => toggleValue(f, chart.x, value))
                            : undefined
                        }
                      />
                    )}
                  </TileState>
                </Card>
              )
            })}
          </section>
        )}

        <div className="dash-row">
          <Card title="Highlights" className="highlights">
            <TileState
              loading={!data && !error}
              error={data ? null : error}
              empty={data !== null && data.highlights.length === 0}
              emptyText="Nothing stands out for this filter."
            >
              <ul>
                {data?.highlights.map((h, i) => (
                  <li key={i}>
                    <span className={`rule rule-${h.rule}`}>{RULE_NAMES[h.rule] ?? h.rule}</span>
                    <span>{h.text}</span>
                    <details className="why">
                      <summary>Why?</summary>
                      {h.why}
                    </details>
                  </li>
                ))}
              </ul>
            </TileState>
          </Card>
          <Card title="Data quality" note="All rows, filters not applied" className="quality">
            <TileState loading={!overview && !error} error={overview ? null : error} empty={false}>
              {overview && <Quality data={overview} locale={locale} />}
            </TileState>
          </Card>
        </div>

        {workflow.steps[step]?.table !== undefined && (
          <Card
            title="Rows"
            note={
              data?.table && !data.table.error
                ? `${formatValue(data.table.row_count, 'number', locale)} rows${data.table.truncated ? `, first ${formatValue(data.table.rows.length, 'number', locale)} shown` : ''}`
                : undefined
            }
            className="table-card"
          >
            <TileState
              loading={!data && !error}
              error={data ? (data.table?.error ?? null) : error}
              empty={data?.table !== null && data?.table?.row_count === 0}
            >
              {data?.table && <DataGrid result={asResult(data.table)} />}
            </TileState>
          </Card>
        )}
      </div>
    </main>
  )
}

function kpiCount(workflow: Workflow, step: string): number {
  const kpis = workflow.steps[step]?.kpis
  return Array.isArray(kpis) ? kpis.length : 0
}

function chartCount(workflow: Workflow, step: string): number {
  const charts = workflow.steps[step]?.charts
  return Array.isArray(charts) ? charts.length : 0
}

function dateFormatPeriod(workflow: Workflow, step: string): string {
  const date = workflow.steps[step]?.date as { period?: string } | undefined
  return date?.period ?? 'month'
}

function barNote(chart: ChartOut | undefined, locale: string): string | undefined {
  if (!chart || chart.type !== 'bar' || chart.total_categories === null) return undefined
  const shown = chart.points.length
  const hint = 'click a bar to filter'
  if (chart.total_categories > shown)
    return `Top ${shown} of ${formatValue(chart.total_categories, 'number', locale)} · ${hint}`
  return hint
}

function asResult(table: NonNullable<DashboardOut['table']>): ResultOut {
  return { sql: '', profile: [], warnings: [], error: null, ...table }
}

function Card({
  title,
  note,
  className = '',
  children,
}: {
  title: string
  note?: string
  className?: string
  children: ReactNode
}) {
  return (
    <section className={`dash-card ${className}`} aria-label={title}>
      <header>
        <h2>{title}</h2>
        {note && <span className="muted">{note}</span>}
      </header>
      {children}
    </section>
  )
}

/** A tile's body, or what to show instead: loading, an error, or "No data for this filter". */
function TileState({
  loading,
  error,
  empty,
  emptyText = NO_DATA,
  children,
}: {
  loading: boolean
  error: string | null | undefined
  empty: boolean
  emptyText?: string
  children: ReactNode
}) {
  if (error) return <p className="tile-error">Couldn’t load: {error}</p>
  if (loading)
    return (
      <p className="tile-loading">
        <span className="spinner" /> Loading…
      </p>
    )
  if (empty) return <p className="tile-empty">{emptyText}</p>
  return <>{children}</>
}

function KpiTile({
  kpi,
  data,
  error,
  locale,
}: {
  kpi: KpiOut | undefined
  data: DashboardOut | null
  error: string | null
  locale: string
}) {
  const period = data?.period
  return (
    <section className="kpi" aria-label={kpi?.label ?? 'KPI'}>
      <h2>{kpi?.label ?? '…'}</h2>
      <TileState
        loading={!kpi && !error}
        error={kpi?.error ?? (kpi ? null : error)}
        empty={kpi !== undefined && (kpi.value === null || kpi.value === undefined)}
      >
        {kpi && (
          <>
            <p className="kpi-value" title={formatValue(kpi.value, kpi.format, locale)}>
              {formatValue(kpi.value, kpi.format, locale, true)}
            </p>
            {period && kpi.current !== null && kpi.current !== undefined && (
              <p className="kpi-period">
                {period.label}: {formatValue(kpi.current, kpi.format, locale, true)}
                <span className="kpi-change">
                  {kpi.change === null
                    ? ` · no ${period.previous_label} to compare`
                    : ` · ${kpi.change > 0 ? '▲' : kpi.change < 0 ? '▼' : '='} ${formatChange(kpi.change, locale)} vs ${period.previous_label}`}
                </span>
              </p>
            )}
          </>
        )}
      </TileState>
    </section>
  )
}

function FilterBar({
  overview,
  filters,
  onChange,
}: {
  overview: DashboardOut | null
  filters: DashboardFilters
  onChange: (filters: DashboardFilters) => void
}) {
  const options = overview?.filter_options ?? []
  const range = overview?.date_range
  const chips = Object.entries(filters.values)
  if (options.length === 0 && !range && chips.length === 0) return null
  return (
    <section className="filter-bar" aria-label="Filters">
      {range && (
        <>
          <label>
            From
            <input
              type="date"
              value={filters.dateFrom ?? ''}
              min={range[0]}
              max={range[1]}
              onChange={(e) => onChange({ ...filters, dateFrom: e.target.value || null })}
            />
          </label>
          <label>
            To
            <input
              type="date"
              value={filters.dateTo ?? ''}
              min={range[0]}
              max={range[1]}
              onChange={(e) => onChange({ ...filters, dateTo: e.target.value || null })}
            />
          </label>
        </>
      )}
      {options.map((option) => {
        const chosen = filters.values[option.column] ?? []
        return (
          <details key={option.column} className="filter-menu">
            <summary>
              {option.column}:{' '}
              {chosen.length === 0 ? 'all' : chosen.map((v) => xLabel(v, null)).join(', ')}
            </summary>
            <div className="filter-options">
              {option.values.map((value) => (
                <label key={String(value)}>
                  <input
                    type="checkbox"
                    checked={chosen.includes(value)}
                    onChange={() => onChange(toggleValue(filters, option.column, value))}
                  />
                  {xLabel(value, null)}
                </label>
              ))}
              {option.more && <p className="muted">Only the first 200 values are listed.</p>}
            </div>
          </details>
        )
      })}
      {chips.map(([column, values]) => (
        <span key={column} className="chip">
          {column} = {values.map((v) => xLabel(v, null)).join(' or ')}
          <button
            type="button"
            aria-label={`Remove the ${column} filter`}
            onClick={() => onChange(clearColumn(filters, column))}
          >
            ✕
          </button>
        </span>
      ))}
      {hasFilters(filters) && (
        <button type="button" className="link" onClick={() => onChange(NO_FILTERS)}>
          Clear filters
        </button>
      )}
      {(filters.dateFrom || filters.dateTo) && (
        <span className="muted">
          {filters.dateFrom ?? '…'} – {filters.dateTo ?? '…'}
        </span>
      )}
    </section>
  )
}

function Quality({ data, locale }: { data: DashboardOut; locale: string }) {
  return (
    <div className="quality-list">
      {data.quality.map((report) => {
        const flagged = report.columns.filter((c) => c.empty > 0 || c.problems.length > 0)
        return (
          <div key={report.source}>
            <h3>
              {report.source}{' '}
              <span className="muted">
                {formatValue(report.row_count, 'number', locale)} rows ·{' '}
                {report.duplicate_rows === 0
                  ? 'no duplicate rows'
                  : `${formatValue(report.duplicate_rows, 'number', locale)} duplicate rows`}
              </span>
            </h3>
            {flagged.length === 0 ? (
              <p className="muted">No problems found.</p>
            ) : (
              <ul>
                {flagged.map((c) => (
                  <li key={c.column}>
                    <code>{c.column}</code>
                    <ul>
                      {c.empty > 0 && (
                        <li>
                          {formatValue(c.empty, 'number', locale)} empty (
                          {formatValue(c.empty / report.row_count, 'percent', locale)})
                        </li>
                      )}
                      {c.problems.map((p, i) => (
                        <li key={i}>{p}</li>
                      ))}
                    </ul>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )
      })}
    </div>
  )
}
