import { useEffect, useState } from 'react'

type HealthState = 'checking' | 'ok' | 'unreachable'

const labels: Record<HealthState, string> = {
  checking: 'Checking backend…',
  ok: 'Backend is up',
  unreachable: 'Backend is unreachable',
}

function App() {
  const [health, setHealth] = useState<HealthState>('checking')

  useEffect(() => {
    fetch('/api/health')
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(res.statusText))))
      .then((body: { status?: string }) => setHealth(body.status === 'ok' ? 'ok' : 'unreachable'))
      .catch(() => setHealth('unreachable'))
  }, [])

  return (
    <main>
      <h1>Flowbench</h1>
      <p role="status">{labels[health]}</p>
    </main>
  )
}

export default App
