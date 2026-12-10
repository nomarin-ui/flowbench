// The roadmap demo, end to end, in Edge at laptop size. Screenshots go to
// e2e-results/screenshots/ so a person can look at what the tests saw.
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { expect, test, type Locator, type Page } from '@playwright/test'

const SHOTS = resolve(import.meta.dirname, '../e2e-results/screenshots')
const DEMO_STEPS = [
  'lines',
  'orders',
  'customers',
  'with_order',
  'joined',
  'revenue',
  'this_year',
  'by_region',
  'ranked',
]

const shot = (page: Page, name: string) => page.screenshot({ path: resolve(SHOTS, `${name}.png`) })
const node = (page: Page, name: string) => page.locator(`.react-flow__node[data-id="${name}"]`)
const dataArea = (page: Page) => page.getByRole('region', { name: 'Data' })
const runButton = (page: Page) => page.getByRole('button', { name: /^(Run|Running…)$/ })
const rowCount = (page: Page) => dataArea(page).getByText(/^[\d.,\s]+ rows/)

/** Every demo step is completely visible on the canvas. */
async function allStepsVisible(page: Page) {
  await expect
    .poll(async () => {
      for (const name of DEMO_STEPS) {
        if (!(await inside(node(page, name), page.locator('.canvas')))) return `${name} is cut off`
      }
      return 'all visible'
    })
    .toBe('all visible')
}

/** Click a step, after fitting the view like a user would when steps are out of sight. */
async function clickStep(page: Page, name: string) {
  await page.locator('.react-flow__controls-fitview').click()
  await node(page, name).click()
}

/** Start with the getting started hint already dismissed. */
async function skipHint(page: Page) {
  await page.addInitScript(() => localStorage.setItem('flowbench.gettingStarted.dismissed', '1'))
}

async function openDemo(page: Page) {
  await page.getByLabel('Open workflow').selectOption('revenue-by-region')
  await expect(node(page, 'ranked')).toBeVisible()
}

/** Is `inner` completely inside `outer` on screen? */
async function inside(inner: Locator, outer: Locator) {
  const a = await inner.boundingBox()
  const b = await outer.boundingBox()
  if (!a || !b) return false
  return (
    a.x >= b.x && a.y >= b.y && a.x + a.width <= b.x + b.width && a.y + a.height <= b.y + b.height
  )
}

/** Drag from one step's output dot to another step's input dot. */
async function connect(page: Page, from: string, port: string, to: string, slot: string) {
  const source = node(page, from).locator(`[data-handleid="out:${port}"]`)
  const target = node(page, to).locator(`[data-handleid="in:${slot}"]`)
  await source.hover()
  await page.mouse.down()
  const box = (await target.boundingBox())!
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 12 })
  await page.mouse.up()
}

test('1. getting started: shown on the first visit, dismissed for good, back with ?', async ({
  page,
}) => {
  await page.goto('/')
  const hint = page.getByRole('region', { name: 'Getting started' })
  await expect(hint).toBeVisible()
  await expect(hint.getByRole('button', { name: 'Open the demo' })).toBeVisible()
  await shot(page, '1-first-visit')
  await hint.getByRole('button', { name: 'Got it' }).click()
  await expect(hint).toBeHidden()
  await page.reload()
  await expect(page.getByRole('button', { name: 'Open the demo' })).toBeHidden()
  await page.getByRole('button', { name: 'Getting started' }).click()
  await expect(hint).toBeVisible()
})

test('2. the demo: open it from the hint and see the data of every step', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Open the demo' }).click()
  await expect(node(page, 'ranked')).toBeVisible()
  // All steps fit on screen after opening, and stay visible whatever is selected.
  await allStepsVisible(page)
  await shot(page, '2-demo-opened')

  for (const name of DEMO_STEPS) {
    await node(page, name).click()
    await expect(dataArea(page).getByRole('strong')).toHaveText(name)
    await expect(rowCount(page)).toBeVisible()
    await expect(dataArea(page).locator('.grid tbody tr').first()).toBeVisible()
    await allStepsVisible(page)
    await shot(page, `2-step-${name}`)
  }

  // Filter outputs: true and false.
  await node(page, 'this_year').click()
  const trueRows = await rowCount(page).textContent()
  await dataArea(page).getByRole('tab', { name: /false/ }).click()
  await expect(rowCount(page)).not.toHaveText(trueRows!)
  await shot(page, '2-this_year-false')
})

test('3. nothing selected: a clear message, and Run says why it is unavailable', async ({
  page,
}) => {
  await skipHint(page)
  await page.goto('/')
  await expect(dataArea(page)).toContainText('open a workflow, to get started')
  await openDemo(page)
  await expect(dataArea(page)).toHaveText('Click a step on the canvas to see its data.')
  await expect(page.getByRole('complementary', { name: 'Step settings' })).toHaveText(
    'Select a step to see its settings.',
  )
  await expect(runButton(page)).toHaveAttribute('aria-disabled', 'true')
  await expect(runButton(page)).toHaveAttribute('title', 'Select a step on the canvas first')
  await shot(page, '3-nothing-selected')
  await node(page, 'lines').click()
  await expect(rowCount(page)).toBeVisible()
  await expect(runButton(page)).toHaveAttribute('aria-disabled', 'false')
  await expect(runButton(page)).toHaveAttribute(
    'title',
    'Run the selected step again and refresh its data',
  )
})

test('4. a typo: plain errors, a blocked step points at it, fixing it refreshes the data', async ({
  page,
}) => {
  await skipHint(page)
  await page.goto('/')
  await openDemo(page)
  await node(page, 'this_year').click()
  await expect(rowCount(page)).toBeVisible()
  const condition = page.getByLabel('Condition')
  await condition.fill("stats = 'completed'")
  const alert = dataArea(page).getByRole('alert')
  await expect(alert).toContainText('This step can’t run yet')
  await expect(alert).toContainText("unknown column 'stats'")
  await expect(runButton(page)).toHaveAttribute('aria-disabled', 'true')
  await expect(runButton(page)).toHaveAttribute('title', /"this_year" can’t run: unknown column/)
  await shot(page, '4-typo')

  await node(page, 'by_region').click()
  await expect(alert).toContainText('A step before this one (this_year) has a problem')
  await expect(runButton(page)).toHaveAttribute('title', 'Fix "this_year" first')
  await shot(page, '4-blocked')

  // The link selects the broken step; fixing it brings data back without pressing Run.
  await alert.getByRole('button', { name: 'this_year' }).click()
  await page.getByLabel('Condition').fill("status = 'completed'")
  await expect(rowCount(page)).toBeVisible()
  await expect(dataArea(page).getByRole('alert')).toHaveCount(0)
  await shot(page, '4-fixed')
})

test('5. build Input → Join → Filter → Summarize from scratch and save it', async ({ page }) => {
  await skipHint(page)
  await page.goto('/')
  await page.getByLabel('Workflow name').fill('e2e-built')

  // The first step by drag and drop, the others by clicking the palette.
  await page
    .locator('.palette-tool', { hasText: 'Input' })
    .dragTo(page.locator('.react-flow__pane'), { targetPosition: { x: 520, y: 260 } })
  await expect(node(page, 'input_1')).toBeVisible()
  await page.getByLabel('Table').selectOption('demo.sales.orders')
  await page.getByLabel('Step name').fill('orders')
  await page.getByLabel('Step name').press('Enter')
  await expect(rowCount(page)).toBeVisible()

  await page.locator('.palette-tool', { hasText: 'Input' }).click()
  await page.getByLabel('Table').selectOption('demo.sales.stores')
  await page.getByLabel('Step name').fill('stores')
  await page.getByLabel('Step name').press('Enter')
  await page.locator('.palette-tool', { hasText: 'Join' }).click()
  await page.locator('.palette-tool', { hasText: 'Filter' }).click()
  await page.locator('.palette-tool', { hasText: 'Summarize' }).click()
  await page.locator('.react-flow__pane').click({ position: { x: 5, y: 5 } })
  await page.locator('.react-flow__controls-fitview').click()

  await connect(page, 'orders', 'out', 'join_1', 'left')
  await connect(page, 'stores', 'out', 'join_1', 'right')
  await connect(page, 'join_1', 'inner', 'filter_1', 'input')
  await connect(page, 'filter_1', 'true', 'summarize_1', 'input')
  await expect(page.locator('.react-flow__edge')).toHaveCount(4)

  await clickStep(page, 'join_1')
  await page.getByRole('button', { name: '+ Add key' }).click()
  await expect(page.getByLabel('Left key 1')).toHaveValue('store_id')
  await expect(rowCount(page)).toBeVisible()

  await clickStep(page, 'filter_1')
  await page.getByLabel('Condition').fill("status = 'completed'")
  await expect(rowCount(page)).toBeVisible()

  await clickStep(page, 'summarize_1')
  await page.getByRole('button', { name: '+ Add group column' }).click()
  await page.getByLabel('Group column 1').selectOption('region')
  await page.getByRole('button', { name: '+ Add calculation' }).click()
  await page.getByLabel(/^Function for /).selectOption('count_distinct')
  await page.getByLabel(/^Column for /).selectOption('order_id')
  await page.getByLabel('Output name 1').fill('orders')
  await page.getByLabel('Output name 1').press('Enter')
  await expect(dataArea(page).locator('.col-name')).toHaveText(['region', 'orders'])
  await shot(page, '5-built')

  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('status').first()).toContainText('Saved')
  const saved = readFileSync(
    resolve(import.meta.dirname, '../e2e-results/workflows/e2e-built.yaml'),
    'utf8',
  )
  expect(saved).toContain('summarize_1: {tool: summarize, input: filter_1, group_by: [region]')
  expect(saved).toContain('keys: [store_id]')
})

test('6. layout at 1366×768: data area fully visible, selected step stays in view', async ({
  page,
}) => {
  await skipHint(page)
  await page.goto('/')
  await openDemo(page)
  const viewport = page.viewportSize()!
  const area = (await dataArea(page).boundingBox())!
  expect(area.y + area.height).toBeLessThanOrEqual(viewport.height)
  expect(area.height).toBeGreaterThanOrEqual(220)
  expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBe(viewport.height)

  // The rightmost step, then the settings panel narrows the canvas: the step stays visible.
  await node(page, 'ranked').click()
  await expect(page.getByRole('complementary', { name: 'Step settings' })).toBeVisible()
  await expect.poll(() => inside(node(page, 'ranked'), page.locator('.canvas'))).toBe(true)
  await expect(rowCount(page)).toBeVisible()
  await shot(page, '6-rightmost-selected')
})

test('8. SQL opens below its toggle, inside the data area, and closes again', async ({
  page,
  context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await skipHint(page)
  await page.goto('/')
  await openDemo(page)
  await node(page, 'revenue').click()
  await expect(rowCount(page)).toBeVisible()
  const canvasBefore = await page.locator('.canvas').boundingBox()
  const area = (await dataArea(page).boundingBox())!
  const grid = dataArea(page).locator('.grid-scroll')
  const gridBefore = (await grid.boundingBox())!
  await shot(page, '8-sql-closed')

  const toggle = page.getByRole('button', { name: '▶ SQL' })
  await toggle.click()
  const box = page.getByRole('region', { name: 'SQL' })
  await expect(box).toContainText('SELECT')
  const toggleBox = (await page.getByRole('button', { name: '▼ SQL' }).boundingBox())!
  const sqlBox = (await box.boundingBox())!
  expect(sqlBox.y).toBeGreaterThanOrEqual(toggleBox.y + toggleBox.height)
  expect(sqlBox.y + sqlBox.height).toBeLessThanOrEqual(area.y + area.height)
  expect(sqlBox.height).toBeLessThanOrEqual(area.height * 0.4 + 2)
  // The SQL is long: it scrolls inside its own box.
  expect(await box.locator('pre').evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(true)
  expect(await page.locator('.canvas').boundingBox()).toEqual(canvasBefore)
  const gridOpen = (await grid.boundingBox())!
  expect(gridOpen.y).toBeGreaterThan(sqlBox.y + sqlBox.height - 1)
  await box.getByRole('button', { name: 'Copy' }).click()
  await expect(box.getByRole('button', { name: 'Copied' })).toBeVisible()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain('SELECT')
  await shot(page, '8-sql-open')

  await page.getByRole('button', { name: '▼ SQL' }).click()
  await expect(box).toBeHidden()
  expect(await grid.boundingBox()).toEqual(gridBefore)
  expect(await page.locator('.canvas').boundingBox()).toEqual(canvasBefore)
})

// ---------------------------------------------------------------- dashboard

async function openDashboardDemo(page: Page) {
  await skipHint(page)
  await page.goto('/')
  await page.getByLabel('Open workflow').selectOption('revenue-dashboard')
  await expect(node(page, 'board')).toBeVisible()
}

const viewButton = (page: Page, name: string) =>
  page.getByRole('group', { name: 'View' }).getByRole('button', { name })
const tile = (page: Page, name: string) =>
  page.getByRole('region', { name: 'KPI tiles' }).getByRole('region', { name, exact: true })
const card = (page: Page, name: string) => page.getByRole('region', { name, exact: true })

/** Wait until every chart has drawn its marks. */
async function chartsDrawn(page: Page, count: number) {
  await expect(page.locator('.chart-canvas svg path')).not.toHaveCount(0)
  await expect(page.locator('.chart-canvas svg')).toHaveCount(count)
}

test('9. dashboard: tiles, charts and highlights; click a bar to filter', async ({ page }) => {
  await openDashboardDemo(page)
  await node(page, 'board').click()
  await expect(dataArea(page)).toContainText('"board" is a dashboard')
  await expect(runButton(page)).toHaveAttribute('aria-disabled', 'true')
  await expect(page.getByLabel('Chart type of chart 1')).toHaveValue('auto')
  await expect(page.getByLabel('Chart type of chart 1').locator('option:checked')).toHaveText(
    'Auto (line)',
  )
  await shot(page, '9-dashboard-settings')

  await dataArea(page).getByRole('button', { name: 'Open dashboard' }).click()
  const dashboard = page.getByRole('main', { name: 'Dashboard' })
  await expect(dashboard.getByRole('heading', { name: 'Revenue', level: 1 })).toBeVisible()
  await expect(tile(page, 'Revenue')).toContainText(/€ [\d,]+[kM]/) // € 3,4M, nl-NL
  await expect(tile(page, 'Revenue')).toContainText(/vs Oct 2026/)
  await expect(tile(page, 'Average discount')).toContainText('%')
  await chartsDrawn(page, 4)
  const highlights = card(page, 'Highlights')
  await expect(highlights).toContainText('has the highest Revenue: € ')
  await highlights.getByText('Why?').first().click()
  await expect(highlights).toContainText('robust standard deviations')
  await shot(page, '9-dashboard')

  // Click the top bar (the largest region) of "Revenue by region": everything filters on it.
  const before = await tile(page, 'Revenue').locator('.kpi-value').textContent()
  const chart = card(page, 'Revenue by region').locator('.chart-canvas')
  await chart.scrollIntoViewIfNeeded()
  const box = (await chart.boundingBox())!
  await page.mouse.click(box.x + box.width * 0.4, box.y + 30)
  const chip = page.getByRole('region', { name: 'Filters' }).locator('.chip')
  await expect(chip).toContainText(/region = \w+/)
  await expect(tile(page, 'Revenue').locator('.kpi-value')).not.toHaveText(before ?? '')
  await expect(card(page, 'Revenue by region')).toContainText('✓')
  await shot(page, '9-dashboard-filtered')

  // Back to no filter: instant, from the browser's cache.
  await chip.getByRole('button').click()
  await expect(tile(page, 'Revenue').locator('.kpi-value')).toHaveText(before ?? '')

  // A date range without data: every tile says so.
  const filters = page.getByRole('region', { name: 'Filters' })
  await filters.getByLabel('From').fill('2030-01-01')
  await expect(tile(page, 'Revenue')).toContainText('No data for this filter')
  await expect(card(page, 'Revenue by region')).toContainText('No data for this filter')
  await shot(page, '9-dashboard-empty')
  await filters.getByLabel('From').fill('')
  await expect(tile(page, 'Revenue').locator('.kpi-value')).toHaveText(before ?? '')

  // The URL keeps the workflow and the view: a reload comes back to this dashboard.
  await expect(page).toHaveURL(/#workflow=revenue-dashboard&view=dashboard&step=board$/)
  await page.reload()
  await expect(dashboard.getByRole('heading', { name: 'Revenue', level: 1 })).toBeVisible()
  await expect(tile(page, 'Revenue').locator('.kpi-value')).toHaveText(before ?? '')

  await viewButton(page, 'Workflow').click()
  await expect(page).toHaveURL(/#workflow=revenue-dashboard$/)
  await expect(node(page, 'board')).toBeVisible()
})

/** Wait until the data-quality section has its report and its heat map is drawn. */
async function qualityShown(page: Page) {
  const quality = card(page, 'Data quality')
  await expect(quality.getByRole('region', { name: 'Quality score' })).toContainText('/ 100')
  await expect(quality.locator('.heatmap-canvas svg path')).not.toHaveCount(0)
  return quality
}

/** Click the heat-map cell in the row of `column`, `area`-th area (0 = Completeness). */
async function clickCell(page: Page, heat: Locator, column: string, area: number) {
  const texts = heat.locator('svg text')
  const label = (await texts.filter({ hasText: new RegExp(`^${column}$`) }).boundingBox())!
  const box = (await heat.boundingBox())!
  const plotLeft = label.x + label.width + 8
  const width = (box.x + box.width - 8 - plotLeft) / 4
  await page.mouse.click(plotLeft + width * (area + 0.5), label.y + label.height / 2)
}

/** Scroll the dashboard so that `locator` starts at the top of the screen. */
const scrollToTop = (locator: Locator) =>
  locator.evaluate((el) => el.scrollIntoView({ block: 'start' }))

test('10. data quality: scores per input and area, explained; a cell or issue shows its rows', async ({
  page,
}) => {
  await openDashboardDemo(page)
  await viewButton(page, 'Dashboard').click()
  const quality = await qualityShown(page)
  // One button per dashboard input; the first (revenue) is shown.
  const inputs = quality.getByRole('group', { name: 'Input to check' })
  await expect(inputs.getByRole('button')).toHaveText([/^revenue/, /^customers/])
  for (const area of ['Completeness', 'Uniqueness', 'Validity', 'Consistency'])
    await expect(quality.getByRole('region', { name: area })).toBeVisible()
  // The demo's planted problems in the revenue input (orders, lines and customers joined).
  const issues = quality.locator('.q-issues')
  await expect(issues).toContainText('Empty values')
  await expect(issues).toContainText('Negative numbers')
  await expect(issues).toContainText('Dates in the wrong order')
  await expect(issues).toContainText('Percentages outside 0–100%')
  await expect(issues).toContainText('signup_date, order_date') // orders before signup
  await scrollToTop(quality)
  await shot(page, '10-quality')

  // Customers: the empty regions and the repeated e-mail addresses.
  await inputs.getByRole('button', { name: /^customers/ }).click()
  await expect(issues).toContainText('Repeated values')
  await expect(issues).toContainText('email')
  const completeness = quality.getByRole('region', { name: 'Completeness' })
  await completeness.getByText('How is this calculated?').click()
  await expect(completeness).toContainText('The score is the weakest of the four areas')
  await expect(completeness).toContainText('checked values have a problem) =')
  await expect(completeness).toContainText('Empty values in region:')

  // Click the region × Completeness cell: the rows without a region.
  const heat = quality.locator('.heatmap-canvas')
  await heat.scrollIntoViewIfNeeded()
  await clickCell(page, heat, 'region', 0)
  const rows = quality.getByRole('region', { name: 'Affected rows' })
  await expect(rows).toContainText(/Rows with completeness problems in region · \d+ rows/)
  await expect(rows.getByRole('columnheader', { name: /region/ })).toBeVisible()
  await scrollToTop(quality.locator('.q-main'))
  await shot(page, '10-quality-rows')

  // An issue's "Show rows" does the same for that issue.
  await quality
    .getByRole('listitem', { name: 'Repeated values (email)' })
    .getByRole('button', { name: 'Show rows' })
    .click()
  await expect(rows).toContainText('Rows with repeated values (email)')
  await rows.getByRole('button', { name: 'Close' }).click()
  await expect(rows).toHaveCount(0)
})

test('11. data quality: add fix steps, the score rises, review on canvas; accept and copy', async ({
  page,
  context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await openDashboardDemo(page)
  await viewButton(page, 'Dashboard').click()
  const quality = await qualityShown(page)
  const inputs = quality.getByRole('group', { name: 'Input to check' })
  await inputs.getByRole('button', { name: /^customers/ }).click()
  const score = quality.getByRole('region', { name: 'Quality score' })
  await expect(score).toContainText('84,7 / 100')

  // Copy for the data owner: the advice and a few example rows on the clipboard.
  const repeated = quality.getByRole('listitem', { name: 'Repeated values (email)' })
  await repeated.getByRole('button', { name: 'Copy for the data owner' }).click()
  await expect(repeated.getByRole('button', { name: 'Copied ✓' })).toBeVisible()
  const copied = await page.evaluate(() => navigator.clipboard.readText())
  expect(copied).toContain('Data quality: repeated values in demo.sales.customers (email)')
  expect(copied).toMatch(/Examples \(2 of 2 rows\):\r?\n- customer_id: \d+/)

  // Add the suggested Unique step: the repeated e-mail addresses go, the score rises.
  await repeated.getByRole('button', { name: 'Add fix step' }).click()
  const notice = quality.getByRole('status', { name: 'Last change' })
  await expect(notice).toContainText('Added the fix step customers_fix_1 (unique) after customers')
  await expect(inputs.getByRole('button', { name: /^customers_fix_1/ })).toBeVisible()
  await expect(score).toContainText('Before the fix steps 84,7 → now 94,7 (+10)')
  await expect(quality.getByRole('listitem', { name: 'Repeated values (email)' })).toHaveCount(0)

  // And the Formula for the empty regions: nothing left, 100.
  const empty = quality.getByRole('listitem', { name: 'Empty values (region)' })
  await empty.getByRole('button', { name: 'Add fix step' }).click()
  await expect(score).toContainText('Before the fix steps 84,7 → now 100 (+15,3)')
  await expect(score.getByRole('list', { name: 'Fix steps' })).toContainText('customers_fix_2')
  await expect(quality.locator('.q-issues')).toContainText('No problems found.')
  await scrollToTop(quality)
  await shot(page, '11-quality-fixed')

  // Review on canvas: the workflow view, the fix step selected, between customers and the rest.
  await notice.getByRole('button', { name: 'Review on canvas' }).click()
  await expect(node(page, 'customers_fix_2')).toBeVisible()
  await expect(node(page, 'customers_fix_2')).toHaveClass(/selected/)
  await expect(page.getByRole('complementary', { name: 'Step settings' })).toContainText('Formula')
  await shot(page, '11-quality-canvas')

  // Back on the dashboard: the customers fixes reach the revenue input too (it joins
  // customers). Accept its negative revenue (refunds) as expected.
  await viewButton(page, 'Dashboard').click()
  const again = await qualityShown(page)
  await again
    .getByRole('group', { name: 'Input to check' })
    .getByRole('button', { name: /^revenue/ })
    .click()
  await expect(again.locator('.q-issues')).not.toContainText('Empty values')
  const negative = again.getByRole('listitem', { name: 'Negative numbers (revenue)' })
  await negative.getByRole('button', { name: 'Accept as expected…' }).click()
  await negative.getByLabel('Why is this expected?').fill('Refunds are negative')
  await negative.getByLabel('Your name').fill('Tester')
  await negative.getByRole('button', { name: 'Accept', exact: true }).click()
  await expect(negative).toContainText('Accepted as expected: “Refunds are negative” — Tester')
  await expect(negative.getByRole('button', { name: 'Count it again' })).toBeVisible()
  await expect(again.getByRole('region', { name: 'Validity' })).toContainText('100')
  await shot(page, '11-quality-accepted')
})

test.describe('dark mode', () => {
  test.use({ colorScheme: 'dark' })

  test('7. with the system in dark mode the app, canvas included, stays light', async ({
    page,
  }) => {
    await skipHint(page)
    await page.goto('/')
    await openDemo(page)
    await node(page, 'lines').click()
    await expect(rowCount(page)).toBeVisible()
    const background = await page
      .locator('.react-flow')
      .evaluate((el) => getComputedStyle(el).backgroundColor)
    // Transparent or white, never React Flow's dark #141414.
    expect(['rgba(0, 0, 0, 0)', 'rgb(255, 255, 255)']).toContain(background)
    await shot(page, '7-dark-mode')
  })

  test('7b. the dashboard follows dark mode', async ({ page }) => {
    await openDashboardDemo(page)
    await viewButton(page, 'Dashboard').click()
    await chartsDrawn(page, 4)
    await expect(card(page, 'Highlights')).toContainText('has the highest')
    const background = await page
      .getByRole('main', { name: 'Dashboard' })
      .evaluate((el) => getComputedStyle(el).backgroundColor)
    expect(background).toBe('rgb(17, 19, 21)')
    await shot(page, '7b-dark-dashboard')
    const quality = await qualityShown(page)
    await quality.getByRole('button', { name: /^customers/ }).click()
    await expect(quality.locator('.q-issues')).toContainText('Repeated values')
    await scrollToTop(quality)
    await shot(page, '7b-dark-quality')
  })
})
