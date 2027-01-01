import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test } from 'vitest'
import { session } from '../src/api/session'
import { account, event, open } from './server'

const user = userEvent.setup()

async function signIn() {
  await user.type(await screen.findByLabelText('Email'), 'admin@example.com')
  await user.type(screen.getByLabelText('Password'), 'a long password')
  await user.click(screen.getByRole('button', { name: 'Sign in' }))
}

test('signing in opens the page that was asked for', async () => {
  const { calls } = open('/policies', null, {
    'GET /auth/me': () => ({ body: account('admin') }),
    'POST /auth/login': () => ({
      body: { access_token: 'new-token', token_type: 'bearer', user: account('admin') },
    }),
  })
  await signIn()
  expect(await screen.findByRole('heading', { name: 'Policies' })).toBeVisible()
  expect(calls[0]?.token).toBeNull()
  expect(calls.slice(1).every(({ token }) => token === 'Bearer new-token')).toBe(true)
  expect(window.location.href).not.toContain('token')
  expect(localStorage).toHaveLength(0)
})

test('a wrong password is explained and nothing is stored', async () => {
  open('/', null, {
    'POST /auth/login': () => ({ status: 401, body: { detail: 'Incorrect email or password' } }),
  })
  await signIn()
  expect(await screen.findByRole('alert')).toHaveTextContent('Incorrect email or password')
  expect(screen.queryByText(/session has ended/)).toBeNull()
  expect(sessionStorage).toHaveLength(0)
})

test('an ended session returns to the login page and says so', async () => {
  open('/audit', 'admin', {
    'GET /audit/events': () => ({ status: 401, body: { detail: 'Expired' } }),
  })
  expect(await screen.findByText(/session has ended/)).toBeVisible()
  expect(sessionStorage).toHaveLength(0)
})

test('a late answer to an old token does not end a newer session', () => {
  session.start('new')
  session.expire('old')
  expect(session.get().token).toBe('new')
})

test('signing out works even if the server is away, and leaves nothing for the next person', async () => {
  let secret = 'first-secret'
  open('/audit', 'admin', {
    'POST /auth/logout': () => new TypeError('offline'),
    'POST /auth/login': () => ({ body: { access_token: 'second' } }),
    'GET /audit/events': async () => {
      if (secret !== 'first-secret') await new Promise(() => undefined)
      return { body: { events: [event({ resource: secret })], next_before: null } }
    },
  })
  expect((await screen.findAllByText('first-secret')).length).toBeGreaterThan(0)
  await user.click(screen.getByRole('button', { name: 'Sign out' }))
  await screen.findByLabelText('Password')
  expect(sessionStorage).toHaveLength(0)
  secret = 'never answered'
  await signIn()
  await screen.findByRole('heading', { name: 'Audit log' })
  expect(screen.queryByText('first-secret')).toBeNull()
})

test('an unreachable server is reported, with a way to try again', async () => {
  let down = true
  open('/', 'admin', {
    'GET /auth/me': () => (down ? new TypeError('offline') : { body: account('admin') }),
  })
  expect(await screen.findByRole('alert')).toHaveTextContent('No usable answer from the server')
  down = false
  await user.click(screen.getByRole('button', { name: 'Try again' }))
  expect(await screen.findByRole('heading', { name: 'Overview' })).toBeVisible()
})

test.each([
  ['admin', ['Overview', 'Approvals', 'Audit log', 'Policies', 'API keys', 'Users', 'Account']],
  ['developer', ['Overview', 'Approvals', 'Audit log', 'Policies', 'API keys', 'Account']],
  ['viewer', ['Overview', 'Approvals', 'Audit log', 'Policies', 'Account']],
] as const)('%s sees only the pages they can use', async (role, pages) => {
  const { calls } = open('/users', role)
  const nav = await screen.findByRole('navigation')
  expect([...nav.querySelectorAll('a')].map((link) => link.textContent)).toEqual(pages)
  if (role === 'admin') return
  expect(screen.getByText('Your role does not allow this page.')).toBeVisible()
  await waitFor(() => expect(calls.some(({ path }) => path === '/approvals')).toBe(true))
  expect(calls.some(({ path }) => path === '/users')).toBe(false)
})

test('changing the password signs out', async () => {
  const { changes } = open('/account', 'viewer', {
    'POST /auth/change-password': () => ({ status: 204 }),
  })
  await user.type(await screen.findByLabelText('Current password'), 'old password')
  await user.type(screen.getByLabelText('New password'), 'a brand new password')
  await user.type(screen.getByLabelText('Repeat new password'), 'a different password')
  await user.click(screen.getByRole('button', { name: 'Change password' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('do not match')
  expect(changes()).toHaveLength(0)
  await user.clear(screen.getByLabelText('Repeat new password'))
  await user.type(screen.getByLabelText('Repeat new password'), 'a brand new password')
  await user.click(screen.getByRole('button', { name: 'Change password' }))
  expect(await screen.findByRole('button', { name: 'Sign in' })).toBeVisible()
})
