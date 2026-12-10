import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, expect, test, vi } from 'vitest'

import type { DashboardOut, DataQualityOut, QualityReportOut } from './api.ts'
import { Dashboard } from './Dashboard.tsx'
import { ToolForm } from './ToolForms.tsx'
import type { Workflow } from './workflow.ts'

// ECharts is tested through its options (dashboard.test.ts) and in the browser (e2e).
vi.mock('./Chart.tsx', () => ({
  Chart: ({ chart }: { chart: { label: string; points: unknown[] } }) => (
    <div>{`${chart.label}: ${chart.points.length} points`}</div>
  ),
}))
vi.mock('./Heatmap.tsx', () => ({
  Heatmap: ({ report, onPick }: { report: QualityReportOut; onPick: (c: unknown) => void }) => (
    <div>
      {report.cells.map((c) => (
        <button key={`${c.column}-${c.dimension}`} type="button" onClick={() => onPick(c)}>
          {`cell ${c.column} ${c.dimension}`}
        </button>
      ))}
    </div>
  ),
}))

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const WORKFLOW: Workflow = {
  name: 't',
  version: 1,
  connection: 'local',
  steps: {
    sales: { tool: 'input', table: 'demo.sales.orders' },
    board: {
      tool: 'dashboard',
      inputs: ['sales'],
      title: 'Sales',
      kpis: [{ measure: { sum: 'revenue' } }, { measure: { count: 'id' } }],
      charts: [
        { x: 'region', measure: { sum: 'revenue' } },
        { x: 'day', measure: { sum: 'revenue' } },
      ],
    },
  },
}

function answer(change: Partial<DashboardOut> = {}): DashboardOut {
  return {
    step: 'board',
    title: 'Sales',
    inputs: ['sales'],
    locale: 'nl-NL',
    period: {
      column: 'day', period: 'month', start: '2026-11-01', end: '2026-12-01',
      previous_start: '2026-10-01', label: 'Nov 2026', previous_label: 'Oct 2026',
    },
    kpis: [
      { label: 'Revenue', function: 'sum', column: 'revenue', format: 'currency',
        value: 3_400_000, current: 167_000, previous: 107_000, change: 0.56 },
      { label: 'count of id', function: 'count', column: 'id', format: 'number',
        value: 6000, current: null, previous: null, change: null },
    ],
    charts: [
      { label: 'Revenue', type: 'bar', x: 'region', x_type: 'string', function: 'sum',
        column: 'revenue', format: 'currency', points: [['North', 1], ['South', 2]],
        total_categories: 30 },
      { label: 'Revenue', type: 'line', x: 'day', x_type: 'date', function: 'sum',
        column: 'revenue', format: 'currency', points: [], total_categories: null },
    ],
    table: null,
    filter_options: [{ column: 'region', values: ['North', 'South', null], more: false }],
    date_range: ['2024-01-01', '2026-11-30'],
    highlights: [{ rule: 'top', why: 'Highest bar of “Revenue by region”.',
                   text: 'North has the highest Revenue: € 1.' }],
    ...change,
  } // prettier-ignore
}

const DIMS = ['completeness', 'uniqueness', 'validity', 'consistency'] as const

function report(change: Partial<QualityReportOut> = {}): QualityReportOut {
  const cell = (column: string, dimension: (typeof DIMS)[number]) => ({
    column,
    dimension,
    checked: dimension !== 'consistency',
    affected: 0,
    share: 0,
    severity: null,
    accepted: false,
  })
  return {
    step: 'sales', source: 'demo.sales.orders', rows: 100, score: 84.5, band: 'attention',
    dimensions: [
      { name: 'completeness', checked: true, score: 94, band: 'good', points: 5,
        worst: 'empty:region', affected_values: 5, checked_values: 500, issues: ['empty:region'] },
      { name: 'uniqueness', checked: true, score: 84.5, band: 'attention', points: 15,
        worst: 'repeated_id:id', affected_values: 1, checked_values: 200,
        issues: ['repeated_id:id'] },
      { name: 'validity', checked: true, score: 100, band: 'good', points: 0, worst: null,
        affected_values: 0, checked_values: 300, issues: [] },
      { name: 'consistency', checked: false, score: null, band: null, points: 0, worst: null,
        affected_values: 0, checked_values: 0, issues: [] },
    ],
    issues: [
      { id: 'empty:region', kind: 'empty', dimension: 'completeness', columns: ['region'],
        severity: 'medium', affected: 5, rows: 100, share: 0.05, impact: 10,
        title: 'Empty values', explanation: '5 rows of 100 (5%) have no region.',
        fix: { tool: 'formula', set: { region: "COALESCE(region, 'Unknown')" } },
        fix_note: "A Formula that writes 'Unknown' where region is empty.",
        source_advice: 'Fill in the missing values.', accepted: null },
      { id: 'repeated_id:id', kind: 'repeated_id', dimension: 'uniqueness', columns: ['id'],
        severity: 'high', affected: 1, rows: 100, share: 0.01, impact: 3,
        title: 'Repeated ids', explanation: '1 row repeats an id.', fix: null,
        fix_note: 'A Unique step.', source_advice: 'Give every row its own id.', accepted: null },
    ],
    checks: [
      { id: 'empty:region', kind: 'empty', title: 'Empty values', dimension: 'completeness',
        columns: ['region'], affected: 5, status: 'issue', note: '' },
      { id: 'empty:id', kind: 'empty', title: 'Empty values', dimension: 'completeness',
        columns: ['id'], affected: 0, status: 'passed', note: '' },
    ],
    cells: [
      ...DIMS.map((d) => cell('id', d)), ...DIMS.map((d) => cell('region', d)),
    ].map((c) =>
      c.column === 'region' && c.dimension === 'completeness'
        ? { ...c, affected: 5, share: 0.05, severity: 'medium' as const } : c),
    unused_accepted: [],
    ...change,
  } // prettier-ignore
}

function quality(change: Partial<QualityReportOut> = {}): DataQualityOut {
  return {
    step: 'board',
    explanation: 'The score is the weakest of the four areas; each area loses points.',
    points: { high: 15, medium: 5, low: 1 },
    bands: { good: 90, attention: 70 },
    inputs: [{ input: 'sales', after: report(change), before: null, fixes: [] }],
  }
}

const ROWS = { columns: [{ name: 'region', type: 'string' }], rows: [[null]], row_count: 5,
               truncated: false } // prettier-ignore

/** Answers /api/dashboard from `responses` in order, /api/quality(/rows) from `quality`. */
function backend(
  responses: (() => Response)[],
  qualityAnswer: () => Response = ok(quality()),
  rows: () => Response = ok(ROWS),
) {
  const fetchMock = vi.fn((url: string) => {
    if (url === '/api/quality') return Promise.resolve(qualityAnswer())
    if (url === '/api/quality/rows') return Promise.resolve(rows())
    return Promise.resolve((responses.shift() ?? responses[0])())
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}
const ok = (body: unknown) => () => new Response(JSON.stringify(body), { status: 200 })
const callsTo = (fetchMock: ReturnType<typeof backend>, url: string) =>
  fetchMock.mock.calls.filter((call) => (call as unknown[])[0] === url) as [string, RequestInit][]

const tile = (name: string) =>
  within(screen.getByRole('region', { name: 'KPI tiles' })).getByRole('region', { name })

test('shows loading, then tiles in the dashboard locale and highlights', async () => {
  const fetchMock = backend([ok(answer())])
  render(<Dashboard workflow={WORKFLOW} step="board" dashboards={['board']} onStep={() => {}} />)
  expect(screen.getAllByText('Loading…').length).toBeGreaterThan(0)
  expect(await screen.findByText('€ 3,4M')).toBeTruthy()
  expect(tile('Revenue').textContent).toContain('Nov 2026: € 167k · ▲ +56% vs Oct 2026')
  expect(tile('count of id').textContent).toContain('6.000')
  expect(screen.getByText('Revenue: 2 points')).toBeTruthy()
  expect(screen.getByText(/Top 2 of 30/)).toBeTruthy()
  // An empty chart says so instead of drawing nothing.
  const line = screen.getByRole('region', { name: 'Revenue by day' })
  expect(line.textContent).toContain('No data for this filter')
  expect(screen.getByText('Top')).toBeTruthy()
  expect(screen.getByText('Highest bar of “Revenue by region”.')).toBeTruthy()
  const [[, init]] = callsTo(fetchMock, '/api/dashboard')
  expect(JSON.parse(String(init.body))).toMatchObject({
    step: 'board',
    overview: true,
    filters: {},
  })
})

test('a tile with no data or a failed query says so; the others still show', async () => {
  const data = answer()
  data.kpis[1] = { ...data.kpis[1], value: null }
  data.kpis[0] = { ...data.kpis[0], error: 'query timed out' }
  backend([ok(data)])
  render(<Dashboard workflow={WORKFLOW} step="board" dashboards={['board']} onStep={() => {}} />)
  expect(await screen.findByText('Couldn’t load: query timed out')).toBeTruthy()
  expect(tile('count of id').textContent).toContain('No data for this filter')
  expect(screen.getByText('Revenue: 2 points')).toBeTruthy()
})

test('a failed request is shown on the page and in every tile', async () => {
  backend([() => new Response(JSON.stringify({ detail: 'boom' }), { status: 500 })])
  render(<Dashboard workflow={WORKFLOW} step="board" dashboards={['board']} onStep={() => {}} />)
  expect((await screen.findByRole('alert')).textContent).toContain('boom')
  expect(screen.getAllByText('Couldn’t load: boom').length).toBeGreaterThanOrEqual(3)
})

test('choosing a filter value asks again without the overview and shows a chip', async () => {
  const fetchMock = backend([ok(answer()), ok(answer())])
  render(<Dashboard workflow={WORKFLOW} step="board" dashboards={['board']} onStep={() => {}} />)
  await screen.findByText('€ 3,4M')
  fireEvent.click(screen.getByRole('checkbox', { name: '(empty)' }))
  expect(screen.getByText('region = (empty)')).toBeTruthy()
  await vi.waitFor(() => expect(callsTo(fetchMock, '/api/dashboard')).toHaveLength(2))
  const body = JSON.parse(String(callsTo(fetchMock, '/api/dashboard')[1][1].body))
  expect(body).toMatchObject({ overview: false, filters: { region: [null] } })
  fireEvent.click(screen.getByRole('button', { name: 'Remove the region filter' }))
  expect(screen.queryByText('region = (empty)')).toBeNull()
  expect(callsTo(fetchMock, '/api/dashboard')).toHaveLength(2) // the unfiltered answer is cached
  expect(callsTo(fetchMock, '/api/quality')).toHaveLength(1) // quality ignores the filters
})

test('the settings form shows what Auto picks and can suggest a first dashboard', () => {
  const onChange = vi.fn()
  const columns = [
    { name: 'day', type: 'date' },
    { name: 'region', type: 'string' },
    { name: 'revenue', type: 'decimal' },
  ]
  const { rerender } = render(
    <ToolForm config={{ tool: 'dashboard', inputs: ['sales'] }} issues={[]}
      columns={() => columns} onChange={onChange} />,
  ) // prettier-ignore
  fireEvent.click(screen.getByRole('button', { name: 'Suggest tiles and charts from the data' }))
  const suggested = onChange.mock.calls[0][0]
  expect(suggested.charts[0]).toEqual({ x: 'day', measure: { sum: 'revenue' } })
  rerender(<ToolForm config={suggested} issues={[]} columns={() => columns} onChange={onChange} />)
  const type = screen.getByLabelText('Chart type of chart 1') as HTMLSelectElement
  expect(type.selectedOptions[0].textContent).toBe('Auto (line)')
  expect((screen.getByLabelText('Chart type of chart 2') as HTMLSelectElement).selectedOptions[0]
    .textContent).toBe('Auto (bars)') // prettier-ignore
  fireEvent.change(screen.getByLabelText('Format of tile 1'), { target: { value: 'currency' } })
  expect(onChange.mock.lastCall?.[0].kpis[0]).toEqual({
    measure: { sum: 'revenue' },
    format: 'currency',
  })
})

test('the Unique form sets keys, which row to keep and the order', () => {
  const onChange = vi.fn()
  const columns = [
    { name: 'customer_id', type: 'integer' },
    { name: 'email', type: 'string' },
  ]
  const { rerender } = render(
    <ToolForm config={{ tool: 'unique', input: 'c' }} issues={[]} columns={() => columns}
      onChange={onChange} />,
  ) // prettier-ignore
  fireEvent.click(screen.getByRole('button', { name: '+ Add key column' }))
  const withKey = onChange.mock.lastCall?.[0]
  expect(withKey.keys).toEqual(['customer_id'])
  rerender(<ToolForm config={withKey} issues={[]} columns={() => columns} onChange={onChange} />)
  fireEvent.change(screen.getByLabelText('Key column 1'), { target: { value: 'email' } })
  expect(onChange.mock.lastCall?.[0].keys).toEqual(['email'])
  fireEvent.change(screen.getByLabelText('Which row to keep'), { target: { value: 'last' } })
  expect(onChange.mock.lastCall?.[0].keep).toBe('last')
  fireEvent.click(screen.getByRole('button', { name: '+ Add sort column' }))
  expect(onChange.mock.lastCall?.[0].order_by).toEqual({ customer_id: 'asc' })
})

const section = () => screen.getByRole('region', { name: 'Data quality' })

test('the quality section shows the score, the areas, the explanation and the issues', async () => {
  backend([ok(answer())])
  render(<Dashboard workflow={WORKFLOW} step="board" dashboards={['board']} onStep={() => {}} />)
  const score = await screen.findByRole('region', { name: 'Quality score' })
  expect(score.textContent).toContain('84,5 / 100')
  expect(score.textContent).toContain('Needs attention')
  const meter = within(score).getByRole('meter')
  expect(meter.getAttribute('aria-valuenow')).toBe('84.5')
  const completeness = within(section()).getByRole('region', { name: 'Completeness' })
  expect(completeness.textContent).toContain('94')
  expect(completeness.textContent).toContain('Worst: empty values in region')
  // "How is this calculated?": the sentence, the sum with this area's numbers, the checks.
  expect(completeness.textContent).toContain('The score is the weakest of the four areas')
  expect(completeness.textContent).toContain('100 − 5 points (worst problem: medium severity) − 1 (5 of 500 checked values have a problem) = 94')
  expect(completeness.textContent).toContain('Empty values in region: 5 rows')
  expect(completeness.textContent).toContain('Empty values in id: passed')
  const consistency = within(section()).getByRole('region', { name: 'Consistency' })
  expect(consistency.textContent).toContain('Not checked')
  // Issues by impact: the empty regions (impact 10) before the repeated id (impact 3).
  const issues = within(section()).getAllByRole('listitem', { name: /Empty values|Repeated ids/ })
  expect(issues.map((i) => i.getAttribute('aria-label'))).toEqual(['Empty values (region)', 'Repeated ids (id)'])
  expect(issues[0].textContent).toContain('Medium')
  expect(issues[0].textContent).toContain('5 rows (5%)')
  expect(issues[0].textContent).toContain('In the workflow:')
}) // prettier-ignore

test('a heat-map cell or an issue shows its rows; a clean cell does nothing', async () => {
  const fetchMock = backend([ok(answer())])
  render(<Dashboard workflow={WORKFLOW} step="board" dashboards={['board']} onStep={() => {}} />)
  fireEvent.click(await screen.findByRole('button', { name: 'cell region completeness' }))
  const rows = await screen.findByRole('region', { name: 'Affected rows' })
  await vi.waitFor(() => expect(rows.textContent).toContain('5 rows'))
  expect(rows.textContent).toContain('Rows with completeness problems in region')
  const [[, init]] = callsTo(fetchMock, '/api/quality/rows')
  expect(JSON.parse(String(init.body))).toMatchObject({
    step: 'board', input: 'sales', issues: ['empty:region'], before: false, limit: 200,
  })
  fireEvent.click(screen.getByRole('button', { name: 'cell id validity' }))
  expect(screen.getByRole('region', { name: 'Affected rows' })).toBeTruthy()
  const repeated = within(section()).getByRole('listitem', { name: 'Repeated ids (id)' })
  fireEvent.click(within(repeated).getByRole('button', { name: 'Show rows' }))
  await vi.waitFor(() => expect(callsTo(fetchMock, '/api/quality/rows')).toHaveLength(2))
  expect(JSON.parse(String(callsTo(fetchMock, '/api/quality/rows')[1][1].body)).issues)
    .toEqual(['repeated_id:id'])
  fireEvent.click(within(section()).getByRole('button', { name: 'Close' }))
  expect(screen.queryByRole('region', { name: 'Affected rows' })).toBeNull()
}) // prettier-ignore

test('accepted issues come last and unused acceptances are a warning', async () => {
  const data = report({
    unused_accepted: [{ issue: 'empty:fax', reason: 'Nobody faxes' }],
  })
  data.issues[0] = { ...data.issues[0], impact: 99,
                     accepted: { issue: 'empty:region', reason: 'New stores', by: 'Ann',
                                 date: '2026-12-10' } } // prettier-ignore
  backend([ok(answer())], ok({ ...quality(), inputs: [{ input: 'sales', after: data,
    before: report({ score: 70.2, band: 'attention' }), fixes: ['fix_1'] }] })) // prettier-ignore
  render(<Dashboard workflow={WORKFLOW} step="board" dashboards={['board']} onStep={() => {}} />)
  const warning = await screen.findByRole('status', { name: 'Unused acceptances' })
  expect(warning.textContent).toContain('An acceptance in sales no longer matches any check')
  expect(warning.textContent).toContain('empty:fax — “Nobody faxes”')
  const issues = within(section()).getAllByRole('listitem', { name: /Empty values|Repeated ids/ })
  expect(issues.map((i) => i.getAttribute('aria-label'))).toEqual([
    'Repeated ids (id)',
    'Empty values (region)',
  ])
  expect(issues[1].textContent).toContain('Accepted as expected: “New stores” — Ann, 2026-12-10')
  const score = screen.getByRole('region', { name: 'Quality score' })
  expect(score.textContent).toContain('Before the fix steps 70,2 → now 84,5 (+14,3)')
})

test('a failed quality request is shown in the section only', async () => {
  backend([ok(answer())], () => new Response(JSON.stringify({ detail: 'nope' }), { status: 500 }))
  render(<Dashboard workflow={WORKFLOW} step="board" dashboards={['board']} onStep={() => {}} />)
  expect(await within(section()).findByText('Couldn’t load: nope')).toBeTruthy()
  expect(await screen.findByText('€ 3,4M')).toBeTruthy()
  expect(screen.queryByRole('alert')).toBeNull()
})

function renderEditable() {
  const onChange = vi.fn()
  const onReview = vi.fn()
  render(
    <Dashboard workflow={WORKFLOW} step="board" dashboards={['board']} onStep={() => {}}
      onChange={onChange} onReview={onReview} />,
  ) // prettier-ignore
  return { onChange, onReview }
}

test('Add fix step inserts the suggested step after the input; Review and Undo', async () => {
  backend([ok(answer())])
  const { onChange, onReview } = renderEditable()
  const empty = await within(section()).findByRole('listitem', { name: 'Empty values (region)' })
  // The repeated id has no automatic fix: no button.
  const repeated = within(section()).getByRole('listitem', { name: 'Repeated ids (id)' })
  expect(within(repeated).queryByRole('button', { name: 'Add fix step' })).toBeNull()
  fireEvent.click(within(empty).getByRole('button', { name: 'Add fix step' }))
  const changed = onChange.mock.lastCall![0] as Workflow
  expect(changed.steps.sales_fix_1).toEqual({
    tool: 'formula', input: 'sales', set: { region: "COALESCE(region, 'Unknown')" },
    fixes: 'sales',
  }) // prettier-ignore
  expect(changed.steps.board.inputs).toEqual(['sales_fix_1'])
  const notice = screen.getByRole('status', { name: 'Last change' })
  expect(notice.textContent).toContain('Added the fix step sales_fix_1 (formula) after sales')
  fireEvent.click(within(notice).getByRole('button', { name: 'Review on canvas' }))
  expect(onReview).toHaveBeenCalledWith('sales_fix_1')
  fireEvent.click(within(notice).getByRole('button', { name: 'Undo' }))
  // Undo works on the workflow shown (here still the original): the fix step is not in it.
  expect((onChange.mock.lastCall![0] as Workflow).steps).toEqual(WORKFLOW.steps)
}) // prettier-ignore

test('after a fix the section stays on that input, actions wait for the new scores; Undo', async () => {
  // Two inputs; the quality answers are released one by one by the test.
  const workflow: Workflow = {
    ...WORKFLOW,
    steps: { ...WORKFLOW.steps, orders: { tool: 'input', table: 'demo.sales.orders' },
      board: { ...WORKFLOW.steps.board, inputs: ['orders', 'sales'] } },
  } // prettier-ignore
  const entry = (input: string, fixes: string[] = []) => ({
    input,
    after: report({ step: input }),
    before: fixes.length ? report() : null,
    fixes,
  })
  const answers = [
    [entry('orders'), entry('sales')],
    [entry('orders'), entry('sales_fix_1', ['sales_fix_1'])],
  ]
  const pending: (() => void)[] = []
  const fetchMock = vi.fn((url: string) => {
    if (url !== '/api/quality') return Promise.resolve(ok(answer())())
    const inputs = answers.shift()!
    return new Promise<Response>((done) => pending.push(() => done(ok({ ...quality(), inputs })())))
  })
  vi.stubGlobal('fetch', fetchMock)
  const release = () => act(async () => pending.shift()!())
  function Editable() {
    const [current, setCurrent] = useState(workflow)
    return (
      <Dashboard workflow={current} step="board" dashboards={['board']} onStep={() => {}}
        onChange={setCurrent} />
    ) // prettier-ignore
  }
  render(<Editable />)
  const pressed = () =>
    within(within(section()).getByRole('group', { name: 'Input to check' }))
      .getAllByRole('button')
      .filter((b) => b.getAttribute('aria-pressed') === 'true')
      .map((b) => b.textContent)
  const fixButton = () =>
    within(within(section()).getByRole('listitem', { name: 'Empty values (region)' })).getByRole(
      'button',
      { name: 'Add fix step' },
    ) as HTMLButtonElement

  await vi.waitFor(() => expect(pending).toHaveLength(1))
  await release()
  fireEvent.click(within(section()).getByRole('button', { name: /^sales/ }))
  fireEvent.click(fixButton())
  // The new scores are still loading: still sales (not the first input), actions locked.
  await vi.waitFor(() => expect(pending).toHaveLength(1))
  expect(pressed()).toEqual([expect.stringMatching(/^sales/)])
  expect(fixButton().matches(':disabled')).toBe(true) // by the fieldset
  await release()
  expect(pressed()).toEqual([expect.stringMatching(/^sales_fix_1/)])

  // Undo: the answer without the fix is still cached, so straight back to sales.
  fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
  expect(pressed()).toEqual([expect.stringMatching(/^sales/)])
  expect(fixButton().matches(':disabled')).toBe(false)
  expect(callsTo(fetchMock as never, '/api/quality')).toHaveLength(2)
})

test('Accept as expected asks why, remembers the name, and writes quality.accept', async () => {
  localStorage.setItem('flowbench.quality.by', 'Ann')
  backend([ok(answer())])
  const { onChange } = renderEditable()
  const empty = await within(section()).findByRole('listitem', { name: 'Empty values (region)' })
  fireEvent.click(within(empty).getByRole('button', { name: 'Accept as expected…' }))
  const form = within(empty).getByRole('form', { name: 'Accept empty values as expected' })
  const accept = within(form).getByRole('button', { name: 'Accept' }) as HTMLButtonElement
  expect(accept.disabled).toBe(true) // a reason is required
  expect((within(form).getByLabelText('Your name') as HTMLInputElement).value).toBe('Ann')
  fireEvent.change(within(form).getByLabelText('Why is this expected?'), {
    target: { value: 'New stores have no region yet' },
  })
  fireEvent.change(within(form).getByLabelText('Your name'), { target: { value: 'Bo' } })
  fireEvent.click(accept)
  const changed = onChange.mock.lastCall![0] as Workflow
  expect(changed.steps.sales.quality).toEqual({
    accept: [{ issue: 'empty:region', reason: 'New stores have no region yet', by: 'Bo',
               date: expect.stringMatching(/^\d{4}-\d\d-\d\d$/) }],
  }) // prettier-ignore
  expect(localStorage.getItem('flowbench.quality.by')).toBe('Bo')
  expect(screen.getByRole('status', { name: 'Last change' }).textContent).toContain(
    'Accepted “empty values” in sales as expected',
  )
})

test('an unused acceptance can be removed; an accepted issue can count again', async () => {
  const data = report({ unused_accepted: [{ issue: 'empty:fax', reason: 'Nobody faxes' }] })
  data.issues[0] = { ...data.issues[0], accepted: { issue: 'empty:region', reason: 'Fine' } }
  const workflow: Workflow = {
    ...WORKFLOW,
    steps: { ...WORKFLOW.steps, sales: { ...WORKFLOW.steps.sales, quality: { accept: [
      { issue: 'empty:region', reason: 'Fine' }, { issue: 'empty:fax', reason: 'Nobody faxes' },
    ] } } },
  } // prettier-ignore
  backend([ok(answer())], ok({ ...quality(), inputs: [{ input: 'sales', after: data,
    before: null, fixes: [] }] })) // prettier-ignore
  const onChange = vi.fn()
  render(
    <Dashboard workflow={workflow} step="board" dashboards={['board']} onStep={() => {}}
      onChange={onChange} />,
  ) // prettier-ignore
  const unused = await screen.findByRole('status', { name: 'Unused acceptances' })
  fireEvent.click(
    within(unused).getByRole('button', { name: 'Remove the acceptance of empty:fax' }),
  )
  expect((onChange.mock.lastCall![0] as Workflow).steps.sales.quality).toEqual({
    accept: [{ issue: 'empty:region', reason: 'Fine' }],
  })
  const empty = within(section()).getByRole('listitem', { name: 'Empty values (region)' })
  expect(within(empty).queryByRole('button', { name: 'Accept as expected…' })).toBeNull()
  fireEvent.click(within(empty).getByRole('button', { name: 'Count it again' }))
  expect((onChange.mock.lastCall![0] as Workflow).steps.sales.quality).toEqual({
    accept: [{ issue: 'empty:fax', reason: 'Nobody faxes' }],
  })
})

test('Copy for the data owner copies the advice with a few example rows', async () => {
  const writeText = vi.fn(() => Promise.resolve())
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } })
  const fetchMock = backend([ok(answer())])
  render(<Dashboard workflow={WORKFLOW} step="board" dashboards={['board']} onStep={() => {}} />)
  const empty = await within(section()).findByRole('listitem', { name: 'Empty values (region)' })
  // Without onChange the section only shows: no buttons that change the workflow.
  expect(within(empty).queryByRole('button', { name: 'Add fix step' })).toBeNull()
  fireEvent.click(within(empty).getByRole('button', { name: 'Copy for the data owner' }))
  expect(await within(empty).findByRole('button', { name: 'Copied ✓' })).toBeTruthy()
  const [[, init]] = callsTo(fetchMock, '/api/quality/rows')
  expect(JSON.parse(String(init.body))).toMatchObject({ issues: ['empty:region'], limit: 5 })
  expect(writeText).toHaveBeenCalledWith(
    [
      'Data quality: empty values in demo.sales.orders (region)',
      '',
      '5 rows of 100 (5%) have no region.',
      '',
      'What to do: Fill in the missing values.',
      '',
      'Examples (1 of 5 rows):',
      '- region: (empty)',
    ].join('\n'),
  )
})

test('when the clipboard refuses, the message is shown to copy by hand', async () => {
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: () => Promise.reject(new Error('no')) } })
  backend([ok(answer())])
  render(<Dashboard workflow={WORKFLOW} step="board" dashboards={['board']} onStep={() => {}} />)
  const empty = await within(section()).findByRole('listitem', { name: 'Empty values (region)' })
  fireEvent.click(within(empty).getByRole('button', { name: 'Copy for the data owner' }))
  const text = await within(empty).findByRole('textbox', { name: 'Message for the data owner' })
  expect((text as HTMLTextAreaElement).value).toContain('What to do: Fill in the missing values.')
}) // prettier-ignore
