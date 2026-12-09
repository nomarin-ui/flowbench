// npm run stop: find and stop leftover Flowbench dev servers, including uvicorn worker
// processes whose parent is gone. Only Flowbench processes are stopped; anything else on the
// ports is reported and left alone.
import { execFileSync } from 'node:child_process'
import { resolve } from 'node:path'

const PORTS = [5173, 5174, 8000]
const repo = resolve(import.meta.dirname, '..').toLowerCase()

/** Is this one of our dev servers (or a process that runs them)? */
function isFlowbench(p) {
  const cmd = (p.CommandLine ?? '').toLowerCase().replaceAll('/', '\\')
  if (!cmd.includes(repo)) return false
  return (
    /vite\\bin\\vite\.js/.test(cmd) || // Vite (not Vitest)
    cmd.includes('concurrently') ||
    (cmd.includes('uvicorn') && cmd.includes('app.main:app'))
  )
}

if (process.platform !== 'win32') {
  // macOS / Linux: match on the command line and stop with SIGTERM.
  const lines = execFileSync('ps', ['-eo', 'pid=,args='], { encoding: 'utf8' }).split('\n')
  let stopped = 0
  for (const line of lines) {
    const [, pid, args] = line.match(/^\s*(\d+)\s+(.*)$/) ?? []
    if (!pid || Number(pid) === process.pid || !isFlowbench({ CommandLine: args })) continue
    try {
      process.kill(Number(pid), 'SIGTERM')
      console.log(`Stopped ${pid}: ${args.slice(0, 100)}`)
      stopped++
    } catch {
      // Already gone.
    }
  }
  console.log(stopped ? `Stopped ${stopped} process(es).` : 'No Flowbench servers running.')
  process.exit(0)
}

function snapshot() {
  const script = `
    $procs = @(Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name, CommandLine)
    $ports = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
      Where-Object { $_.LocalPort -in ${PORTS.join(',')} } | Select-Object LocalPort, OwningProcess)
    @{ procs = $procs; ports = $ports } | ConvertTo-Json -Depth 3 -Compress`
  const out = execFileSync('powershell', ['-NoProfile', '-Command', script], { encoding: 'utf8' })
  return JSON.parse(out)
}

const { procs, ports } = snapshot()
const byId = new Map(procs.map((p) => [p.ProcessId, p]))
const targets = new Map()
for (const p of procs) if (isFlowbench(p)) targets.set(p.ProcessId, p)

// A uvicorn worker whose reloader is gone: a python "spawn_main(parent_pid=N)" process whose
// parent N no longer exists, while a port of ours is still listed under that dead N.
const deadOwners = new Set(ports.map((c) => c.OwningProcess).filter((id) => !byId.has(id)))
for (const p of procs) {
  const parent = /spawn_main\(parent_pid=(\d+)/.exec(p.CommandLine ?? '')?.[1]
  if (parent && !byId.has(Number(parent)) && deadOwners.has(Number(parent))) {
    targets.set(p.ProcessId, p)
  }
}

// Anything else listening on our ports is not ours: report it, leave it alone.
for (const { LocalPort, OwningProcess } of ports) {
  const owner = byId.get(OwningProcess)
  if (owner && !targets.has(OwningProcess) && !isDescendant(OwningProcess)) {
    console.log(`Port ${LocalPort} is used by ${owner.Name} (${OwningProcess}), not Flowbench: left alone.`)
  }
}

function isDescendant(id) {
  for (let p = byId.get(id); p; p = byId.get(p.ParentProcessId)) {
    if (targets.has(p.ProcessId)) return true
    if (p.ParentProcessId === p.ProcessId) break
  }
  return false
}

// Stop each process with its children; skip ones already taken down with an ancestor.
let stopped = 0
for (const [id, p] of targets) {
  if (id === process.pid) continue
  let ancestorStopped = false
  for (let q = byId.get(p.ParentProcessId); q; q = byId.get(q.ParentProcessId)) {
    if (targets.has(q.ProcessId)) ancestorStopped = true
    if (q.ParentProcessId === q.ProcessId) break
  }
  if (ancestorStopped) continue
  try {
    execFileSync('taskkill', ['/PID', String(id), '/T', '/F'], { stdio: 'ignore' })
    console.log(`Stopped ${p.Name} (${id}) and its children: ${(p.CommandLine ?? '').trim().slice(0, 90)}`)
    stopped++
  } catch {
    // Already gone.
  }
}

const left = snapshot().ports.filter((c) => targets.has(c.OwningProcess) || deadOwners.has(c.OwningProcess))
if (left.length > 0) {
  console.log(`Still listening: ${left.map((c) => c.LocalPort).join(', ')}. Try again in a few seconds.`)
}
console.log(stopped ? `Stopped ${stopped} Flowbench server process tree(s).` : 'No Flowbench servers running.')
