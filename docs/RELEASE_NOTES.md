# FabricOps v0.1.0: release notes

A local, synthetic-data demo of an evidence-grounded infrastructure investigation assistant. This release describes only
what was verified, how it was verified, and what was not. For how to run it, see the [README](../README.md).

**This header describes v0.1.0 as first tagged** (a local demo, not ready for the internet, no real model called).
That has since changed; the dated sections below say how. **Current state (2026-12-05):** deployed on Vercel with Neon
Postgres and open visitor access, seven scenarios (four replaying real public GPU traces, three synthetic reference
cases), and OpenAI `gpt-4.1` has answered 13 times on the live site (5 accepted by the validator, 8 rejected).

## What is in the release

- A FastAPI backend: incidents, background investigation runs, a fixed bounded workflow, read-only telemetry tools, versioned runbook retrieval with citations, a validated model investigator, deterministic risk policy, hashed and versioned proposals, approvals by signed-in reviewers, replayable run events, SQLite persistence.
- A React UI: incident intake, run timeline, evidence and citation viewers, report (facts, hypotheses with counterevidence, limitations), proposal and approval panel, run history.
- Three synthetic scenarios (inference slowdown, isolated link instability, stale telemetry) and five synthetic runbooks.
- A **scripted demo model** (not an AI) so everything can be tried without an API key, labelled as such wherever it appears.
- An evaluation of the safeguards (29 cases), a security and reliability review (10 issues found and fixed), an architecture document, a five-minute demo script, and lock files for both languages.

## Verified

| Claim | How it was verified |
|---|---|
| 403 backend tests pass | `pytest -q` in `backend/` |
| 70 frontend tests pass; the frontend type-checks, builds and lints | `npm test`, `npm run build`, `npm run lint` in `frontend/` |
| 29 evaluation cases pass and the critical safety metrics are at full count | `python -m evals`; a test fails if `docs/evaluation/EVAL_REPORT.md` is stale |
| Both lock files satisfy the declared version ranges | `tests/test_release.py` |
| Dependencies had no known vulnerabilities | `pip-audit` and `npm audit`, 2026-11-18 |
| Stale or missing telemetry abstains without calling a model | Evaluation cases E03, E04, E10; run on a live server |
| Invented evidence or document IDs are refused | Evaluation cases E08, E13; unit tests |
| Out-of-scope and command-like proposals are refused; risky ones wait for a human | Evaluation cases E12, E14 to E17; unit tests |
| Approvals bind to a proposal's hash, expire, and survive a restart | `tests/test_policy_approvals.py`; a restart on a real server |
| No execution path exists | `tests/test_policy_approvals.py::test_no_execution_adapter_exists_anywhere_in_the_app` |
| The UI works against the real backend | Driven in a browser: create incident, start run, open evidence and a cited passage, approve, refresh, abstained state, history |
| The demo scenarios are reproducible | The demo model is deterministic; evaluation cases E28 and E29 run it end to end; the demo script was followed in the fresh-clone check |

### Fresh-clone verification

Done on 2026-11-18, on Windows 11 with Python 3.13.5 and Node 24, from a **clean `git clone` of the release commit into an empty directory**, following only the README. The only deviation: the README's `.venv/bin/python` lines were run as `.venv/Scripts/python`, which the README notes for Windows.

| Step (from the README) | Result |
|---|---|
| `python -m venv .venv`, `pip install -r requirements-lock.txt`, `pip install -e . --no-deps` | Installed the 36 pinned packages |
| `pytest -q` | 403 passed |
| `python -m evals --check-report` | 29/29 cases passed; the committed report matches |
| `npm ci`, `npm test`, `npm run build`, `npm run lint` | 70 tests passed; build and lint clean; 0 vulnerabilities |
| Start the backend with `FABRICOPS_LLM_PROVIDER=demo`, then `npm run dev` | Both started; the UI showed "Backend ok" |
| The README's `curl` block, verbatim | Run reached ABSTAINED in about a second; the report listed the stale host and the missing baseline; 21 events |
| The demo script, in a browser, against this clone | Followed steps 1 to 10: the incident form was pre-filled; the run reached *Waiting for approval* with the scripted-model notice, *Controlled test* risk and "Nothing is executed"; an evidence record showed *Observed at* 2026-03-10 and *Collected at* the current time; the citation opened runbook RB-KV-001 version 2.0; the stale scenario abstained with no model call; approving recorded the decision and completed the run; after stopping and restarting the backend, the decision, the 19 evidence rows and all 3 runs were still there |

Not covered by this check: Linux and macOS, other Python or Node versions, and any use of a real API key.

## After v0.1.0

- **OpenAI provider added** (`FABRICOPS_LLM_PROVIDER=openai`, key from `OPENAI_API_KEY` in `backend/.env`, default model `gpt-4.1`), with a free key-and-model check (`python -m evals.live --check`). Verified only against a fake client: 38 new tests, 441 backend tests in total. **Not run against the live OpenAI API.** The default model name was chosen from the installed SDK's list of model names and has not been confirmed to be available to any particular account.

- **Review on 2026-12-03** found and fixed: (1) the OpenAI commit added fake keys to a test file that the repository's own key scanner then flagged, so `main` briefly had one failing test; (2) the tests read the developer's own `backend/.env`, so adding a real key would have changed test results (now isolated in `tests/conftest.py`, and checked by running the whole suite with a real-looking `.env` present); (3) a `.env` saved as UTF-16 crashed the backend with a decode error (now a clear message); (4) a key in the repository-root `.env` was ignored (both the root and `backend/.env` are now read); (5) after an approval window expired, "Start investigation" kept returning the old run until someone opened it (expired runs are now cancelled before a new start). The backend suite was also run on Python 3.11 (passes). 450 backend tests now.

## Not verified (read this)

- **The real model, beyond single runs.** On 2026-12-04 the OpenAI adapter answered on the live deployment (see *Checked on the live deployment* below). The Anthropic adapter, refusal fallbacks and answer quality in general are still unexercised, and the optional live smoke test (`python -m evals.live`) has not been run.
- **Claim support, beyond one run.** One real-data run (`run_bd705daa3e25`) was reviewed claim by claim on 2026-12-04, by an AI at the author's request: 10 claims, 8 supported, 2 partly supported, none unsupported ([the sheet](evaluation/reviews/2026-12-04-real-trace-run_bd705daa3e25.md)). No person has confirmed those ratings, and no synthetic-scenario run has been reviewed.
- **Latency and token cost** of real runs, beyond the one run noted below.
- **Other platforms.** Developed and tested on Windows with Python 3.13 and Node 24. The Python lock file was generated there. Linux and macOS were not tried.
- **Anything about scale:** large inputs, many concurrent users, long uptime.

## Added after v0.1.0: sign-in and usage limits (sign-in later removed, see below)

- Accounts with three roles (viewer, operator, reviewer), created on the server with `python -m app.admin`; no self sign-up.
- Every API route except `/health` and sign-in needs a bearer token. Passwords are scrypt hashes; tokens are stored only as hashes and expire; repeated failed sign-ins lock the username and the client address.
- Approvals are recorded under the signed-in reviewer. The old `X-Demo-Reviewer` header and `FABRICOPS_DEMO_REVIEWERS` setting are gone.
- Usage limits: investigations per person per hour and per day, incidents per person per day, and daily caps on model calls and tokens for everyone (HTTP 429 with `Retry-After`). Token use is now recorded on each run.
- The UI has a sign-in page, shows who is signed in, and hides actions the role cannot take (the backend still checks).
- Verified by the backend and frontend test suites (see the README for counts). Not verified: running behind a reverse proxy or on a hosted platform.

## Added after v0.1.0: deployment on Vercel

- Postgres support beside SQLite (`FABRICOPS_DATABASE_URL`, or `DATABASE_URL` / `POSTGRES_URL` as Vercel sets them).
- Request execution (`FABRICOPS_RUN_EXECUTION=request`): each investigation runs in its own `POST /api/runs/{id}/execute` request, and runs whose worker died are closed when next looked at, which is safe with many processes.
- `vercel.json`, `requirements.txt` and `api/index.py` for one Vercel project serving the frontend and the backend, with a strict CSP and HSTS; the sign-in lockout can read the real client address from the proxy.
- Verified: the full backend suite on both SQLite and Postgres; the Vercel entry point loaded as Vercel would and driven through a whole investigation and approval on Postgres; the sign-in, start, execute and approve flow in a browser; the built frontend under the CSP. Deployed and checked on 2026-12-04 (next section).

## Checked on the live deployment (2026-12-04)

- `/health` answered `ok` in production; every API route answered 401 without a token; `/docs` and `/openapi.json` answered 404; the security headers from `vercel.json` were present.
- Signed in as a reviewer in a browser. A *stale or missing telemetry* run ended **Abstained** in 413 ms with no model call.
- One paid *inference slowdown* run with OpenAI `gpt-4.1`: the browser's start (202) was followed by its execute request (200); the model answered in about 10 seconds; the answer passed validation and the run ended **waiting for approval**, with a read-only-tool evidence list, a hypothesis with counterevidence, and a note that the logs contain instructions it ignored. This is one run: it shows the path works, not how good the answers are.

## Added after v0.1.0: real data from a public GPU trace

- A fourth scenario, **Real GPU trace (Alibaba 2020)**, replays one hour of four T4 machines from Alibaba's public cluster-trace-gpu-v2020 (CC BY 4.0): one machine at 94% CPU with a load average of about 451 and 8% GPU use, against three peers. See [REAL_DATA.md](REAL_DATA.md).
- The fixture format accepts real data only with its source, license, checksums and list of changes, and the label (synthetic or real) must agree on the fixture, incident and hosts. Incidents, evidence, the prompt and every report carry it, and the UI shows a *real data* tag and the dataset credit.
- `app/importers/alibaba_gpu_2020.py` builds the slice from the downloaded CSVs; notes on the trace's columns (`DS-ALI-2020`) were added to the document corpus. The prompt says whether data is synthetic or replayed (`investigator-v2`).
- Fixed: an incident whose title and description ran past 300 characters made the documentation search reject its query, so no runbook was retrieved; the query is now cut at a word boundary.
- Verified: 531 backend and 86 frontend tests, including an end-to-end run on the real slice with a scripted model.
- **First real-model run on the real slice (live site, 2026-12-04): Failed, `model_output_rejected`.** `gpt-4.1` answered in about 7 seconds, and the validator refused the answer: one observation cited no evidence, and two hypotheses cited a document ID with its final `:0` missing (`DS-ALI-2020:1.0:what-the-trace-cannot-tell-you`). The safeguards worked as designed (no unsupported answer was shown), but the model has not yet produced an accepted analysis of real data. One run is not a measure of how often this happens.
- **Response to that run** (prompt `investigator-v3`): the prompt now says to copy IDs character for character, including a document ID's final number, and to report absences (no logs, no configuration) as missing evidence, never as observations. The validator corrects exactly one slip: a document ID cited without its final chunk number, when exactly one passage retrieved for that run matches. The correction is written into the report's limitations; any other unknown ID, and any observation without evidence, is still rejected (`tests/test_real_data.py`). A second run on `investigator-v2` (started in the browser before the deploy) failed in the same way.
- **First accepted real-data analysis (live site, 2026-12-04, `investigator-v3`): Complete in 7.7 seconds.** Every observation cites evidence; the hypotheses (CPU-bound jobs starving the GPUs; CPU oversubscription from about 9 co-located workers against 2.5 to 6 on the peers) are worded as possibilities with medium, uncalibrated confidence and say what is unknown; missing evidence lists job configuration, logs, allocation policy and profiling; the next step is a read-only diagnostic, so no approval was needed. All three document IDs were copied correctly, so the new correction was not used. One accepted run out of three on this slice: no rate can be read from that, and no person has yet reviewed whether each claim is supported.

## Added after v0.1.0: most scenarios now replay real data (Microsoft Philly 2017)

- Three new scenarios replay one hour each of Microsoft's public Philly GPU cluster trace (CC BY 4.0): a job crash loop on one machine, job failures on two machines at once, and a machine whose 8 GPUs drop to 0% while a job still holds them. Four of seven scenarios are now real; the three synthetic ones stay as labelled reference cases and are listed after the real ones. See [REAL_DATA.md](REAL_DATA.md).
- `app/importers/philly_2017.py` builds the slices from the downloaded trace; log records are derived from the job log. The trace's machine list turned out to misstate GPU counts, so the importer derives them from the readings and refuses inconsistent slices.
- Notes on the trace (`DS-PHILLY-2017`) were added to the document corpus, with evaluation notes for the new scenarios (no ground-truth cause; must compare with peers).
- The live smoke test (`python -m evals.live`) now runs every scenario once, with limits sized to the number of scenarios.
- Verified: 529 backend and 86 frontend tests, including end-to-end runs on each new slice with a scripted model.
- **First real-model runs on the Philly slices (live site, 2026-12-04, `gpt-4.1`, one run each): 1 accepted, 2 rejected.**
  - *Allocated GPUs left idle* ([run_97600fe806be](https://fabric-ops-ai-infrastructure-missio.vercel.app/#/runs/run_97600fe806be)): Complete in 5.6 s. It cites the GPU drop, the CPU falling with it, the job attempt still running, and the busy peers; the one hypothesis (the job stalled) is worded as a possibility, and the limitations say the trace cannot show why. Not yet reviewed claim by claim. Two slips a reviewer would mark: the first observation says the drop came in "the last 15 minutes" when it came 30 minutes before the end (it repeats the description's wording), and one limitation says NA readings cannot be told apart from offline events, the opposite of what the data notes say.
  - *Job crash loop* (run_ef1f6d00a415): Failed, `model_output_rejected`. One observation cited an evidence ID that was never collected, and another cited two document IDs as evidence.
  - *Failures on several machines* (run_1cb8af77eb9e): Failed, `model_output_rejected`. One observation cited the incident's ID as evidence.
  - The safeguards worked as designed: no answer citing records that do not exist was shown. Three runs are not a rate.
  - **Follow-up.** The idle-GPU description said "last 15 minutes 0%", which the model repeated as the time of the drop. Descriptions now list each affected machine's GPU use per 5-minute bucket with its UTC time. The two rejected scenarios were run once more on the new descriptions (run_694f769a5a75, run_7cd206a951e7): **both rejected again, the same way.** Observations listed document IDs (`DS-PHILLY-2017:…`) and, in one, the incident's ID among their evidence IDs. Across four rejected Philly answers, this is now the repeated failure: the model treats the incident description and the data notes as evidence. The prompt did not say that observations may cite only collected evidence records, not the incident or documents.
  - **Response** (prompt `investigator-v4`): the prompt now says evidence IDs are only the ids of records in the evidence list, document IDs belong only in citations, and the incident (its id, title and description) is not evidence; numbers in the description must be cited from the records that show them (`tests/test_investigator.py`). One more run of each on the live site (2026-12-05):
    - *Failures on several machines* ([run_9c5e2020d231](https://fabric-ops-ai-infrastructure-missio.vercel.app/#/runs/run_9c5e2020d231)): **Complete in 6.3 s, accepted.** Observations cite metric and log records; the one hypothesis (repeated job failures, possibly a problem local to the two hosts) is worded as a possibility; missing evidence lists hardware logs, job error output, configuration history and network and storage metrics. Not yet reviewed claim by claim. Slips a reviewer would mark: one limitation says the peers ran no jobs in the window (each had a job running), it does not notice that the same anonymised user's jobs failed on both hosts, and it proposed no next test.
    - *Job crash loop* (run_5d7e6bdb0a0c): **Failed, `model_output_rejected`**, for a different reason: it cited `DS-PHILLY-2017:1.0:what-the-utilisation-metrics-were-measured:0`, a section name it made up (the real one starts `how-the-…`). The v3 mistakes (document and incident IDs as evidence) did not recur in either run. Two runs show the change did what it was meant to, not that it always will.

## Changed after v0.1.0: sign-in removed, open visitor access

The live demo is meant to be opened from a link (for example by someone reading the author's resume), so a sign-in
page was in the way. It was removed on 2026-12-04.

- The home page offers **Enter as Reviewer** and **Enter as Owner**. Both can do everything: create incidents, start
  investigations, approve or reject. The choice is kept in the browser (localStorage) and sent as the
  `X-FabricOps-Visitor` header; *Switch* in the header goes back to the home page.
- Reading needs nothing. Every change needs one of the two names (403 `forbidden` otherwise), so each change is
  attributed. A decision is recorded as the name plus a keyed hash of the visitor's address, for example
  `reviewer (visitor-1a2b3c4d5e)`. **The name is attribution, not identity:** anyone can pick either.
- Removed: accounts, passwords, tokens, roles, the sign-in lockout, the `python -m app.admin` command and the
  users, sessions and login-attempts tables (an existing database keeps the old tables; nothing reads them). The
  `FABRICOPS_SESSION_HOURS` and `FABRICOPS_LOGIN_*` settings are ignored.
- Usage limits stay, now per visitor (a keyed hash of the network address; the address itself is never stored), and
  the defaults are lower because the site is open: 5 investigations per visitor per hour and 15 per day, 20 incidents
  per visitor per day, and for everyone together 20 model runs and 200,000 tokens per day. Switching between Owner
  and Reviewer does not reset a limit. New optional setting: `FABRICOPS_VISITOR_SALT`.
- Verified by the test suites (see the README for counts): the limit tests moved to `tests/test_limits.py`, and the
  frontend tests cover the home page, the header switch and the visitor header.

## Known limitations and security limitations

Listed in full in the README ([known limitations](../README.md#known-limitations), [security limitations](../README.md#security-limitations)) and in [security/THREAT_REVIEW.md](security/THREAT_REVIEW.md). The headline ones: no sign-in at all (an open demo; the visitor name is attribution only), approximate usage limits, keyword-based risk policy, citation relevance not machine-checked, single-process assumption.

## History

One milestone commit per phase on `main`:

| Phase | Commit | What |
|---|---|---|
| 00 | `87145b9`, `d325cbc` | Repository audit; branch agreed |
| 01 | `87477bd` | Backend and frontend skeleton |
| 02 | `5656ea4` | Schemas and synthetic fixtures |
| 03 | `81b2e5b` | SQLite persistence, incident API, run state machine |
| 04 | `913998c` | Read-only telemetry tools |
| 05 | `a0e3e22` | Versioned retrieval and citations |
| 06 | `e88782d` | Validated LLM investigator |
| 07 | `75f7744` | Bounded, idempotent workflow |
| 08 | `cd5e404` | Policy, proposals, approvals |
| audit | `2fd3d81` | Cross-check of phases 00 to 08; fixes; README rewrite |
| 09 | `ab93089` | Mission-control UI |
| 10 | `33b2426` | Evaluation |
| 11 | `769269e` | Security and reliability review |
| 12 | `62ec003`, `f55717e` (this release is tagged `v0.1.0`) | Documentation, lock files, demo script, demo model, fresh-clone verification |
