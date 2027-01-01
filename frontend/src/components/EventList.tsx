import type { AuditEvent } from '../api/client'
import { APPROVAL_STATUSES, EFFECTS, EXECUTIONS, formatTime } from '../format'
import { ExactText } from './ExactText'
import { Badge, Facts, Time } from './ui'

const execution = (event: AuditEvent) =>
  event.execution && event.execution in EXECUTIONS
    ? EXECUTIONS[event.execution as keyof typeof EXECUTIONS]
    : null

/** The one thing to know about an event: what was decided, or else how it ended. */
function summary(event: AuditEvent) {
  if (event.action === 'approval.rejected') return APPROVAL_STATUSES.rejected
  if (event.action === 'approval.blocked') return APPROVAL_STATUSES.blocked
  const ended = execution(event)
  if (event.decision === 'allow' && ended && ended[1] !== 'good') return ended
  return event.decision ? EFFECTS[event.decision] : ended
}

export function EventList({ events }: { events: AuditEvent[] }) {
  return (
    <ul className="divide-y divide-line rounded-lg border border-line bg-surface">
      {events.map((event) => {
        const badge = summary(event)
        const ended = execution(event)
        return (
          <li key={event.id}>
            <details>
              <summary className="grid gap-x-4 gap-y-1 px-4 py-2.5 text-sm hover:bg-sunken sm:grid-cols-[9.500rem_1fr_auto]">
                <span>
                  {badge ? <Badge label={badge} /> : <span className="text-muted">Change</span>}
                </span>
                <span className="min-w-0 break-words">
                  <span className="font-medium">{event.tool ?? event.action}</span>{' '}
                  <span className="break-all">{event.resource}</span>
                  <span className="block text-xs text-muted">
                    {event.actor}
                    {event.tool && event.action !== 'tool.call' && ` · ${event.action}`}
                  </span>
                </span>
                <span className="text-xs text-muted tabular-nums">
                  {formatTime(event.occurred_at)}
                </span>
              </summary>
              <div className="space-y-4 border-t border-line px-4 py-4">
                <Facts
                  items={[
                    ['Event', `${event.action} (number ${event.id})`],
                    ['Time', <Time iso={event.occurred_at} />],
                    ['By', event.actor],
                    ['API key', event.api_key_name],
                    ['Tool', event.tool],
                    ['Target', event.resource],
                    ['Decision', event.decision && <Badge label={EFFECTS[event.decision]} />],
                    ['Policy', event.policy],
                    ['Reason', event.reason],
                    ['Execution', ended && <Badge label={ended} />],
                    ['Duration', event.duration_ms === null ? null : `${event.duration_ms} ms`],
                    ['Error', event.error],
                    ['Approval request', event.approval_id],
                    ['Request ID', event.request_id],
                  ]}
                />
                {Object.keys(event.details).length > 0 && (
                  <ExactText label="Details" text={JSON.stringify(event.details, null, 2)} />
                )}
              </div>
            </details>
          </li>
        )
      })}
    </ul>
  )
}
