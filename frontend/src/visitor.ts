import { useSyncExternalStore } from 'react'

/** Who the visitor chose to be on the home page. There is no sign-in: both names can do everything, and the
 * name only says whom an incident, investigation or decision is attributed to. */
export type VisitorName = 'owner' | 'reviewer'

export const VISITOR_LABELS: Record<VisitorName, string> = { owner: 'Owner', reviewer: 'Reviewer' }

// Kept in localStorage so a visitor who comes back (or opens a second tab) goes straight in.
const VISITOR_KEY = 'fabricops.visitor'
const listeners = new Set<() => void>()

function read(): VisitorName | null {
  try {
    const value = window.localStorage.getItem(VISITOR_KEY)
    return value === 'owner' || value === 'reviewer' ? value : null
  } catch {
    return memory
  }
}

let memory: VisitorName | null = null // used when storage is unavailable
const notify = () => listeners.forEach((l) => l())

export const getVisitor = read

export function setVisitor(name: VisitorName): void {
  memory = name
  try {
    window.localStorage.setItem(VISITOR_KEY, name)
  } catch {
    /* storage unavailable: the choice lasts until a reload */
  }
  notify()
}

export function clearVisitor(): void {
  memory = null
  try {
    window.localStorage.removeItem(VISITOR_KEY)
  } catch {
    /* nothing to clear */
  }
  notify()
}

export function useVisitor(): VisitorName | null {
  return useSyncExternalStore(
    (onChange) => {
      listeners.add(onChange)
      return () => listeners.delete(onChange)
    },
    read,
    read,
  )
}
