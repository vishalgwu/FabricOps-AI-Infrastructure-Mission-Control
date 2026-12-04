import { api } from './api/client'

// On a serverless host the backend does an investigation's work in its own request,
// POST /api/runs/{id}/execute, instead of after the start request. The browser sends it once per run;
// the backend makes repeats and races harmless (exactly one caller does the work), and on a normal
// long-running server the run has usually started by itself already, so the request just returns.
// The run page polls for progress meanwhile, so the answer to this request is not needed.
const sent = new Set<string>()

export function executeInBackground(runId: string): void {
  if (sent.has(runId)) return
  sent.add(runId)
  api.executeRun(runId).catch(() => {
    /* the run page shows whatever state the backend ends up recording */
  })
}

/** Tests only: forget which runs were sent. */
export function resetExecutionTracking(): void {
  sent.clear()
}
