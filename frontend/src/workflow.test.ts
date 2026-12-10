import { describe, expect, test } from 'vitest'

import { toEdges, toNodes } from './canvasGraph.ts'
import {
  addStep,
  chainKey,
  connect,
  createsLoop,
  deleteStep,
  disconnect,
  emptyWorkflow,
  links,
  moveStep,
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
