import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'

import { Palette } from './Palette.tsx'

afterEach(cleanup)

test('shows the nine tools and adds one on click', () => {
  const onAdd = vi.fn()
  render(<Palette onAdd={onAdd} />)
  const tools = screen.getAllByRole('button')
  expect(tools.map((b) => b.textContent?.slice(1))).toEqual([
    'Input',
    'Select',
    'Filter',
    'Formula',
    'Sort',
    'Join',
    'Union',
    'Summarize',
    'Dashboard',
  ])
  fireEvent.click(screen.getByText('Join'))
  expect(onAdd).toHaveBeenCalledWith('join')
})
