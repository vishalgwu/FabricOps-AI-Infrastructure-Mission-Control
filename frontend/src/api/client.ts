import type {
  DecisionRequest,
  DocumentChunk,
  EventsResponse,
  EvidenceRecord,
  Incident,
  IncidentList,
  NewIncident,
  ProposalView,
  Report,
  Run,
  RunList,
  ScenarioInfo,
} from './types'
import { clearSession, getSession, type Session } from '../auth'

// The only configuration the browser gets. It is a public URL: no keys or secrets live here.
export const API_BASE_URL: string =
  import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'

export interface HealthResponse {
  status: string
  service: string
  environment: string
}

/** An error response from the backend ({"error": {"code", "message", "details"}}). */
export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: { field: string; message: string }[]

  constructor(status: number, code: string, message: string, details: { field: string; message: string }[] = []) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
  }
}

function retryHint(res: Response): string {
  const seconds = Number(res.headers.get('Retry-After'))
  if (!Number.isFinite(seconds) || seconds <= 0) return ''
  if (seconds < 90) return ` Try again in ${Math.ceil(seconds)} seconds.`
  if (seconds < 5400) return ` Try again in ${Math.ceil(seconds / 60)} minutes.`
  return ` Try again in about ${Math.round(seconds / 3600)} hours.`
}

async function request<T>(path: string, init: RequestInit = {}): Promise<{ data: T; status: number }> {
  const session = getSession()
  const headers: Record<string, string> = { ...((init.headers ?? {}) as Record<string, string>) }
  if (session) headers.Authorization = `Bearer ${session.token}`
  let res: Response
  try {
    res = await fetch(`${API_BASE_URL}${path}`, { ...init, headers })
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new ApiError(0, 'network_error', 'Cannot reach the FabricOps backend. Is it running?')
  }
  if (!res.ok) {
    let code = 'http_error'
    let message = `The backend returned HTTP ${res.status}`
    let details: { field: string; message: string }[] = []
    try {
      const body = (await res.json()) as { error?: { code?: string; message?: string; details?: typeof details } }
      if (body.error) {
        code = body.error.code ?? code
        message = body.error.message ?? message
        details = body.error.details ?? []
      }
    } catch {
      /* not JSON: keep the generic message */
    }
    const hint = res.status === 429 ? retryHint(res) : ''
    if (hint) message = `${message.replace(/\.$/, '')}.${hint}`
    // A rejected token means the session is over (expired, signed out elsewhere, or disabled): back to sign-in.
    if (res.status === 401 && session) clearSession()
    throw new ApiError(res.status, code, message, details)
  }
  if (res.status === 204) return { data: undefined as T, status: res.status }
  return { data: (await res.json()) as T, status: res.status }
}

const get = async <T>(path: string, signal?: AbortSignal) => (await request<T>(path, { signal })).data

/** Like `get`, but a 404 becomes `null` (used for things that may legitimately not exist yet). */
async function getOrNull<T>(path: string, signal?: AbortSignal): Promise<T | null> {
  try {
    return await get<T>(path, signal)
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null
    throw err
  }
}

const jsonInit = (method: string, body: unknown, headers: Record<string, string> = {}): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json', ...headers },
  body: JSON.stringify(body),
})

export const api = {
  login: async (username: string, password: string) =>
    (await request<Session>('/api/auth/login', jsonInit('POST', { username, password }))).data,
  logout: async () => {
    await request<void>('/api/auth/logout', { method: 'POST' })
  },
  me: (signal?: AbortSignal) => get<Session['user']>('/api/auth/me', signal),

  health: (signal?: AbortSignal) => get<HealthResponse>('/health', signal),
  scenarios: (signal?: AbortSignal) => get<ScenarioInfo[]>('/api/scenarios', signal),

  listIncidents: (limit = 20, offset = 0, signal?: AbortSignal) =>
    get<IncidentList>(`/api/incidents?limit=${limit}&offset=${offset}`, signal),
  createIncident: async (body: NewIncident) =>
    (await request<Incident>('/api/incidents', jsonInit('POST', body))).data,
  getIncident: (id: string, signal?: AbortSignal) => get<Incident>(`/api/incidents/${encodeURIComponent(id)}`, signal),
  listIncidentRuns: (id: string, signal?: AbortSignal) =>
    get<Run[]>(`/api/incidents/${encodeURIComponent(id)}/runs`, signal),

  /** Start an investigation. `created` is false when the backend returned an existing run. */
  startRun: async (incidentId: string, idempotencyKey: string) => {
    const { data, status } = await request<Run>(`/api/incidents/${encodeURIComponent(incidentId)}/runs`, {
      method: 'POST',
      headers: { 'Idempotency-Key': idempotencyKey },
    })
    return { run: data, created: status === 202 }
  },

  /** Do a queued run's work now (serverless hosts). Returns when the run has ended. */
  executeRun: async (runId: string) =>
    (await request<Run>(`/api/runs/${encodeURIComponent(runId)}/execute`, { method: 'POST' })).data,

  listRuns: (limit = 20, offset = 0, signal?: AbortSignal) =>
    get<RunList>(`/api/runs?limit=${limit}&offset=${offset}`, signal),
  getRun: (id: string, signal?: AbortSignal) => get<Run>(`/api/runs/${encodeURIComponent(id)}`, signal),
  getEvents: (id: string, afterSeq = 0, signal?: AbortSignal) =>
    get<EventsResponse>(`/api/runs/${encodeURIComponent(id)}/events?after_seq=${afterSeq}`, signal),
  getReport: (id: string, signal?: AbortSignal) =>
    getOrNull<Report>(`/api/runs/${encodeURIComponent(id)}/report`, signal),
  listEvidence: (id: string, signal?: AbortSignal) =>
    get<EvidenceRecord[]>(`/api/runs/${encodeURIComponent(id)}/evidence`, signal),
  getProposal: (runId: string, signal?: AbortSignal) =>
    getOrNull<ProposalView>(`/api/runs/${encodeURIComponent(runId)}/proposal`, signal),

  getChunk: (chunkId: string, signal?: AbortSignal) =>
    get<DocumentChunk>(`/api/documents/chunks/${encodeURIComponent(chunkId)}`, signal),

  /** Approve or reject as the signed-in user (the backend records who, from the session). */
  decide: async (proposalId: string, body: DecisionRequest) =>
    (await request<ProposalView>(`/api/proposals/${encodeURIComponent(proposalId)}/decision`, jsonInit('POST', body)))
      .data,
}

export const fetchHealth = api.health
