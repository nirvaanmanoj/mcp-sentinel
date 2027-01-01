import { useState, type SubmitEvent } from 'react'
import { api, call } from '../api/client'
import { session } from '../api/session'
import { Button, Input, Problem } from '../components/ui'
import { useSubmit } from '../hooks'

export function Login({ sessionEnded }: { sessionEnded: boolean }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const { pending, error, submit } = useSubmit()

  function onSubmit(event: SubmitEvent) {
    event.preventDefault()
    void submit(async () => {
      const { access_token } = await call(
        api.POST('/api/v1/auth/login', { body: { email, password } }),
      )
      session.start(access_token)
    })
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-sm flex-col justify-center p-6">
      <title>Sign in · MCP Sentinel</title>
      <img src="/icon.svg" alt="" className="mb-4 size-12" />
      <h1 className="text-2xl font-semibold tracking-tight">MCP Sentinel</h1>
      <p className="mt-1 mb-6 text-sm text-muted">
        Control what AI agents may do with your tools, and see everything they did.
      </p>
      {sessionEnded && (
        <p role="status" className="mb-4 rounded-md border border-line bg-surface p-3 text-sm">
          Your session has ended. Sign in again.
        </p>
      )}
      <form onSubmit={onSubmit} className="space-y-4">
        <Input
          label="Email"
          type="email"
          autoComplete="username"
          required
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <Input
          label="Password"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <Problem error={error} />
        <Button kind="primary" type="submit" disabled={pending} className="w-full">
          {pending ? 'Signing in…' : 'Sign in'}
        </Button>
      </form>
    </main>
  )
}
