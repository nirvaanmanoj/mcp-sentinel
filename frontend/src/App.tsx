import type { ReactNode } from 'react'
import { Route, Routes } from 'react-router'
import { AuthGate, useAuth, type Permission } from './auth'
import { Layout } from './components/Layout'
import { Empty, Page } from './components/ui'
import { Account } from './pages/Account'
import { ApiKeys } from './pages/ApiKeys'
import { Approvals } from './pages/Approvals'
import { Audit } from './pages/Audit'
import { Overview } from './pages/Overview'
import { Policies } from './pages/Policies'
import { Users } from './pages/Users'

export function App() {
  return (
    <AuthGate>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Overview />} />
          <Route path="approvals" element={<Approvals />} />
          <Route path="audit" element={<Audit />} />
          <Route path="policies" element={<Policies />} />
          <Route
            path="api-keys"
            element={<Needs permission="api_keys:manage_own" page={<ApiKeys />} />}
          />
          <Route path="users" element={<Needs permission="users:manage" page={<Users />} />} />
          <Route path="account" element={<Account />} />
          <Route path="*" element={<NotFound />} />
        </Route>
      </Routes>
    </AuthGate>
  )
}

function Needs({ permission, page }: { permission: Permission; page: ReactNode }) {
  const { can } = useAuth()
  if (can(permission)) return page
  return (
    <Page title="Not available">
      <Empty>Your role does not allow this page.</Empty>
    </Page>
  )
}

const NotFound = () => (
  <Page title="Page not found">
    <Empty>There is no page at this address.</Empty>
  </Page>
)
