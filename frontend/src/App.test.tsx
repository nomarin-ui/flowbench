import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeAll, beforeEach, expect, test, vi } from 'vitest'

import App from './App.tsx'

beforeAll(() => {
  // React Flow measures elements; jsdom doesn't, so give it a no-op ResizeObserver.
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver
})

beforeEach(() => localStorage.clear())

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function backend() {
  const fetchMock = vi.fn((url: string) => {
    const body = url.startsWith('/api/workflows')
      ? [{ name: 'revenue-by-region', description: null, error: null }]
      : url.startsWith('/api/tables')
        ? []
        : { ok: true, issues: [], steps: {} }
    return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }))
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

test('starts empty, explains what to do, and Run says why it is unavailable', async () => {
  backend()
  render(<App />)
  expect(screen.getByDisplayValue('untitled')).toBeTruthy()
  expect(
    screen.getByText(/Drag a tool from the left onto the canvas, or open a workflow/),
  ).toBeTruthy()
  expect(screen.getByText('Select a step to see its settings.')).toBeTruthy()
  expect(await screen.findByRole('option', { name: 'revenue-by-region' })).toBeTruthy()
  const run = screen.getByRole('button', { name: 'Run' })
  expect(run.getAttribute('aria-disabled')).toBe('true')
  expect(run.getAttribute('title')).toBe('Select a step on the canvas first')
})

test('the getting started hint can be dismissed for good and shown again', async () => {
  backend()
  render(<App />)
  expect(await screen.findByRole('button', { name: 'Open the demo' })).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Got it' }))
  expect(screen.queryByRole('region', { name: 'Getting started' })).toBeNull()
  expect(localStorage.getItem('flowbench.gettingStarted.dismissed')).toBe('1')
  cleanup()
  render(<App />)
  expect(screen.queryByRole('region', { name: 'Getting started' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Getting started' }))
  expect(screen.getByRole('region', { name: 'Getting started' })).toBeTruthy()
})

test('says plainly when the server is unreachable', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
  render(<App />)
  expect(await screen.findByText(/Can’t reach the Flowbench server/)).toBeTruthy()
})
