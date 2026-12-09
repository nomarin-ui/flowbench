import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, beforeAll, expect, test } from 'vitest'

import type { ResultOut } from './api.ts'
import { DataGrid } from './DataGrid.tsx'

beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver
  // jsdom lays nothing out; the virtualizer reads the scroll box size from these.
  Object.defineProperty(HTMLElement.prototype, 'clientHeight', { configurable: true, value: 400 })
  Object.defineProperty(HTMLElement.prototype, 'clientWidth', { configurable: true, value: 800 })
})

afterEach(cleanup)

function result(rowCount: number): ResultOut {
  return {
    sql: 'SELECT 1',
    columns: [
      { name: 'region', type: 'string' },
      { name: 'revenue', type: 'decimal' },
    ],
    rows: Array.from({ length: rowCount }, (_, i) => [i === 0 ? null : `r${i}`, i * 1.5]),
    row_count: rowCount,
    truncated: false,
    profile: [
      {
        column: 'region',
        non_empty: rowCount - 1,
        empty: 1,
        distinct: rowCount - 1,
        min: 'r1',
        max: 'r9',
      },
      { column: 'revenue', non_empty: rowCount, empty: 0, distinct: rowCount, min: 0, max: 99 },
    ],
    warnings: [],
    error: null,
  }
}

test('headers show the type and profile of each column', () => {
  render(<DataGrid result={result(10)} />)
  const headers = screen.getAllByRole('columnheader')
  expect(headers.map((h) => h.textContent)).toEqual([
    '#',
    'regionstring9 distinct · 1 emptyr1 … r9',
    'revenuedecimal10 distinct0 … 99',
  ])
})

test('cells: empty values are marked, numbers right-aligned', () => {
  render(<DataGrid result={result(3)} />)
  const rows = screen.getAllByRole('row').slice(1)
  expect(
    rows.map((r) =>
      within(r)
        .getAllByRole('cell')
        .map((c) => c.textContent),
    ),
  ).toEqual([
    ['1', 'empty', '0'],
    ['2', 'r1', '1.5'],
    ['3', 'r2', '3'],
  ])
  expect(screen.getByText('empty').className).toBe('cell-null')
  expect(screen.getByText('1.5').className).toBe('cell-num')
})

test('only the visible rows are rendered', () => {
  render(<DataGrid result={result(1000)} />)
  const rendered = screen.getAllByRole('row').length
  expect(rendered).toBeGreaterThan(10)
  expect(rendered).toBeLessThan(100)
})

test('no rows', () => {
  render(<DataGrid result={result(0)} />)
  expect(screen.getByText('No rows.')).toBeTruthy()
})
