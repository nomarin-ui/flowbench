import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'

import type { DashboardOut } from './api.ts'
import { Dashboard } from './Dashboard.tsx'
import { ToolForm } from './ToolForms.tsx'
import type { Workflow } from './workflow.ts'

// ECharts is tested through its options (dashboard.test.ts) and in the browser (e2e).
vi.mock('./Chart.tsx', () => ({
  Chart: ({ chart }: { chart: { label: string; points: unknown[] } }) => (
    <div>{`${chart.label}: ${chart.points.length} points`}</div>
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
    quality: [{ source: 'sales', row_count: 100, duplicate_rows: 2,
                columns: [{ column: 'region', type: 'string', empty: 5, problems: [] }] }],
    ...change,
  } // prettier-ignore
}

function backend(responses: (() => Response)[]) {
  const fetchMock = vi.fn(() => Promise.resolve((responses.shift() ?? responses[0])()))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}
const ok = (body: unknown) => () => new Response(JSON.stringify(body), { status: 200 })

const tile = (name: string) =>
  within(screen.getByRole('region', { name: 'KPI tiles' })).getByRole('region', { name })

test('shows loading, then tiles in the dashboard locale, highlights and data quality', async () => {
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
  const quality = screen.getByRole('region', { name: 'Data quality' })
  expect(quality.textContent).toContain('100 rows · 2 duplicate rows')
  expect(quality.textContent).toContain('5 empty (5%)')
  const body = JSON.parse(
    String(
      (fetchMock.mock.calls[0] as unknown[])[1] &&
        (fetchMock.mock.calls[0] as [string, RequestInit])[1].body,
    ),
  )
  expect(body).toMatchObject({ step: 'board', overview: true, filters: {} })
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
  expect(screen.getAllByText('Couldn’t load: boom').length).toBeGreaterThanOrEqual(4)
})

test('choosing a filter value asks again without the overview and shows a chip', async () => {
  const fetchMock = backend([ok(answer()), ok(answer())])
  render(<Dashboard workflow={WORKFLOW} step="board" dashboards={['board']} onStep={() => {}} />)
  await screen.findByText('€ 3,4M')
  fireEvent.click(screen.getByRole('checkbox', { name: '(empty)' }))
  expect(screen.getByText('region = (empty)')).toBeTruthy()
  await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2))
  const body = JSON.parse(String((fetchMock.mock.calls[1] as [string, RequestInit])[1].body))
  expect(body).toMatchObject({ overview: false, filters: { region: [null] } })
  fireEvent.click(screen.getByRole('button', { name: 'Remove the region filter' }))
  expect(screen.queryByText('region = (empty)')).toBeNull()
  expect(fetchMock).toHaveBeenCalledTimes(2) // the unfiltered answer is cached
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
