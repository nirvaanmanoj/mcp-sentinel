import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { ApiError, api, call, type Approval, type ApprovalStatus } from '../api/client'
import { useAuth } from '../auth'
import { ExactText } from '../components/ExactText'
import {
  Badge,
  Button,
  Card,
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
  Time,
} from '../components/ui'
import { APPROVAL_STATUSES, formatRemaining } from '../format'
import { useNow, usePendingApprovals, useSubmit } from '../hooks'

const PAGE_SIZE = 20

interface Deciding {
  request: Approval
  decision: 'approve' | 'reject'
}

export function Approvals() {
  const { can } = useAuth()
  const pending = usePendingApprovals()
  const now = useNow()
  const [deciding, setDeciding] = useState<Deciding | null>(null)
  const mayDecide = can('approvals:decide')

  return (
    <Page
      title="Approvals"
      intro={
        mayDecide
          ? 'A policy holds these calls until a person decides. Nothing has run yet.'
          : 'Calls by your agents that need an administrator to decide.'
      }
    >
      <Section title="Waiting">
        <Loaded query={pending}>
          {(requests) =>
            requests.length === 0 ? (
              <Empty>No calls are waiting.</Empty>
            ) : (
              <ul className="space-y-4">
                {requests.map((request) => (
                  <li key={request.id}>
                    <Card>
                      <Call request={request} />
                      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
                        <p className="text-sm text-muted">
                          Expires in {formatRemaining(request.expires_at, now)}
                        </p>
                        {mayDecide && (
                          <div className="flex gap-2">
                            <Button
                              kind="danger"
                              onClick={() => setDeciding({ request, decision: 'reject' })}
                            >
                              Reject…
                            </Button>
                            <Button
                              kind="primary"
                              onClick={() => setDeciding({ request, decision: 'approve' })}
                            >
                              Approve…
                            </Button>
                          </div>
                        )}
                      </div>
                    </Card>
                  </li>
                ))}
              </ul>
            )
          }
        </Loaded>
      </Section>
      <History />
      {deciding && (
        <DecisionDialog key={deciding.request.id} {...deciding} onClose={() => setDeciding(null)} />
      )}
    </Page>
  )
}

/** What would run, and why a person was asked. */
function Call({ request }: { request: Approval }) {
  return (
    <div className="space-y-3">
      <h3 className="font-mono font-semibold break-all">{request.tool}</h3>
      <ExactText label="Arguments" text={request.arguments_text} />
      <Facts
        items={[
          ['Requested by', `${request.requested_by} (key: ${request.api_key_name})`],
          ['Reason', request.reason],
          ['Policy', request.policy],
          ['Requested', <Time iso={request.created_at} />],
        ]}
      />
    </div>
  )
}

/**
 * Asks once more, showing the call again. The list behind refreshes by itself, so a button in it
 * could move just before a click.
 */
function DecisionDialog({ request, decision, onClose }: Deciding & { onClose: () => void }) {
  const queryClient = useQueryClient()
  const { pending, error, submit } = useSubmit()
  const [note, setNote] = useState('')
  const [result, setResult] = useState<Approval | null>(null)
  const params = { path: { request_id: request.id } }
  // Someone else decided, or time ran out: trying again cannot help.
  const tooLate = error instanceof ApiError && error.status === 409

  const decide = () =>
    submit(async () => {
      try {
        setResult(
          await call(
            decision === 'approve'
              ? api.POST('/api/v1/approvals/{request_id}/approve', { params })
              : api.POST('/api/v1/approvals/{request_id}/reject', {
                  params,
                  body: { note: note.trim() || null },
                }),
          ),
        )
      } finally {
        // Also after an error: without an answer, the call may still have been decided.
        void queryClient.invalidateQueries({ queryKey: ['approvals'] })
        void queryClient.invalidateQueries({ queryKey: ['audit'] })
      }
    })

  if (result) {
    return (
      <Dialog title="Result" onClose={onClose}>
        <Outcome request={result} />
        <DialogButtons>
          <Button kind="primary" onClick={onClose}>
            Close
          </Button>
        </DialogButtons>
      </Dialog>
    )
  }
  return (
    <Dialog
      title={decision === 'approve' ? 'Run this call?' : 'Reject this call?'}
      busy={pending}
      onClose={onClose}
    >
      <div className="space-y-4">
        <Call request={request} />
        {decision === 'approve' ? (
          <p className="text-sm">It runs immediately, exactly as shown, and only once.</p>
        ) : (
          <Input
            label="Note (optional)"
            hint="The agent can read this."
            maxLength={300}
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
        )}
        <Problem error={error} />
      </div>
      <DialogButtons>
        <Button onClick={onClose} disabled={pending}>
          {tooLate ? 'Close' : 'Cancel'}
        </Button>
        {!tooLate && (
          <Button
            kind={decision === 'approve' ? 'primary' : 'danger'}
            disabled={pending}
            onClick={decide}
          >
            {pending ? 'Working…' : decision === 'approve' ? 'Approve and run' : 'Reject'}
          </Button>
        )}
      </DialogButtons>
    </Dialog>
  )
}

const EXPLANATIONS: Partial<Record<ApprovalStatus, string>> = {
  blocked: 'The call did not run, because it was no longer permitted when it was approved.',
  unknown: 'The tool server gave no usable answer. The call may or may not have run.',
  tool_error: 'The call ran, and the tool reported a failure.',
  rejected: 'The call did not run and never will.',
  expired: 'Nobody decided in time. The call did not run.',
}

function Outcome({ request }: { request: Approval }) {
  return (
    <div className="space-y-3">
      <Badge label={APPROVAL_STATUSES[request.status]} />
      {EXPLANATIONS[request.status] && <p className="text-sm">{EXPLANATIONS[request.status]}</p>}
      <Facts
        items={[
          ['Decided by', request.decided_by],
          ['Decided', request.decided_at && <Time iso={request.decided_at} />],
          ['Note', request.note],
        ]}
      />
      {request.result && <ExactText label="Tool result" text={resultText(request.result)} />}
    </div>
  )
}

/** The text a tool returned, or its whole answer if there is anything besides text. */
function resultText(result: NonNullable<Approval['result']>): string {
  const content = Array.isArray(result.content) ? (result.content as Record<string, unknown>[]) : []
  const texts = content.map((block) => block.text)
  return texts.length > 0 && texts.every((text) => typeof text === 'string')
    ? texts.join('\n')
    : JSON.stringify(result, null, 2)
}

const FILTERS = [
  ['', 'All'],
  ...Object.entries(APPROVAL_STATUSES).map(([value, [text]]) => [value, text] as const),
] as const

function History() {
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(0)
  const history = useQuery({
    queryKey: ['approvals', 'history', status, page],
    queryFn: () =>
      call(
        api.GET('/api/v1/approvals', {
          params: {
            query: {
              status: (status || undefined) as ApprovalStatus | undefined,
              // One more than shown tells whether there is another page.
              limit: PAGE_SIZE + 1,
              offset: page * PAGE_SIZE,
            },
          },
        }),
      ),
    placeholderData: keepPreviousData,
    refetchInterval: 15_000,
  })
  return (
    <Section
      title="All requests"
      action={
        <Select
          label="Status"
          options={FILTERS}
          value={status}
          onChange={(event) => {
            setStatus(event.target.value)
            setPage(0)
          }}
        />
      }
    >
      <Loaded query={history}>
        {(requests) => (
          <>
            {requests.length === 0 ? (
              <Empty>No requests to show.</Empty>
            ) : (
              <ul className="divide-y divide-line rounded-lg border border-line bg-surface">
                {requests.slice(0, PAGE_SIZE).map((request) => (
                  <li key={request.id}>
                    <details>
                      <summary className="grid gap-x-4 gap-y-1 px-4 py-2.5 text-sm hover:bg-sunken sm:grid-cols-[10.500rem_1fr_auto]">
                        <Badge label={APPROVAL_STATUSES[request.status]} />
                        <span className="min-w-0 break-words">
                          <span className="font-medium">{request.tool}</span>
                          <span className="block text-xs text-muted">{request.requested_by}</span>
                        </span>
                        <span className="text-xs text-muted tabular-nums">
                          <Time iso={request.created_at} />
                        </span>
                      </summary>
                      <div className="space-y-6 border-t border-line p-4">
                        <Call request={request} />
                        {request.status !== 'pending' && <Outcome request={request} />}
                      </div>
                    </details>
                  </li>
                ))}
              </ul>
            )}
            {(page > 0 || requests.length > PAGE_SIZE) && (
              <div className="mt-3 flex justify-end gap-2">
                <Button disabled={page === 0} onClick={() => setPage(page - 1)}>
                  Newer
                </Button>
                <Button disabled={requests.length <= PAGE_SIZE} onClick={() => setPage(page + 1)}>
                  Older
                </Button>
              </div>
            )}
          </>
        )}
      </Loaded>
    </Section>
  )
}
