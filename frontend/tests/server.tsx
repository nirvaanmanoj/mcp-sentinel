/** A stand-in for the backend. Its data has the types generated from the real one. */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { vi } from 'vitest'
import type {
  ApiKey,
  Approval,
  AuditEvent,
  CurrentUser,
  Policy,
  Role,
  User,
} from '../src/api/client'
import { session } from '../src/api/session'
import { App } from '../src/App'

export interface Call {
  method: string
  path: string
  query: URLSearchParams
  body: unknown
  token: string | null
}
type Answer = { status?: number; body?: unknown } | Error
type Handler = (call: Call) => Answer | Promise<Answer>

const PERMISSIONS: Record<Role, string[]> = {
  admin: [
    'api_keys:manage_all',
    'api_keys:manage_own',
    'approvals:decide',
    'audit:view_all',
    'policies:manage',
    'users:manage',
  ],
  developer: ['api_keys:manage_own'],
  viewer: [],
}

export const account = (role: Role): CurrentUser => ({
  id: `${role}-id`,
  email: `${role}@example.com`,
  display_name: role,
  role,
  is_active: true,
  created_at: '2026-01-01T00:00:00Z',
  permissions: PERMISSIONS[role],
})

export const approval = (changes: Partial<Approval> = {}): Approval => ({
  id: 'request-1',
  status: 'pending',
  requested_by: 'developer@example.com',
  api_key_name: 'agent',
  tool: 'delete_file',
  arguments: { path: '/protected/report.txt' },
  arguments_text: '{\n  "path": "/protected/report.txt"\n}',
  policy: 'Approve deletions',
  reason: 'A person must confirm.',
  created_at: '2026-01-01T00:00:00Z',
  expires_at: '2999-01-01T00:00:00Z',
  decided_by: null,
  decided_at: null,
  note: null,
  finished_at: null,
  result: null,
  ...changes,
})

export const event = (changes: Partial<AuditEvent> = {}): AuditEvent => ({
  id: 1,
  occurred_at: '2026-01-01T00:00:00Z',
  request_id: 'abc',
  actor: 'developer@example.com',
  api_key_name: 'agent',
  action: 'tool.call',
  resource: '/public/welcome.txt',
  details: { path: '/public/welcome.txt' },
  tool: 'read_file',
  decision: 'allow',
  policy: 'Read shared files',
  reason: 'Shared.',
  approval_id: null,
  execution: 'succeeded',
  duration_ms: 12,
  error: null,
  ...changes,
})

export const policy = (changes: Partial<Policy> = {}): Policy => ({
  id: 'policy-1',
  name: 'Read shared files',
  explanation: 'Shared.',
  effect: 'allow',
  roles: ['developer'],
  tools: ['read_file'],
  paths: ['/public/**'],
  conditions: [],
  enabled: true,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  ...changes,
})

/**
 * Show the dashboard as it looks to someone signed in with this role, or signed out if null.
 * Handlers are keyed like "GET /approvals". Returns every request the dashboard makes.
 */
export function open(path: string, role: Role | null, handlers: Record<string, Handler> = {}) {
  const calls: Call[] = []
  const all: Record<string, Handler> = {
    'GET /auth/me': () => ({ body: account(role ?? 'viewer') }),
    'GET /approvals': () => ({ body: [] satisfies Approval[] }),
    'GET /audit/events': () => ({ body: { events: [], next_before: null } }),
    'GET /audit/summary': () => ({
      body: { hours: 24, total: 0, allowed: 0, denied: 0, held: 0, pending_approvals: 0 },
    }),
    'GET /policies': () => ({ body: [] satisfies Policy[] }),
    'GET /users': () => ({ body: [] satisfies User[] }),
    'GET /api-keys': () => ({ body: [] satisfies ApiKey[] }),
    ...handlers,
  }
  vi.stubGlobal('fetch', async (request: Request) => {
    const url = new URL(request.url)
    const text = await request.text()
    const call: Call = {
      method: request.method,
      path: url.pathname.replace('/api/v1', ''),
      query: url.searchParams,
      body: text ? JSON.parse(text) : undefined,
      token: request.headers.get('Authorization'),
    }
    calls.push(call)
    const handler = all[`${call.method} ${call.path}`]
    if (!handler) throw new Error(`No handler for ${call.method} ${call.path}`)
    const answer = await handler(call)
    if (answer instanceof Error) throw answer
    const { status = 200, body } = answer
    return new Response(body === undefined ? null : JSON.stringify(body), {
      status,
      headers: { 'Content-Type': 'application/json', 'X-Request-ID': 'ref-1' },
    })
  })
  if (role) session.start(`${role}-token`)
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return {
    calls,
    /** Requests that change something. */
    changes: () => calls.filter(({ method }) => method !== 'GET'),
  }
}
