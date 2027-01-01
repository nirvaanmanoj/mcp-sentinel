/** What an administrator controls in the dashboard takes effect at the gateway. */

import AxeBuilder from '@axe-core/playwright'
import { Agent, Dashboard, expect, test } from './fixtures.ts'

test('a key made in the dashboard connects an agent until it is revoked', async ({
  developer,
  page,
  unique,
}) => {
  const dashboard = new Dashboard(page)
  await dashboard.signIn(developer, '/api-keys')
  await page.getByRole('button', { name: 'New key' }).click()
  await page.getByRole('textbox', { name: 'Name' }).fill(`made-here-${unique}`)
  await page.getByRole('button', { name: 'Create key' }).click()
  const key = await page.getByLabel('API key', { exact: true }).innerText()
  await page.getByRole('button', { name: 'I have stored it' }).click()

  const agent = await Agent.connect(key)
  expect((await agent.tools()).sort()).toEqual([
    'delete_file',
    'list_files',
    'read_file',
    'sentinel_check_approval',
    'write_file',
  ])

  await page.getByRole('button', { name: `Revoke made-here-${unique}` }).click()
  await page.getByRole('button', { name: 'Revoke key' }).click()
  await expect(page.getByRole('dialog')).toBeHidden()
  // At once for the connected agent as well.
  await expect(agent.call('read_file', { path: '/public/welcome.txt' })).rejects.toThrow()
  await expect(Agent.connect(key)).rejects.toThrow()
})

test('a policy applies from the next call, until it is switched off', async ({
  developer,
  dashboard,
  unique,
}) => {
  const { page } = dashboard
  const name = `E2E ${unique}`
  const path = `/public/${unique}.txt`
  const write = () => developer.agent.call('write_file', { path, content: 'x' })
  expect((await write()).ok).toBe(true)

  await dashboard.open('Policies')
  await page.getByRole('button', { name: 'New policy' }).click()
  const form = page.getByRole('dialog')
  await form.getByLabel('Name').fill(name)
  await form.getByLabel('Explanation').fill('Frozen during the test.')
  await form.getByLabel('Effect').selectOption('Deny')
  await form.getByLabel('Developer').check()
  await form.getByLabel('Tools').fill('write_*')
  await form.getByLabel('Paths').fill(path)
  await form.getByRole('button', { name: 'Save policy' }).click()
  await expect(form).toBeHidden()
  try {
    const refused = await write()
    expect(refused.ok).toBe(false)
    expect(refused.text).toContain('Frozen during the test.')

    await page.getByRole('button', { name: `Edit ${name}` }).click()
    await form.getByLabel('Policy is on').uncheck()
    await form.getByRole('button', { name: 'Save policy' }).click()
    await expect(form).toBeHidden()
    expect((await write()).ok).toBe(true)
  } finally {
    await page.getByRole('button', { name: `Delete ${name}` }).click()
    await page.getByRole('button', { name: 'Delete policy' }).click()
    await expect(form).toBeHidden()
  }
})

test('a developer sees their own activity and decides nothing', async ({ developer, page }) => {
  await developer.agent.hold('delete_file', { path: '/public/welcome.txt' })
  const dashboard = new Dashboard(page)
  await dashboard.signIn(developer, '/approvals')
  await expect(page.getByLabel('Arguments').first()).toContainText('/public/welcome.txt')
  await expect(page.getByRole('button', { name: /Approve|Reject/ })).toHaveCount(0)
  await expect(page.getByRole('link', { name: 'Users' })).toHaveCount(0)
  await dashboard.open('Audit log')
  // Only what this developer's agent did, although other tests are running.
  await expect(page.getByRole('main').getByRole('listitem')).toHaveCount(1)
})

test('every page is accessible in light and dark', async ({ developer, dashboard }) => {
  await developer.agent.hold('delete_file', { path: '/public/welcome.txt' })
  const { page } = dashboard
  for (const colorScheme of ['light', 'dark'] as const) {
    await page.emulateMedia({ colorScheme })
    for (const link of [
      'Overview',
      'Approvals',
      'Audit log',
      'Policies',
      'API keys',
      'Users',
      'Account',
    ]) {
      await dashboard.open(link)
      await expect(page.getByText('Loading…')).toHaveCount(0)
      const { violations } = await new AxeBuilder({ page }).analyze()
      expect(violations.map(({ id, nodes }) => [link, id, nodes[0]?.html])).toEqual([])
    }
  }
})
