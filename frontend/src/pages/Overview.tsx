import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'
import { api, call } from '../api/client'
import { useAuth } from '../auth'
import { EventList } from '../components/EventList'
import { Badge, Empty, Loaded, Page, Section, Select } from '../components/ui'
import { EFFECTS } from '../format'

const PERIODS = [
  ['24', 'Last 24 hours'],
  ['168', 'Last 7 days'],
  ['720', 'Last 30 days'],
] as const

export function Overview() {
  const { can } = useAuth()
  const [hours, setHours] = useState('24')
  const summary = useQuery({
    queryKey: ['audit', 'summary', hours],
    queryFn: () =>
      call(api.GET('/api/v1/audit/summary', { params: { query: { hours: Number(hours) } } })),
    refetchInterval: 15_000,
  })
  const recent = useQuery({
    queryKey: ['audit', 'recent'],
    queryFn: () => call(api.GET('/api/v1/audit/events', { params: { query: { limit: 10 } } })),
    refetchInterval: 15_000,
  })

  return (
    <Page
      title="Overview"
      intro={
        can('audit:view_all')
          ? 'Everything that passed through the gateway.'
          : 'Activity of your agents.'
      }
      action={
        <Select
          label="Period"
          options={PERIODS}
          value={hours}
          onChange={(event) => setHours(event.target.value)}
        />
      }
    >
      <Loaded query={summary}>
        {(data) => (
          <>
            {data.pending_approvals > 0 && (
              <p className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-warn bg-surface p-4 text-sm">
                <span>
                  <strong>{data.pending_approvals}</strong>{' '}
                  {data.pending_approvals === 1 ? 'call is' : 'calls are'} waiting for a decision.
                </span>
                <Link to="/approvals" className="font-medium text-accent underline">
                  Open approvals
                </Link>
              </p>
            )}
            <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Total name="Tool calls" value={data.total} />
              <Total name={<Badge label={EFFECTS.allow} />} value={data.allowed} />
              <Total name={<Badge label={['Held for approval', 'warn']} />} value={data.held} />
              <Total name={<Badge label={EFFECTS.deny} />} value={data.denied} />
            </dl>
          </>
        )}
      </Loaded>
      <Section
        title="Latest events"
        action={
          <Link to="/audit" className="text-sm font-medium text-accent underline">
            Search the audit log
          </Link>
        }
      >
        <Loaded query={recent}>
          {({ events }) =>
            events.length ? <EventList events={events} /> : <Empty>Nothing has happened yet.</Empty>
          }
        </Loaded>
      </Section>
    </Page>
  )
}

const Total = ({ name, value }: { name: React.ReactNode; value: number }) => (
  <div className="flex flex-col rounded-lg border border-line bg-surface p-4">
    <dt className="text-sm text-muted">{name}</dt>
    <dd className="mt-2 text-3xl font-semibold">{value.toLocaleString()}</dd>
  </div>
)
