import {
  Background,
  Controls,
  ReactFlow,
  useReactFlow,
  type Connection,
  type Edge,
  type EdgeChangeset,
  type NodeChangeset,
} from '@xyflow/react'
import { useCallback, useState, type DragEvent } from 'react'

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
  onChange: (workflow: Workflow) => void
  onSelect: (step: string | null) => void
}

/** The workflow canvas. The workflow is the source of truth; nodes and edges follow it. */
export function Canvas({ workflow, plan, selected, onChange, onSelect }: CanvasProps) {
  const { screenToFlowPosition } = useReactFlow()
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
    <div className="canvas" onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
      <ReactFlow<StepNodeType, Edge>
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onConnect={onConnect}
        isValidConnection={isValidConnection}
        onDelete={onDelete}
        onPaneClick={() => onSelect(null)}
        deleteKeyCode={['Delete', 'Backspace']}
        fitView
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
