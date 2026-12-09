import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeAll, expect, test, vi } from 'vitest'

import App from './App.tsx'

beforeAll(() => {
  // React Flow measures elements; jsdom doesn't, so give it a no-op ResizeObserver.
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test('starts with an empty workflow and lists saved ones', async () => {
  const fetchMock = vi.fn((url: string) => {
    const body = url.startsWith('/api/workflows')
      ? [{ name: 'revenue-by-region', description: null, error: null }]
      : { ok: true, issues: [], steps: {} }
    return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }))
  })
  vi.stubGlobal('fetch', fetchMock)

  render(<App />)

  expect(screen.getByDisplayValue('untitled')).toBeTruthy()
  expect(screen.getByText('Select a step to see its data.')).toBeTruthy()
  expect(await screen.findByRole('option', { name: 'revenue-by-region' })).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Run' })).toHaveProperty('disabled', true)
})

test('shows when the backend is unreachable', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('network down')))
  render(<App />)
  expect(await screen.findByText(/backend is unreachable/i)).toBeTruthy()
})
