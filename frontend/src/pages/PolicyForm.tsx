import { useQueryClient } from '@tanstack/react-query'
import { useState, type SubmitEvent } from 'react'
import {
  api,
  call,
  type Effect,
  type Policy,
  type PolicyDefinition,
  type Role,
} from '../api/client'
import { Button, Dialog, DialogButtons, Input, Problem, Select, TextArea } from '../components/ui'
import { ROLES } from '../format'
import { useSubmit } from '../hooks'

type Condition = PolicyDefinition['conditions'][number]

/** A condition as typed. The kind separates the text "5" from the number 5. */
interface Draft {
  id: number
  argument: string
  kind: keyof typeof KINDS
  value: string
}

const KINDS = {
  text: 'equals the text',
  number: 'equals the number',
  boolean: 'equals true/false',
  contains: 'contains the text',
  longer_than: 'is text longer than',
}

const EFFECT_CHOICES = [
  ['allow', 'Allow'],
  ['require_approval', 'Require approval'],
  ['deny', 'Deny'],
] as const

const lines = (text: string) =>
  text
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)

function toDraft({ argument, operator, value }: Condition, id: number): Draft {
  const kind =
    operator !== 'equals'
      ? operator
      : typeof value === 'string'
        ? 'text'
        : typeof value === 'number'
          ? 'number'
          : 'boolean'
  return { id, argument, kind, value: String(value) }
}

function toCondition({ argument, kind, value }: Draft): Condition {
  switch (kind) {
    case 'text':
      return { argument, operator: 'equals', value }
    case 'boolean':
      return { argument, operator: 'equals', value: value === 'true' }
    case 'contains':
      return { argument, operator: 'contains', value }
    case 'number':
      return { argument, operator: 'equals', value: toNumber(argument, value) }
    case 'longer_than':
      return { argument, operator: 'longer_than', value: toNumber(argument, value) }
  }
}

/** Browsers round very large whole numbers. Saving one would quietly change the rule. */
function toNumber(argument: string, text: string): number {
  const value = Number(text)
  if (!text.trim() || !Number.isFinite(value)) {
    throw new Error(`The condition on “${argument}” needs a number.`)
  }
  if (Number.isInteger(value) && !Number.isSafeInteger(value)) {
    throw new Error(`The number for “${argument}” is too large to edit here. Use the API instead.`)
  }
  return value
}

export function PolicyForm({ policy, onClose }: { policy: Policy | null; onClose: () => void }) {
  const queryClient = useQueryClient()
  const { pending, error, submit } = useSubmit()
  const [name, setName] = useState(policy?.name ?? '')
  const [explanation, setExplanation] = useState(policy?.explanation ?? '')
  const [effect, setEffect] = useState<Effect>(policy?.effect ?? 'require_approval')
  const [roles, setRoles] = useState<Role[]>(policy?.roles ?? [])
  const [tools, setTools] = useState(policy?.tools.join('\n') ?? '')
  const [paths, setPaths] = useState(policy?.paths.join('\n') ?? '')
  const [conditions, setConditions] = useState<Draft[]>(policy?.conditions.map(toDraft) ?? [])
  const [nextId, setNextId] = useState(conditions.length)
  const [enabled, setEnabled] = useState(policy?.enabled ?? true)

  const change = (id: number, changes: Partial<Draft>) =>
    setConditions(conditions.map((draft) => (draft.id === id ? { ...draft, ...changes } : draft)))

  function onSubmit(event: SubmitEvent) {
    event.preventDefault()
    void submit(async () => {
      const body: PolicyDefinition = {
        name,
        explanation,
        effect,
        roles,
        tools: lines(tools),
        paths: lines(paths),
        conditions: conditions.map(toCondition),
        enabled,
      }
      if (roles.length === 0) throw new Error('Choose at least one role.')
      await call<unknown>(
        policy
          ? api.PUT('/api/v1/policies/{policy_id}', {
              params: { path: { policy_id: policy.id } },
              body,
            })
          : api.POST('/api/v1/policies', { body }),
      )
      await queryClient.invalidateQueries({ queryKey: ['policies'] })
      onClose()
    })
  }

  return (
    <Dialog title={policy ? 'Edit policy' : 'New policy'} busy={pending} onClose={onClose}>
      <form onSubmit={onSubmit} className="space-y-4">
        <Input
          label="Name"
          required
          maxLength={100}
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        <Input
          label="Explanation"
          hint="Shown to agents and reviewers with each decision."
          required
          maxLength={300}
          value={explanation}
          onChange={(event) => setExplanation(event.target.value)}
        />
        <Select
          label="Effect"
          options={EFFECT_CHOICES}
          value={effect}
          onChange={(event) => setEffect(event.target.value as Effect)}
        />
        <fieldset>
          <legend className="text-sm font-medium">Roles</legend>
          <div className="mt-1 flex flex-wrap gap-4">
            {(Object.keys(ROLES) as Role[]).map((role) => (
              <Checkbox
                key={role}
                label={ROLES[role]}
                checked={roles.includes(role)}
                onChange={(checked) =>
                  setRoles(checked ? [...roles, role] : roles.filter((other) => other !== role))
                }
              />
            ))}
          </div>
        </fieldset>
        <TextArea
          label="Tools"
          hint="One per line. * matches any characters."
          required
          value={tools}
          onChange={(event) => setTools(event.target.value)}
        />
        <TextArea
          label="Paths"
          hint="One per line. * matches one segment, and /public/** everything below /public. Empty applies to any path."
          value={paths}
          onChange={(event) => setPaths(event.target.value)}
        />
        <fieldset className="space-y-3">
          <legend className="text-sm font-medium">Conditions on arguments (all must hold)</legend>
          {conditions.map((draft) => (
            <div key={draft.id} className="grid items-end gap-2 sm:grid-cols-[1fr_1fr_1fr_auto]">
              <Input
                label="Argument"
                required
                maxLength={128}
                value={draft.argument}
                onChange={(event) => change(draft.id, { argument: event.target.value })}
              />
              <Select
                label="Test"
                options={Object.entries(KINDS)}
                value={draft.kind}
                onChange={(event) => {
                  const kind = event.target.value as Draft['kind']
                  change(draft.id, { kind, value: kind === 'boolean' ? 'true' : '' })
                }}
              />
              {draft.kind === 'boolean' ? (
                <Select
                  label="Value"
                  options={[
                    ['true', 'true'],
                    ['false', 'false'],
                  ]}
                  value={draft.value}
                  onChange={(event) => change(draft.id, { value: event.target.value })}
                />
              ) : (
                <Input
                  label="Value"
                  required={draft.kind !== 'text'}
                  inputMode={
                    draft.kind === 'number' || draft.kind === 'longer_than' ? 'decimal' : 'text'
                  }
                  value={draft.value}
                  onChange={(event) => change(draft.id, { value: event.target.value })}
                />
              )}
              <Button
                aria-label={`Remove condition on ${draft.argument || 'new argument'}`}
                onClick={() => setConditions(conditions.filter(({ id }) => id !== draft.id))}
              >
                Remove
              </Button>
            </div>
          ))}
          <Button
            onClick={() => {
              setConditions([...conditions, { id: nextId, argument: '', kind: 'text', value: '' }])
              setNextId(nextId + 1)
            }}
          >
            Add condition
          </Button>
        </fieldset>
        <Checkbox label="Policy is on" checked={enabled} onChange={setEnabled} />
        <Problem error={error} />
        <DialogButtons>
          <Button onClick={onClose} disabled={pending}>
            Cancel
          </Button>
          <Button kind="primary" type="submit" disabled={pending}>
            {pending ? 'Saving…' : 'Save policy'}
          </Button>
        </DialogButtons>
      </form>
    </Dialog>
  )
}

function Checkbox({
  label,
  checked,
  onChange,
}: {
  label: string
  checked: boolean
  onChange: (checked: boolean) => void
}) {
  return (
    <label className="flex items-center gap-2 text-sm">
      <input
        type="checkbox"
        className="size-4 accent-accent"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
      />
      {label}
    </label>
  )
}
