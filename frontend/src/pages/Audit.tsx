import { useInfiniteQuery } from '@tanstack/react-query'
import type { SubmitEvent } from 'react'
import { useSearchParams } from 'react-router'
import { api, call, type Effect } from '../api/client'
import { EventList } from '../components/EventList'
import { Button, Card, Empty, Input, Loaded, Page, Select } from '../components/ui'
import { EFFECTS, EXECUTIONS } from '../format'

const FILTERS = [
  'search',
  'decision',
  'execution',
  'actor',
  'tool',
  'action',
  'from',
  'to',
] as const
type Filters = Record<(typeof FILTERS)[number], string | undefined>

const options = (labels: Record<string, readonly [string, unknown]>) =>
  [['', 'Any'], ...Object.entries(labels).map(([value, [text]]) => [value, text] as const)] as const

/** Midnight in the reader's own time zone, some days after the given date. */
function midnight(date: string | undefined, daysLater = 0): string | undefined {
  if (!date) return undefined
  const day = new Date(`${date}T00:00:00`)
  if (Number.isNaN(day.getTime())) return undefined
  day.setDate(day.getDate() + daysLater)
  return day.toISOString()
}

export function Audit() {
  // The filters are in the address, so a search can be bookmarked, and Back works.
  const [params, setParams] = useSearchParams()
  const filters = Object.fromEntries(
    FILTERS.map((name) => [name, params.get(name) ?? undefined]),
  ) as Filters

  const events = useInfiniteQuery({
    queryKey: ['audit', 'search', filters],
    queryFn: ({ pageParam }) => {
      const { from, to, decision, execution, ...text } = filters
      return call(
        api.GET('/api/v1/audit/events', {
          params: {
            query: {
              ...text,
              decision: decision as Effect | undefined,
              execution: execution as keyof typeof EXECUTIONS | undefined,
              since: midnight(from),
              until: midnight(to, 1),
              before: pageParam,
            },
          },
        }),
      )
    },
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (page) => page.next_before ?? undefined,
  })

  function onSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const next = new URLSearchParams()
    for (const name of FILTERS) {
      const value = form.get(name)
      if (typeof value === 'string' && value.trim()) next.set(name, value.trim())
    }
    if (next.toString() === params.toString()) void events.refetch()
    else setParams(next)
  }

  return (
    <Page
      title="Audit log"
      intro="Every tool call, approval and change, newest first. Nobody can edit or delete these records here. Of the arguments, only paths, numbers and flags are kept."
    >
      <Card>
        {/* A new key resets the fields when the address changes, for example through Back. */}
        <form key={params.toString()} onSubmit={onSubmit}>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Input label="Search" name="search" maxLength={200} defaultValue={filters.search} />
            <Select
              label="Decision"
              name="decision"
              options={options(EFFECTS)}
              defaultValue={filters.decision}
            />
            <Select
              label="Execution"
              name="execution"
              options={options(EXECUTIONS)}
              defaultValue={filters.execution}
            />
            <Input
              label="By (exact email)"
              name="actor"
              maxLength={200}
              defaultValue={filters.actor}
            />
            <Input
              label="Tool (exact name)"
              name="tool"
              maxLength={200}
              defaultValue={filters.tool}
            />
            <Input
              label="Event (exact name)"
              name="action"
              maxLength={200}
              placeholder="tool.call"
              defaultValue={filters.action}
            />
            <Input label="From" name="from" type="date" defaultValue={filters.from} />
            <Input label="To" name="to" type="date" defaultValue={filters.to} />
          </div>
          <div className="mt-4 flex gap-2">
            <Button kind="primary" type="submit">
              Search
            </Button>
            <Button onClick={() => setParams({})}>Clear</Button>
          </div>
        </form>
      </Card>
      <Loaded query={events}>
        {({ pages }) => {
          const found = pages.flatMap((page) => page.events)
          if (found.length === 0) return <Empty>No events match.</Empty>
          return (
            <div className="space-y-4">
              <EventList events={found} />
              {events.hasNextPage && (
                <div className="text-center">
                  <Button
                    disabled={events.isFetchingNextPage}
                    onClick={() => void events.fetchNextPage()}
                  >
                    {events.isFetchingNextPage ? 'Loading…' : 'Load older events'}
                  </Button>
                </div>
              )}
            </div>
          )
        }}
      </Loaded>
    </Page>
  )
}
