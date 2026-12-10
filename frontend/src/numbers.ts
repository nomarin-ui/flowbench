// Number formatting for dashboards, the same as backend/app/engine/numbers.py: both are tested
// against format-cases.json, so tiles here and highlight sentences from the server agree.
// Written by hand (not Intl) so the two can't drift apart: Intl's compact notation differs
// per locale ("1,2 mln.") and per browser.

export type NumberFormat = 'number' | 'currency' | 'percent'
export type Locale = 'nl-NL' | 'en-GB' | 'en-US' | 'de-DE'
export const LOCALES: Locale[] = ['nl-NL', 'en-GB', 'en-US', 'de-DE']
export const FORMATS: NumberFormat[] = ['number', 'currency', 'percent']

// group separator, decimal separator, currency pattern, percent pattern
const PATTERNS: Record<Locale, [string, string, string, string]> = {
  'nl-NL': ['.', ',', '€ {}', '{}%'],
  'de-DE': ['.', ',', '{} €', '{} %'],
  'en-GB': [',', '.', '€{}', '{}%'],
  'en-US': [',', '.', '€{}', '{}%'],
}
const UNITS: [number, number, string][] = [
  [1e9, 1e9, 'B'],
  [1e6, 1e6, 'M'],
  [1e4, 1e3, 'k'],
]

function patterns(locale: string): [string, string, string, string] {
  return PATTERNS[locale as Locale] ?? PATTERNS['nl-NL']
}

export function roundHalfAway(value: number, decimals: number): number {
  const factor = 10 ** decimals
  const rounded = Math.floor(Math.abs(value) * factor + 0.5) / factor
  return value < 0 ? -rounded : rounded
}

export function digits(value: number, decimals: number, locale: string, trim = false): string {
  const [group, point] = patterns(locale)
  const rounded = roundHalfAway(value, decimals)
  let [whole, fraction = ''] = Math.abs(rounded).toFixed(decimals).split('.')
  if (trim && /^0*$/.test(fraction)) fraction = ''
  whole = whole.replace(/\B(?=(\d{3})+(?!\d))/g, group)
  return (rounded < 0 ? '-' : '') + whole + (fraction ? point + fraction : '')
}

/** A value as text: `full` (€ 412.000) or `short` (€ 412k); "–" when there is none. */
export function formatValue(
  value: unknown,
  format: string = 'number',
  locale: string = 'nl-NL',
  short = false,
): string {
  if (value === null || value === undefined) return '–'
  const n = typeof value === 'number' ? value : Number(value)
  if (typeof value === 'boolean' || !Number.isFinite(n)) return String(value)
  const [, , currency, percent] = patterns(locale)
  if (format === 'percent') return percent.replace('{}', digits(n * 100, 1, locale, true))
  let text: string | null = null
  if (short) {
    for (const [start, size, unit] of UNITS) {
      if (Math.abs(n) >= start) {
        const scaled = n / size
        text = digits(scaled, Math.abs(scaled) < 100 ? 1 : 0, locale, true) + unit
        break
      }
    }
  }
  if (text === null) {
    const small = Math.abs(n) < 100 && !Number.isInteger(n)
    text = digits(n, small ? 2 : 0, locale)
  }
  return format === 'currency' ? currency.replace('{}', text) : text
}

/** 0.123 → "+12%", -0.47 → "-47%" (whole percents). */
export function formatChange(change: number | null | undefined, locale: string = 'nl-NL'): string {
  if (change === null || change === undefined) return '–'
  const pct = roundHalfAway(change * 100, 0)
  const sign = pct > 0 ? '+' : pct < 0 ? '-' : ''
  return patterns(locale)[3].replace('{}', sign + digits(Math.abs(pct), 0, locale))
}
