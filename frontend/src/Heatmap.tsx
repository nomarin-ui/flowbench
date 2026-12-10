// The data-quality heat map (columns × dimensions), drawn with ECharts' SVG renderer. Options in
// quality.ts; clicking a cell picks it.

import { HeatmapChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, VisualMapPiecewiseComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import { SVGRenderer } from 'echarts/renderers'
import { useEffect, useRef } from 'react'

import type { Dimension, QualityCellOut, QualityReportOut } from './api.ts'
import { heatHeight, heatmapOption } from './quality.ts'

echarts.use([
  HeatmapChart,
  GridComponent,
  TooltipComponent,
  VisualMapPiecewiseComponent,
  SVGRenderer,
])

interface HeatmapProps {
  report: QualityReportOut
  locale: string
  dark: boolean
  selected: { column: string; dimension: Dimension } | null
  onPick: (cell: QualityCellOut) => void
}

export function Heatmap({ report, locale, dark, selected, onPick }: HeatmapProps) {
  const box = useRef<HTMLDivElement>(null)
  const instance = useRef<echarts.ECharts | null>(null)
  const pick = useRef(onPick)
  const cells = useRef(report.cells)
  useEffect(() => {
    pick.current = onPick
    cells.current = report.cells
  })

  useEffect(() => {
    const element = box.current
    if (!element) return
    const created = echarts.init(element, null, { renderer: 'svg' })
    instance.current = created
    created.on('click', (event) => {
      const cell = cells.current[event.dataIndex]
      if (cell) pick.current(cell)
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
    instance.current?.setOption(heatmapOption(report, locale, dark, selected), true)
  }, [report, locale, dark, selected])

  return (
    <div
      ref={box}
      className="heatmap-canvas"
      style={{ height: heatHeight(report) }}
      role="img"
      aria-label={`Problems per column and area in ${report.step}`}
    />
  )
}
