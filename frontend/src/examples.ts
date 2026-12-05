import { isRealScenario, type RunSummary } from './api/types'

export interface Example {
  run: RunSummary
  title: string
  text: string
}

/** Pick one finished run of each interesting kind, newest first, so a first-time visitor can see real results
 * without starting anything. Works on any deployment: it only uses runs that exist there. */
export function pickExamples(runs: RunSummary[]): Example[] {
  const find = (ok: (r: RunSummary) => boolean) => runs.find(ok)
  const picks: (Example | null)[] = [
    ((r) => (r ? { run: r, title: 'Real data, real model', text: `A replayed hour of a public GPU cluster trace, analysed by ${r.model_id ?? 'a language model'}: facts with evidence, hypotheses with what argues against them, and what is still unknown.` } : null))(
      find((r) => isRealScenario(r.scenario_type) && r.status === 'COMPLETE'),
    ),
    ((r) => (r ? { run: r, title: 'Waiting for a human', text: 'The model proposed a change on one host. The backend rated it risky, so it waits for an approval; nothing is ever executed.' } : null))(
      find((r) => r.status === 'WAITING_APPROVAL' || (r.status === 'COMPLETE' && r.scenario_type === 'inference_slowdown')),
    ),
    ((r) => (r ? { run: r, title: 'Refusing to guess', text: 'The telemetry was stale and a peer had none, so it abstained without calling the model and listed exactly what is missing.' } : null))(
      find((r) => r.status === 'ABSTAINED'),
    ),
    ((r) => (r ? { run: r, title: 'A safeguard catching the model', text: "The model's answer broke one of the validator's rules (for example a shell command in the proposed step, or a claim without evidence), so the whole answer was rejected instead of shown." } : null))(
      find((r) => r.status === 'FAILED' && r.error_code === 'model_output_rejected'),
    ),
  ]
  return picks.filter((p): p is Example => p !== null)
}
