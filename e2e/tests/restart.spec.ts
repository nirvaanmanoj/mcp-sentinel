/** Nothing that matters lives only in a container, which a host may replace at any time. */

import { execSync } from 'node:child_process'
import { expect, test } from './fixtures.ts'

const REPORT = '/protected/financial-report.txt'

test('history and waiting requests survive new containers', async ({ developer, dashboard }) => {
  test.setTimeout(90_000)
  await developer.agent.hold('delete_file', { path: REPORT })

  // Elsewhere meanwhile, as the page would rightly complain about a missing server.
  await dashboard.page.goto('about:blank')
  const compose = process.env.E2E_COMPOSE
  execSync(`${compose} up --detach --wait --no-build --force-recreate`, { stdio: 'pipe' })

  // The person is still signed in, the request still waits, and approving it still works.
  await dashboard.page.goto('/')
  const result = await dashboard.decide(developer.keyName, 'approve', REPORT)
  await expect(result).toContainText('Approved and run')
  await result.getByRole('button', { name: 'Close' }).click()

  const held = await dashboard.auditEvents('By (exact email)', developer.email)
  await expect(held).toHaveCount(1)
  await expect(held).toContainText('Needs approval')
  // The same agent connection goes on working too.
  expect((await developer.agent.call('read_file', { path: REPORT })).ok).toBe(false)
})
