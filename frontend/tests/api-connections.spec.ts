import { test, expect } from '@playwright/test'

test('live client sends Results and Settings requests to the expected routes', async ({ page }) => {
  const calls: { method: string; path: string; body: unknown }[] = []
  let reads = 0
  const version = '2027-01-01T00:00:00Z'
  const versions: (string | undefined)[] = []
  await page.route('**/admin/**', async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    const method = request.method()
    expect(request.headers().authorization).toBe('Bearer test-token')
    calls.push({ method, path, body: request.postDataJSON() })
    if (path === '/admin/flags') {
      if (method === 'GET') reads++
      else versions.push(request.headers()['if-match'])
      const initial = method === 'GET' && reads === 1
      await route.fulfill({ json: {
        current_cycle: 2027, enrollment_open: initial, domain_selection_enabled: false, quiz_grace_seconds: 15,
        published_rounds: initial ? '' : method === 'GET' ? '2' : '1,2',
        last_modified_at: initial ? null : version,
      } })
      return
    }
    const json = path.endsWith('/apply-cutoff')
      ? { round_number: 1, subdomain: 'WEB', cutoff: 80, qualified: 1, disqualified: 2, skipped: 0 }
      : method === 'GET' ? [] : {}
    await route.fulfill({ json })
  })
  await page.goto('/')
  await page.evaluate(async () => {
    const modulePath = '/src/api.ts'
    const { createApi } = await import(modulePath)
    const api = createApi(async () => 'test-token')
    await api.results(1)
    await api.userResults(1, 'STU-1')
    await api.saveResult(1, 'APP-1', 'STU-1', 85)
    await api.firstScore({ id: 'APP-1', user_id: 'STU-1', round_number: 1, mcq_possible: 2, written_questions: 1 } as never, 3)
    await api.applyCutoff(1, 'WEB', 80)
    const settings = await api.settings()
    if (settings.current_cycle !== 2027 || settings.quiz_grace_seconds !== 15 || settings.published_rounds.length)
      throw new Error('Incomplete initial flags')
    const saved = await api.saveSettings({ enrollment_open: false }, settings.last_modified_at)
    if (saved.published_rounds.join(',') !== '1,2') throw new Error('Published rounds were not parsed')
    const refreshed = await api.settings()
    if (refreshed.published_rounds.join(',') !== '2') throw new Error('The latest flags were not reloaded')
    await api.saveSettings({ published_rounds: [2, 3] }, refreshed.last_modified_at)
  })
  expect(versions).toEqual(['initial', version])
  expect(calls).toEqual([
    { method: 'GET', path: '/admin/results/round/1', body: null },
    { method: 'GET', path: '/admin/results/round/1/user/STU-1', body: null },
    { method: 'POST', path: '/admin/results/round/1/application/APP-1', body: { user_id: 'STU-1', score: 85 } },
    { method: 'POST', path: '/admin/applications/APP-1/responses/round/1/score', body: { user_id: 'STU-1', written_score: 3 } },
    { method: 'POST', path: '/admin/results/round/1/apply-cutoff', body: { subdomain: 'WEB', cutoff: 80 } },
    { method: 'GET', path: '/admin/flags', body: null },
    { method: 'PUT', path: '/admin/flags', body: { enrollment_open: false } },
    { method: 'GET', path: '/admin/flags', body: null },
    { method: 'PUT', path: '/admin/flags', body: { published_rounds: [2, 3] } },
  ])
})
