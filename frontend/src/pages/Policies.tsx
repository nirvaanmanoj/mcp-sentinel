import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, call, type Policy } from '../api/client'
import { useAuth } from '../auth'
import { Badge, Button, Card, Confirm, Empty, Facts, Loaded, Page, Section } from '../components/ui'
import { EFFECTS, ROLES } from '../format'
import { useSubmit } from '../hooks'
import { PolicyForm } from './PolicyForm'
import { PolicyTester } from './PolicyTester'

const OPERATORS = { equals: 'equals', contains: 'contains', longer_than: 'is longer than' }

export function Policies() {
  const { can } = useAuth()
  const mayEdit = can('policies:manage')
  const [editing, setEditing] = useState<Policy | 'new' | null>(null)
  const [deleting, setDeleting] = useState<Policy | null>(null)
  const policies = useQuery({
    queryKey: ['policies'],
    queryFn: () => call(api.GET('/api/v1/policies')),
  })

  return (
    <Page
      title="Policies"
      intro="Every call is checked against all policies. If several apply, the strictest wins: deny, then approval, then allow. If none applies, the call is denied."
      action={
        mayEdit && (
          <Button kind="primary" onClick={() => setEditing('new')}>
            New policy
          </Button>
        )
      }
    >
      <PolicyTester />
      <Section title="All policies">
        <Loaded query={policies}>
          {(list) =>
            list.length === 0 ? (
              <Empty>There are no policies, so every call is denied.</Empty>
            ) : (
              <ul className="space-y-3">
                {list.map((policy) => (
                  <li key={policy.id}>
                    <Card>
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="min-w-0">
                          <h3 className="font-semibold break-words">
                            {policy.name}
                            {!policy.enabled && (
                              <span className="ml-2 text-sm font-normal text-muted">(off)</span>
                            )}
                          </h3>
                          <p className="mt-0.5 mb-3 text-sm break-words text-muted">
                            {policy.explanation}
                          </p>
                        </div>
                        {mayEdit && (
                          <div className="flex gap-2">
                            <Button
                              aria-label={`Edit ${policy.name}`}
                              onClick={() => setEditing(policy)}
                            >
                              Edit
                            </Button>
                            <Button
                              kind="danger"
                              aria-label={`Delete ${policy.name}`}
                              onClick={() => setDeleting(policy)}
                            >
                              Delete
                            </Button>
                          </div>
                        )}
                      </div>
                      <Facts
                        items={[
                          ['Effect', <Badge label={EFFECTS[policy.effect]} />],
                          ['Roles', policy.roles.map((role) => ROLES[role]).join(', ')],
                          ['Tools', <code className="break-all">{policy.tools.join(', ')}</code>],
                          [
                            'Paths',
                            policy.paths.length ? (
                              <code className="break-all">{policy.paths.join(', ')}</code>
                            ) : (
                              'Any'
                            ),
                          ],
                          ...policy.conditions.map(
                            ({ argument, operator, value }, index) =>
                              [
                                index ? `And if (${index + 1})` : 'Only if',
                                <code className="break-all">
                                  {argument} {OPERATORS[operator]} {JSON.stringify(value)}
                                </code>,
                              ] as const,
                          ),
                        ]}
                      />
                    </Card>
                  </li>
                ))}
              </ul>
            )
          }
        </Loaded>
      </Section>
      {editing && (
        <PolicyForm policy={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />
      )}
      {deleting && <DeletePolicy policy={deleting} onClose={() => setDeleting(null)} />}
    </Page>
  )
}

function DeletePolicy({ policy, onClose }: { policy: Policy; onClose: () => void }) {
  const queryClient = useQueryClient()
  const { pending, error, submit } = useSubmit()
  return (
    <Confirm
      title={`Delete “${policy.name}”?`}
      action="Delete policy"
      pending={pending}
      error={error}
      onClose={onClose}
      onConfirm={() =>
        submit(async () => {
          await call(
            api.DELETE('/api/v1/policies/{policy_id}', {
              params: { path: { policy_id: policy.id } },
            }),
          )
          await queryClient.invalidateQueries({ queryKey: ['policies'] })
          onClose()
        })
      }
    >
      <p>
        {policy.effect === 'allow'
          ? 'Calls that only this policy allows will be denied from now on.'
          : 'Calls that this policy stops may run from now on, if another policy allows them.'}
      </p>
    </Confirm>
  )
}
