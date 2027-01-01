import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type SubmitEvent } from 'react'
import { api, call, type Role, type User } from '../api/client'
import { useAuth } from '../auth'
import {
  Button,
  Confirm,
  Dialog,
  DialogButtons,
  Input,
  Loaded,
  Page,
  Problem,
  Select,
  Table,
  Time,
} from '../components/ui'
import { ROLES } from '../format'
import { useSubmit } from '../hooks'

interface Change {
  user: User
  to: { role: Role } | { is_active: boolean }
}

export function Users() {
  const { user: me } = useAuth()
  const [creating, setCreating] = useState(false)
  const [changing, setChanging] = useState<Change | null>(null)
  const users = useQuery({
    queryKey: ['users'],
    queryFn: () => call(api.GET('/api/v1/users')),
  })
  return (
    <Page
      title="Users"
      intro="People who can sign in. An agent has the same role as the person whose key it uses."
      action={
        <Button kind="primary" onClick={() => setCreating(true)}>
          New user
        </Button>
      }
    >
      <Loaded query={users}>
        {(list) => (
          <Table head={['Name', 'Email', 'Role', 'Status', 'Created', 'Actions']}>
            {list.map((user) => (
              <tr key={user.id}>
                <td className="font-medium">
                  {user.display_name}
                  {user.id === me.id && <span className="font-normal text-muted"> (you)</span>}
                </td>
                <td>{user.email}</td>
                <td>
                  <select
                    aria-label={`Role of ${user.email}`}
                    className="rounded-md border border-line bg-surface px-2 py-1"
                    value={user.role}
                    onChange={(event) =>
                      setChanging({ user, to: { role: event.target.value as Role } })
                    }
                  >
                    {Object.entries(ROLES).map(([role, text]) => (
                      <option key={role} value={role}>
                        {text}
                      </option>
                    ))}
                  </select>
                </td>
                <td>{user.is_active ? 'Active' : 'Deactivated'}</td>
                <td className="whitespace-nowrap">
                  <Time iso={user.created_at} />
                </td>
                <td>
                  <Button
                    kind={user.is_active ? 'danger' : 'secondary'}
                    aria-label={`${user.is_active ? 'Deactivate' : 'Reactivate'} ${user.email}`}
                    onClick={() => setChanging({ user, to: { is_active: !user.is_active } })}
                  >
                    {user.is_active ? 'Deactivate' : 'Reactivate'}
                  </Button>
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Loaded>
      {creating && <NewUser onClose={() => setCreating(false)} />}
      {changing && <ConfirmChange {...changing} onClose={() => setChanging(null)} />}
    </Page>
  )
}

function ConfirmChange({ user, to, onClose }: Change & { onClose: () => void }) {
  const { user: me } = useAuth()
  const queryClient = useQueryClient()
  const { pending, error, submit } = useSubmit()
  const [title, action, effect] =
    'role' in to
      ? ([
          `Make ${user.email} ${to.role === 'admin' ? 'an administrator' : `a ${to.role}`}?`,
          'Change role',
          'This also applies to agents using their API keys, from the next call.',
        ] as const)
      : to.is_active
        ? ([
            `Reactivate ${user.email}?`,
            'Reactivate',
            'They can sign in again, and their API keys that were not revoked work again.',
          ] as const)
        : ([
            `Deactivate ${user.email}?`,
            'Deactivate',
            'This signs them out and stops all their agents immediately.',
          ] as const)
  return (
    <Confirm
      title={title}
      action={action}
      pending={pending}
      error={error}
      onClose={onClose}
      onConfirm={() =>
        submit(async () => {
          await call(
            api.PATCH('/api/v1/users/{user_id}', {
              params: { path: { user_id: user.id } },
              body: to,
            }),
          )
          onClose()
          await queryClient.invalidateQueries({ queryKey: user.id === me.id ? [] : ['users'] })
        })
      }
    >
      <p>{effect}</p>
      {user.id === me.id && <p className="font-medium">This is your own account.</p>}
    </Confirm>
  )
}

function NewUser({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient()
  const { pending, error, submit } = useSubmit()
  const [displayName, setDisplayName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [role, setRole] = useState<Role>('viewer')

  function onSubmit(event: SubmitEvent) {
    event.preventDefault()
    void submit(async () => {
      await call(
        api.POST('/api/v1/users', { body: { display_name: displayName, email, password, role } }),
      )
      await queryClient.invalidateQueries({ queryKey: ['users'] })
      onClose()
    })
  }

  return (
    <Dialog title="New user" busy={pending} onClose={onClose}>
      <form onSubmit={onSubmit} className="space-y-4">
        <Input
          label="Name"
          required
          maxLength={100}
          value={displayName}
          onChange={(event) => setDisplayName(event.target.value)}
        />
        <Input
          label="Email"
          type="email"
          required
          autoComplete="off"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <Input
          label="Initial password"
          hint="At least 12 characters. Ask them to change it after signing in."
          type="password"
          required
          minLength={12}
          maxLength={128}
          autoComplete="new-password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <Select
          label="Role"
          options={Object.entries(ROLES)}
          value={role}
          onChange={(event) => setRole(event.target.value as Role)}
        />
        <Problem error={error} />
        <DialogButtons>
          <Button onClick={onClose} disabled={pending}>
            Cancel
          </Button>
          <Button kind="primary" type="submit" disabled={pending}>
            {pending ? 'Creating…' : 'Create user'}
          </Button>
        </DialogButtons>
      </form>
    </Dialog>
  )
}
