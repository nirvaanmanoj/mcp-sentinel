import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test } from 'vitest'
import type { Approval } from '../src/api/client'
import { ExactText } from '../src/components/ExactText'
import { approval, open } from './server'

const user = userEvent.setup()
const APPROVE = 'POST /approvals/request-1/approve'
const REJECT = 'POST /approvals/request-1/reject'

const waiting = (request = approval()) => ({ 'GET /approvals': () => ({ body: [request] }) })

test('approving needs a confirmation that shows the call', async () => {
  const { changes } = open('/approvals', 'admin', {
    ...waiting(),
    [APPROVE]: () => ({
      body: approval({
        status: 'succeeded',
        decided_by: 'admin@example.com',
        result: { content: [{ type: 'text', text: 'Deleted it' }] },
      }),
    }),
  })
  await user.click(await screen.findByRole('button', { name: 'Approve…' }))
  const dialog = screen.getByRole('dialog', { name: 'Run this call?' })
  expect(within(dialog).getByLabelText('Arguments')).toHaveTextContent('/protected/report.txt')
  expect(changes()).toHaveLength(0)

  await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(changes()).toHaveLength(0)

  await user.click(screen.getByRole('button', { name: 'Approve…' }))
  await user.click(screen.getByRole('button', { name: 'Approve and run' }))
  const result = await screen.findByRole('dialog', { name: 'Result' })
  expect(result).toHaveTextContent('Approved and run')
  expect(result).toHaveTextContent('Deleted it')
  expect(changes()).toHaveLength(1)
})

test('a refreshed list cannot change which call is being approved', async () => {
  let list: Approval[] = [approval()]
  const { changes } = open('/approvals', 'admin', {
    'GET /approvals': () => ({ body: list }),
    [APPROVE]: () => ({ body: approval({ status: 'succeeded' }) }),
  })
  await user.click(await screen.findByRole('button', { name: 'Approve…' }))
  list = [approval({ id: 'other', arguments_text: '{"path": "/other"}' })]
  window.dispatchEvent(new Event('visibilitychange'))
  await waitFor(() => expect(screen.getAllByText(/\/other/).length).toBeGreaterThan(0), {
    timeout: 7000,
  })
  const dialog = screen.getByRole('dialog')
  expect(dialog).toHaveTextContent('/protected/report.txt')
  expect(dialog).not.toHaveTextContent('/other')
  await user.click(within(dialog).getByRole('button', { name: 'Approve and run' }))
  expect(changes().map(({ path }) => path)).toEqual(['/approvals/request-1/approve'])
}, 10_000)

test('a second click while it runs sends nothing', async () => {
  const { changes } = open('/approvals', 'admin', {
    ...waiting(),
    [APPROVE]: () => new Promise(() => undefined),
  })
  await user.click(await screen.findByRole('button', { name: 'Approve…' }))
  await user.dblClick(screen.getByRole('button', { name: 'Approve and run' }))
  expect(screen.getByRole('button', { name: 'Working…' })).toBeDisabled()
  expect(changes()).toHaveLength(1)
})

test('rejecting passes the note on', async () => {
  const { changes } = open('/approvals', 'admin', {
    ...waiting(),
    [REJECT]: () => ({ body: approval({ status: 'rejected', note: 'Keep it.' }) }),
  })
  await user.click(await screen.findByRole('button', { name: 'Reject…' }))
  await user.type(screen.getByLabelText('Note (optional)'), ' Keep it. ')
  await user.click(screen.getByRole('button', { name: 'Reject' }))
  expect(await screen.findByRole('dialog', { name: 'Result' })).toHaveTextContent('never will')
  expect(changes()[0]?.body).toEqual({ note: 'Keep it.' })
})

test.each([
  ['blocked', 'did not run, because it was no longer permitted'],
  ['unknown', 'may or may not have run'],
  ['tool_error', 'the tool reported a failure'],
] as const)('an approval that ended as %s is not shown as a success', async (status, text) => {
  open('/approvals', 'admin', { ...waiting(), [APPROVE]: () => ({ body: approval({ status }) }) })
  await user.click(await screen.findByRole('button', { name: 'Approve…' }))
  await user.click(screen.getByRole('button', { name: 'Approve and run' }))
  const result = await screen.findByRole('dialog', { name: 'Result' })
  expect(result).toHaveTextContent(text)
  expect(result).not.toHaveTextContent('Approved and run')
})

test('a request someone else decided cannot be tried again', async () => {
  open('/approvals', 'admin', {
    ...waiting(),
    [APPROVE]: () => ({ status: 409, body: { detail: 'This request was already decided' } }),
  })
  await user.click(await screen.findByRole('button', { name: 'Approve…' }))
  await user.click(screen.getByRole('button', { name: 'Approve and run' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('already decided')
  expect(screen.queryByRole('button', { name: 'Approve and run' })).toBeNull()
})

test.each(['developer', 'viewer'] as const)('a %s can follow but not decide', async (role) => {
  open('/approvals', role, waiting())
  expect((await screen.findAllByLabelText('Arguments')).length).toBeGreaterThan(0)
  expect(screen.queryByRole('button', { name: /Approve|Reject/ })).toBeNull()
})

test('the exact text from the server is shown, not a rounded number', async () => {
  const request = approval({
    arguments: { amount: 12345678901234567000 },
    arguments_text: '{"amount": 12345678901234567891}',
  })
  open('/approvals', 'admin', waiting(request))
  const [shown] = await screen.findAllByLabelText('Arguments')
  expect(shown).toHaveTextContent('12345678901234567891')
})

test('characters that hide or reorder text become visible', () => {
  render(<ExactText label="t" text={'/a\u202Etxt\u200B\u00A0\u3164é 🔒\n{}'} />)
  const shown = screen.getByLabelText('t')
  expect(shown.textContent).toBe('/a\\u{202E}txt\\u{200B}\\u{A0}\\u{3164}é 🔒\n{}')
  expect(shown.querySelectorAll('mark')).toHaveLength(4)
  expect(screen.getByText(/hidden or unusual/)).toBeVisible()
})

test('markup from an agent stays text', () => {
  const text = '<img src=x onerror=alert(1)>'
  render(<ExactText label="t" text={text} />)
  expect(screen.getByLabelText('t').textContent).toBe(text)
  expect(document.querySelector('img')).toBeNull()
})
