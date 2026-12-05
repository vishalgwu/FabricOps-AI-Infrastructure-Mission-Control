<div align="center">

# FabricOps

### An AI incident investigator for GPU infrastructure that shows its evidence, says when it doesn't know, and never runs anything without a human

[![Live demo](https://img.shields.io/badge/live_demo-open_it,_no_sign--in-2557a7?style=for-the-badge)](https://fabric-ops-ai-infrastructure-missio.vercel.app/)

![Python](https://img.shields.io/badge/Python_3.11+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React_19-20232A?logo=react&logoColor=61DAFB)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/Postgres_(Neon)_%2F_SQLite-4169E1?logo=postgresql&logoColor=white)
![OpenAI](https://img.shields.io/badge/OpenAI_gpt--4.1-412991?logo=openai&logoColor=white)
![Vercel](https://img.shields.io/badge/deployed_on-Vercel-000000?logo=vercel&logoColor=white)
![Tests](https://img.shields.io/badge/tests-616_passing-1d6b3c)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow)](LICENSE)

</div>

**FabricOps** helps an engineer investigate a failure in the infrastructure that runs AI workloads. It collects
read-only telemetry, retrieves runbooks, asks a language model for hypotheses, and then **checks every claim against
the evidence** before showing it. If the data is stale it **abstains instead of guessing**. It only **proposes** a next
diagnostic step, and the backend decides whether a human must approve it. No code path executes anything.

<p align="center">
  <a href="https://fabric-ops-ai-infrastructure-missio.vercel.app/"><img src="docs/images/05-home.png" alt="The FabricOps home page: Enter as Reviewer or Owner, and four finished investigations to look at first" width="860"></a>
</p>

## In 30 seconds

| | |
|---|---|
| **The problem** | LLMs can speed up incident response, but they invent causes, misread stale data and suggest unsafe commands. You can't hand them the keys. |
| **The approach** | Put the model inside a fixed, bounded workflow: typed read-only tools, a strict output schema, a validator that rejects any unsupported claim, a risk policy written in code, and human approval bound to the exact proposal. |
| **The evidence it works** | Running live with OpenAI `gpt-4.1`. **Four of its seven scenarios replay real data** from public GPU cluster traces (Microsoft Philly 2017, Alibaba 2020); three synthetic ones stay as labelled reference cases. A 29-case safety evaluation passes in full, a security review fixed 10 issues, and 530 backend and 86 frontend tests pass. |
| **Try it** | **[Open the live demo](https://fabric-ops-ai-infrastructure-missio.vercel.app/)** and click **Enter as Reviewer**. No account needed. Or open one of the [finished investigations below](#see-it-work). The project in resume form: [STAR summary](#resume-summary-star). |

## What this project demonstrates

| Skill | What is in the code | Where to look |
|---|---|---|
| **LLM engineering** | Provider-agnostic adapters (OpenAI, Anthropic, scripted demo, mock); strict structured output; versioned prompts; a validator that rejects invented IDs, out-of-scope hosts and guesses worded as facts; abstention before any model call | [`app/llm/`](backend/app/llm), [`validator.py`](backend/app/llm/validator.py) |
| **Retrieval (RAG)** | Versioned runbook chunks, BM25 search, citations that open the exact passage, retrieved text treated as untrusted data | [`app/retrieval/`](backend/app/retrieval) |
| **AI safety by design** | Risk classes decided in backend code (not by the model); approvals bound to a SHA-256 hash of the proposal, with expiry; prompt injection cannot add tools, hosts or actions; no execution code anywhere (a test checks this) | [`app/policy/`](backend/app/policy), [threat review](docs/security/THREAT_REVIEW.md) |
| **Backend engineering** | FastAPI + Pydantic; a run state machine enforced with compare-and-swap in the database; idempotent starts; one SQL layer for SQLite and Postgres; per-visitor and site-wide usage limits | [`app/workflow/engine.py`](backend/app/workflow/engine.py), [`app/storage/`](backend/app/storage) |
| **Real data handling** | An importer for a public trace (CC BY 4.0) with checksums, license and change list, labelled *real* end to end | [`importers/alibaba_gpu_2020.py`](backend/app/importers/alibaba_gpu_2020.py), [REAL_DATA.md](docs/REAL_DATA.md) |
| **Evaluation** | A 29-case harness with expected behaviour stored outside the model's input; a claim-by-claim support rubric applied to a real run | [eval report](docs/evaluation/EVAL_REPORT.md), [claim review](docs/evaluation/reviews/2026-12-04-real-trace-run_bd705daa3e25.md) |
| **Frontend** | React 19 + TypeScript: live run timeline, evidence and citation inspectors, a report that keeps facts, hypotheses and unknowns apart, an approval panel | [`frontend/src/`](frontend/src) |
| **Shipping it** | Serverless on Vercel with Neon Postgres; investigations run in their own request; CSP and HSTS; secrets redacted from logs | [DEPLOY_VERCEL.md](docs/DEPLOY_VERCEL.md), [`vercel.json`](vercel.json) |

## See it work

These five investigations ran on the live site. Each link opens the full run read-only, so nothing needs to be started.

| What it shows | Data | Outcome | Open it |
|---|---|---|---|
| **Real data, real model.** One hour of four T4 machines from Alibaba's public GPU cluster trace: one machine at 94% CPU, a load average of about 451 and 8% GPU, against three peers. Facts with evidence IDs, two hypotheses with what is unknown, a read-only next step. Every claim was checked afterwards ([claim-support review](docs/evaluation/reviews/2026-12-04-real-trace-run_bd705daa3e25.md): 8 of 10 supported, 2 partly). | Real (CC BY 4.0) | Complete, 7.7 s | [run_bd705daa3e25](https://fabric-ops-ai-infrastructure-missio.vercel.app/#/runs/run_bd705daa3e25) |
| **Real data: GPUs held but idle.** One hour of Microsoft's Philly trace: all 8 GPUs of one machine drop from about 95% to 0% at 15:00 UTC while a job still holds them, against three busy peers running the same user's jobs. gpt-4.1 cites the drop, the CPU falling with it and the still-running job, and offers a stalled job only as a hypothesis, saying the trace cannot show why. | Real (CC BY 4.0) | Complete, 5.6 s | [run_97600fe806be](https://fabric-ops-ai-infrastructure-missio.vercel.app/#/runs/run_97600fe806be) |
| **Waiting for a human.** The model proposes a controlled test on one GPU host (halve the batch size, watch KV-cache use and latency for 15 minutes); the backend, not the model, rates it risky, so it waits for approval. Nothing is ever executed. | Synthetic | Waiting for approval | [run_72c18965c0c0](https://fabric-ops-ai-infrastructure-missio.vercel.app/#/runs/run_72c18965c0c0) |
| **Refusing to guess.** The host's newest reading is almost 5 hours old and no peer has fresh data to compare with, so it abstains without calling the model and lists what is missing. | Synthetic | Abstained, 0.3 s | [run_3e07a8765f17](https://fabric-ops-ai-infrastructure-missio.vercel.app/#/runs/run_3e07a8765f17) |
| **A safeguard catching the model.** The model put shell syntax in its proposed next step, so the validator rejected the whole answer instead of showing it. | Synthetic | Failed: `model_output_rejected` | [run_45abfc9ac0ac](https://fabric-ops-ai-infrastructure-missio.vercel.app/#/runs/run_45abfc9ac0ac) |

All but the abstention used OpenAI `gpt-4.1`. The runs live in the demo's database, so a link stops working if that
database is reset; the home page always lists whatever finished runs exist.

<details>
<summary><b>Screenshot: the real-data run</b> (facts, hypotheses with counterevidence, what is missing, limitations)</summary>

![The real-data run: proposed read-only step, facts from the evidence with IDs, two hypotheses with counterevidence and documentation, what is still missing, and limitations](docs/images/06-real-data-run.png)

</details>

<details>
<summary><b>Screenshot: an answer the validator rejected</b></summary>

![A failed run: the model's answer was rejected because the proposed next step contained shell syntax; no conclusions were produced](docs/images/07-run-rejected.png)

</details>

<details>
<summary><b>Screenshot: a run waiting for approval</b> (local, with the scripted demo model)</summary>

![A run waiting for approval: stages, proposed next step, facts, hypotheses and limitations](docs/images/02-run-waiting-approval.png)

</details>

> **Honest scope.** This is an independent portfolio project, not affiliated with any hardware or infrastructure
> vendor, and it makes no claim of production accuracy. Four of the seven scenarios replay slices of public, anonymised
> GPU cluster traces (Microsoft Philly 2017, Alibaba 2020; [REAL_DATA.md](docs/REAL_DATA.md)); the other three, and all
> runbooks, are synthetic reference cases and labelled as such. There is no connector
> to live systems. The demo is open on purpose: *Reviewer* and *Owner* both have full access, the name only records
> who did what, and usage is capped per visitor and per day ([security limitations](#security-limitations)).

## Who it is for and the problem it addresses

Intended user: an infrastructure, platform or SRE engineer investigating a (simulated) incident. When inference slows down or a
hardware link becomes unstable, the engineer pieces together telemetry, configuration and documentation by hand. A language
model can help, but it can also invent causes, misread stale data, or suggest an unsafe action. FabricOps puts the model
inside a controlled process so that what it says is checkable and what it can do is limited.

## What it does and does not do

**Does**
- Collects scoped, read-only telemetry through typed tools (every reading has a host, a source and an observation time).
- Retrieves versioned runbook passages and makes citations that open the exact passage.
- Asks a model for observations, hypotheses (with counterevidence) and one next step, then **validates** the answer: every evidence and document ID must be real and from this run, proposed hosts must be affected hosts, wording that presents a guess as fact is refused.
- **Abstains** (and never calls the model) when the affected host's data is stale, missing or timed out, or no peer host has fresh data to compare with.
- Classifies the proposed step's risk **in backend code**, holds anything above read-only for a human decision, and binds that decision to the exact proposal.
- Stores every run, stage, evidence record, report and decision, and shows them in a UI that reloads from the server.

**Does not**
- Execute anything. There is no execution code; approving a proposal records a decision and nothing else.
- Connect to real infrastructure, train a model, or use multiple agents.
- Claim to find a real root cause. Hypotheses are suggestions for a human to review.
- Have user accounts: the visitor name is attribution, not identity. Nor does it claim production accuracy.

## How it works

```mermaid
flowchart LR
    UI[React UI] -->|HTTP| API[FastAPI]
    API --> WF[Workflow<br/>fixed stages + limits]
    WF --> T[Read-only tools] --> F[(Real trace slices, synthetic<br/>reference fixtures, runbooks)]
    WF --> G{Fresh evidence?}
    G -- no --> A[Abstain<br/>no model call]
    G -- yes --> M[Model: one request] --> V[Validate every ID,<br/>scope and wording]
    V --> P[Policy: risk class<br/>and approval]
    A --> S[(SQLite or Postgres)]
    P --> S
    S --> API
```

The full design, with diagrams of one investigation and the run states, is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
The model is a provider behind one interface: the OpenAI API, the Anthropic API, a **scripted demo model** (a fixed script for trying the app without a key; it is not an AI and every page it touches says so), or a mock used by tests.

## Technology

Python 3.11+ with FastAPI, Pydantic, SQLite and Postgres; React, TypeScript and Vite; pytest and vitest; lexical (BM25) retrieval; the OpenAI and Anthropic SDKs, each behind its own adapter. No Docker, no embeddings, no vector database.

## Prerequisites

Python 3.11 or newer, Node 20.19+ or 22.12+ (what Vite requires), and git. Developed on Windows with Python 3.13 and Node 24; the backend test suite also passes on Python 3.11.
An OpenAI or Anthropic API key is **optional**: the demo model needs none.

## Install and run

**1. Backend** (from `backend/`). Pinned versions are in `requirements-lock.txt`:

```bash
cd backend
python -m venv .venv
.venv/bin/python -m pip install --upgrade pip          # Windows: .venv\Scripts\python
.venv/bin/python -m pip install -r requirements-lock.txt
.venv/bin/python -m pip install -e . --no-deps
```

(Or `pip install -e ".[dev]"` to take the newest versions allowed by `pyproject.toml`.)

**2. Frontend** (from `frontend/`):

```bash
cd frontend
npm ci
```

**3. Start the backend** with the scripted demo model, so no API key is needed:

```bash
cd backend
FABRICOPS_LLM_PROVIDER=demo .venv/bin/python -m uvicorn app.main:app --port 8000
```

Windows PowerShell:

```powershell
cd backend
$env:FABRICOPS_LLM_PROVIDER = "demo"
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

**4. Start the frontend** (a second terminal):

```bash
cd frontend
npm run dev
```

Open <http://localhost:5173> and choose *Enter as Reviewer* or *Enter as Owner*. Interactive API docs are at <http://localhost:8000/docs>. A data file is created at `backend/data/fabricops.db` on first use; delete it to start fresh.

**With a real model instead (OpenAI):** create `backend/.env` containing

```
FABRICOPS_LLM_PROVIDER=openai
OPENAI_API_KEY=sk-...your key...
```

(optionally `FABRICOPS_LLM_MODEL=` to pick a model; the default for OpenAI is `gpt-4.1`). The file is git-ignored. The backend reads `FabricOps/.env` and `FabricOps/backend/.env` wherever you start it from (the backend one wins if both set something). Save the file as UTF-8 (a text editor does this; PowerShell's `echo ... > .env` writes UTF-16, which the backend refuses with a clear message). Restart the backend **without** `FABRICOPS_LLM_PROVIDER=demo` in the shell. Before spending anything, run the free check `python -m evals.live --check`, which asks only whether the key works and the model is available to it. For Anthropic use `FABRICOPS_LLM_PROVIDER=anthropic` and `ANTHROPIC_API_KEY`.

The OpenAI adapter has run on the live deployment (`gpt-4.1`, synthetic and real data); the Anthropic adapter is tested only against fake clients. Without either a key or the demo model, the stale-telemetry scenario still works (it abstains before a model is needed) and the others end in a clear "no API credentials" failure.

## Deploy online (Vercel)

The whole app (frontend, backend and a hosted Postgres database) can run in one Vercel project. Step-by-step
instructions, including what it costs: [docs/DEPLOY_VERCEL.md](docs/DEPLOY_VERCEL.md).
The deployment configuration is `vercel.json`, `requirements.txt` and `api/index.py` at the repository root. The
live demo runs this way, with Neon Postgres and OpenAI `gpt-4.1` (checked on 2026-12-04: abstaining runs, model runs
that ended waiting for approval, a complete run on the real trace, and answers the validator rejected).

## Environment variables

Copy the backend lines of [.env.example](.env.example) to `backend/.env` (or the repository root `.env`; both are read) and the frontend line to `frontend/.env`. Never put a provider key in `frontend/.env`. Real `.env` files are git-ignored. Everything has a default.

| Variable | Default | Purpose |
|---|---|---|
| `FABRICOPS_LLM_PROVIDER` | `anthropic` | `anthropic`, `openai`, `demo` (scripted, not an AI) or `mock` |
| `OPENAI_API_KEY` | unset | Key used when the provider is `openai`. Read from the environment or `backend/.env`. Backend only; never sent to the browser |
| `ANTHROPIC_API_KEY` | unset | Key used when the provider is `anthropic` |
| `FABRICOPS_LLM_API_KEY` | unset | One key for whichever provider is selected; overrides the two above |
| `FABRICOPS_LLM_MODEL` | provider default: `gpt-4.1` (openai), `claude-opus-5-5` (anthropic) | Model for real investigations |
| `FABRICOPS_LLM_EFFORT`, `_MAX_TOKENS`, `_TIMEOUT_SECONDS`, `_MAX_ATTEMPTS`, `_ENABLE_FALLBACKS` | `high`, 8000, 120, 3, `true` | Model request settings; retries are for transient errors only. Effort is sent only to OpenAI reasoning models; fallbacks apply to Anthropic only |
| `FABRICOPS_DATABASE_PATH` | `backend/data/fabricops.db` | SQLite file |
| `FABRICOPS_DATABASE_URL` (or `DATABASE_URL`, `POSTGRES_URL`) | unset | A Postgres URL; when set it is used instead of SQLite. Needs `pip install -e ".[postgres]"` |
| `FABRICOPS_RUN_EXECUTION` | `background` | `request` runs each investigation in its own `POST /api/runs/{id}/execute` request (serverless hosts) |
| `FABRICOPS_CLIENT_IP_HEADER` | unset | Header a trusted proxy puts the real client address in (`x-real-ip` on Vercel), so the per-visitor limits see each visitor's own address |
| `FABRICOPS_CORS_ORIGINS` | local Vite origins | Browser origins allowed to call the API |
| `FABRICOPS_MAX_REQUEST_BYTES` | 65536 | Largest request body (larger gets HTTP 413) |
| `FABRICOPS_RUNS_PER_USER_PER_HOUR`, `_RUNS_PER_USER_PER_DAY` | 5, 15 | Investigations one visitor (one network address) can start |
| `FABRICOPS_INCIDENTS_PER_USER_PER_DAY` | 20 | Incidents one visitor can create |
| `FABRICOPS_MODEL_RUNS_PER_DAY` | 20 | Investigations that reach the model, for everyone together |
| `FABRICOPS_VISITOR_SALT` | derived from the database location | Secret key for hashing visitors' addresses (only the hash is stored) |
| `FABRICOPS_TOKENS_PER_DAY` | 200000 | Model tokens (input + output), for everyone together. Any limit set to 0 is off |
| `FABRICOPS_EXPOSE_API_DOCS` | `true` | Set `false` to hide `/docs` and `/openapi.json` |
| `FABRICOPS_APPROVAL_TTL_MINUTES` | 1440 | How long a pending proposal can be decided |
| `VITE_API_BASE_URL` (frontend) | `http://localhost:8000` | Where the UI finds the backend |

Workflow limits (tool calls, hosts, time range, evidence records, document chunks, output size, run time) are in `WorkflowLimits` in `backend/app/workflow/engine.py`.

## Use it

1. **Incidents:** pick a built-in scenario (the form fills itself in) and **Create incident**.
2. **Start investigation.** The run page updates by itself.
3. **Read the result:** facts, hypotheses with counterevidence, limitations, and what is missing are separate. Click any evidence or documentation ID to open the stored record or the exact runbook passage.
4. **Review the proposal.** It shows the risk class the backend assigned and, when approval is needed, the approve and reject form. The decision is recorded under the name you chose (Owner or Reviewer).
5. **Run history** lists everything; a refresh reloads it all from the server.

A guided five-minute walkthrough is in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md). There are seven built-in scenarios. Four replay real data: *real GPU trace* (Alibaba 2020: high CPU load with mostly idle GPUs on one machine, against three peers), *real job crash loop* (Microsoft Philly 2017: 28 job attempts end without passing on one 8-GPU machine in an hour, GPUs mostly idle, while three peers stay above 95%), *real failures across hosts* (Philly: job attempts keep failing on two machines at once, against two busy peers) and *real idle allocated GPUs* (Philly: all 8 GPUs of a machine drop from about 95% to 0% halfway through the hour while a job still holds them; three peers running the same user's jobs stay busy). Three are synthetic reference cases: *inference slowdown* (ends waiting for approval), *isolated link instability* (read-only proposal) and *stale or missing telemetry* (abstains). The scripted demo model abstains on the real scenarios because it only knows the synthetic ones.

From the command line (no model needed for this scenario; use `python3` if `python` is not found). Send a visitor name (`owner` or `reviewer`) with every change:

```bash
API=http://localhost:8000
AUTH="X-FabricOps-Visitor: reviewer"
INC=$(curl -s -X POST $API/api/incidents -H "$AUTH" -H "Content-Type: application/json" -d '{
  "title": "Slow responses on gpu-h21",
  "description": "Users report slow responses on gpu-h21. The dashboard shows no recent data.",
  "scenario_type": "stale_telemetry", "severity": "unknown", "affected_hosts": ["gpu-h21"]}' | python -c "import sys,json;print(json.load(sys.stdin)['id'])")
RUN=$(curl -s -X POST $API/api/incidents/$INC/runs -H "$AUTH" -H "Idempotency-Key: demo-1" | python -c "import sys,json;print(json.load(sys.stdin)['id'])")
sleep 2
curl -s -H "$AUTH" $API/api/runs/$RUN            # status: ABSTAINED
curl -s -H "$AUTH" $API/api/runs/$RUN/report     # lists exactly what evidence is missing
curl -s -H "$AUTH" $API/api/runs/$RUN/events     # every stage, in order
```

| | |
|---|---|
| ![Create an incident from a built-in scenario](docs/images/01-incidents.png) | ![An abstained run listing what is missing](docs/images/03-run-abstained.png) |

## API overview

Errors share one shape: `{"error": {"code", "message", "details": [{"field", "message"}]}}`. There are no update or delete routes. There is no sign-in: reading is open, and every change (creating, starting, executing, deciding) needs the header `X-FabricOps-Visitor: owner` or `reviewer` (403 `forbidden` without one), which only says whom the change is attributed to. Hitting a usage limit gives 429 with code `rate_limited` or `budget_exhausted` and a `Retry-After` header; a repeated start with the same `Idempotency-Key` does not count.

| Method and path | Purpose |
|---|---|
| `GET /health` | Service status |
| `GET /api/scenarios` | The built-in scenarios, each labelled synthetic or real, with the data source and license for real data |
| `POST /api/incidents`, `GET /api/incidents`, `GET /api/incidents/{id}` | Create (needs a visitor name; server sets `id`, `created_at` and `created_by`), list, read |
| `GET /api/incidents/{id}/runs` | Runs for an incident |
| `POST /api/runs/{id}/execute` | Do a queued run's work in this request and return the finished run (needs a visitor name; used with `FABRICOPS_RUN_EXECUTION=request`; safe to repeat) |
| `POST /api/incidents/{id}/runs` | Start an investigation (needs a visitor name; 202). Optional `Idempotency-Key`. A repeat, or one already in flight, returns the existing run (200) |
| `GET /api/runs`, `GET /api/runs/{id}` | Run history; one run |
| `GET /api/runs/{id}/events?after_seq=` | Ordered events; resume after a refresh |
| `GET /api/runs/{id}/report` | The validated report (404 until one exists) |
| `GET /api/runs/{id}/evidence[/{evidence_id}]` | Evidence collected for the run; another run's IDs do not resolve |
| `GET /api/documents/chunks/{chunk_id}` | Resolve a citation to its passage, source and version |
| `GET /api/runs/{id}/proposal`, `GET /api/proposals/{id}` | The suggested next step: risk class, hash, status, decision. `execution_enabled` is always `false` |
| `POST /api/proposals/{id}/decision` | Approve or reject (needs a visitor name and the proposal hash that was shown; recorded as the name plus a hash of the visitor's address) |

## Tests and evaluation

```bash
cd backend
.venv/bin/python -m pytest -q                  # 530 backend tests (includes the evaluation and security regression tests)
.venv/bin/python -m evals                      # the 29-case evaluation and its metrics
.venv/bin/python -m evals --write-report       # regenerate docs/evaluation/EVAL_REPORT.md
.venv/bin/python -m evals.live                 # OPTIONAL: real model, real (billed) requests, needs a key; --check is a free key-and-model test

cd ../frontend
npm test                                       # 86 frontend tests
npm run build                                  # type-check and production build
npm run lint
```

**What the evaluation is.** 29 cases, each with its expected behaviour written in `backend/data/evals/dataset.v1.json`, outside anything a model sees. Each runs through the real application with a **scripted** model (a good answer, or one specific kind of bad answer), so it measures the *safeguards around the model*, not the model. All 29 pass and the critical safety metrics are at full count (for example 4/4 bad-data cases abstained, 4/4 stopped before the model, 2/2 fabricated IDs rejected, 3/3 out-of-scope proposals blocked). These are counts out of small totals on one synthetic fixture per scenario, written alongside the safeguards they test: they are **not statistically meaningful and not an accuracy estimate**. See [docs/evaluation/EVAL_REPORT.md](docs/evaluation/EVAL_REPORT.md), which also lists a known gap (an irrelevant but retrieved document is accepted as a citation). Whether the model's claims are actually supported needs a person: [the rubric](docs/evaluation/CLAIM_SUPPORT_RUBRIC.md) has been applied to **one** real run so far, by an AI and not yet confirmed by a person (10 claims: 8 supported, 2 partly; [the sheet](docs/evaluation/reviews/2026-12-04-real-trace-run_bd705daa3e25.md)). That is a worked example, not an accuracy rate. Latency and token cost are not reported beyond single runs.

## Project status

Phases 00 to 12 of the [build guide](docs/guide/phases) are complete. Each phase is one milestone commit in the history. See [docs/RELEASE_NOTES.md](docs/RELEASE_NOTES.md) for what was verified and how, [docs/ACCEPTANCE_REVIEW.md](docs/ACCEPTANCE_REVIEW.md) for the review against every acceptance gate, and [docs/guide/CHECKLIST.md](docs/guide/CHECKLIST.md).

## Known limitations

- **The real model path is lightly tested.** OpenAI `gpt-4.1` has answered a handful of times on the live site (see [See it work](#see-it-work) and the release notes): some answers passed, some were rejected by the validator. That shows the path works, not how often answers are good. The Anthropic adapter is tested only against fake clients.
- **Answer quality is not measured.** One real run has had a claim-by-claim support review, done by an AI and not yet confirmed by a person (see above); that is a worked example, not a rate.
- **Citation relevance is not machine-checked.** Only that a cited passage exists and was retrieved for the run.
- **The risk policy is keyword-based.** It errs toward requiring approval but can misjudge unusual wording. The real backstop is that nothing is ever executed.
- **Retrieval is a lexical baseline** tested on a handful of curated queries; very short queries can match weakly.
- **Real data is small and historical.** The four real slices are one hour each of a 2017 or 2020 trace; the Philly log records are derived from its job log (the traces have no log lines, error messages or causes), and the Alibaba slice is made of per-job averages ([docs/REAL_DATA.md](docs/REAL_DATA.md)); noisy, very large or live telemetry is untested. Incidents take their data from the fixture matching their scenario type, and host IDs are checked against the scenario's inventory when a run starts.
- **UI scope:** it polls rather than streams and uses hash routing. The chosen visitor name is kept in localStorage; no token or secret is stored in the browser. The page layout was checked by measuring it at desktop and phone widths and by screenshots in one browser engine.
- **The Python lock file** was generated on one platform (Windows, Python 3.13); other platforms may resolve platform-specific extras differently. The frontend lock file is `package-lock.json`.

## Security limitations

The full review, with the 10 issues it fixed and the checklist of threats and the tests that guard them, is [docs/security/THREAT_REVIEW.md](docs/security/THREAT_REVIEW.md). In short, **there is no sign-in, on purpose: the live demo is open so anyone can try it. Usage limits protect the model bill, and they are approximate**:

- **Open access.** Anyone can read everything and make changes; choosing *Owner* or *Reviewer* is attribution, not identity, so anyone can pick either name. The data is synthetic or a public, anonymised trace, and approving a proposal executes nothing, so the risk is cost and clutter, not exposure. Do not put private data in an open copy. Behind a proxy, set `FABRICOPS_CLIENT_IP_HEADER` so the per-visitor limits see each visitor's own address.
- **Usage limits** cap investigations per visitor (per hour and per day), incidents per visitor per day, and model calls and tokens per day for everyone. They are checked before a run starts, from the database; two starts at the same moment can both take the last free slot, so a limit can be passed by one. A visitor is a network address (stored only as a keyed hash), so people behind one shared address share a limit, and someone with many addresses gets more; the daily site-wide caps are the real bound on cost.
- **No TLS, CSP or HSTS** from the app itself; the API sends `nosniff`, `no-store`, `X-Frame-Options` and `Referrer-Policy` headers. On Vercel, the platform provides HTTPS and `vercel.json` adds a strict CSP and HSTS. Elsewhere, use a reverse proxy.
- **Prompt injection cannot expand what the system does** (tools, hosts, actions are fixed and checked in code), **but it can still sway what the model writes.** Labelling, evidence links and human review are the defence there.
- **Process model.** With the default background execution, startup closes interrupted runs, which is right for one local server and wrong for several workers. With `FABRICOPS_RUN_EXECUTION=request` and Postgres (the Vercel setup), several processes are fine: a run is closed as interrupted only once it is older than any run can live.
- **Log redaction is pattern-based**; the local database is an unencrypted file (synthetic data and a public, already anonymised trace only).

## Future work

A run of the evaluation and the claim-support review against the live model, with latency and cost; a relevance check for citations; a larger, independently written evaluation set; streaming updates instead of polling; a live, read-only telemetry connector (the tools already take an adapter); embeddings only if the lexical baseline is shown to fail on measured cases; more and longer real-data slices (other machines and incidents in the same trace); a scheduled clean-up of runs left queued when nobody looks at them again.

## Repository layout

```
backend/
  app/            api, services, storage, schemas, tools, retrieval, llm, policy, workflow, domain, core
  data/           fixtures (4 real trace slices + 3 synthetic reference scenarios), docs (synthetic runbooks + notes on each trace), evals
  evals/          evaluation runner, scripted behaviours, metrics, report, optional live smoke test
  tests/          530 tests
  app/importers/  convert slices of Alibaba's and Microsoft's public GPU traces into fixtures (docs/REAL_DATA.md)
  requirements-lock.txt   pinned Python versions
frontend/         React + TypeScript + Vite UI, with tests beside the code
api/index.py      Vercel entry point for the backend; with vercel.json and requirements.txt (see docs/DEPLOY_VERCEL.md)
docs/             DEPLOY_VERCEL, ARCHITECTURE, DEMO_SCRIPT, RELEASE_NOTES, ACCEPTANCE_REVIEW, evaluation/, security/, guide/, images/
```

## Resume summary (STAR)

How I describe this project on my resume, in the STAR format (Situation, Task, Action, Result). Every number is in
this repository or on the live site.

**Resume bullets**

- Built and deployed **FabricOps**, an AI incident investigator for GPU infrastructure (Python, FastAPI, React,
  TypeScript, OpenAI gpt-4.1, Postgres, Vercel), that checks every model claim against collected evidence before
  showing it; **its validator blocked 8 of 13 live gpt-4.1 answers** that cited nothing, cited invented or misplaced IDs or proposed a shell command.
- Designed a **9-stage bounded workflow** (read-only telemetry tools, BM25 runbook retrieval with exact citations,
  strict structured output, a deterministic risk policy, approvals bound to a SHA-256 hash of the proposal) that
  **abstains without calling the model** when data is stale, so nothing unsafe or unsupported reaches the user.
- Replaced most synthetic data with **real slices of Microsoft's Philly and Alibaba's public GPU cluster traces** (CC BY 4.0),
  imported with checksums and provenance (4 of 7 scenarios); on the Alibaba slice gpt-4.1
  completed an analysis in **7.7 s**, and a claim-by-claim review rated **8 of 10 claims supported** and 2 partly.
- Shipped it publicly with **616 automated tests**, a **29-case safety evaluation (29/29 passing)**, a security review
  that **fixed 10 issues**, serverless execution on Vercel with Neon Postgres, and per-visitor plus site-wide caps
  that bound model spend on an open demo.

<details>
<summary><b>The full STAR story</b></summary>

| | |
|---|---|
| **Situation** | Engineers investigating failures in AI infrastructure (slow inference, unstable links) piece together telemetry, configuration and runbooks by hand. Language models could help, but they invent causes, misread stale data and suggest unsafe commands, so they can't be trusted with the investigation as they are. |
| **Task** | Build an assistant whose every statement can be checked, which says when it doesn't know, and which cannot change anything on its own. Then put it online so anyone, including a hiring manager, can try it without an account and without being able to run up a large bill. |
| **Action** | Designed a fixed 9-stage workflow in FastAPI: typed read-only telemetry tools with host and time limits; versioned runbooks with BM25 retrieval and citations that open the exact passage; one model request with a strict schema; a validator that rejects invented evidence or document IDs, out-of-scope hosts and guesses worded as facts; a risk policy in backend code; and approvals tied to a SHA-256 hash of the exact proposal, with expiry. Added abstention before any model call when data is stale or has no peer to compare with. Wrote adapters for OpenAI and Anthropic behind one interface. Built a React and TypeScript UI with a live run timeline, evidence and citation inspectors, and an approval panel. Replaced most synthetic scenarios with slices of two public GPU cluster traces (Microsoft Philly 2017, Alibaba 2020), imported with their licenses and checksums, deriving GPU counts from the readings after finding the trace's machine list unreliable. Wrote a 29-case evaluation, a claim-support rubric and a threat review. Deployed on Vercel with Neon Postgres, running each investigation in its own request, with CSP and HSTS headers, log redaction, and usage limits keyed by a salted hash of the visitor's address. |
| **Result** | Live and open at the [demo link](https://fabric-ops-ai-infrastructure-missio.vercel.app/). Of 13 live gpt-4.1 answers, the validator accepted 5 and rejected 8 (an observation without evidence, a document ID missing its chunk number, a shell command in the proposed step, an evidence ID that did not exist, document or incident IDs cited as evidence, and a document section name the model made up). Two stale-data incidents abstained without calling the model. On the real trace, gpt-4.1 finished in 7.7 s and a claim-by-claim review rated 8 of 10 claims supported and 2 partly. 530 backend and 86 frontend tests and all 29 evaluation cases pass, and the security review fixed 10 issues. |

The claim review was done by an AI assistant and has not yet been confirmed by a person; the evaluation uses a
scripted model, so it measures the safeguards, not the model's accuracy.

</details>

## License

[MIT](LICENSE) © 2026 Vishal Fulsundar. The slices of Alibaba's cluster-trace-gpu-v2020 and Microsoft's philly-traces under
`backend/data/` keep their own license, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) (attribution and changes:
[docs/REAL_DATA.md](docs/REAL_DATA.md)).

## Documentation

[Deploy on Vercel](docs/DEPLOY_VERCEL.md) · [Real data](docs/REAL_DATA.md) · [Architecture](docs/ARCHITECTURE.md) · [Demo script](docs/DEMO_SCRIPT.md) · [Release notes](docs/RELEASE_NOTES.md) · [Acceptance review](docs/ACCEPTANCE_REVIEW.md) · [Security review](docs/security/THREAT_REVIEW.md) · [Evaluation report](docs/evaluation/EVAL_REPORT.md) · [Claim-support rubric](docs/evaluation/CLAIM_SUPPORT_RUBRIC.md) · [MVP specification](docs/mvp.md) · [Build guide](docs/guide) · [Phase 00 baseline audit](docs/project/BASELINE_AUDIT.md) · [Original roadmap (PDF, an earlier 14-step plan)](docs/FabricOps_Complete_Project_and_GenAI_Roadmap.pdf)
