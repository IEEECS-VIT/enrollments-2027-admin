// Run via check_portal.py. All writes must go to its disposable database.
import { chromium, expect } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { initializeApp } from 'firebase/app'
import { connectAuthEmulator, getAuth, GoogleAuthProvider, signInWithCredential, signOut } from 'firebase/auth'
import { createServer } from 'vite'

if (process.env.VITE_DATA_MODE !== 'local' || process.env.VITE_LOCAL_API_PORT !== '8001')
  throw new Error('Use check_portal.py to start the isolated API.')

const base = 'http://127.0.0.1:8001/'

async function localSignIn(sub, email) {
  const projectId = 'demo-enrollments-2027'
  const auth = getAuth(initializeApp({ apiKey: projectId, projectId }, sub))
  connectAuthEmulator(auth, 'http://127.0.0.1:9099', { disableWarnings: true })
  const fixture = JSON.stringify({ sub, email, email_verified: true })
  await signInWithCredential(auth, GoogleAuthProvider.credential(fixture))
  return auth
}

async function checkDetailRoutes() {
  // These convenience endpoints are available even where the UI uses list data.
  const auth = await localSignIn('local-admin', 'admin@example.com')
  try {
    for (const [path, expected] of [
      ['applications/subdomain/WEB', 'APP-104'],
      ['applications/user/STU-104', 'APP-126'],
      ['domain/TECH', 'Technical'],
      ['domain/TECH/subdomain/WEB', 'Web Development'],
      ['question/WEB-1?round=1&subdomain=WEB', '404'],
      ['round/1', 'closed'],
      ['user/STU-104', 'Aarav Mehta'],
    ]) {
      const response = await fetch(base + 'admin/' + path, {
        headers: { Authorization: 'Bearer ' + await auth.currentUser.getIdToken() },
        redirect: 'error',
      })
      expect(response.status, path).toBe(200)
      expect(await response.text(), path).toContain(expected)
    }
  } finally {
    await signOut(auth)
  }
}

async function studentRequest(auth, path, method = 'GET', body, status = 200) {
  const response = await fetch(base + path, {
    method, redirect: 'error', body: JSON.stringify(body),
    headers: {
      Authorization: 'Bearer ' + await auth.currentUser.getIdToken(),
      'Content-Type': 'application/json',
    },
  })
  expect(response.status, method + ' ' + path).toBe(status)
  if (status !== 204) return response.json()
}

async function checkStudentSelection(auth) {
  expect((await studentRequest(auth, 'health')).database).toBe('ok')
  expect((await studentRequest(auth, 'rounds/2/status')).status).toBe('active')
  const app = await studentRequest(auth, 'application', 'POST', { domain: 'DESIGN', subdomain: 'UIUX' }, 201)
  expect((await studentRequest(auth, 'application')).map(item => item.id)).toContain(app.id)
  await studentRequest(auth, 'application/' + app.id, 'DELETE', undefined, 204)
  expect((await studentRequest(auth, 'application')).map(item => item.id)).toEqual(['APP-112'])
}

async function checkPublication(auth, published) {
  const request = (...args) => studentRequest(auth, ...args)
  const path = 'applications/APP-112/rounds/'
  const result = await request(path + '1/result')
  const [first, second] = (await request('dashboard')).applications[0].rounds
  expect(result.published).toBe(published)
  expect(first.result).toEqual(result.result)
  if (!published) {
    expect(result.result).toBeNull()
    expect(second.state).toBe('locked')
    const denied = await request(path + '2/attempt', 'POST', undefined, 403)
    expect(denied.detail).toBe('previous_round_not_qualified')
    return
  }
  expect(result.result.status).toBe('qualified')
  expect(second.state).toBe('available')
  const attempt = await request(path + '2/attempt', 'POST')
  expect(attempt.questions['WEB-2'].type).toBe('subjective')
  expect(attempt.questions['WEB-2-mcq'].type).toBe('mcq')
  expect(attempt.questions['WEB-2-mcq']).not.toHaveProperty('correct')
  await request(path + '2/respond', 'POST', { question_id: 'WEB-2-mcq', response: 'b' })
  await request(path + '2/respond', 'PUT', { question_id: 'WEB-2-mcq', response: 'a' })
  for (const method of ['POST', 'PUT']) {
    const response = method === 'POST' ? 'First submission' : 'Revised submission'
    const saved = await request(path + '2/respond', method, { question_id: 'WEB-2', response })
    expect(saved.response).toBe(response)
  }
}

async function checkSetup() {
  // Executed inside the signed-in browser with the portal's own API client.
  const { subscribe } = await import('/src/firebase.ts')
  const api = await new Promise((resolve, reject) => {
    const stop = subscribe(session => {
      stop()
      if (session?.api) resolve(session.api)
      else reject(new Error('Failed to restore the admin session'))
    })
  })
  await api.importStudents(new File(['name,reg_no,email\n'], 'empty.csv', {type: 'text/csv'}))
  const domain = { code: 'EXTRA', name: 'Extra domain', desc: 'new' }
  const child = { code: 'ONE', name: 'Extra track', desc: 'new' }
  await api.saveDomain(domain, false)
  await api.saveDomain({ ...domain, desc: 'edited' }, true)
  await api.saveSubdomain('EXTRA', child, false)
  await api.saveSubdomain('EXTRA', { ...child, desc: 'edited' }, true)
  const stored = (await api.domains()).find(d => d.code === 'EXTRA')
  if (stored?.desc !== 'edited' || stored.subdomains[0]?.desc !== 'edited')
    throw new Error('Catalog update failed')

  await api.createRound(4)
  await api.saveRoundConfig(4, 'ONE', 0, 1)
  const [config] = await api.roundConfigs(4)
  if (config?.subjective_count !== 1) throw new Error('Configuration create failed')
  await api.saveRoundConfig(4, 'ONE', 1, 2, config.last_modified_at)
  const [updatedConfig] = await api.roundConfigs(4)
  if (updatedConfig?.mcq_count !== 1 || updatedConfig.subjective_count !== 2)
    throw new Error('Configuration edit failed')
  await api.deleteRoundConfig(4, 'ONE', updatedConfig.last_modified_at)
  if ((await api.roundConfigs(4)).length) throw new Error('Configuration removal failed')
  const question = {
    question: 'Describe your project', type: 'subjective', round: 4, subdomain: 'ONE',
    timed: false, time_seconds: null, options: null, correct: null,
  }
  await api.saveQuestion(question)
  const [created] = await api.questions(4, 'ONE')
  await api.saveQuestion({ ...question, question: 'Edited question' }, created.id)
  if ((await api.questions(4, 'ONE'))[0].question !== 'Edited question')
    throw new Error('Question edit failed')
  await api.deleteQuestion(created)
  await api.deleteRound(4)
  await api.deleteSubdomain('EXTRA', 'ONE')
  await api.deleteDomain('EXTRA')
  if ((await api.domains()).length !== 3 || (await api.rounds()).length !== 3)
    throw new Error('Catalog cleanup failed')

  await api.updateRound(2, 'closed')
  await api.updateRound(1, 'active')
  await api.resetQuiz('APP-125')
  await api.updateRound(1, 'closed')
  await api.updateRound(2, 'active')
  if ((await api.userResults(1, 'STU-104'))[0]?.applicant_name !== 'Aarav Mehta')
    throw new Error('Student results mismatch')
}

async function checkRegularAdmin(owner) {
  const page = await owner.context().browser().newPage({ viewport: { width: 1280, height: 890 } })
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('response', response => {
    if (response.status() >= 400) errors.push([new URL(response.url()).pathname, response.status()])
  })
  await page.route('http://127.0.0.1:8000/**', route => route.abort())
  page.setDefaultTimeout(10000)
  const go = path => page.goto('http://localhost:8082' + path)
  const button = name => page.getByRole('button', { name, exact: true })
  const dialog = page.getByRole('dialog')
  const row = id => page.locator('.people-row').filter({hasText: id})
  await go('/')
  await button('Sign in as local admin').click()
  await expect(page.getByText('Evaluate submissions', {exact: true})).toBeVisible()
  await expect(page.getByText('Add domain', {exact: true})).toHaveCount(0)
  for (const path of ['/domains?new=1', '/rounds?new=1', '/settings', '/results']) {
    await go(path)
    await expect(page.getByText('Read only', {exact: true})).toBeVisible()
    await expect(dialog).toHaveCount(0)
    await expect(page.getByRole('button', {name: /Add domain|Create round|Save settings|Apply cutoff|Record score/})).toHaveCount(0)
    if (path === '/settings') await expect(page.getByLabel('Enrollment open')).toBeDisabled()
    if (path === '/results') {
      await expect(page.locator('tr').filter({hasText: 'STU-104'}).filter({hasText: 'Web Development'})).toBeVisible()
      await expect(button('Edit score')).toHaveCount(0)
    }
  }
  await go('/questions?round=3&domain=TECH&subdomain=WEB')
  await button('Add question').click()
  await dialog.getByLabel('Question type').selectOption('subjective')
  await dialog.getByPlaceholder('Enter your question').fill('Reviewer draft')
  await button('Save question').click()
  const draft = page.getByRole('article').filter({hasText: 'Reviewer draft'})
  await draft.getByRole('button', {name: /Edit question/}).click()
  await dialog.getByPlaceholder('Enter your question').fill('Reviewer draft updated')
  await button('Save changes').click()
  await expect(draft).toContainText('Reviewer draft updated')
  await draft.getByRole('button', {name: /Delete question/}).click()
  await dialog.getByRole('button', {name: 'Delete question'}).click()
  await expect(draft).toHaveCount(0)
  await go('/candidates/applicants?student=STU-112')
  await expect(dialog).toContainText('Rohan Kapoor')
  await expect(page.locator('main button').filter({hasText: 'Export CSV'})).toHaveCount(0)
  await expect(page.getByRole('link', {name: 'Activity logs'})).toHaveCount(0)
  await expect(button('Edit profile')).toHaveCount(0)
  await page.getByText('APP-112', {exact: true}).click()
  await expect(dialog).toContainText('Final decision')
  await expect(button('Accepted')).toHaveCount(0)
  await dialog.getByText(/Round 02/).click()
  await expect(dialog.getByLabel('Written marks')).toHaveCount(0)
  await dialog.getByText('Open Evaluation to enter the first score').click()
  await expect(dialog).toContainText('MCQ grading pending')
  await expect(button('Add student')).toHaveCount(0)
  await expect(button('Grade MCQs')).toHaveCount(0)
  await dialog.getByLabel('Written marks').fill('3.5')
  await dialog.getByRole('button', {name: /^Save (score|and next)$/}).click()
  await expect(row('APP-112')).toContainText('MCQ grading pending')
  await go('/candidates/evaluation?round=2')
  await row('APP-112').getByText('Review').click()
  await expect(dialog).toContainText('Only a super admin can edit a saved score')
  await expect(dialog.getByLabel('Written marks')).toHaveCount(0)
  await page.getByLabel('Close dialog').click()
  await row('APP-108').getByText('Review').click()
  await dialog.getByLabel('Score', {exact: true}).fill('0')
  await dialog.getByRole('button', {name: /^Save (score|and next)$/}).click()
  await expect(row('APP-108').locator('strong').filter({hasText: /^0$/})).toBeVisible()
  await go('/candidates/evaluation?round=2&review=APP-108')
  await expect(dialog).toContainText('Saved score 0')
  await expect(dialog.getByRole('spinbutton')).toHaveCount(0)
  const directory = page.getByRole('link', {name: 'Admins', exact: true})
  await expect(directory).toHaveCount(0)
  await go('/admins')
  await expect(page).toHaveURL('http://localhost:8082/')
  await go('/profile')
  await expect(page.locator('.profile-band p')).toHaveText('Admin')
  await expect(page.locator('.role-manager')).toHaveCount(0)
  await owner.goto('http://localhost:8082/profile')
  await expect(owner.locator('.profile-band p')).toHaveText('Super admin')
  await expect(owner.locator('.role-manager')).toHaveCount(0)
  await owner.getByRole('link', {name: 'Admins', exact: true}).click()
  const reviewer = owner.locator('.role-manager li').filter({hasText: 'admin@example.com'})
  for (const [label, action, role] of [['Make super admin', 'Grant access', 'Super admin'], ['Make admin', 'Remove access', 'Admin']]) {
    await reviewer.getByRole('button', {name: label}).click()
    await owner.getByRole('button', {name: action, exact: true}).click()
    await expect(reviewer.locator('.access-badge')).toHaveText(role)
    await page.evaluate(() => window.dispatchEvent(new Event('focus')))
    if (role === 'Super admin') {
      await expect(page.locator('.profile-band p')).toHaveText(role)
      await directory.click()
      await expect(page.locator('.role-manager')).toBeVisible()
    } else {
      await expect(page).toHaveURL('http://localhost:8082/')
      await expect(directory).toHaveCount(0)
      await expect(page.locator('.role-manager')).toHaveCount(0)
    }
  }
  expect(errors).toEqual([])
  await page.close()
}

async function checkPortal(page, student) {
  const errors = []
  page.setDefaultTimeout(10000)
  page.on('pageerror', error => errors.push(error.message))
  page.on('response', response => {
    if (response.status() >= 400) errors.push([new URL(response.url()).pathname, response.status()])
  })
  // Prevent accidental access to the regular development server.
  await page.route('http://127.0.0.1:8000/**', route => route.abort())
  const go = path => page.goto('http://localhost:8082' + path)
  const button = name => page.getByRole('button', { name, exact: true })
  const dialog = page.getByRole('dialog')
  const rows = page.locator('.people-row:not(.people-label)')

  await go('/')
  await button('Sign in as local super admin').click()
  await expect(page.locator('.account-stat strong')).toHaveText(['6', '2'])
  await expect(page.locator('.participation-total strong')).toHaveText('2')
  await expect(page.locator('.participation dl > div').filter({hasText: 'Technical'})).toContainText('2')
  await page.getByRole('link', { name: 'Admins', exact: true }).click()
  await button('Add admin').click()
  const reviewerId = 'review-' + crypto.randomUUID()
  const email = reviewerId + '@example.com'
  await dialog.getByLabel('Full name').fill('New Reviewer')
  await dialog.getByLabel('Google account email').fill(email)
  await dialog.getByRole('button', { name: 'Add admin' }).click()
  const added = page.locator('.role-manager li').filter({hasText: email})
  await expect(added.locator('.access-badge')).toHaveText('Admin')
  const reviewer = await localSignIn(reviewerId, email)
  try {
    await expect(added.locator('code')).toHaveText(reviewer.currentUser.uid)
    const login = await studentRequest(reviewer, 'admin/login', 'POST')
    expect(login.user.role).toBe('admin')
    await studentRequest(reviewer, 'admin/admins', 'GET', undefined, 403)
    await studentRequest(reviewer, 'admin/logs', 'GET', undefined, 403)
    await studentRequest(reviewer, 'admin/candidates/export?selection=accepted', 'GET', undefined, 403)
    await studentRequest(reviewer, 'admin/admins', 'POST', {name: 'Denied', email: 'denied@example.com'}, 403)
  } finally {
    await signOut(reviewer)
  }
  await page.getByRole('link', {name: 'Dashboard', exact: true}).click()
  await expect(page.locator('.account-stat strong')).toHaveText(['6', '3'])
  await page.evaluate(checkSetup)
  await checkStudentSelection(student)
  await checkPublication(student, false)

  await go('/candidates')
  await expect(page.locator('.people-tabs a[aria-current="page"]')).toHaveText('Evaluation')
  await page.getByRole('link', { name: 'Applicants', exact: true }).click()
  await expect(page.locator('.people-tabs a[aria-current="page"]')).toHaveText('Applicants')
  await page.getByLabel('Search').fill('Aarav')
  await expect(rows).toHaveCount(1)
  await button('Profile').click()
  await expect(dialog).toContainText('Aarav Mehta')
  await page.getByText('APP-104', { exact: true }).click()
  await button('Accepted').click()
  await button('Confirm decision').click()
  await expect(button('Accepted')).toBeDisabled()
  await go('/candidates/applicants')
  await button('Export CSV').click()
  await expect(dialog).toContainText('1 student · 1 CSV row')
  const downloading = page.waitForEvent('download')
  await button('Download CSV').click()
  const file = await downloading
  expect(file.suggestedFilename()).toBe('students-2027-accepted.csv')
  const csv = await readFile(await file.path(), 'utf8')
  expect(csv).toContain('Aarav Mehta,25BCE0104,student104@example.com,,Technical,Web Development')
  expect(csv.trim().split('\n')).toHaveLength(2)
  await page.getByRole('link', {name: 'Activity logs'}).click()
  const events = page.locator('.log-event')
  await expect(events.filter({hasText: 'Contacts exported'})).toHaveCount(1)
  await expect(events.filter({hasText: 'Decision changed'})).toHaveCount(1)
  await events.filter({hasText: 'Decision changed'}).click()
  await expect(dialog.getByRole('table')).toContainText('accepted')
  await expect(dialog).not.toContainText('student104@example.com')
  await dialog.getByLabel('Close dialog').click()
  await go('/candidates/applications')
  await page.getByLabel('Decision').selectOption('accepted')
  await expect(rows).toHaveCount(1)
  await expect(rows).toContainText('Accepted')

  await go('/candidates/evaluation?round=1')
  await page.getByLabel('Scoring').selectOption('false')
  await expect(rows.filter({hasText: 'APP-126'})).toContainText('Unscored')
  await button('Grade MCQs').click()
  await button('Grade round').click()
  await expect(page.getByText('MCQ grading complete')).toBeVisible()
  await expect(page.getByText('No submissions for this selection.')).toBeVisible()
  await page.getByLabel('Scoring').selectOption('true')
  await rows.filter({hasText: 'APP-126'}).getByText('Review').click()
  await expect(dialog.locator('.answer-mark')).toHaveText('Correct · +1')
  await expect(dialog.getByLabel('Score', { exact: true })).toHaveValue('1')
  await page.getByLabel('Close dialog').click()
  await go('/results')
  const autoResult = page.locator('tr').filter({ hasText: 'STU-104' }).filter({ hasText: 'Competitive Coding' })
  await expect(autoResult.locator('.result-score')).toHaveText('1')
  await autoResult.getByText('Edit score').click()
  await dialog.getByLabel('Score', { exact: true }).fill('0')
  await button('Save score').click()
  await expect(autoResult.locator('.result-score')).toHaveText('0')
  for (const subdomain of ['WEB', 'CC', 'AIML']) {
    await button('Apply cutoff').click()
    await dialog.getByLabel('Subdomain').selectOption(subdomain)
    await dialog.getByLabel('Cutoff score').fill('65')
    await dialog.getByRole('button', { name: 'Apply cutoff' }).click()
    await expect(dialog).toHaveCount(0)
    await expect(page.locator('.cutoff-summary')).toBeVisible()
  }
  for (const checked of [true, false]) {
    await go('/settings')
    await page.getByLabel('Publish Round 01').setChecked(checked)
    await button('Save settings').click()
    await button('Confirm changes').click()
    await expect(page.getByRole('status')).toContainText('Settings saved')
    await page.reload()
    await expect(page.getByLabel('Publish Round 01')).toBeChecked({ checked })
    await checkPublication(student, checked)
    if (checked) {
      await go('/')
      await expect(page.locator('.participation-total strong')).toHaveText('3')
    }
    await go('/results')
    if (checked) {
      await expect(page.getByText('Round 01 results are published.', { exact: false })).toBeVisible()
      await expect(button('Apply cutoff')).toBeDisabled()
      await expect(button('Edit score').first()).toBeDisabled()
    } else {
      await expect(button('Apply cutoff')).toBeEnabled()
      await expect(button('Edit score').first()).toBeEnabled()
    }
  }

  await go('/rounds')
  await button('Close').click()
  await button('Close round').click()
  await expect(dialog).toHaveCount(0)
  await checkRegularAdmin(page)
  await go('/candidates/evaluation?round=2')
  await button('Grade MCQs').click()
  await button('Grade round').click()
  await expect(page.getByText('MCQ grading complete')).toBeVisible()
  await expect(rows.filter({hasText: 'APP-112'})).toContainText('4.5')
  await rows.filter({hasText: 'APP-112'}).getByText('Review').click()
  await expect(dialog.locator('.mcq-summary')).toContainText('1 / 1')
  await expect(dialog.getByLabel('Written marks')).toHaveValue('3.5')
  await dialog.getByLabel('Written marks').fill('4')
  await expect(dialog).toContainText('Total score 5')
  await dialog.getByRole('button', { name: /^Save (score|and next)$/ }).click()
  await expect(rows.filter({hasText: 'APP-112'}).locator('strong').filter({hasText: /^5$/})).toBeVisible()
  await page.reload()
  await expect(rows.filter({hasText: 'APP-112'}).locator('strong').filter({hasText: /^5$/})).toBeVisible()
  await go('/candidates/users')
  await button('Add student').click()
  await dialog.getByLabel('Full name').fill('Test Candidate')
  await dialog.getByLabel('Email').fill('sample-' + crypto.randomUUID() + '@example.com')
  await dialog.getByLabel('Registration number').fill('25BCE8976')
  await expect(dialog.getByLabel('Mobile number')).toHaveCount(0)
  await dialog.getByRole('button', { name: 'Add student' }).click()
  await button('Edit profile').click()
  await page.getByLabel('Full name').fill('Updated Candidate')
  await page.getByLabel('Mobile number').fill('9876543210')
  await button('Save profile').click()
  await expect(page.locator('dialog.modal')).toHaveCount(0)
  await expect(page.locator('.drawer')).toContainText('Updated Candidate')
  await button('Delete student').click()
  await button('Delete').click()
  await expect(dialog).toHaveCount(0)
  await go('/logs')
  await expect(events.filter({hasText: 'Student deleted'})).toHaveCount(1)
  await expect(events.filter({hasText: 'Score updated'}).filter({hasText: 'APP-112'})).toHaveCount(1)
  await expect(events.filter({hasText: 'Score recorded'}).filter({hasText: 'APP-108'})).toHaveCount(1)
  await expect(events).not.toContainText(['9876543210'])
  await go('/profile')
  await button('Log out of this session').click()
  await expect(button('Sign in as local admin')).toBeVisible()
  expect(errors).toEqual([])
}

await checkDetailRoutes()
const student = await localSignIn('local-student-112', 'student112@example.com')
const vite = await createServer({ server: { host: 'localhost', port: 8082, strictPort: true } })
let browser
try {
  await vite.listen()
  browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || 'chrome' })
  await checkPortal(await browser.newPage({ viewport: { width: 1280, height: 890 } }), student)
} finally {
  await signOut(student)
  await browser?.close()
  await vite.close()
}
