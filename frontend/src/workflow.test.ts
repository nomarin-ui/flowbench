import { describe, expect, test } from 'vitest'

import { toEdges, toNodes } from './canvasGraph.ts'
import {
  acceptIssue,
  addFixStep,
  addStep,
  chainKey,
  connect,
  createsLoop,
  deleteStep,
  disconnect,
  emptyWorkflow,
  links,
  moveStep,
  removeAcceptance,
  removeFixStep,
  renameStep,
  type Workflow,
} from './workflow.ts'

function sample(): Workflow {
  return {
    ...emptyWorkflow('t'),
    steps: {
      orders: { tool: 'input', table: 'demo.sales.orders' },
      stores: { tool: 'input', table: 'demo.sales.stores' },
      j: { tool: 'join', left: 'orders', right: 'stores', keys: ['store_id'] },
      f: { tool: 'filter', input: 'j', where: "status = 'completed'" },
      s: { tool: 'sort', input: 'f.false', by: { order_id: 'asc' } },
      u: { tool: 'union', inputs: ['f', 'j.left_unmatched'] },
    },
    layout: { orders: [0, 0] },
  }
}

describe('links', () => {
  test('reads every connection with its port and slot', () => {
    expect(links(sample())).toEqual([
      { source: 'orders', port: 'out', target: 'j', slot: 'left', index: 0 },
      { source: 'stores', port: 'out', target: 'j', slot: 'right', index: 0 },
      { source: 'j', port: 'inner', target: 'f', slot: 'input', index: 0 },
      { source: 'f', port: 'false', target: 's', slot: 'input', index: 0 },
      { source: 'f', port: 'true', target: 'u', slot: 'inputs', index: 0 },
      { source: 'j', port: 'left_unmatched', target: 'u', slot: 'inputs', index: 1 },
    ])
  })

  test('ignores references to steps that do not exist', () => {
    const w = { ...emptyWorkflow(), steps: { f: { tool: 'filter', input: 'ghost' } } }
    expect(links(w)).toEqual([])
  })
})

describe('edits', () => {
  test('addStep picks a free name and stores the position', () => {
    let w = emptyWorkflow()
    const first = addStep(w, 'filter', [10.4, 20.6])
    w = first.workflow
    const second = addStep(w, 'filter', [0, 0])
    expect([first.name, second.name]).toEqual(['filter_1', 'filter_2'])
    expect(second.workflow.steps.filter_1).toEqual({ tool: 'filter' })
    expect(second.workflow.layout?.filter_1).toEqual([10, 21])
  })

  test('connect writes plain names for default ports and step.port otherwise', () => {
    let w = sample()
    w = connect(w, 'j', 'inner', 's', 'input')
    expect(w.steps.s.input).toBe('j')
    w = connect(w, 'j', 'right_unmatched', 's', 'input')
    expect(w.steps.s.input).toBe('j.right_unmatched')
    w = connect(w, 'f', 'true', 'j', 'left') // would make a loop: ignored
    expect(w.steps.j.left).toBe('orders')
  })

  test('union inputs grow and do not repeat', () => {
    let w = sample()
    w = connect(w, 'orders', 'out', 'u', 'inputs')
    w = connect(w, 'orders', 'out', 'u', 'inputs')
    expect(w.steps.u.inputs).toEqual(['f', 'j.left_unmatched', 'orders'])
    w = disconnect(w, 'u', 'inputs', 1)
    expect(w.steps.u.inputs).toEqual(['f', 'orders'])
  })

  test('disconnect clears a single slot', () => {
    const w = disconnect(sample(), 'j', 'right')
    expect('right' in w.steps.j).toBe(false)
    expect(w.steps.j.left).toBe('orders')
  })

  test('deleteStep removes it, its position and every reference to it', () => {
    const w = deleteStep(sample(), 'f')
    expect('f' in w.steps).toBe(false)
    expect('input' in w.steps.s).toBe(false)
    expect(w.steps.u.inputs).toEqual(['j.left_unmatched'])
    const w2 = deleteStep(sample(), 'orders')
    expect(w2.layout).toEqual({})
    expect('left' in w2.steps.j).toBe(false)
  })

  test('renameStep keeps fix steps pointing at the step they fix', () => {
    const w = sample()
    const fix = { tool: 'filter', input: 'f', fixes: 'f', where: 'x > 0' }
    const fixed = { ...w, steps: { ...w.steps, fix } }
    expect(renameStep(fixed, 'f', 'completed').steps.fix.fixes).toBe('completed')
    expect(renameStep(fixed, 'fix', 'fix_2').steps.fix_2.fixes).toBe('f')
  })

  test('renameStep updates references with and without ports', () => {
    const w = renameStep(sample(), 'f', 'completed')
    expect(Object.keys(w.steps)).toEqual(['orders', 'stores', 'j', 'completed', 's', 'u'])
    expect(w.steps.s.input).toBe('completed.false')
    expect(w.steps.u.inputs).toEqual(['completed', 'j.left_unmatched'])
    expect(renameStep(sample(), 'f', 'j')).toEqual(sample()) // name taken: no change
  })

  test('moveStep and createsLoop', () => {
    expect(moveStep(sample(), 'f', [5.2, 6.7]).layout?.f).toEqual([5, 7])
    expect(createsLoop(sample(), 's', 'orders')).toBe(true)
    expect(createsLoop(sample(), 'orders', 's')).toBe(false)
  })

  test('edits never change the original workflow', () => {
    const w = sample()
    const copy = structuredClone(w)
    connect(w, 'orders', 'out', 'u', 'inputs')
    disconnect(w, 'j', 'left')
    deleteStep(w, 'j')
    renameStep(w, 'j', 'joined')
    expect(w).toEqual(copy)
  })
})

describe('chainKey', () => {
  test('editing a downstream step keeps the upstream key', () => {
    const w = sample()
    const edited = { ...w, steps: { ...w.steps, s: { ...w.steps.s, by: { order_id: 'desc' } } } }
    expect(chainKey(edited, 'f')).toBe(chainKey(w, 'f'))
    expect(chainKey(edited, 's')).not.toBe(chainKey(w, 's'))
  })

  test('editing an upstream step changes the keys after it', () => {
    const w = sample()
    const edited = {
      ...w,
      steps: { ...w.steps, orders: { tool: 'input', table: 'demo.sales.returns' } },
    }
    expect(chainKey(edited, 'j')).not.toBe(chainKey(w, 'j'))
    expect(chainKey(edited, 'stores')).toBe(chainKey(w, 'stores'))
  })

  test('the order of formula assignments matters', () => {
    const a = { ...emptyWorkflow(), steps: { m: { tool: 'formula', set: { x: '1', y: 'x' } } } }
    const b = { ...emptyWorkflow(), steps: { m: { tool: 'formula', set: { y: 'x', x: '1' } } } }
    expect(chainKey(a, 'm')).not.toBe(chainKey(b, 'm'))
  })

  test('moving a step on the canvas keeps the key', () => {
    expect(chainKey(moveStep(sample(), 'f', [300, 300]), 'f')).toBe(chainKey(sample(), 'f'))
  })
})

describe('canvas graph', () => {
  test('nodes carry status, issues, slots and ports', () => {
    const plan = {
      ok: false,
      issues: [],
      steps: {
        f: {
          tool: 'filter',
          status: 'error' as const,
          issues: [{ step: 'f', message: 'unknown column', field: 'where' }],
          outputs: {},
        },
      },
    }
    const nodes = toNodes(sample(), plan)
    const f = nodes.find((n) => n.id === 'f')
    expect(f?.data).toMatchObject({
      status: 'error',
      issues: ['unknown column'],
      slots: ['input'],
      ports: ['true', 'false'],
    })
    expect(nodes.find((n) => n.id === 'orders')?.position).toEqual({ x: 0, y: 0 })
    expect(nodes.find((n) => n.id === 'j')?.data.ports).toEqual([
      'inner',
      'left_unmatched',
      'right_unmatched',
    ])
  })

  test('edges connect port handles to slot handles', () => {
    const edges = toEdges(sample())
    expect(edges.find((e) => e.target === 's')).toMatchObject({
      source: 'f',
      sourceHandle: 'out:false',
      targetHandle: 'in:input',
    })
    expect(new Set(edges.map((e) => e.id)).size).toBe(edges.length)
  })
})

describe('data-quality edits', () => {
  function board(): Workflow {
    return {
      ...emptyWorkflow('q'),
      steps: {
        customers: { tool: 'input', table: 'demo.sales.customers' },
        orders: { tool: 'input', table: 'demo.sales.orders' },
        j: { tool: 'join', left: 'orders', right: 'customers', keys: ['customer_id'] },
        board: { tool: 'dashboard', inputs: ['j', 'customers'] },
      },
      layout: { customers: [100, 100], orders: [100, 300], j: [400, 200], board: [700, 200] },
    }
  }
  const unique = {
    tool: 'unique',
    keys: ['email'],
    keep: 'first',
    order_by: { customer_id: 'asc' },
  }
  const fill = { tool: 'formula', set: { region: "COALESCE(region, 'Unknown')" } }

  test('a fix step goes right after the input; every step that read it reads the fix', () => {
    const { workflow, name } = addFixStep(board(), 'customers', unique)
    expect(name).toBe('customers_fix_1')
    expect(workflow.steps.customers_fix_1).toEqual({
      tool: 'unique', input: 'customers', keys: ['email'], keep: 'first',
      order_by: { customer_id: 'asc' }, fixes: 'customers',
    }) // prettier-ignore
    expect(workflow.steps.board.inputs).toEqual(['j', 'customers_fix_1'])
    expect(workflow.steps.j.right).toBe('customers_fix_1')
    expect(workflow.steps.j.left).toBe('orders')
    // Placed below the input, not on top of another step.
    expect(workflow.layout?.customers_fix_1).toEqual([140, 210])
  })

  test('a second fix chains after the first and fixes the same step', () => {
    const first = addFixStep(board(), 'customers', unique)
    const second = addFixStep(first.workflow, 'customers_fix_1', fill)
    expect(second.name).toBe('customers_fix_2')
    expect(second.workflow.steps.customers_fix_2).toMatchObject({
      input: 'customers_fix_1',
      fixes: 'customers',
    })
    expect(second.workflow.steps.customers_fix_1.input).toBe('customers')
    expect(second.workflow.steps.board.inputs).toEqual(['j', 'customers_fix_2'])
    expect(chainOf(second.workflow)).toEqual(['customers', 'customers_fix_1', 'customers_fix_2'])
  })

  test('a fix of a port reads that port; only refs to that port move', () => {
    const w = board()
    w.steps.board.inputs = ['j.left_unmatched', 'j']
    const { workflow, name } = addFixStep(w, 'j.left_unmatched', fill)
    expect(name).toBe('j_fix_1')
    expect(workflow.steps.j_fix_1).toMatchObject({ input: 'j.left_unmatched', fixes: 'j' })
    expect(workflow.steps.board.inputs).toEqual(['j_fix_1', 'j'])
  })

  test('removing a fix step puts its input back', () => {
    const first = addFixStep(board(), 'customers', unique)
    const second = addFixStep(first.workflow, 'customers_fix_1', fill)
    const removed = removeFixStep(second.workflow, 'customers_fix_1')
    expect('customers_fix_1' in removed.steps).toBe(false)
    expect(removed.steps.customers_fix_2.input).toBe('customers')
    expect(removed.steps.j.right).toBe('customers_fix_2')
    const none = removeFixStep(removeFixStep(second.workflow, 'customers_fix_2'), 'customers_fix_1')
    expect(none.steps).toEqual(board().steps)
    expect(Object.keys(none.layout ?? {})).toEqual(Object.keys(board().layout ?? {}))
  })

  test('accepting writes quality.accept once per issue; removing cleans up', () => {
    const one = acceptIssue(board(), 'customers', {
      issue: 'empty:region', reason: 'Optional', by: '', date: '2026-12-10',
    }) // prettier-ignore
    expect(one.steps.customers.quality).toEqual({
      accept: [{ issue: 'empty:region', reason: 'Optional', date: '2026-12-10' }],
    })
    const again = acceptIssue(one, 'customers', { issue: 'empty:region', reason: 'Really', by: 'Ann' })
    const two = acceptIssue(again, 'customers', { issue: 'spaces:name', reason: 'Fine' })
    expect((two.steps.customers.quality as { accept: unknown[] }).accept).toEqual([
      { issue: 'empty:region', reason: 'Really', by: 'Ann' },
      { issue: 'spaces:name', reason: 'Fine' },
    ])
    const fewer = removeAcceptance(two, ['customers_fix_1', 'customers'], 'empty:region')
    expect((fewer.steps.customers.quality as { accept: unknown[] }).accept).toHaveLength(1)
    const none = removeAcceptance(fewer, ['customers'], 'spaces:name')
    expect(none.steps.customers).toEqual(board().steps.customers)
    expect(removeAcceptance(none, ['customers'], 'nothing')).toBe(none)
  }) // prettier-ignore

  function chainOf(workflow: Workflow): string[] {
    const chain = ['customers']
    for (;;) {
      const next = Object.entries(workflow.steps).find(
        ([, c]) => c.fixes === 'customers' && c.input === chain[chain.length - 1],
      )
      if (!next) return chain
      chain.push(next[0])
    }
  }
})
