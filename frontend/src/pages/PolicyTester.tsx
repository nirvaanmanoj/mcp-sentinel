import { useState, type SubmitEvent } from 'react'
import { api, call, type Decision, type Role } from '../api/client'
import {
  Badge,
  Button,
  Card,
  Facts,
  Input,
  Problem,
  Section,
  Select,
  TextArea,
} from '../components/ui'
import { EFFECTS, ROLES } from '../format'
import { useSubmit } from '../hooks'

/** Asks the server what would happen to a call. Nothing runs. */
export function PolicyTester() {
  const [role, setRole] = useState<Role>('developer')
  const [tool, setTool] = useState('read_file')
  const [text, setText] = useState('{"path": "/public/welcome.txt"}')
  const [decision, setDecision] = useState<Decision | null>(null)
  const { pending, error, submit } = useSubmit()

  function onSubmit(event: SubmitEvent) {
    event.preventDefault()
    setDecision(null)
    void submit(async () => {
      setDecision(
        await call(
          api.POST('/api/v1/policies/test', {
            body: { role, tool, arguments: parseArguments(text) },
          }),
        ),
      )
    })
  }

  return (
    <Section title="Try a call">
      <Card>
        <form onSubmit={onSubmit} className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <Select
              label="Role"
              options={Object.entries(ROLES)}
              value={role}
              onChange={(event) => setRole(event.target.value as Role)}
            />
            <Input
              label="Tool"
              required
              maxLength={128}
              value={tool}
              onChange={(event) => setTool(event.target.value)}
            />
          </div>
          <TextArea
            label="Arguments (JSON)"
            rows={2}
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" disabled={pending}>
              {pending ? 'Checking…' : 'Check'}
            </Button>
            <p className="text-sm text-muted">Shows the decision. Nothing runs.</p>
          </div>
        </form>
        <div aria-live="polite" className="mt-3 empty:hidden">
          <Problem error={error} />
          {decision && (
            <Facts
              items={[
                ['Decision', <Badge label={EFFECTS[decision.effect]} />],
                ['Reason', decision.reason],
                ['Policy', decision.policy ?? 'None'],
              ]}
            />
          )}
        </div>
      </Card>
    </Section>
  )
}

function parseArguments(text: string): Record<string, unknown> {
  let value: unknown
  try {
    value = JSON.parse(text || '{}')
  } catch {
    throw new Error('The arguments are not valid JSON.')
  }
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    throw new Error('The arguments must be a JSON object, such as {"path": "/public"}.')
  }
  return value as Record<string, unknown>
}
