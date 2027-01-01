import type { ApprovalStatus, Effect, Role } from './api/client'

export type Tone = 'good' | 'warn' | 'bad' | 'neutral'
type Label = readonly [text: string, tone: Tone]

export const EFFECTS: Record<Effect, Label> = {
  allow: ['Allowed', 'good'],
  deny: ['Denied', 'bad'],
  require_approval: ['Needs approval', 'warn'],
}

export const APPROVAL_STATUSES: Record<ApprovalStatus, Label> = {
  pending: ['Waiting', 'warn'],
  rejected: ['Rejected', 'bad'],
  expired: ['Expired', 'neutral'],
  blocked: ['Blocked', 'bad'],
  executing: ['Running', 'neutral'],
  succeeded: ['Approved and run', 'good'],
  tool_error: ['Run, but failed', 'bad'],
  unknown: ['Outcome unknown', 'warn'],
}

export const EXECUTIONS = {
  not_run: ['Not run', 'neutral'],
  running: ['Running', 'neutral'],
  succeeded: ['Succeeded', 'good'],
  tool_error: ['Failed', 'bad'],
  unknown: ['Outcome unknown', 'warn'],
} satisfies Record<string, Label>

export const ROLES: Record<Role, string> = {
  admin: 'Administrator',
  developer: 'Developer',
  viewer: 'Viewer',
}

const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'medium' })

export const formatTime = (iso: string) => dateTime.format(new Date(iso))

export function formatRemaining(iso: string, now: number): string {
  const minutes = Math.floor((Date.parse(iso) - now) / 60_000)
  if (minutes < 1) return 'less than a minute'
  if (minutes < 60) return `${minutes} min`
  const hours = Math.floor(minutes / 60)
  return hours < 48 ? `${hours} h ${minutes % 60} min` : `${Math.floor(hours / 24)} days`
}
