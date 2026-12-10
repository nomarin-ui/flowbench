// ECharts options for one dashboard chart (kept apart from Chart.tsx, which only exports the
// component). Every chart shows one measure, so one series colour and no legend.
//
// Bars run horizontally (category labels stay readable), largest first, at most 24 px thick,
// rounded at the value end, with the value at the end of each bar. Lines are 2 px with a
// crosshair tooltip. Grid lines are faint 1 px hairlines.

import type { EChartsCoreOption } from 'echarts/core'

import type { ChartOut } from './api.ts'
import { xLabel, type Period } from './dashboard.ts'
import { formatValue } from './numbers.ts'

// One series colour per mode, checked with the data-viz palette validator (lightness, chroma
// and contrast against the card surface: #ffffff light, #191919 dark).
export const THEMES = {
  light: {
    series: '#257de0',
    text: '#1f2933',
    muted: '#6b7684',
    grid: '#e6e9ee',
    surface: '#ffffff',
  },
  dark: {
    series: '#338ced',
    text: '#efefef',
    muted: '#9c9c9c',
    grid: '#33373d',
    surface: '#191919',
  },
}
const FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'

export function chartOption(
  chart: ChartOut,
  period: Period | null,
  selected: unknown[],
  locale: string = 'nl-NL',
  dark = false,
): EChartsCoreOption {
  const {
    series: SERIES,
    text: TEXT,
    muted: MUTED,
    grid: GRID,
    surface,
  } = THEMES[dark ? 'dark' : 'light']
  const short = (v: unknown) => formatValue(v, chart.format, locale, true)
  const datePeriod = chart.x_type === 'date' || chart.x_type === 'timestamp' ? period : null
  const labels = chart.points.map(([x]) => xLabel(x, datePeriod ?? 'month'))
  const axisText = { color: MUTED, fontFamily: FONT, fontSize: 11 }
  const valueAxis = {
    type: 'value' as const,
    axisLabel: { ...axisText, formatter: (v: number) => short(v) },
    splitLine: { lineStyle: { color: GRID, width: 1 } },
  }
  const tooltip = {
    backgroundColor: surface,
    borderColor: GRID,
    textStyle: { color: TEXT, fontFamily: FONT, fontSize: 12 },
    valueFormatter: (v: unknown) => formatValue(v, chart.format, locale),
  }
  if (chart.type === 'line') {
    return {
      animation: false,
      grid: { left: 8, right: 16, top: 16, bottom: 8, containLabel: true },
      tooltip: { ...tooltip, trigger: 'axis', axisPointer: { type: 'line' } },
      xAxis: {
        type: 'category',
        data: labels,
        boundaryGap: false,
        axisLabel: axisText,
        axisLine: { lineStyle: { color: GRID } },
        axisTick: { show: false },
      },
      yAxis: valueAxis,
      series: [
        {
          type: 'line',
          name: chart.label,
          data: chart.points.map(([, y]) => y),
          lineStyle: { width: 2, color: SERIES },
          itemStyle: { color: SERIES },
          symbol: 'circle',
          symbolSize: 8,
          showSymbol: chart.points.length <= 1,
        },
      ],
    }
  }
  const filtering = selected.length > 0
  // A filtered bar is brighter *and* marked ✓ in its label: colour is never the only cue.
  const barLabels = chart.points.map(([x], i) =>
    filtering && selected.includes(x) ? `✓ ${labels[i]}` : labels[i],
  )
  return {
    animation: false,
    grid: { left: 8, right: 56, top: 8, bottom: 8, containLabel: true },
    tooltip: { ...tooltip, trigger: 'item' },
    xAxis: { ...valueAxis, axisLabel: { ...valueAxis.axisLabel, show: false } },
    yAxis: {
      type: 'category',
      data: barLabels,
      inverse: true, // largest on top
      axisLabel: { ...axisText, color: TEXT, width: 120, overflow: 'truncate' },
      axisLine: { lineStyle: { color: GRID } },
      axisTick: { show: false },
    },
    series: [
      {
        type: 'bar',
        name: chart.label,
        barMaxWidth: 24,
        data: chart.points.map(([x, y]) => ({
          value: y,
          itemStyle: {
            color: SERIES,
            borderRadius: [0, 4, 4, 0],
            opacity: filtering && !selected.includes(x) ? 0.35 : 1,
          },
        })),
        label: {
          show: true,
          position: 'right',
          color: TEXT,
          fontFamily: FONT,
          fontSize: 11,
          formatter: ({ value }: { value: unknown }) => short(value),
        },
        cursor: 'pointer',
      },
    ],
  }
}
