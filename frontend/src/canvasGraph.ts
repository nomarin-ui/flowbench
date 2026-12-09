// Turn the workflow (plus the planner's view of it) into React Flow nodes and edges.

import type { Edge, Node } from '@xyflow/react'

import type { PlanOut, StepStatus } from './api.ts'
import { links, toolInfo, type Workflow } from './workflow.ts'

export interface StepNodeData extends Record<string, unknown> {
  name: string
  tool: string
  status: StepStatus | 'unknown'
  issues: string[]
  slots: string[]
  ports: string[]
}

export type StepNode = Node<StepNodeData, 'step'>

export const slotHandle = (slot: string) => `in:${slot}`
export const portHandle = (port: string) => `out:${port}`
export const handleSlot = (handle: string | null | undefined) => handle?.replace(/^in:/, '') ?? ''
export const handlePort = (handle: string | null | undefined) => handle?.replace(/^out:/, '') ?? ''

export function toNodes(workflow: Workflow, plan: PlanOut | null): StepNode[] {
  return Object.entries(workflow.steps).map(([name, config], i) => {
    const info = toolInfo(config.tool)
    const step = plan?.steps[name]
    const [x, y] = workflow.layout?.[name] ?? [40 + (i % 4) * 220, 40 + Math.floor(i / 4) * 140]
    return {
      id: name,
      type: 'step',
      position: { x, y },
      data: {
        name,
        tool: config.tool,
        status: step?.status ?? 'unknown',
        issues: step?.issues.map((issue) => issue.message) ?? [],
        slots: info?.slots ?? [],
        ports: info?.ports ?? ['out'],
      },
    }
  })
}

export function toEdges(workflow: Workflow): Edge[] {
  return links(workflow).map((link) => ({
    id: edgeId(link.target, link.slot, link.index),
    source: link.source,
    sourceHandle: portHandle(link.port),
    target: link.target,
    targetHandle: slotHandle(link.slot),
    data: { slot: link.slot, index: link.index },
  }))
}

export function edgeId(target: string, slot: string, index: number): string {
  return `${target}|${slot}|${index}`
}
