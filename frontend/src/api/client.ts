import createClient, { type Middleware } from 'openapi-fetch'
import type { components, paths } from './schema'
import { session } from './session'

type Schemas = components['schemas']
export type Approval = Schemas['ApprovalOut']
export type ApprovalStatus = Schemas['ApprovalStatus']
export type ApiKey = Schemas['ApiKeyOut']
export type AuditEvent = Schemas['AuditEventOut']
export type CurrentUser = Schemas['CurrentUser']
export type Decision = Schemas['DecisionOut']
export type Effect = Schemas['Effect']
export type Policy = Schemas['PolicyOut']
export type PolicyDefinition = Schemas['PolicyDefinition']
export type Role = Schemas['Role']
export type User = Schemas['UserOut']

export const API_URL = (import.meta.env.VITE_API_URL ?? 'http://localhost:8000').replace(/\/+$/, '')

const authentication: Middleware = {
  onRequest({ request }) {
    const { token } = session.get()
    if (token) request.headers.set('Authorization', `Bearer ${token}`)
  },
  onResponse({ request, response }) {
    const token = request.headers.get('Authorization')?.slice('Bearer '.length)
    if (response.status === 401 && token) session.expire(token)
  },
}

export const api = createClient<paths>({
  baseUrl: API_URL,
  fetch: (request) => globalThis.fetch(request),
})
api.use(authentication)

/** A failure with a message written for the person using the dashboard. */
export class ApiError extends Error {
  /** The HTTP status, or 0 if there was no answer. */
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

interface Result<T> {
  data?: T
  error?: unknown
  response: Response
}

/** Wait for a request and return its data, or throw an ApiError. */
export async function call<T>(request: Promise<Result<T>>): Promise<T> {
  let result: Result<T>
  try {
    result = await request
  } catch {
    throw new ApiError('No usable answer from the server. Check your connection and try again.', 0)
  }
  const { data, error, response } = result
  if (!response.ok) throw new ApiError(explain(error, response), response.status)
  return data as T
}

function explain(error: unknown, response: Response): string {
  const detail =
    typeof error === 'object' && error !== null && 'detail' in error ? error.detail : undefined
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return (detail as Schemas['ValidationError'][])
      .map(({ loc, msg }) => {
        const field = loc.slice(1).join(' → ').replaceAll('_', ' ')
        const problem = msg.replace(/^Value error, /, '')
        return field ? `${field}: ${problem}` : problem
      })
      .join('\n')
  }
  const reference = response.headers.get('X-Request-ID')
  return `The server reported a problem (${response.status}).${reference ? ` Reference: ${reference}` : ''}`
}
