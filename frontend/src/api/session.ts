/**
 * The login token.
 *
 * sessionStorage keeps it through a page reload, but not after the tab closes, and does not share
 * it with other tabs. The server decides how long it is valid.
 */

const STORAGE_KEY = 'sentinel.session'

interface Session {
  token: string | null
  /** True after the server stopped accepting the token, so that the login page can say so. */
  ended: boolean
}

let current: Session = { token: sessionStorage.getItem(STORAGE_KEY), ended: false }
const listeners = new Set<() => void>()

function change(next: Session) {
  current = next
  if (next.token) sessionStorage.setItem(STORAGE_KEY, next.token)
  else sessionStorage.removeItem(STORAGE_KEY)
  listeners.forEach((listener) => listener())
}

export const session = {
  get: () => current,
  start: (token: string) => change({ token, ended: false }),
  clear: () => change({ token: null, ended: false }),
  /** Ignores late answers to requests made with an earlier token. */
  expire: (token: string) => {
    if (current.token === token) change({ token: null, ended: true })
  },
  subscribe: (listener: () => void) => {
    listeners.add(listener)
    return () => listeners.delete(listener)
  },
}
