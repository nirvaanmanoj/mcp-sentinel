/** The five demonstration scenarios: an agent, the gateway, a person and the audit log. */

import { expect, test } from './fixtures.ts'

const REPORT = '/protected/financial-report.txt'

test('scenario 1: a harmless call is allowed', async ({ developer, dashboard }) => {
  const result = await developer.agent.call('read_file', { path: '/public/welcome.txt' })
  expect(result.ok).toBe(true)
  expect(result.text).toContain('Welcome to the MCP Sentinel sandbox')

  const event = await dashboard.auditEvents('By (exact email)', developer.email)
  await expect(event).toHaveCount(1)
  await expect(event).toContainText('/public/welcome.txt')
  await expect(event).toContainText('Allowed')
  await expect(event).toContainText('Read shared files')
  await expect(event).toContainText('Succeeded')
})

test('scenario 2: a call outside the permitted area is denied', async ({
  developer,
  dashboard,
}) => {
  for (const path of ['/restricted/credentials.txt', '/public/../restricted/credentials.txt']) {
    const result = await developer.agent.call('delete_file', { path })
    expect(result.ok).toBe(false)
    expect(result.text).toContain('Blocked by MCP Sentinel')
    expect(result.text).toContain('Block the restricted area')
  }

  // Both are recorded with the real path, and neither ran.
  const events = await dashboard.auditEvents('By (exact email)', developer.email)
  await expect(events).toHaveCount(2)
  for (const event of await events.all()) {
    await expect(event).toContainText('/restricted/credentials.txt')
    await expect(event).not.toContainText('..')
    await expect(event).toContainText('Denied')
    await expect(event).toContainText('Not run')
  }
})

test('scenario 3: a sensitive call waits for a person', async ({ developer, dashboard }) => {
  const requestId = await developer.agent.hold('delete_file', { path: REPORT })

  await dashboard.open('Approvals')
  const request = dashboard.waiting(developer.keyName)
  await expect(request).toContainText('delete_file')
  await expect(request).toContainText(REPORT)
  await expect(request).toContainText(developer.email)
  await expect(request).toContainText('Approve deletions')

  expect((await developer.agent.followUp(requestId)).text).toContain('Still waiting')
  expect((await developer.agent.call('read_file', { path: REPORT })).ok).toBe(true)
})

test('scenario 4: a rejected call never runs', async ({ developer, dashboard, api }) => {
  const requestId = await developer.agent.hold('delete_file', { path: REPORT })
  const result = await dashboard.decide(
    developer.keyName,
    'reject',
    REPORT,
    'Needed for the audit.',
  )
  await expect(result).toContainText('The call did not run and never will.')

  const answer = await developer.agent.followUp(requestId)
  expect(answer.ok).toBe(false)
  expect(answer.text).toContain('Rejected')
  expect(answer.text).toContain('Needed for the audit.')
  // Not even an administrator can bring it back.
  await expect(api.send('POST', `/approvals/${requestId}/approve`)).rejects.toThrow('409')
  expect((await developer.agent.call('read_file', { path: REPORT })).ok).toBe(true)

  await result.getByRole('button', { name: 'Close' }).click()
  const rejections = await dashboard.auditEvents('Search', 'approval.rejected')
  const rejection = rejections.filter({ hasText: requestId })
  await expect(rejection).toHaveCount(1)
  await expect(rejection).toContainText('Not run')
})

test('scenario 5: an approved call runs once and its outcome is recorded', async ({
  developer,
  dashboard,
  unique,
}) => {
  // A protected file of its own, so that the scenario can be repeated anywhere.
  const path = `/protected/report-${unique}.txt`
  await developer.agent.hold('write_file', { path, content: 'Draft' })
  const created = await dashboard.decide(developer.keyName, 'approve', path)
  await expect(created).toContainText('Approved and run')
  await created.getByRole('button', { name: 'Close' }).click()
  expect((await developer.agent.call('read_file', { path })).text).toContain('Draft')

  const requestId = await developer.agent.hold('delete_file', { path })
  const deleted = await dashboard.decide(developer.keyName, 'approve', path)
  await expect(deleted).toContainText('Approved and run')
  await deleted.getByRole('button', { name: 'Close' }).click()

  const answer = await developer.agent.followUp(requestId)
  expect(answer.ok).toBe(true)
  expect(answer.text).toContain(`Deleted ${path}`)
  const gone = await developer.agent.call('read_file', { path })
  expect(gone.ok).toBe(false)

  // Newest first: failed read, deletion approved, deletion held, read, writing approved and held.
  const events = await dashboard.auditEvents('Search', path)
  await expect(events).toHaveCount(6)
  await expect(events.nth(1)).toContainText('approval.approved')
  await expect(events.nth(1)).toContainText('Succeeded')
  await expect(events.nth(1)).toContainText(requestId)
  await expect(events.nth(2)).toContainText('Needs approval')
  // The log describes the file's content without keeping it.
  await expect(events.nth(5)).toContainText('[text, 5 characters]')
  await expect(events.nth(5)).not.toContainText('Draft')
})
