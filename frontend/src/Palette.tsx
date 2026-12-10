import { groupClass, TOOLS, type ToolName } from './workflow.ts'

export const DRAG_TYPE = 'application/x-flowbench-tool'

const GROUPS = ['In / out', 'Prepare', 'Combine', 'Transform', 'Output'] as const

/** The tools, grouped. Drag one onto the canvas, or click it to add it. */
export function Palette({ onAdd }: { onAdd: (tool: ToolName) => void }) {
  return (
    <nav className="palette" aria-label="Tools">
      {GROUPS.map((group) => (
        <section key={group}>
          <h2>{group}</h2>
          {(Object.entries(TOOLS) as [ToolName, (typeof TOOLS)[ToolName]][])
            .filter(([, info]) => info.group === group)
            .map(([tool, info]) => (
              <button
                key={tool}
                type="button"
                className={`palette-tool ${groupClass(info.group)}`}
                draggable
                onDragStart={(event) => {
                  event.dataTransfer.setData(DRAG_TYPE, tool)
                  event.dataTransfer.effectAllowed = 'move'
                }}
                onClick={() => onAdd(tool)}
                title={info.description}
              >
                <span className="step-glyph" aria-hidden="true">
                  {info.glyph}
                </span>
                {info.label}
              </button>
            ))}
        </section>
      ))}
    </nav>
  )
}
