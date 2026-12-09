import { Handle, Position, type NodeProps } from '@xyflow/react'

import { portHandle, slotHandle, type StepNode as StepNodeType } from './canvasGraph.ts'
import { groupClass, PORT_LABELS, toolInfo } from './workflow.ts'

const SLOT_LABELS: Record<string, string> = { input: '', left: 'L', right: 'R', inputs: '+' }

/** A step on the canvas: tool, name, status, and one handle per input slot / output port. */
export function StepNode({ data, selected }: NodeProps<StepNodeType>) {
  const info = toolInfo(data.tool)
  const title = data.issues.length > 0 ? data.issues.join('\n') : (info?.description ?? data.tool)
  return (
    <div
      className={`step-node status-${data.status} ${groupClass(info?.group)}${selected ? ' selected' : ''}`}
      title={title}
    >
      {data.slots.map((slot, i) => (
        <Handle
          key={slot}
          id={slotHandle(slot)}
          type="target"
          position={Position.Left}
          style={{ top: `${((i + 1) * 100) / (data.slots.length + 1)}%` }}
          title={`input: ${slot}`}
        >
          <span className="handle-label left">{SLOT_LABELS[slot] ?? slot}</span>
        </Handle>
      ))}
      <div className="step-glyph" aria-hidden="true">
        {info?.glyph ?? '?'}
      </div>
      <div className="step-text">
        <div className="step-tool">{info?.label ?? data.tool}</div>
        <div className="step-name">{data.name}</div>
      </div>
      {data.status === 'error' && (
        <div className="step-badge" aria-label="has problems">
          !
        </div>
      )}
      {data.ports.map((port, i) => (
        <Handle
          key={port}
          id={portHandle(port)}
          type="source"
          position={Position.Right}
          style={{ top: `${((i + 1) * 100) / (data.ports.length + 1)}%` }}
          title={`output: ${port}`}
        >
          <span className="handle-label right">{PORT_LABELS[port] ?? port}</span>
        </Handle>
      ))}
    </div>
  )
}
