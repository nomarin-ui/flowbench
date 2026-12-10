// Data quality in the dashboard: names, which issues a heat-map cell stands for, and the
// heat map's ECharts options (kept apart from QualitySection.tsx, which only exports
// components).
//
// The heat map has a row per column and a column per dimension. A cell is coloured by the
// severity of its worst problem on one ordinal blue ramp (validated with the data-viz palette
// validator for light and dark), and always shows the % of rows affected as text, so colour
// is never the only cue.

import type { EChartsCoreOption } from 'echarts/core'

import type {
  Band,
  Dimension,
  InputQualityOut,
  QualityCellOut,
  QualityIssueOut,
  QualityReportOut,
  QualityRowsOut,
  Severity,
} from './api.ts'
import { digits, formatValue } from './numbers.ts'

/**
 * The input to show for the one the user chose. Right after adding, undoing or removing a fix
 * step, `chosen` is a name the last report (still shown while the new one loads) doesn't have
 * yet, or no longer has: then the input of the same fix chain, so the section doesn't jump to
 * another input. `rootOf` gives the step a chain fixes, in the current workflow.
 */
export function pickInput(
  inputs: InputQualityOut[],
  chosen: string | null,
  rootOf: (ref: string) => string,
): InputQualityOut | null {
  const exact = inputs.find((i) => i.input === chosen)
  if (exact || chosen === null) return exact ?? inputs[0] ?? null
  const root = rootOf(chosen)
  const sameChain = inputs.find((i) => {
    const chain = [i.input, i.before?.step, ...i.fixes]
    return chain.includes(chosen) || chain.includes(root)
  })
  return sameChain ?? inputs[0] ?? null
}

export const ALL_COLUMNS = '*'
export const DIMENSIONS: Dimension[] = ['completeness', 'uniqueness', 'validity', 'consistency']

export const DIMENSION_NAMES: Record<Dimension, string> = {
  completeness: 'Completeness',
  uniqueness: 'Uniqueness',
  validity: 'Validity',
  consistency: 'Consistency',
}

export const DIMENSION_QUESTIONS: Record<Dimension, string> = {
  completeness: 'Is every value filled in?',
  uniqueness: 'Is every row and id there once?',
  validity: 'Are the values possible?',
  consistency: 'Do the values agree with each other?',
}

/** A band is shown as icon + label, never by colour alone. */
export const BANDS: Record<Band, { label: string; icon: string }> = {
  good: { label: 'Good', icon: '✓' },
  attention: { label: 'Needs attention', icon: '!' },
  poor: { label: 'Poor', icon: '✕' },
}

export const SEVERITY_NAMES: Record<Severity, string> = {
  high: 'High',
  medium: 'Medium',
  low: 'Low',
}

export function columnLabel(column: string): string {
  return column === ALL_COLUMNS ? '(whole row)' : column
}

export function formatScore(score: number | null | undefined, locale: string): string {
  return score === null || score === undefined ? '–' : digits(score, 1, locale, true)
}

/** The share of rows as a percentage; a tiny share that isn't zero shows as "<0,1%". */
export function shareText(share: number, affected: number, locale: string): string {
  if (affected > 0 && share < 0.001) return `<${formatValue(0.001, 'percent', locale)}`
  return formatValue(share, 'percent', locale)
}

/** The issues a heat-map cell stands for: the counted ones, or (if none) the accepted ones. */
export function cellIssues(
  report: QualityReportOut,
  column: string,
  dimension: Dimension,
): QualityIssueOut[] {
  const mine = report.issues.filter((i) => i.dimension === dimension && i.columns.includes(column))
  const counted = mine.filter((i) => !i.accepted)
  return counted.length > 0 ? counted : mine
}

/** Issues by impact (rows × severity weight), the accepted ones last. */
export function sortedIssues(report: QualityReportOut): QualityIssueOut[] {
  return [...report.issues].sort(
    (a, b) => Number(Boolean(a.accepted)) - Number(Boolean(b.accepted)) || b.impact - a.impact,
  )
}

// One ordinal ramp per mode (blue 250/500/650 on light, 600/400/200 on dark: the step nearest
// the surface clears 2:1, adjacent steps differ visibly). Text on every fill is ≥ 4.5:1.
export const HEAT = {
  light: {
    surface: '#ffffff',
    none: '#f1f3f6',
    text: '#1f2933',
    muted: '#6b7684',
    line: '#dde2e8',
    fill: { low: '#84b9f3', medium: '#2370cd', high: '#0f4a96' },
    ink: { low: '#1f2933', medium: '#ffffff', high: '#ffffff' },
  },
  dark: {
    surface: '#191919',
    none: '#232629',
    text: '#efefef',
    muted: '#9c9c9c',
    line: '#33373d',
    fill: { low: '#1757ac', medium: '#338ced', high: '#9dc8f7' },
    ink: { low: '#ffffff', medium: '#191919', high: '#191919' },
  },
}

/** Heat-map levels: 0 not checked, 1 no problem, then the severities. */
const LEVELS = ['unchecked', 'none', 'low', 'medium', 'high']

export const ROW_HEIGHT = 28
const FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'

/** The heat map's columns, top to bottom (whole-row checks last). */
export function heatColumns(report: QualityReportOut): string[] {
  const seen: string[] = []
  for (const cell of report.cells) if (!seen.includes(cell.column)) seen.push(cell.column)
  return seen
}

/** The text in a cell: "–" not checked, "accepted", or the % of rows with a problem. */
export function cellText(cell: QualityCellOut, locale: string): string {
  if (!cell.checked) return '–'
  if (cell.affected === 0 && cell.accepted) return 'accepted'
  return shareText(cell.share, cell.affected, locale)
}

export function cellTooltip(cell: QualityCellOut, rows: number, locale: string): string {
  const where = `${columnLabel(cell.column)} · ${DIMENSION_NAMES[cell.dimension]}`
  if (!cell.checked) return `${where}: not checked (no check applies to this column)`
  if (cell.affected === 0)
    return `${where}: ${cell.accepted ? 'only accepted problems' : 'no problems found'}`
  const n = (v: number) => formatValue(v, 'number', locale)
  return (
    `${where}: ${n(cell.affected)} of ${n(rows)} rows (${shareText(cell.share, cell.affected, locale)})` +
    ` have a problem · severity ${SEVERITY_NAMES[cell.severity ?? 'low'].toLowerCase()}`
  )
}

export function heatHeight(report: QualityReportOut): number {
  return heatColumns(report).length * ROW_HEIGHT + 40
}

export function heatmapOption(
  report: QualityReportOut,
  locale: string,
  dark: boolean,
  selected: { column: string; dimension: Dimension } | null = null,
): EChartsCoreOption {
  const theme = HEAT[dark ? 'dark' : 'light']
  const columns = heatColumns(report)
  const data = report.cells.map((cell) => {
    const severity = cell.affected > 0 ? cell.severity : null
    const level = !cell.checked ? 0 : severity ? LEVELS.indexOf(severity) : 1
    const isSelected =
      selected !== null && selected.column === cell.column && selected.dimension === cell.dimension
    return {
      value: [DIMENSIONS.indexOf(cell.dimension), columns.indexOf(cell.column), level],
      itemStyle: {
        borderColor: isSelected ? theme.text : theme.surface,
        borderWidth: isSelected ? 3 : 2,
        borderRadius: 4,
      },
      label: {
        color: !cell.checked ? theme.muted : severity ? theme.ink[severity] : theme.text,
        fontStyle: cell.accepted && !severity ? 'italic' : 'normal',
        fontWeight: severity ? 600 : 400,
      },
      cursor: cell.affected > 0 || cell.accepted ? 'pointer' : 'default',
    }
  })
  const texts = report.cells.map((cell) => cellText(cell, locale))
  const tooltips = report.cells.map((cell) => cellTooltip(cell, report.rows, locale))
  const axisText = { color: theme.muted, fontFamily: FONT, fontSize: 12 }
  return {
    animation: false,
    grid: { left: 8, right: 8, top: 28, bottom: 4, containLabel: true },
    tooltip: {
      trigger: 'item',
      backgroundColor: theme.surface,
      borderColor: theme.line,
      textStyle: { color: theme.text, fontFamily: FONT, fontSize: 12 },
      formatter: ({ dataIndex }: { dataIndex: number }) => escapeHtml(tooltips[dataIndex]),
    },
    xAxis: {
      type: 'category',
      position: 'top',
      data: DIMENSIONS.map((d) => DIMENSION_NAMES[d]),
      axisLabel: { ...axisText, color: theme.text },
      axisLine: { show: false },
      axisTick: { show: false },
      splitArea: { show: false },
    },
    yAxis: {
      type: 'category',
      inverse: true,
      data: columns.map(columnLabel),
      axisLabel: { ...axisText, color: theme.text, width: 140, overflow: 'truncate' },
      axisLine: { show: false },
      axisTick: { show: false },
    },
    // ECharts colours heat-map cells through a visual map: one piece per level, not shown (the
    // section has its own legend).
    visualMap: {
      type: 'piecewise',
      show: false,
      dimension: 2,
      pieces: [theme.surface, theme.none, theme.fill.low, theme.fill.medium, theme.fill.high].map(
        (color, value) => ({ value, color }),
      ),
    },
    series: [
      {
        type: 'heatmap',
        data,
        label: {
          show: true,
          fontFamily: FONT,
          fontSize: 12,
          formatter: ({ dataIndex }: { dataIndex: number }) => texts[dataIndex],
        },
        emphasis: { disabled: true },
      },
    ],
  }
}

function escapeHtml(text: string): string {
  return text.replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c] as string,
  )
}

/** Today as YYYY-MM-DD, in local time (for `quality.accept` dates). */
export function today(now: Date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}

function plainValue(value: unknown): string {
  if (value === null || value === undefined) return '(empty)'
  if (typeof value === 'string') return value === '' ? "''" : value
  return String(value)
}

/** A short message for whoever owns the data: what is wrong, what to do, a few example rows. */
export function sourceMessage(
  issue: QualityIssueOut,
  report: QualityReportOut,
  rows: QualityRowsOut,
  locale: string,
): string {
  const n = (v: number) => formatValue(v, 'number', locale)
  const where = issue.columns.map(columnLabel).join(', ')
  const examples = rows.rows.map(
    (row) => '- ' + rows.columns.map((c, i) => `${c.name}: ${plainValue(row[i])}`).join(', '),
  )
  return [
    `Data quality: ${issue.title.toLowerCase()} in ${report.source} (${where})`,
    '',
    issue.explanation,
    '',
    `What to do: ${issue.source_advice}`,
    '',
    `Examples (${n(rows.rows.length)} of ${n(rows.row_count)} rows):`,
    ...examples,
  ].join('\n')
}
