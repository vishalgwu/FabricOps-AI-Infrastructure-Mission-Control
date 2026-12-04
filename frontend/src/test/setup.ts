import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach } from 'vitest'
import { clearSession, setSession } from '../auth'
import { resetExecutionTracking } from '../execution'

// Most tests act as a signed-in reviewer; tests about signing in clear this first.
beforeEach(() => {
  setSession({ token: 'test-token', expires_at: '2999-01-01T00:00:00Z', user: { username: 'demo-reviewer', role: 'reviewer' } })
})

afterEach(() => {
  cleanup()
  clearSession()
  resetExecutionTracking()
  window.location.hash = ''
  try {
    window.localStorage.clear()
  } catch {
    /* not available */
  }
})
