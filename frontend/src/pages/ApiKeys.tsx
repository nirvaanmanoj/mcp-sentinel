import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type SubmitEvent } from 'react'
import { API_URL, api, call, type ApiKey } from '../api/client'
import { useAuth } from '../auth'
import {
  Badge,
  Button,
  Card,
  Confirm,
  Dialog,
  DialogButtons,
  Empty,
  Facts,
  Input,
  Loaded,
  Page,
  Problem,
  Section,
  Select,
  Table,
  Time,
} from '../components/ui'
import type { Tone } from '../format'
import { useNow, useSubmit } from '../hooks'

const LIFETIMES = [
  ['30', '30 days'],
  ['90', '90 days'],
  ['365', '1 year'],
  ['', 'Never'],
] as const

function keyStatus(key: ApiKey, now: number): readonly [string, Tone] {
  if (key.revoked_at) return ['Revoked', 'bad']
  if (key.expires_at && Date.parse(key.expires_at) <= now) return ['Expired', 'neutral']
  return ['Active', 'good']
}

/** Names by user ID. Only administrators may list users, and only they see others' keys. */
function useUsers() {
  const { can } = useAuth()
  return useQuery({
    queryKey: ['users'],
    queryFn: () => call(api.GET('/api/v1/users')),
    enabled: can('users:manage'),
  })
}

export function ApiKeys() {
  const { user: me, can } = useAuth()
  const now = useNow()
  const users = useUsers()
  const [creating, setCreating] = useState(false)
  const [revoking, setRevoking] = useState<ApiKey | null>(null)
  const seesAll = can('api_keys:manage_all')
  const keys = useQuery({
    queryKey: ['api-keys'],
    queryFn: () => call(api.GET('/api/v1/api-keys')),
  })
  const owner = (id: string) =>
    id === me.id ? 'You' : (users.data?.find((user) => user.id === id)?.email ?? id)

  return (
    <Page
      title="API keys"
      intro="Agents connect to the gateway with a key. Give each agent its own, so you can tell them apart and stop one alone."
      action={
        <Button kind="primary" onClick={() => setCreating(true)}>
          New key
        </Button>
      }
    >
      <Loaded query={keys}>
        {(list) =>
          list.length === 0 ? (
            <Empty>No keys yet. Create one to connect an agent.</Empty>
          ) : (
            <Table
              head={[
                'Name',
                'Key',
                ...(seesAll ? ['Owner'] : []),
                'Status',
                'Last used',
                'Expires',
                'Actions',
              ]}
            >
              {list.map((key) => (
                <tr key={key.id}>
                  <td className="font-medium">{key.name}</td>
                  <td>
                    <code>{key.prefix}…</code>
                  </td>
                  {seesAll && <td>{owner(key.user_id)}</td>}
                  <td>
                    <Badge label={keyStatus(key, now)} />
                  </td>
                  <td className="whitespace-nowrap">
                    {key.last_used_at ? <Time iso={key.last_used_at} /> : 'Never'}
                  </td>
                  <td className="whitespace-nowrap">
                    {key.expires_at ? <Time iso={key.expires_at} /> : 'Never'}
                  </td>
                  <td>
                    {!key.revoked_at && (
                      <Button
                        kind="danger"
                        aria-label={`Revoke ${key.name}`}
                        onClick={() => setRevoking(key)}
                      >
                        Revoke
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </Table>
          )
        }
      </Loaded>
      <Section title="Connect an agent">
        <Card>
          <p className="mb-3 text-sm">
            Any MCP client that can send a header works. Give it these settings:
          </p>
          <Connection />
        </Card>
      </Section>
      {creating && <NewKey onClose={() => setCreating(false)} />}
      {revoking && <RevokeKey apiKey={revoking} onClose={() => setRevoking(null)} />}
    </Page>
  )
}

function RevokeKey({ apiKey, onClose }: { apiKey: ApiKey; onClose: () => void }) {
  const queryClient = useQueryClient()
  const { pending, error, submit } = useSubmit()
  return (
    <Confirm
      title={`Revoke “${apiKey.name}”?`}
      action="Revoke key"
      pending={pending}
      error={error}
      onClose={onClose}
      onConfirm={() =>
        submit(async () => {
          await call(
            api.DELETE('/api/v1/api-keys/{key_id}', { params: { path: { key_id: apiKey.id } } }),
          )
          await queryClient.invalidateQueries({ queryKey: ['api-keys'] })
          onClose()
        })
      }
    >
      <p>Agents using it stop working immediately. This cannot be undone.</p>
    </Confirm>
  )
}

function NewKey({ onClose }: { onClose: () => void }) {
  const { user: me, can } = useAuth()
  const queryClient = useQueryClient()
  const users = useUsers()
  const { pending, error, submit } = useSubmit()
  const [name, setName] = useState('')
  const [ownerId, setOwnerId] = useState(me.id)
  const [days, setDays] = useState('90')
  // Kept nowhere else, so closing the dialog forgets it.
  const [secret, setSecret] = useState<string | null>(null)

  function onSubmit(event: SubmitEvent) {
    event.preventDefault()
    void submit(async () => {
      const expires_at = days
        ? new Date(Date.now() + Number(days) * 24 * 60 * 60 * 1000).toISOString()
        : null
      const created = await call(
        api.POST('/api/v1/api-keys', { body: { name, expires_at, user_id: ownerId } }),
      )
      setSecret(created.key)
      await queryClient.invalidateQueries({ queryKey: ['api-keys'] })
    })
  }

  if (secret) return <ShowKey secret={secret} onClose={onClose} />
  const owners = (users.data ?? []).filter((user) => user.is_active && user.id !== me.id)
  return (
    <Dialog title="New API key" busy={pending} onClose={onClose}>
      <form onSubmit={onSubmit} className="space-y-4">
        <Input
          label="Name"
          hint="Which agent will use it?"
          required
          maxLength={100}
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        {can('api_keys:manage_all') && (
          <Select
            label="Owner"
            hint="The agent gets this person's role."
            options={[
              [me.id, `${me.email} (you)`],
              ...owners.map((user) => [user.id, user.email] as const),
            ]}
            value={ownerId}
            onChange={(event) => setOwnerId(event.target.value)}
          />
        )}
        <Select
          label="Expires after"
          options={LIFETIMES}
          value={days}
          onChange={(event) => setDays(event.target.value)}
        />
        <Problem error={error} />
        <DialogButtons>
          <Button onClick={onClose} disabled={pending}>
            Cancel
          </Button>
          <Button kind="primary" type="submit" disabled={pending}>
            {pending ? 'Creating…' : 'Create key'}
          </Button>
        </DialogButtons>
      </form>
    </Dialog>
  )
}

function ShowKey({ secret, onClose }: { secret: string; onClose: () => void }) {
  const [copied, setCopied] = useState<boolean | null>(null)
  return (
    // `busy` stops a stray Escape from throwing the key away.
    <Dialog title="Copy your key now" busy onClose={onClose}>
      <div className="space-y-4 text-sm">
        <p>
          This is the only time it is shown. Store it like a password. Anyone who has it can act as
          this agent.
        </p>
        <code aria-label="API key" className="block rounded-md bg-sunken p-3 break-all select-all">
          {secret}
        </code>
        <div className="flex items-center gap-3">
          <Button
            onClick={() => {
              navigator.clipboard.writeText(secret).then(
                () => setCopied(true),
                () => setCopied(false),
              )
            }}
          >
            Copy key
          </Button>
          <span role="status">
            {copied === true && 'Copied.'}
            {copied === false && 'Could not copy. Select the key and copy it yourself.'}
          </span>
        </div>
        <Connection />
      </div>
      <DialogButtons>
        <Button kind="primary" onClick={onClose}>
          I have stored it
        </Button>
      </DialogButtons>
    </Dialog>
  )
}

const Connection = () => (
  <Facts
    items={[
      ['Server URL', <code className="break-all">{API_URL}/mcp</code>],
      ['Transport', 'Streamable HTTP'],
      ['Header', <code className="break-all">Authorization: Bearer YOUR_KEY</code>],
    ]}
  />
)
