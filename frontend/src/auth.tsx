import { useQuery, useQueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, useSyncExternalStore, type ReactNode } from 'react'
import { api, call, type CurrentUser } from './api/client'
import { session } from './api/session'
import { Loading, Problem } from './components/ui'
import { Login } from './pages/Login'

interface Auth {
  user: CurrentUser
  /** Hides what a role cannot use. The server enforces it in any case. */
  can: (permission: Permission) => boolean
  signOut: () => Promise<void>
}

/** As listed in the backend's auth/permissions.py. */
export type Permission =
  | 'users:manage'
  | 'api_keys:manage_own'
  | 'api_keys:manage_all'
  | 'policies:manage'
  | 'approvals:decide'
  | 'audit:view_all'

const AuthContext = createContext<Auth | null>(null)

export function useAuth(): Auth {
  const auth = useContext(AuthContext)
  if (!auth) throw new Error('useAuth needs an AuthGate above it')
  return auth
}

/** Shows the login page until someone is signed in, and the dashboard after that. */
export function AuthGate({ children }: { children: ReactNode }) {
  const { token, ended } = useSyncExternalStore(session.subscribe, session.get)
  const queryClient = useQueryClient()
  // Nothing one person loaded may be left for the next one to see.
  useEffect(() => {
    if (!token) queryClient.clear()
  }, [token, queryClient])

  if (!token) return <Login sessionEnded={ended} />
  return <SignedIn key={token}>{children}</SignedIn>
}

function SignedIn({ children }: { children: ReactNode }) {
  const me = useQuery({ queryKey: ['me'], queryFn: () => call(api.GET('/api/v1/auth/me')) })
  if (!me.data) {
    return (
      <main className="mx-auto max-w-md p-8">
        {me.error ? <Problem error={me.error} retry={me.refetch} /> : <Loading />}
      </main>
    )
  }
  const user = me.data
  const auth: Auth = {
    user,
    can: (permission) => user.permissions.includes(permission),
    signOut: async () => {
      // Leave this browser signed out even if the server cannot be told.
      await call(api.POST('/api/v1/auth/logout')).catch(() => undefined)
      session.clear()
    },
  }
  return <AuthContext value={auth}>{children}</AuthContext>
}
