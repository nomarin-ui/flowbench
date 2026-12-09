import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, describe, expect, test, vi } from 'vitest'

import type { ColumnOut, IssueOut, PlanOut, StepOut, TableOut } from './api.ts'
import { ConfigPanel } from './ConfigPanel.tsx'
import { emptyWorkflow, type StepConfig, type Workflow } from './workflow.ts'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const ORDERS: ColumnOut[] = [
  { name: 'order_id', type: 'integer' },
  { name: 'store_id', type: 'integer' },
  { name: 'amount', type: 'decimal' },
  { name: 'Order Date', type: 'date' },
]
const STORES: ColumnOut[] = [
  { name: 'store_id', type: 'integer' },
  { name: 'region', type: 'string' },
]
const TABLES: TableOut[] = [
  { name: 'demo.sales.orders', columns: ORDERS },
  { name: 'demo.sales.stores', columns: STORES },
]

function out(columns: ColumnOut[], ports = ['out']): StepOut['outputs'] {
  return Object.fromEntries(ports.map((p) => [p, { columns, result: null }]))
}

/** Render the panel for `step` (fed by `orders` and `stores`) and keep its edits. */
function setup(
  step: StepConfig,
  { issues = [] as IssueOut[], status = 'ok' as StepOut['status'] } = {},
) {
  let workflow: Workflow = {
    ...emptyWorkflow(),
    steps: {
      orders: { tool: 'input', table: 'demo.sales.orders' },
      stores: { tool: 'input', table: 'demo.sales.stores' },
      s: step,
    },
  }
  const plan: PlanOut = {
    ok: true,
    issues,
    steps: {
      orders: { tool: 'input', status: 'ok', issues: [], outputs: out(ORDERS) },
      stores: { tool: 'input', status: 'ok', issues: [], outputs: out(STORES) },
      s: { tool: step.tool, status, issues, outputs: {} },
    },
  }
  const calls = { rename: vi.fn(), remove: vi.fn(), uploaded: vi.fn() }
  function Harness() {
    const [w, setW] = useState(workflow)
    return (
      <ConfigPanel
        workflow={w}
        plan={plan}
        step="s"
        tables={TABLES}
        onChange={(next) => {
          workflow = next
          setW(next)
        }}
        onRename={calls.rename}
        onDelete={calls.remove}
        onUploaded={calls.uploaded}
      />
    )
  }
  render(<Harness />)
  return { config: () => workflow.steps.s, calls }
}

const pick = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } })

describe('common', () => {
  test('step names are checked before renaming', () => {
    const { calls } = setup({ tool: 'sort', input: 'orders' })
    const name = screen.getByLabelText('Step name')
    fireEvent.change(name, { target: { value: 'Bad Name' } })
    fireEvent.keyDown(name, { key: 'Enter' })
    expect(screen.getByText(/lowercase letters/)).toBeTruthy()
    fireEvent.change(name, { target: { value: 'orders' } })
    fireEvent.blur(name)
    expect(screen.getByText('another step has this name')).toBeTruthy()
    expect(calls.rename).not.toHaveBeenCalled()
    fireEvent.change(name, { target: { value: 'by_date' } })
    fireEvent.keyDown(name, { key: 'Enter' })
    expect(calls.rename).toHaveBeenCalledWith('s', 'by_date')
  })

  test('issues without a form field are shown at the top; blocked steps say why', () => {
    setup(
      { tool: 'filter' },
      {
        issues: [{ step: 's', message: "'input' is required", field: 'input' }],
        status: 'blocked',
      },
    )
    expect(screen.getByText("'input' is required")).toBeTruthy()
    expect(screen.getByText(/A step before this one has a problem/)).toBeTruthy()
  })

  test('delete', () => {
    const { calls } = setup({ tool: 'filter', input: 'orders' })
    fireEvent.click(screen.getByRole('button', { name: 'Delete step' }))
    expect(calls.remove).toHaveBeenCalledWith('s')
  })
})

describe('input', () => {
  test('choose a table', () => {
    const { config } = setup({ tool: 'input' })
    const select = screen.getByLabelText('Table')
    expect(within(select).getByRole('group', { name: 'demo.sales' })).toBeTruthy()
    pick('Table', 'demo.sales.stores')
    expect(config()).toEqual({ tool: 'input', table: 'demo.sales.stores' })
    expect(screen.getByText(/2 columns: store_id, region/)).toBeTruthy()
  })

  test('upload a CSV and use it', async () => {
    const added = { name: 'uploads.main.targets', columns: STORES }
    const fetchMock = vi
      .fn()
      .mockResolvedValue(new Response(JSON.stringify(added), { status: 201 }))
    vi.stubGlobal('fetch', fetchMock)
    const { config, calls } = setup({ tool: 'input' })
    const file = new File(['a,b\n1,2\n'], 'Targets.csv', { type: 'text/csv' })
    fireEvent.change(screen.getByLabelText('Upload CSV…'), { target: { files: [file] } })
    await vi.waitFor(() => expect(calls.uploaded).toHaveBeenCalledWith(added))
    expect(fetchMock.mock.calls[0][0]).toBe('/api/uploads?filename=Targets.csv')
    expect(config().table).toBe('uploads.main.targets')
  })

  test('upload errors are shown', async () => {
    const body = { detail: "table 'targets' already exists; rename the file" }
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status: 409 })),
    )
    setup({ tool: 'input' })
    const file = new File(['a\n1\n'], 'targets.csv')
    fireEvent.change(screen.getByLabelText('Upload CSV…'), { target: { files: [file] } })
    expect(await screen.findByText(/already exists/)).toBeTruthy()
  })
})

describe('select', () => {
  test('drop, rename and cast columns', () => {
    const { config } = setup({ tool: 'select', input: 'orders' })
    fireEvent.click(screen.getByLabelText('Keep order_id'))
    pick('Rename amount', 'revenue')
    pick('Type of Order Date', 'string')
    expect(config()).toEqual({
      tool: 'select',
      input: 'orders',
      drop: ['order_id'],
      rename: { amount: 'revenue' },
      cast: { 'Order Date': 'string' },
    })
    // Dropping a renamed column removes its rename; clearing the rename removes the map.
    fireEvent.click(screen.getByLabelText('Keep amount'))
    expect(config().rename).toBeUndefined()
    expect(config().drop).toEqual(['order_id', 'amount'])
  })

  test('switching to "left out" lists the kept columns', () => {
    const { config } = setup({ tool: 'select', input: 'orders', drop: ['order_id'] })
    fireEvent.click(screen.getByLabelText('are left out'))
    expect(config()).toEqual({
      tool: 'select',
      input: 'orders',
      keep: ['store_id', 'amount', 'Order Date'],
    })
    fireEvent.click(screen.getByLabelText('Keep order_id'))
    expect(config().keep).toEqual(['store_id', 'amount', 'Order Date', 'order_id'])
  })

  test('matches names in the file without regard to case', () => {
    setup({ tool: 'select', input: 'orders', drop: ['ORDER_ID'], rename: { Amount: 'x' } })
    expect(screen.getByLabelText('Keep order_id')).toHaveProperty('checked', false)
    expect(screen.getByLabelText('Rename amount')).toHaveProperty('value', 'x')
  })

  test('asks for an input first', () => {
    setup({ tool: 'select' })
    expect(screen.getByText(/input is connected/)).toBeTruthy()
  })
})

describe('filter', () => {
  test('type a condition, insert columns, see its issue', () => {
    const { config } = setup(
      { tool: 'filter', input: 'orders', where: 'x' },
      { issues: [{ step: 's', message: "unknown column 'x'", field: 'where' }] },
    )
    expect(screen.getByText("unknown column 'x'")).toBeTruthy()
    pick('Condition', 'amount > 100 AND ')
    const box = screen.getByLabelText('Condition') as HTMLTextAreaElement
    box.setSelectionRange(box.value.length, box.value.length)
    fireEvent.click(screen.getByRole('button', { name: 'Order Date' }))
    expect(config().where).toBe('amount > 100 AND "Order Date"')
  })
})

describe('formula', () => {
  test('add, name, write and reorder columns', () => {
    const { config } = setup(
      { tool: 'formula', input: 'orders', set: { a: '1' } },
      { issues: [{ step: 's', message: 'bad a', field: 'set.a' }] },
    )
    expect(screen.getByText('bad a')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: '+ Add column' }))
    expect(config().set).toEqual({ a: '1', new_column: '' })
    pick('Expression for new_column', 'amount * 2')
    const name = screen.getByLabelText('Column name 2')
    fireEvent.change(name, { target: { value: 'A' } })
    fireEvent.blur(name)
    expect(screen.getByText('already used in this step')).toBeTruthy()
    fireEvent.change(name, { target: { value: 'double' } })
    fireEvent.blur(name)
    fireEvent.click(screen.getByRole('button', { name: 'Move double up' }))
    expect(config().set).toEqual({ double: 'amount * 2', a: '1' })
    expect(Object.keys(config().set as object)).toEqual(['double', 'a'])
    fireEvent.click(screen.getByRole('button', { name: 'Remove a' }))
    fireEvent.click(screen.getByRole('button', { name: 'Remove double' }))
    expect('set' in config()).toBe(false)
  })
})

describe('sort', () => {
  test('add columns and set the direction', () => {
    const { config } = setup({ tool: 'sort', input: 'orders' })
    fireEvent.click(screen.getByRole('button', { name: '+ Add sort column' }))
    fireEvent.click(screen.getByRole('button', { name: '+ Add sort column' }))
    expect(config().by).toEqual({ order_id: 'asc', store_id: 'asc' })
    pick('Sort column 2', 'amount')
    pick('Direction for amount', 'desc')
    expect(config().by).toEqual({ order_id: 'asc', amount: 'desc' })
    // A column already used can't be picked twice.
    const options = within(screen.getByLabelText('Sort column 2')).getAllByRole('option')
    expect(options.map((o) => o.textContent)).not.toContain('order_id')
  })
})

describe('join', () => {
  test('keys pair left and right columns', () => {
    const { config } = setup({ tool: 'join', left: 'orders', right: 'stores' })
    fireEvent.click(screen.getByRole('button', { name: '+ Add key' }))
    expect(config().keys).toEqual(['store_id'])
    pick('Right key 1', 'region')
    expect(config().keys).toEqual([{ left: 'store_id', right: 'region' }])
    fireEvent.click(screen.getByRole('button', { name: '+ Add key' }))
    expect(config().keys).toEqual([
      { left: 'store_id', right: 'region' },
      { left: 'order_id', right: 'store_id' },
    ])
    fireEvent.click(screen.getByRole('button', { name: 'Remove key 1' }))
    expect(config().keys).toEqual([{ left: 'order_id', right: 'store_id' }])
  })

  test('keys can be added only once both sides are known', () => {
    setup({ tool: 'join', left: 'orders' })
    expect(screen.getByRole('button', { name: '+ Add key' })).toHaveProperty('disabled', true)
  })

  test('the first key picks the same name on the right when there is one', () => {
    const { config } = setup({ tool: 'join', left: 'stores', right: 'orders' })
    fireEvent.click(screen.getByRole('button', { name: '+ Add key' }))
    expect(config().keys).toEqual(['store_id'])
  })
})

describe('union', () => {
  test('mode and input order', () => {
    const { config } = setup({ tool: 'union', inputs: ['orders', 'stores'] })
    pick('Match columns', 'by_position')
    expect(config().mode).toBe('by_position')
    fireEvent.click(screen.getByRole('button', { name: 'Move stores up' }))
    expect(config().inputs).toEqual(['stores', 'orders'])
    pick('Match columns', 'by_name')
    expect('mode' in config()).toBe(false)
  })
})

describe('summarize', () => {
  test('groups and calculations', () => {
    const { config } = setup({ tool: 'summarize', input: 'orders' })
    fireEvent.click(screen.getByRole('button', { name: '+ Add group column' }))
    pick('Group column 1', 'store_id')
    fireEvent.click(screen.getByRole('button', { name: '+ Add calculation' }))
    expect(config().measures).toEqual({ count_order_id: { count: 'order_id' } })
    // An automatic name follows the function and column…
    pick('Function for count_order_id', 'sum')
    pick('Column for sum_order_id', 'amount')
    expect(config().measures).toEqual({ sum_amount: { sum: 'amount' } })
    // …until it is renamed by hand.
    const name = screen.getByLabelText('Output name 1')
    fireEvent.change(name, { target: { value: 'revenue' } })
    fireEvent.keyDown(name, { key: 'Enter' })
    pick('Function for revenue', 'avg')
    expect(config()).toEqual({
      tool: 'summarize',
      input: 'orders',
      group_by: ['store_id'],
      measures: { revenue: { avg: 'amount' } },
    })
  })

  test('a measure name may not repeat a group column', () => {
    setup({
      tool: 'summarize',
      input: 'orders',
      group_by: ['store_id'],
      measures: { n: { count: 'order_id' } },
    })
    const name = screen.getByLabelText('Output name 1')
    fireEvent.change(name, { target: { value: 'Store_ID' } })
    fireEvent.blur(name)
    expect(screen.getByText('already used in this step')).toBeTruthy()
  })
})
