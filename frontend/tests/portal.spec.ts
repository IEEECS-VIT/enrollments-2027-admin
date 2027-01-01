import { test, expect } from '@playwright/test'

test('manage a domain and its children, then verify the dashboard', async ({ page }) => {
  await page.goto('/')
  const domainCard = page.locator('.stat').filter({ hasText: /^Domains/ })
  await expect(domainCard).toContainText('3')
  await page.getByRole('link', { name: 'Add domain' }).click()
  const form = page.getByRole('dialog', { name: 'Add domain' })
  await form.getByLabel('Name').fill('Research')
  await form.getByLabel('Code').fill('RES')
  await form.getByRole('button', { name: 'Add domain' }).click()
  const card = page.getByRole('article').filter({ hasText: 'Research' })
  await card.getByRole('button', { name: 'Manage subdomains' }).click()
  await page.getByRole('button', { name: 'Add subdomain' }).click()
  const sub = page.getByRole('dialog', { name: 'Add subdomain' })
  await sub.getByLabel('Name').fill('Theory')
  await sub.getByLabel('Code').fill('TH')
  await sub.getByRole('button', { name: 'Add subdomain' }).click()
  await page.getByRole('button', { name: 'Edit Theory' }).click()
  await page.getByLabel('Name', { exact: true }).fill('Logic')
  await page.getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByRole('dialog').getByRole('link', { name: /Logic/ })).toBeVisible()
  await page.getByRole('button', { name: 'Close dialog' }).click()
  await card.getByRole('button', { name: 'Delete Research' }).click()
  await page.getByRole('button', { name: 'Delete', exact: true }).click()
  await expect(page.getByRole('alert')).toHaveText(/Remove the subdomains/)
  await page.getByRole('button', { name: 'Cancel' }).click()
  await page.getByRole('link', { name: 'Dashboard', exact: true }).click()
  await expect(domainCard).toContainText('4')
  await page.getByRole('link', { name: /Subdomains/ }).click()
  await page.getByRole('button', { name: 'Delete Logic' }).click()
  await page.getByRole('button', { name: 'Delete', exact: true }).click()
  await card.getByRole('button', { name: 'Delete Research' }).click()
  await page.getByRole('button', { name: 'Delete', exact: true }).click()
  await expect(card).toHaveCount(0)
})

test('referenced subdomains stay in the catalog', async ({ page }) => {
  await page.goto('/domains?expanded=1')
  const remove = page.getByRole('button', { name: 'Delete Web Development' })
  await remove.click()
  await page.getByRole('button', { name: 'Delete', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('applications or questions on file')
  await page.getByRole('button', { name: 'Cancel' }).click()
  await page.reload()
  await expect(remove).toBeVisible()
})

test('round lifecycle, draft deletion and refreshed dashboard', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('link', { name: 'Create round' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Create round' }).click()
  await expect(page.locator('article')).toHaveCount(4)
  const draft = page.locator('article').filter({ hasText: 'Round 04' })
  await expect(draft.getByRole('button', { name: 'Activate' })).toBeDisabled()
  await page.getByRole('button', { name: 'Delete Round 04' }).click()
  await page.getByRole('button', { name: 'Delete round', exact: true }).click()
  await expect(draft).toHaveCount(0)
  await page.getByRole('button', { name: 'Close', exact: true }).click()
  await page.getByRole('button', { name: 'Close round' }).click()
  await page.getByRole('button', { name: 'Activate', exact: true }).click()
  await page.getByRole('button', { name: 'Activate round' }).click()
  await page.getByRole('link', { name: 'Dashboard', exact: true }).click()
  await expect(page.locator('.hero')).toContainText('Round 03')
  await page.reload()
  await expect(page.locator('.hero')).toContainText('Round 03')
})

test('mobile menu, session and navigation', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/')
  await page.getByLabel('Open navigation').click()
  await page.getByRole('link', { name: 'Question bank', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Question bank' })).toBeVisible()
  await page.getByLabel('Open navigation').click()
  await page.getByRole('button', { name: 'Log out' }).click()
  await page.getByRole('button', { name: 'Open demo' }).click()
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
})

test('student and admin cards appear below setup totals and above rounds', async ({ page }) => {
  await page.goto('/')
  const totals = page.locator('.account-stat')
  await expect(totals).toHaveText(['Students1,248', 'Admins12'])
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 })
    const questions = await page.locator('.stat').filter({ hasText: 'Questions' }).boundingBox()
    const students = await totals.first().boundingBox()
    const admins = await totals.last().boundingBox()
    const rounds = await page.locator('.dashboard-bottom').boundingBox()
    expect(students!.y).toBeGreaterThan(questions!.y + questions!.height)
    expect(admins!.y).toEqual(students!.y)
    expect(rounds!.y).toBeGreaterThan(admins!.y + admins!.height)
  }
})

test('round participation follows the active round, including resets, without counting subdomains twice', async ({ page }) => {
  await page.clock.install()
  await page.goto('/')
  const panel = page.getByRole('region', { name: /Round participation/ })
  await expect(panel).toContainText('even before submitting')
  await expect(panel.getByRole('button')).toContainText('Counted at')
  const total = panel.locator('.participation-total strong')
  await expect(panel.getByRole('heading')).toContainText('Round 02')
  await expect(total).toHaveText('2')
  await expect(panel.locator('dt')).toHaveText(['Technical', 'Design', 'Management'])
  await expect(panel.locator('dd')).toHaveText(['2', '0', '0'])
  await page.evaluate(async () => {
    const path = '/src/demo.ts'
    const { demoApi } = await import(path)
    await demoApi.updateRound(2, 'closed')
    await demoApi.updateRound(1, 'active')
  })
  await page.clock.fastForward(61_000)
  await expect(panel.getByRole('heading')).toContainText('Round 01')
  // Seven attempts, including two Technical subdomains for STU-104.
  await expect(total).toHaveText('6')
  await expect(panel.locator('dd')).toHaveText(['6', '0', '0'])
  await page.evaluate(async () => {
    const path = '/src/demo.ts'
    const { demoApi } = await import(path)
    await demoApi.resetQuiz('APP-125')
  })
  await panel.getByRole('button', { name: 'Refresh round participation' }).click()
  await expect(total).toHaveText('5')
  await page.evaluate(async () => {
    const path = '/src/demo.ts'
    await (await import(path)).demoApi.updateRound(1, 'closed')
  })
  await page.clock.fastForward(61_000)
  await expect(page.getByRole('heading', {name: 'No active round'})).toBeVisible()
  await expect(panel).toHaveCount(0)
})

test('Admins is separate from Account and prevents duplicate accounts', async ({ page }) => {
  await page.goto('/profile')
  await expect(page.locator('.profile-band')).toBeVisible()
  await expect(page.locator('.role-manager')).toHaveCount(0)
  await page.getByRole('link', { name: 'Admins', exact: true }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'Admins' })).toBeVisible()
  await expect(page.locator('.role-manager li').filter({hasText: '(you)'}).getByRole('button')).toHaveCount(0)
  const dialog = page.getByRole('dialog', { name: 'Add admin' })
  await page.getByRole('button', { name: 'Add admin' }).click()
  await dialog.getByLabel('Full name').fill('New Reviewer')
  await dialog.getByLabel('Google account email').fill('ADMIN@example.com')
  await dialog.getByRole('button', { name: 'Add admin' }).click()
  await expect(dialog.getByRole('alert')).toContainText('already has admin access')
  await dialog.getByLabel('Google account email').fill('new@example.com')
  await dialog.getByRole('button', { name: 'Add admin' }).click()
  const row = page.locator('.role-manager li').filter({ hasText: 'new@example.com' })
  await expect(row.locator('.access-badge')).toHaveText('Admin')
  await row.getByRole('button', {name: 'Make super admin'}).click()
  await page.getByRole('button', {name: 'Grant access'}).click()
  await expect(row.locator('.access-badge')).toHaveText('Super admin')
  await page.reload()
  await expect(row.locator('.access-badge')).toHaveText('Super admin')
  await page.getByRole('link', { name: 'Dashboard', exact: true }).click()
  await expect(page.locator('.account-stat strong').last()).toHaveText('13')
})

test('responsive layouts', async ({ page }, testInfo) => {
  for (const width of [1440, 1024, 390, 340]) {
    await page.setViewportSize({ width, height: width > 700 ? 920 : 844 })
    for (const path of ['/', '/domains', '/rounds', '/questions', '/results', '/candidates', '/candidates/users', '/candidates/applicants', '/admins', '/profile']) {
      await page.goto(path)
      await expect(page.locator('main h1')).toBeVisible()
      await page.evaluate(async () => {
        await document.fonts.ready
      })
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
        .toBeLessThanOrEqual(width)
      if (path === '/results') {
        const table = page.locator('.results-table-wrap')
        await expect(table.locator('.result-applicant strong').first()).toBeVisible()
        expect(await table.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true)
      }
      if (process.env.CAPTURE) {
        await page.screenshot({
          path: testInfo.outputPath((path.slice(1) || 'dashboard') + width + '.png'),
          animations: 'disabled',
        })
      }
    }
  }
})
