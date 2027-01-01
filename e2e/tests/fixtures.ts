import { Client, StreamableHTTPClientTransport } from '@modelcontextprotocol/client'
import { test as base, expect, type Locator, type Page } from '@playwright/test'
import { randomBytes } from 'node:crypto'

function setting(name: string): string {
  const value = process.env[name]
  if (!value) throw new Error(`Set ${name}, or start the tests with ./run.sh`)
  return value
}

const API_URL = setting('E2E_API_URL').replace(/\/+$/, '')
const ADMIN = { email: setting('E2E_ADMIN_EMAIL'), password: setting('E2E_ADMIN_PASSWORD') }

type Json = Record<string, unknown>

/** The management API, used to prepare a test and clean up after it. */
class Api {
  private readonly token: string

  private constructor(token: string) {
    this.token = token
  }

  static async signIn(credentials: { email: string; password: string }): Promise<Api> {
    const { access_token } = await new Api('').send('POST', '/auth/login', credentials)
    return new Api(access_token as string)
  }

  async send(method: string, path: string, body?: Json): Promise<Json> {
    const response = await fetch(`${API_URL}/api/v1${path}`, {
      method,
      headers: {
        'Content-Type': 'application/json',
        ...(this.token && { Authorization: `Bearer ${this.token}` }),
      },
      body: body && JSON.stringify(body),
    })
    const text = await response.text()
    if (!response.ok) throw new Error(`${method} ${path}: ${response.status} ${text}`)
    return text ? (JSON.parse(text) as Json) : {}
  }
}

/**
 * An AI agent, as far as the gateway can tell: the official TypeScript MCP client. The gateway uses
 * the Python one, so this also shows that the two implementations understand each other.
 */
export class Agent {
  private readonly client: Client

  private constructor(client: Client) {
    this.client = client
  }

  static async connect(apiKey: string): Promise<Agent> {
    const client = new Client({ name: 'e2e-agent', version: '1.0.0' })
    await client.connect(
      new StreamableHTTPClientTransport(new URL(`${API_URL}/mcp`), {
        requestInit: { headers: { Authorization: `Bearer ${apiKey}` } },
      }),
    )
    return new Agent(client)
  }

  async tools(): Promise<string[]> {
    return (await this.client.listTools()).tools.map(({ name }) => name)
  }

  async call(name: string, args: Json) {
    const result = await this.client.callTool({ name, arguments: args })
    const text = result.content.map((block) => (block.type === 'text' ? block.text : '')).join('\n')
    return { ok: !result.isError, text, meta: result._meta ?? {} }
  }

  /** Make a call that a policy holds, and return the approval request's ID. */
  async hold(name: string, args: Json): Promise<string> {
    const result = await this.call(name, args)
    expect(result.ok).toBe(false)
    expect(result.text).toContain('NOT RUN YET')
    const id = result.meta['mcp-sentinel/approval-request-id']
    expect(id).toEqual(expect.any(String))
    return id as string
  }

  followUp(requestId: string) {
    return this.call('sentinel_check_approval', { request_id: requestId })
  }

  close() {
    return this.client.close()
  }
}

interface Developer {
  email: string
  password: string
  /** The name of the agent's key, which the dashboard shows next to its requests. */
  keyName: string
  agent: Agent
}

interface Fixtures {
  /** Something no other test uses, for names. */
  unique: string
  /** A new developer with one connected agent. Deactivated after the test. */
  developer: Developer
  /** The dashboard, signed in as the administrator. */
  dashboard: Dashboard
  noBrowserErrors: undefined
}

export class Dashboard {
  readonly page: Page

  constructor(page: Page) {
    this.page = page
  }

  async signIn(credentials: { email: string; password: string }, path = '/') {
    await this.page.goto(path)
    await this.page.getByLabel('Email').fill(credentials.email)
    await this.page.getByLabel('Password').fill(credentials.password)
    await this.page.getByRole('button', { name: 'Sign in' }).click()
    await expect(this.page.getByRole('navigation', { name: 'Main' })).toBeVisible()
  }

  async open(link: string) {
    await this.page
      .getByRole('navigation', { name: 'Main' })
      .getByRole('link', { name: link })
      .click()
    await expect(this.page.getByRole('heading', { level: 1, name: link })).toBeVisible()
  }

  /** The card of a waiting request. */
  waiting(keyName: string): Locator {
    return this.page
      .getByRole('listitem')
      .filter({ hasText: `key: ${keyName}` })
      .filter({ has: this.page.getByRole('button', { name: 'Approve…' }) })
  }

  /** Decide the only waiting request of this key. Returns the dialog with the result. */
  async decide(keyName: string, decision: 'approve' | 'reject', path: string, note?: string) {
    await this.open('Approvals')
    const button = decision === 'approve' ? 'Approve…' : 'Reject…'
    await this.waiting(keyName).getByRole('button', { name: button }).click()
    const question = this.page.getByRole('dialog')
    await expect(question.getByLabel('Arguments')).toContainText(path)
    if (note) await question.getByLabel('Note (optional)').fill(note)
    await question
      .getByRole('button', {
        name: decision === 'approve' ? 'Approve and run' : 'Reject',
        exact: true,
      })
      .click()
    const result = this.page.getByRole('dialog', { name: 'Result' })
    await expect(result).toBeVisible()
    return result
  }

  /** Filter the audit log. Returns the matching events, newest first. */
  async auditEvents(filter: 'Search' | 'By (exact email)', value: string): Promise<Locator> {
    await this.open('Audit log')
    await this.page.getByLabel(filter).fill(value)
    await this.page.getByRole('button', { name: 'Search' }).click()
    await this.page.waitForURL((url) => [...url.searchParams.values()].includes(value))
    return this.page.getByRole('main').getByRole('listitem')
  }
}

export const test = base.extend<Fixtures, { api: Api }>({
  api: [async ({}, use) => use(await Api.signIn(ADMIN)), { scope: 'worker' }],

  unique: async ({}, use) => use(randomBytes(6).toString('hex')),

  developer: async ({ api, unique }, use) => {
    const email = `e2e-${unique}@example.com`
    const password = randomBytes(18).toString('base64url')
    const keyName = `agent-${unique}`
    const user = await api.send('POST', '/users', {
      email,
      password,
      display_name: 'End-to-end test',
      role: 'developer',
    })
    try {
      const key = await api.send('POST', '/api-keys', { name: keyName, user_id: user.id })
      const agent = await Agent.connect(key.key as string)
      await use({ email, password, keyName, agent })
      await agent.close()
    } finally {
      await api.send('PATCH', `/users/${user.id as string}`, { is_active: false })
    }
  },

  dashboard: async ({ page }, use) => {
    const dashboard = new Dashboard(page)
    await dashboard.signIn(ADMIN)
    await use(dashboard)
  },

  // Applies to every test. Catches scripts that fail, and anything the security policy blocks.
  noBrowserErrors: [
    async ({ page }, use) => {
      const errors: string[] = []
      page.on('pageerror', (error) => errors.push(error.message))
      page.on('console', (message) => {
        if (message.type() === 'error') errors.push(message.text())
      })
      await use(undefined)
      expect(errors).toEqual([])
    },
    { auto: true },
  ],
})

export { ADMIN, expect }
