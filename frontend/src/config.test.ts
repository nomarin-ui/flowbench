import { describe, expect, test } from 'vitest'

import {
  columnInExpression,
  entryIssues,
  generalIssues,
  inputColumns,
  joinKeys,
  keyPairs,
  measureList,
  measureMap,
  moveKey,
  renameKey,
  setField,
  uniqueName,
} from './config.ts'
import { emptyWorkflow, type Workflow } from './workflow.ts'

const workflow: Workflow = {
  ...emptyWorkflow(),
  steps: {
    a: { tool: 'input', table: 'demo.sales.orders' },
    f: { tool: 'filter', input: 'a', where: 'x > 1' },
    u: { tool: 'union', inputs: ['f.false', 'a'] },
  },
}
const plan = {
  ok: true,
  issues: [],
  steps: {
    a: {
      tool: 'input',
      status: 'ok' as const,
      issues: [],
      outputs: { out: { columns: [{ name: 'x', type: 'integer' }], result: null } },
    },
    f: {
      tool: 'filter',
      status: 'ok' as const,
      issues: [],
      outputs: {
        true: { columns: [{ name: 'x', type: 'integer' }], result: null },
        false: { columns: [{ name: 'x', type: 'integer' }], result: null },
      },
    },
  },
}

test('inputColumns follows the reference to the right output', () => {
  expect(inputColumns(workflow, plan, 'f', 'input')).toEqual([{ name: 'x', type: 'integer' }])
  expect(inputColumns(workflow, plan, 'u', 'inputs', 0)).toEqual([{ name: 'x', type: 'integer' }])
  expect(inputColumns(workflow, plan, 'u', 'inputs', 5)).toBeNull()
  expect(inputColumns(workflow, null, 'f', 'input')).toBeNull()
  expect(inputColumns(workflow, plan, 'a', 'input')).toBeNull()
})

describe('issues', () => {
  const issues = [
    { step: 'm', message: 'bad total', field: 'set.total' },
    { step: 'm', message: 'set must not be empty', field: 'set' },
    { step: 'm', message: 'input missing', field: 'input' },
    { step: 'm', message: 'general', field: null },
  ]
  test('form fields vs general issues', () => {
    expect(generalIssues(issues, 'formula').map((i) => i.message)).toEqual([
      'input missing',
      'general',
    ])
  })
  test('per-entry issues', () => {
    const { own, rest } = entryIssues(issues, 'set', ['total'])
    expect(own('total').map((i) => i.message)).toEqual(['bad total'])
    expect(rest.map((i) => i.message)).toEqual(['set must not be empty'])
  })
})

test('ordered maps keep their order when renamed or moved', () => {
  const map = { a: 1, b: 2, c: 3 }
  expect(Object.keys(renameKey(map, 'b', 'z'))).toEqual(['a', 'z', 'c'])
  expect(Object.keys(moveKey(map, 'c', -1))).toEqual(['a', 'c', 'b'])
  expect(Object.keys(moveKey(map, 'a', -1))).toEqual(['a', 'b', 'c'])
})

test('setField drops empty values', () => {
  expect(setField({ tool: 'select', drop: ['a'] }, 'drop', [])).toEqual({ tool: 'select' })
  expect(setField({ tool: 'union' }, 'mode', '')).toEqual({ tool: 'union' })
  expect(setField({ tool: 'sort' }, 'by', { a: 'asc' })).toEqual({ tool: 'sort', by: { a: 'asc' } })
})

test('uniqueName ignores case', () => {
  expect(uniqueName('total', ['Total', 'total_2'])).toBe('total_3')
  expect(uniqueName('total', [])).toBe('total')
})

test('join keys use the short form for same names', () => {
  const pairs = keyPairs(['store_id', { left: 'cust', right: 'customer_id' }])
  expect(pairs).toEqual([
    { left: 'store_id', right: 'store_id' },
    { left: 'cust', right: 'customer_id' },
  ])
  expect(joinKeys(pairs)).toEqual(['store_id', { left: 'cust', right: 'customer_id' }])
})

test('measures round-trip in order', () => {
  const measures = { revenue: { sum: 'amount' }, orders: { count: 'order_id' } }
  expect(measureMap(measureList(measures))).toEqual(measures)
  expect(Object.keys(measureMap(measureList(measures)))).toEqual(['revenue', 'orders'])
})

test('column names are quoted in expressions only when needed', () => {
  expect(columnInExpression('amount')).toBe('amount')
  expect(columnInExpression('Order Date')).toBe('"Order Date"')
  expect(columnInExpression('say "hi"')).toBe('"say ""hi"""')
})
