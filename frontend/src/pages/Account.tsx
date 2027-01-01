import { useState, type SubmitEvent } from 'react'
import { api, call } from '../api/client'
import { session } from '../api/session'
import { useAuth } from '../auth'
import { Button, Card, Facts, Input, Page, Problem, Section } from '../components/ui'
import { ROLES } from '../format'
import { useSubmit } from '../hooks'

export function Account() {
  const { user } = useAuth()
  const { pending, error, submit } = useSubmit()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [repeated, setRepeated] = useState('')

  function onSubmit(event: SubmitEvent) {
    event.preventDefault()
    void submit(async () => {
      if (next !== repeated) throw new Error('The new passwords do not match.')
      await call(
        api.POST('/api/v1/auth/change-password', {
          body: { current_password: current, new_password: next },
        }),
      )
      session.clear()
    })
  }

  return (
    <Page title="Account">
      <Card>
        <Facts
          items={[
            ['Name', user.display_name],
            ['Email', user.email],
            ['Role', ROLES[user.role]],
          ]}
        />
      </Card>
      <Section title="Change password">
        <Card>
          <form onSubmit={onSubmit} className="max-w-sm space-y-4">
            <Input
              label="Current password"
              type="password"
              autoComplete="current-password"
              required
              maxLength={128}
              value={current}
              onChange={(event) => setCurrent(event.target.value)}
            />
            <Input
              label="New password"
              hint="At least 12 characters."
              type="password"
              autoComplete="new-password"
              required
              minLength={12}
              maxLength={128}
              value={next}
              onChange={(event) => setNext(event.target.value)}
            />
            <Input
              label="Repeat new password"
              type="password"
              autoComplete="new-password"
              required
              value={repeated}
              onChange={(event) => setRepeated(event.target.value)}
            />
            <Problem error={error} />
            <p className="text-sm text-muted">You will be signed out everywhere, including here.</p>
            <Button kind="primary" type="submit" disabled={pending}>
              {pending ? 'Changing…' : 'Change password'}
            </Button>
          </form>
        </Card>
      </Section>
    </Page>
  )
}
