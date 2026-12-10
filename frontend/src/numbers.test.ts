import { describe, expect, test } from 'vitest'

import cases from './format-cases.json'
import { formatChange, formatValue } from './numbers.ts'

// The same cases as backend/tests/test_numbers.py.
describe('formatValue', () => {
  test.each(cases.values)('$value as $format in $locale', (c) => {
    expect(formatValue(c.value, c.format, c.locale)).toBe(c.full)
    expect(formatValue(c.value, c.format, c.locale, true)).toBe(c.short)
  })

  test('text and unknown locales', () => {
    expect(formatValue('North')).toBe('North')
    expect(formatValue(1500, 'currency', 'xx-XX')).toBe('€ 1.500') // falls back to nl-NL
  })
})

test.each(cases.changes)('formatChange($change, $locale)', (c) => {
  expect(formatChange(c.change, c.locale)).toBe(c.text)
})
