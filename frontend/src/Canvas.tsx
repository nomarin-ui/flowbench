import {
  Background,
  Controls,
  ReactFlow,
  useNodesInitialized,
  useReactFlow,
  type Connection,
  type Edge,
  type EdgeChangeset,
  type NodeChangeset,
} from '@xyflow/react'
import { useCallback, useEffect, useRef, useState, type DragEvent } from 'react'

import type { PlanOut } from './api.ts'
import {
  handlePort,
  handleSlot,
  toEdges,
  toNodes,
  type StepNode as StepNodeType,
} from './canvasGraph.ts'
import { DRAG_TYPE } from './Palette.tsx'
import { StepNode } from './StepNode.tsx'
import {
  addStep,
  connect,
  createsLoop,
  deleteStep,
  disconnect,
  moveStep,
  type ToolName,
  type Workflow,
} from './workflow.ts'

const nodeTypes = { step: StepNode }

interface CanvasProps {
  workflow: Workflow
  plan: PlanOut | null
  selected: string | null
  /** Bumped when a workflow is opened or started: fit all its steps on screen. */
  fitRequest: number
  onChange: (workflow: Workflow) => void
  onSelect: (step: string | null) => void
}

/** The workflow canvas. The workflow is the source of truth; nodes and edges follow it. */
const IN_VIEW_MARGIN = 24
// Room around the steps when fitting; more on the left, where the zoom buttons are.
// React Flow's default minimum zoom (0.5) is too large to show a long workflow: fitting then
// cuts steps off, so allow zooming out further.
const MIN_ZOOM = 0.2
const FIT_VIEW = {
  padding: { top: '24px', bottom: '24px', left: '64px', right: '32px' },
  minZoom: MIN_ZOOM,
  maxZoom: 1.2,
} as const

export function Canvas({ workflow, plan, selected, fitRequest, onChange, onSelect }: CanvasProps) {
  const { screenToFlowPosition, fitView, getInternalNode, getViewport, setViewport } = useReactFlow<
    StepNodeType,
    Edge
  >()
  const box = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState({ width: 0, height: 0 })
  const nodesReady = useNodesInitialized()
  const [nodes, setNodes] = useState<StepNodeType[]>([])
  const [edges, setEdges] = useState<Edge[]>([])

  // Rebuild nodes and edges whenever the workflow, plan or selection changes, keeping what
  // React Flow measured. Done during render (not in an effect) to avoid a second render pass.
  const [synced, setSynced] = useState<[Workflow, PlanOut | null, string | null] | null>(null)
  if (!synced || synced[0] !== workflow || synced[1] !== plan || synced[2] !== selected) {
    setSynced([workflow, plan, selected])
    const byId = new Map(nodes.map((n) => [n.id, n]))
    setNodes(
      toNodes(workflow, plan).map((node) => ({
        ...byId.get(node.id),
        ...node,
        selected: node.id === selected,
      })),
    )
    const selectedEdges = new Set(edges.filter((e) => e.selected).map((e) => e.id))
    setEdges(toEdges(workflow).map((e) => ({ ...e, selected: selectedEdges.has(e.id) })))
  }

  // Track the canvas size: it changes when the getting started hint wraps, shows or hides.
  useEffect(() => {
    const el = box.current
    if (!el) return
    const observer = new ResizeObserver(([entry]) =>
      setSize({ width: entry.contentRect.width, height: entry.contentRect.height }),
    )
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  // Fit all steps on screen when a workflow is opened, once its steps have been measured. Until
  // the user pans, zooms or drags, fit again whenever the canvas changes size (the hint above it
  // can wrap or close), so the first view always shows every step.
  const fitted = useRef(-1)
  const autoFit = useRef(false)
  const lastSize = useRef(size)
  useEffect(() => {
    const resized = lastSize.current !== size
    lastSize.current = size
    if (!nodesReady || size.width === 0) return
    const newRequest = fitted.current !== fitRequest
    if (!newRequest && !(resized && autoFit.current)) return
    const measured = Object.keys(workflow.steps).every((id) => getInternalNode(id)?.measured.width)
    if (!measured) return
    fitted.current = fitRequest
    autoFit.current = true
    void fitView({ ...FIT_VIEW, duration: newRequest ? 200 : 0 })
  }, [fitRequest, nodesReady, size, workflow, getInternalNode, fitView])

  // Keep the selected step in view, e.g. after the settings panel made the canvas narrower.
  useEffect(() => {
    if (!selected || size.width === 0) return
    const node = getInternalNode(selected)
    if (!node) return
    const { x, y, zoom } = getViewport()
    const left = node.internals.positionAbsolute.x * zoom + x
    const top = node.internals.positionAbsolute.y * zoom + y
    const width = (node.measured.width ?? 160) * zoom
    const height = (node.measured.height ?? 50) * zoom
    const shift = (start: number, length: number, room: number) => {
      if (start + length > room - IN_VIEW_MARGIN) return room - IN_VIEW_MARGIN - (start + length)
      if (start < IN_VIEW_MARGIN) return IN_VIEW_MARGIN - start
      return 0
    }
    const dx = shift(left, width, size.width)
    const dy = shift(top, height, size.height)
    if (dx !== 0 || dy !== 0) void setViewport({ x: x + dx, y: y + dy, zoom }, { duration: 200 })
  }, [selected, size, getInternalNode, getViewport, setViewport])

  const onNodesChange = useCallback(
    (changes: NodeChangeset<StepNodeType>) => {
      setNodes((current) => changes.applyTo(current))
      for (const change of changes) {
        if (change.type === 'position' && change.dragging === false && change.position) {
          // Drag finished: store the position in the workflow's layout.
          onChange(moveStep(workflow, change.id, [change.position.x, change.position.y]))
        }
        if (change.type === 'select' && change.selected) onSelect(change.id)
      }
    },
    [workflow, onChange, onSelect],
  )

  const onEdgesChange = useCallback((changes: EdgeChangeset<Edge>) => {
    setEdges((current) => changes.applyTo(current))
  }, [])

  const onConnect = useCallback(
    (c: Connection) =>
      onChange(
        connect(
          workflow,
          c.source,
          handlePort(c.sourceHandle),
          c.target,
          handleSlot(c.targetHandle),
        ),
      ),
    [workflow, onChange],
  )

  const isValidConnection = useCallback(
    (c: Connection | Edge) => c.source !== c.target && !createsLoop(workflow, c.source, c.target),
    [workflow],
  )

  const onDelete = useCallback(
    ({ nodes: gone, edges: cut }: { nodes: StepNodeType[]; edges: Edge[] }) => {
      let next = workflow
      // Cut edges from the highest index down, so the other indexes stay right.
      const sorted = [...cut].sort(
        (a, b) => Number(b.data?.index ?? 0) - Number(a.data?.index ?? 0),
      )
      for (const edge of sorted) {
        if (!gone.some((n) => n.id === edge.target)) {
          next = disconnect(next, edge.target, String(edge.data?.slot), Number(edge.data?.index))
        }
      }
      for (const node of gone) next = deleteStep(next, node.id)
      if (gone.some((n) => n.id === selected)) onSelect(null)
      onChange(next)
    },
    [workflow, selected, onChange, onSelect],
  )

  const onDrop = useCallback(
    (event: DragEvent) => {
      const tool = event.dataTransfer.getData(DRAG_TYPE) as ToolName
      if (!tool) return
      event.preventDefault()
      const { x, y } = screenToFlowPosition({ x: event.clientX, y: event.clientY })
      const added = addStep(workflow, tool, [x - 80, y - 24])
      onChange(added.workflow)
      onSelect(added.name)
    },
    [workflow, onChange, onSelect, screenToFlowPosition],
  )

  return (
    <div className="canvas" ref={box} onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
      <ReactFlow<StepNodeType, Edge>
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onNodesChange={onNodesChange}
        onMoveStart={(event) => {
          // A pan or zoom by the user (not by fitView): stop fitting automatically.
          if (event) autoFit.current = false
        }}
        onNodeDragStart={() => (autoFit.current = false)}
        onEdgesChange={onEdgesChange}
        onConnect={onConnect}
        isValidConnection={isValidConnection}
        onDelete={onDelete}
        onPaneClick={() => onSelect(null)}
        deleteKeyCode={['Delete', 'Backspace']}
        forceColorMode="light"
        fitView
        fitViewOptions={FIT_VIEW}
        minZoom={MIN_ZOOM}
      >
        <Background gap={16} />
        <Controls showInteractive={false} />
      </ReactFlow>
      {Object.keys(workflow.steps).length === 0 && (
        <p className="canvas-hint">Drag a tool from the left onto the canvas to start.</p>
      )}
    </div>
  )
}
