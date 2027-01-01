import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test } from 'vitest'
import type { ApiKey } from '../src/api/client'
import { account, event, open, policy } from './server'

const user = userEvent.setup()

// --- Overview and audit log

test('the overview shows live totals and leads to waiting calls', async () => {
  const { calls } = open('/', 'admin', {
    'GET /audit/summary': ({ query }) => ({
      body: {
        hours: 24,
        total: query.get('hours') === '720' ? 9000 : 6,
        allowed: 1,
        denied: 4,
        held: 1,
        pending_approvals: 2,
      },
    }),
    'GET /audit/events': () => ({ body: { events: [event()], next_before: null } }),
  })
  expect(await screen.findByText('6')).toBeVisible()
  expect(screen.getByText(/calls are waiting/)).toHaveTextContent('2 calls')
  expect(await screen.findByText('read_file', { selector: 'summary *' })).toBeInTheDocument()
  await user.selectOptions(screen.getByLabelText('Period'), 'Last 30 days')
  expect(await screen.findByText((9000).toLocaleString())).toBeVisible()
  expect(calls.every(({ method }) => method === 'GET')).toBe(true)
})

test('an allowed call that failed is not shown as allowed', async () => {
  open('/audit', 'admin', {
    'GET /audit/events': () => ({
      body: { events: [event({ execution: 'unknown' })], next_before: null },
    }),
  })
  const row = (await screen.findAllByRole('listitem')).at(-1)
  expect(row?.querySelector('summary')).toHaveTextContent('Outcome unknown')
})

test('a rejection in the log says so', async () => {
  const rejection = event({ action: 'approval.rejected', decision: null, execution: 'not_run' })
  open('/audit', 'admin', {
    'GET /audit/events': () => ({ body: { events: [rejection], next_before: null } }),
  })
  const row = (await screen.findAllByRole('listitem')).at(-1)
  expect(row?.querySelector('summary')).toHaveTextContent('Rejected')
})

test('audit filters reach the server and the address', async () => {
  const { calls } = open('/audit?decision=deny', 'admin')
  expect(await screen.findByText('No events match.')).toBeVisible()
  expect(screen.getByLabelText('Decision')).toHaveValue('deny')
  await user.type(screen.getByLabelText('Search'), ' secret ')
  await user.type(screen.getByLabelText('From'), '2026-01-02')
  await user.type(screen.getByLabelText('To'), '2026-01-02')
  await user.click(screen.getByRole('button', { name: 'Search' }))
  await waitFor(() => expect(calls.at(-1)?.query.get('search')).toBe('secret'))
  const query = calls.at(-1)?.query
  expect(query?.get('decision')).toBe('deny')
  // The whole of the last day is included.
  const since = Date.parse(query?.get('since') ?? '')
  const until = Date.parse(query?.get('until') ?? '')
  expect(until - since).toBe(24 * 60 * 60 * 1000)
  await user.click(screen.getByRole('button', { name: 'Clear' }))
  await waitFor(() => expect(screen.getByLabelText('Search')).toHaveValue(''))
})

test('older events are added below', async () => {
  open('/audit', 'admin', {
    'GET /audit/events': ({ query }) => ({
      body: query.get('before')
        ? { events: [event({ id: 1, tool: 'older_tool' })], next_before: null }
        : { events: [event({ id: 2, tool: 'newer_tool' })], next_before: 2 },
    }),
  })
  await user.click(await screen.findByRole('button', { name: 'Load older events' }))
  expect(await screen.findByText('older_tool', { selector: 'summary *' })).toBeInTheDocument()
  expect(screen.getByText('newer_tool', { selector: 'summary *' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Load older events' })).toBeNull()
})

// --- Policies

test('a new policy is sent as typed', async () => {
  const { changes } = open('/policies', 'admin', {
    'POST /policies': () => ({ status: 201, body: policy() }),
  })
  await user.click(await screen.findByRole('button', { name: 'New policy' }))
  const form = within(screen.getByRole('dialog'))
  await user.type(form.getByLabelText('Name'), 'Big writes')
  await user.type(form.getByLabelText('Explanation'), 'Too big.')
  await user.type(form.getByLabelText('Tools'), 'write_file\n\n move_* ')
  await user.click(form.getByRole('button', { name: 'Add condition' }))
  await user.type(form.getByLabelText('Argument'), 'content')
  await user.selectOptions(form.getByLabelText('Test'), 'is text longer than')
  await user.type(form.getByLabelText('Value'), '1000')
  await user.click(form.getByRole('button', { name: 'Save policy' }))
  expect(await form.findByRole('alert')).toHaveTextContent('at least one role')
  expect(changes()).toHaveLength(0)

  await user.click(form.getByLabelText('Developer'))
  await user.click(form.getByRole('button', { name: 'Save policy' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  expect(changes()[0]?.body).toEqual({
    name: 'Big writes',
    explanation: 'Too big.',
    effect: 'require_approval',
    roles: ['developer'],
    tools: ['write_file', 'move_*'],
    paths: [],
    conditions: [{ argument: 'content', operator: 'longer_than', value: 1000 }],
    enabled: true,
  })
})

test('saving an untouched policy changes nothing about it', async () => {
  const existing = policy({
    enabled: false,
    conditions: [
      { argument: 'a', operator: 'equals', value: '5' },
      { argument: 'b', operator: 'equals', value: 5 },
      { argument: 'c', operator: 'equals', value: false },
      { argument: 'd', operator: 'contains', value: ' x ' },
      { argument: 'e', operator: 'longer_than', value: 7 },
    ],
  })
  const { changes } = open('/policies', 'admin', {
    'GET /policies': () => ({ body: [existing] }),
    'PUT /policies/policy-1': () => ({ body: existing }),
  })
  await user.click(await screen.findByRole('button', { name: 'Edit Read shared files' }))
  await user.click(screen.getByRole('button', { name: 'Save policy' }))
  await waitFor(() => expect(changes()).toHaveLength(1))
  const { id, created_at, updated_at, ...definition } = existing
  expect([id, created_at, updated_at]).toHaveLength(3)
  expect(changes()[0]?.body).toEqual(definition)
})

test('a number the browser would round is not saved', async () => {
  const { changes } = open('/policies', 'admin', {
    'GET /policies': () => ({
      body: [policy({ conditions: [{ argument: 'n', operator: 'equals', value: 2 ** 60 }] })],
    }),
  })
  await user.click(await screen.findByRole('button', { name: 'Edit Read shared files' }))
  await user.click(screen.getByRole('button', { name: 'Save policy' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('too large')
  expect(changes()).toHaveLength(0)
})

test('the server explains what is wrong with a policy', async () => {
  open('/policies', 'admin', {
    'GET /policies': () => ({ body: [policy()] }),
    'PUT /policies/policy-1': () => ({
      status: 422,
      body: {
        detail: [
          { type: 'x', loc: ['body', 'paths', 0], msg: 'Value error, write this path as /a' },
        ],
      },
    }),
  })
  await user.click(await screen.findByRole('button', { name: 'Edit Read shared files' }))
  await user.click(screen.getByRole('button', { name: 'Save policy' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('paths → 0: write this path as /a')
})

test('a viewer can read and try policies but not change them', async () => {
  const { changes } = open('/policies', 'viewer', {
    'GET /policies': () => ({ body: [policy()] }),
    'POST /policies/test': () => ({
      body: { effect: 'deny', reason: 'No policy allows this.', policy: null },
    }),
  })
  expect(await screen.findByText('Read shared files')).toBeVisible()
  expect(screen.queryByRole('button', { name: /New|Edit|Delete/ })).toBeNull()
  const box = screen.getByLabelText('Arguments (JSON)')
  await user.clear(box)
  await user.type(box, '[[1]')
  await user.click(screen.getByRole('button', { name: 'Check' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('must be a JSON object')
  expect(changes()).toHaveLength(0)
  await user.clear(box)
  await user.click(screen.getByRole('button', { name: 'Check' }))
  expect(await screen.findByText('No policy allows this.')).toBeVisible()
  expect(changes()[0]?.body).toEqual({ role: 'developer', tool: 'read_file', arguments: {} })
})

// --- API keys and users

const key: ApiKey = {
  id: 'key-1',
  user_id: 'developer-id',
  name: 'old agent',
  prefix: 'mcps_abcdef',
  created_at: '2026-01-01T00:00:00Z',
  expires_at: null,
  last_used_at: null,
  revoked_at: null,
}

test('a new key is shown once and then forgotten', async () => {
  const secret = 'mcps_the-full-secret'
  const { changes } = open('/api-keys', 'developer', {
    'POST /api-keys': () => ({ status: 201, body: { ...key, name: 'new agent', key: secret } }),
  })
  expect(await screen.findByText('http://localhost:8000/mcp')).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'New key' }))
  await user.type(screen.getByLabelText('Name'), 'new agent')
  await user.click(screen.getByRole('button', { name: 'Create key' }))
  expect(await screen.findByLabelText('API key')).toHaveTextContent(secret)
  expect(JSON.stringify([sessionStorage, localStorage])).not.toContain(secret)
  await user.click(screen.getByRole('button', { name: 'I have stored it' }))
  expect(document.body).not.toHaveTextContent(secret)
  // Keys expire unless someone chooses otherwise.
  expect(changes()[0]?.body).toHaveProperty('expires_at', expect.stringMatching(/Z$/))
})

test('revoking a key needs a confirmation', async () => {
  const { changes } = open('/api-keys', 'developer', {
    'GET /api-keys': () => ({
      body: [key, { ...key, id: 'key-2', name: 'gone', revoked_at: key.created_at }],
    }),
    'DELETE /api-keys/key-1': () => ({ status: 204 }),
  })
  await user.click(await screen.findByRole('button', { name: 'Revoke old agent' }))
  expect(screen.queryByRole('button', { name: 'Revoke gone' })).toBeNull()
  expect(changes()).toHaveLength(0)
  await user.click(screen.getByRole('button', { name: 'Revoke key' }))
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  expect(changes()).toHaveLength(1)
})

test('a refused role change is explained and the old role stays', async () => {
  const { changes } = open('/users', 'admin', {
    'GET /users': () => ({ body: [account('admin')] }),
    'PATCH /users/admin-id': () => ({
      status: 409,
      body: { detail: 'This is the last active administrator' },
    }),
  })
  const select = await screen.findByLabelText('Role of admin@example.com')
  await user.selectOptions(select, 'Viewer')
  expect(changes()).toHaveLength(0)
  expect(screen.getByRole('dialog')).toHaveTextContent('This is your own account.')
  await user.click(screen.getByRole('button', { name: 'Change role' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('last active administrator')
  expect(changes()[0]?.body).toEqual({ role: 'viewer' })
  expect(select).toHaveValue('admin')
})
