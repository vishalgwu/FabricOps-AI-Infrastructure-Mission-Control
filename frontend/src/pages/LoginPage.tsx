import { useState } from 'react'
import { ApiError, api } from '../api/client'
import { setSession } from '../auth'
import { toApiError } from '../hooks'

export default function LoginPage() {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)

  const submit = async () => {
    setBusy(true)
    setError(null)
    try {
      setSession(await api.login(username, password))
    } catch (err) {
      setError(toApiError(err))
      setPassword('')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="login">
      <h2>Sign in</h2>
      <p className="hint">Accounts are created by the person who runs this server. There is no public sign-up.</p>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          void submit()
        }}
      >
        <label>
          Username
          <input value={username} autoComplete="username" onChange={(e) => setUsername(e.target.value)} />
        </label>
        <label>
          Password
          <input
            type="password"
            value={password}
            autoComplete="current-password"
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <button type="submit" disabled={busy || !username.trim() || !password}>
          {busy ? 'Signing in…' : 'Sign in'}
        </button>
      </form>
      {error ? (
        <p className="state state-error" role="alert">
          {error.message}
        </p>
      ) : null}
    </section>
  )
}
