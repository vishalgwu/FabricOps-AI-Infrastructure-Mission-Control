import { useSyncExternalStore } from 'react'

export type Role = 'viewer' | 'operator' | 'reviewer'

export interface Session {
  token: string
  expires_at: string
  user: { username: string; role: Role }
}

// The sign-in token is kept in sessionStorage: it is gone when the tab closes, and it is never put in a URL.
// The backend is the real gatekeeper; the role here only decides which buttons to show.
const SESSION_KEY = 'fabricops.session'
const RANK: Record<Role, number> = { viewer: 0, operator: 1, reviewer: 2 }

const listeners = new Set<() => void>()
let cached: { raw: string | null; session: Session | null } = { raw: null, session: null }

function read(): Session | null {
  let raw: string | null = null
  try {
    raw = window.sessionStorage.getItem(SESSION_KEY)
  } catch {
    /* storage unavailable: treat as signed out */
  }
  if (raw === cached.raw) return cached.session
  let session: Session | null = null
  try {
    const parsed = raw ? (JSON.parse(raw) as Session) : null
    if (parsed && typeof parsed.token === 'string' && parsed.user && new Date(parsed.expires_at) > new Date()) {
      session = parsed
    }
  } catch {
    session = null
  }
  cached = { raw, session }
  return session
}

const notify = () => listeners.forEach((l) => l())

export const getSession = read

export function setSession(session: Session): void {
  try {
    window.sessionStorage.setItem(SESSION_KEY, JSON.stringify(session))
  } catch {
    /* storage unavailable: the session lasts only until a reload */
  }
  cached = { raw: JSON.stringify(session), session }
  notify()
}

export function clearSession(): void {
  try {
    window.sessionStorage.removeItem(SESSION_KEY)
  } catch {
    /* nothing to clear */
  }
  cached = { raw: null, session: null }
  notify()
}

export function useSession(): Session | null {
  return useSyncExternalStore(
    (onChange) => {
      listeners.add(onChange)
      return () => listeners.delete(onChange)
    },
    read,
    read,
  )
}

/** Whether the signed-in user's role includes `needed` (viewer < operator < reviewer). */
export const can = (session: Session | null, needed: Role): boolean =>
  session !== null && RANK[session.user.role] >= RANK[needed]
