import { NavLink, Outlet } from 'react-router'
import { useAuth, type Permission } from '../auth'
import { ROLES } from '../format'
import { PENDING_LIMIT, useSubmit, usePendingApprovals } from '../hooks'
import { Button } from './ui'

const LINKS: { to: string; text: string; needs?: Permission }[] = [
  { to: '/', text: 'Overview' },
  { to: '/approvals', text: 'Approvals' },
  { to: '/audit', text: 'Audit log' },
  { to: '/policies', text: 'Policies' },
  { to: '/api-keys', text: 'API keys', needs: 'api_keys:manage_own' },
  { to: '/users', text: 'Users', needs: 'users:manage' },
  { to: '/account', text: 'Account' },
]

export function Layout() {
  const { user, can, signOut } = useAuth()
  const { pending, submit } = useSubmit()
  const waiting = usePendingApprovals().data?.length ?? 0
  return (
    <div className="min-h-screen md:grid md:grid-cols-[14rem_1fr]">
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:absolute focus:z-10 focus:bg-surface focus:p-3"
      >
        Skip to content
      </a>
      <header className="flex flex-col border-b border-line bg-surface p-4 md:sticky md:top-0 md:h-screen md:border-r md:border-b-0">
        <p className="mb-4 flex items-center gap-2 font-semibold tracking-tight">
          <img src="/icon.svg" alt="" className="size-7" />
          MCP Sentinel
        </p>
        <nav aria-label="Main" className="flex gap-1 overflow-x-auto md:flex-col">
          {LINKS.filter(({ needs }) => !needs || can(needs)).map(({ to, text }) => (
            <NavLink
              key={to}
              to={to}
              className="flex items-center justify-between gap-2 rounded-md px-3 py-1.5 text-sm whitespace-nowrap hover:bg-sunken aria-[current=page]:bg-sunken aria-[current=page]:font-semibold"
            >
              {text}
              {to === '/approvals' && waiting > 0 && (
                <span className="rounded-full bg-accent px-2 text-xs font-semibold text-on-accent tabular-nums">
                  {waiting < PENDING_LIMIT ? waiting : `${PENDING_LIMIT}+`}
                  <span className="sr-only"> waiting</span>
                </span>
              )}
            </NavLink>
          ))}
        </nav>
        <div className="mt-4 flex items-center justify-between gap-3 text-sm md:mt-auto md:block">
          <p className="min-w-0 md:mb-3">
            <span className="block truncate font-medium">{user.display_name}</span>
            <span className="text-muted">{ROLES[user.role]}</span>
          </p>
          <Button disabled={pending} onClick={() => submit(signOut)}>
            Sign out
          </Button>
        </div>
      </header>
      <main id="content" tabIndex={-1} className="min-w-0 p-4 outline-none md:p-8">
        <div className="mx-auto max-w-5xl">
          <Outlet />
        </div>
      </main>
    </div>
  )
}
