interface GettingStartedProps {
  demoAvailable: boolean
  onOpenDemo: () => void
  onClose: () => void
}

/** A short first-visit guide above the canvas; dismissed for good with "Got it". */
export function GettingStarted({ demoAvailable, onOpenDemo, onClose }: GettingStartedProps) {
  return (
    <section className="getting-started" aria-label="Getting started">
      <strong>Getting started</strong>
      <ol>
        <li>
          {demoAvailable ? (
            <button type="button" className="primary" onClick={onOpenDemo}>
              Open the demo
            </button>
          ) : (
            'Open a workflow with Open… in the top bar'
          )}
        </li>
        <li>Click a step on the canvas: its data appears below.</li>
        <li>Change its settings on the right: the data updates. Run refreshes it.</li>
      </ol>
      <span className="muted">Or drag a tool from the left to build your own.</span>
      <button type="button" className="close" onClick={onClose}>
        Got it
      </button>
    </section>
  )
}
