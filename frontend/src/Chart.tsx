// One dashboard chart, drawn with ECharts (SVG renderer: sharp at any zoom, and testable in
// jsdom). Every chart shows one measure, so one series colour and no legend.
//
// Bars run horizontally (category labels stay readable), largest first, at most 24 px thick,
// rounded at the value end, with the value at the end of each bar. Lines are 2 px with a
// crosshair tooltip. Grid lines are faint 1 px hairlines.

import { BarChart, LineChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import { SVGRenderer } from 'echarts/renderers'
import { useEffect, useRef } from 'react'

import type { ChartOut } from './api.ts'
import { chartOption } from './chartOptions.ts'
import type { Period } from './dashboard.ts'

echarts.use([BarChart, LineChart, GridComponent, TooltipComponent, SVGRenderer])

interface ChartProps {
  chart: ChartOut
  period: Period | null
  locale: string
  dark: boolean
  /** Values of `chart.x` that the dashboard is filtered on (their bars stay bright). */
  selected: unknown[]
  onPick?: (value: unknown) => void
}

export function Chart({ chart, period, locale, dark, selected, onPick }: ChartProps) {
  const box = useRef<HTMLDivElement>(null)
  const instance = useRef<echarts.ECharts | null>(null)
  const pick = useRef(onPick)
  const points = useRef(chart.points)
  useEffect(() => {
    pick.current = onPick
    points.current = chart.points
  })

  useEffect(() => {
    const element = box.current
    if (!element) return
    const created = echarts.init(element, null, { renderer: 'svg' })
    instance.current = created
    created.on('click', (event) => {
      const point = points.current[event.dataIndex]
      if (point && pick.current) pick.current(point[0])
    })
    const observer =
      typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => created.resize())
    observer?.observe(element)
    return () => {
      observer?.disconnect()
      created.dispose()
      instance.current = null
    }
  }, [])

  useEffect(() => {
    instance.current?.setOption(chartOption(chart, period, selected, locale, dark), true)
  }, [chart, period, selected, locale, dark])

  const label = `${chart.label} by ${chart.x}`
  return <div ref={box} className="chart-canvas" role="img" aria-label={label} />
}
