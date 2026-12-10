// npm run demo: build the frontend and serve it together with the API on one port
// (http://localhost:8000), from its own folder data/demo-run/ (demo database, uploads and
// workflows), so your own workflows/ and data/ are never touched.
//
//   npm run demo                   localhost only
//   npm run demo -- --lan          also reachable from other computers on the same network
//   npm run demo -- --port 8010    another port (default 8000)
//   npm run demo:reset             put data/demo-run back to its original state; the old one
//                                  is moved to data/demo-backups/<date-time>/ first
import { execFileSync, spawn, spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, renameSync, writeFileSync } from 'node:fs'
import { networkInterfaces } from 'node:os'
import { join, resolve } from 'node:path'

const repo = resolve(import.meta.dirname, '..')
const runDir = join(repo, 'data', 'demo-run')
const backupsDir = join(repo, 'data', 'demo-backups')
const workflowsDir = join(runDir, 'workflows')
const staticDir = join(repo, 'frontend', 'dist')

const args = process.argv.slice(2)
const lan = args.includes('--lan')
const reset = args.includes('--reset')
const portArg = args.indexOf('--port')
const port = portArg >= 0 ? Number(args[portArg + 1]) : 8000
const unknown = args.filter(
  (a, i) => !['--lan', '--reset', '--port'].includes(a) && !(portArg >= 0 && i === portArg + 1),
)
if (unknown.length > 0 || !Number.isInteger(port) || port < 1 || port > 65535) {
  fail(
    `Unknown option ${unknown.join(' ') || `--port ${args[portArg + 1]}`}. ` +
      'Use: npm run demo [-- --lan] [-- --port 8000], or npm run demo:reset.',
  )
}

function fail(message) {
  console.error(`\n${message}`)
  process.exit(1)
}

function run(command, commandArgs, what) {
  console.log(`\n> ${what}`)
  const result = spawnSync(command, commandArgs, { cwd: repo, stdio: 'inherit' })
  if (result.status !== 0) fail(`Failed: ${what}. See the messages above.`)
}

/** Fill data/demo-run with what is missing: the demo database and the example workflows. */
function prepare() {
  mkdirSync(workflowsDir, { recursive: true })
  const db = join(runDir, 'demo.duckdb')
  if (!existsSync(db)) {
    run(
      'uv',
      ['run', '--directory', 'backend', 'python', '-m', 'app.demo_data', '--out', db],
      'Generating the demo data (about 5 seconds)',
    )
  }
  // The example workflows as committed in Git (not your local edits of them), only the ones
  // that are missing: a workflow saved during an earlier demo stays as it is.
  const examples = execFileSync('git', ['ls-files', 'workflows/*.yaml'], {
    cwd: repo,
    encoding: 'utf8',
  })
    .split('\n')
    .filter(Boolean)
  for (const path of examples) {
    const target = join(workflowsDir, path.slice('workflows/'.length))
    if (existsSync(target)) continue
    const text = execFileSync('git', ['show', `HEAD:${path}`], { cwd: repo, encoding: 'utf8' })
    writeFileSync(target, text, 'utf8')
    console.log(`Example workflow: ${path}`)
  }
}

if (reset) {
  if (existsSync(runDir)) {
    const now = new Date()
    const local = new Date(now.getTime() - now.getTimezoneOffset() * 60_000) // local time
    const stamp = local.toISOString().slice(0, 19).replaceAll(':', '-').replace('T', '_')
    const backup = join(backupsDir, stamp)
    mkdirSync(backupsDir, { recursive: true })
    try {
      renameSync(runDir, backup)
    } catch (error) {
      fail(
        `Couldn't move ${runDir} (${error.code}). Is the demo still running? ` +
          'Stop it with Ctrl+C in its terminal (or npm run stop) and try again.',
      )
    }
    console.log(`Backed up the previous demo to ${backup}`)
  }
  prepare()
  console.log('\nThe demo is back to its original state. Start it with: npm run demo')
  process.exit(0)
}

run(
  process.execPath,
  [join(repo, 'scripts', 'check-ports.mjs'), String(port)],
  `Checking that port ${port} is free`,
)
prepare()
// npm itself, through node: npm.cmd can't be started without a shell on Windows.
const npmCli = process.env.npm_execpath
if (!npmCli) fail('Start this with: npm run demo')
run(process.execPath, [npmCli, 'run', 'build', '--prefix', 'frontend'], 'Building the frontend')

const host = lan ? '0.0.0.0' : '127.0.0.1'
const server = spawn(
  'uv',
  [
    'run',
    '--directory',
    'backend',
    'uvicorn',
    'app.main:app',
    '--host',
    host,
    '--port',
    String(port),
    '--log-level',
    'warning',
  ],
  {
    cwd: repo,
    stdio: 'inherit',
    env: {
      ...process.env,
      FLOWBENCH_DATA_DIR: runDir,
      FLOWBENCH_WORKFLOWS_DIR: workflowsDir,
      FLOWBENCH_STATIC_DIR: staticDir,
    },
  },
)
server.on('exit', (code) => process.exit(code ?? 0))
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => server.kill(signal))

// Tell the user where to go once the server answers.
let up = false
for (const started = Date.now(); !up && Date.now() - started < 60_000;) {
  try {
    up = (await fetch(`http://127.0.0.1:${port}/api/health`)).ok
  } catch {
    await new Promise((done) => setTimeout(done, 300)) // not up yet
  }
}
if (!up) console.error(`\nThe server didn't answer within a minute; see the messages above.`)
const lines = [
  '',
  `Flowbench demo is running: http://localhost:${port}`,
  `  Workflows, uploads and demo data: ${runDir}`,
  '  Your own workflows/ and data/ are not used. Start fresh with: npm run demo:reset',
]
if (lan) {
  const addresses = Object.values(networkInterfaces())
    .flat()
    .filter((a) => a && a.family === 'IPv4' && !a.internal)
    .map((a) => `http://${a.address}:${port}`)
  lines.push(
    '',
    'For a colleague on the same network, try:',
    ...(addresses.length ? addresses.map((a) => `  ${a}`) : ['  (no network address found)']),
    '',
    'WARNING: there is no login. Anyone on this network who can reach this laptop can open',
    'Flowbench, see the demo data, upload files and save workflows. Use it only on a trusted',
    'office network and stop it right after the demo. Windows may ask to allow Python through',
    'the firewall: allow it for private networks only.',
  )
}
lines.push('', 'Press Ctrl+C to stop.', '')
console.log(lines.join('\n'))
