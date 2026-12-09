// Fresh test data for the e2e run: small demo data and a copy of the repo's workflows/.
import { execFileSync } from 'node:child_process'
import { cpSync, mkdirSync, rmSync } from 'node:fs'
import { resolve } from 'node:path'

const frontend = resolve(import.meta.dirname, '..')
const results = resolve(frontend, 'e2e-results')
for (const dir of ['data', 'workflows', 'screenshots']) {
  rmSync(resolve(results, dir), { recursive: true, force: true })
  mkdirSync(resolve(results, dir), { recursive: true })
}
cpSync(resolve(frontend, '../workflows'), resolve(results, 'workflows'), { recursive: true })
execFileSync(
  'uv',
  [
    'run',
    '--directory',
    '../backend',
    'python',
    '-m',
    'app.demo_data',
    '--scale',
    '0.05',
    '--out',
    resolve(results, 'data/demo.duckdb'),
  ],
  { cwd: frontend, stdio: 'inherit' },
)
