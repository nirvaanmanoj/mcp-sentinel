import { useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api, call } from './api/client'

/**
 * Run an action, with its progress and error for display. Disable its button while `pending`.
 *
 * Used for every change instead of the query library's mutations, which keep what was submitted in
 * a cache. Here that can be a password.
 */
export function useSubmit() {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<unknown>(null)

  async function submit(action: () => Promise<void>) {
    setPending(true)
    setError(null)
    try {
      await action()
    } catch (caught) {
      setError(caught)
    } finally {
      setPending(false)
    }
  }
  return { pending, error, submit }
}

/** The current time, updated now and then so that "expires in" stays true. */
export function useNow(everyMs = 15_000): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), everyMs)
    return () => clearInterval(timer)
  }, [everyMs])
  return now
}

export const PENDING_LIMIT = 200

/** Requests waiting for a decision. Shared by the menu, the overview and the approvals page. */
export function usePendingApprovals() {
  return useQuery({
    queryKey: ['approvals', 'pending'],
    queryFn: () =>
      call(
        api.GET('/api/v1/approvals', {
          params: { query: { status: 'pending', limit: PENDING_LIMIT } },
        }),
      ),
    refetchInterval: 5_000,
  })
}
