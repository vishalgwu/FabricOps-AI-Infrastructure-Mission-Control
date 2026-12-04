import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach } from 'vitest'
import { clearVisitor, setVisitor } from '../visitor'
import { resetExecutionTracking } from '../execution'

// Most tests act as the Reviewer visitor; tests about the home page clear this first.
beforeEach(() => {
  setVisitor('reviewer')
})

afterEach(() => {
  cleanup()
  clearVisitor()
  resetExecutionTracking()
  window.location.hash = ''
  try {
    window.localStorage.clear()
  } catch {
    /* not available */
  }
})
