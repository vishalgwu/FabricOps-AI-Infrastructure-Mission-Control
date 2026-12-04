# Deploy FabricOps on Vercel

Everything runs in one Vercel project: the React frontend as static files, and the FastAPI backend as one
Python function (`api/index.py`). Data lives in a hosted Postgres database (Neon, added from the Vercel
Marketplace). The configuration is in [`vercel.json`](../vercel.json) and [`requirements.txt`](../requirements.txt)
at the repository root.

**What was checked before this guide was written:** the whole backend test suite passes on Postgres as well as
SQLite, and the function module `api/index.py` was loaded the way Vercel loads it (with `VERCEL=1`, request
execution and a Postgres URL) and driven through a full investigation and approval. **Then it was deployed** (the
live demo in the README): on 2026-12-04, `/health` answered, every API route refused requests without a token, sign-in
worked, a *stale telemetry* run abstained without a model call, and an *inference slowdown* run with OpenAI `gpt-4.1`
finished in about 10 seconds and waited for approval. If something fails on your deployment, the build or function
logs on Vercel say what.

## How it differs from running it locally

| | Local | Vercel |
|---|---|---|
| Database | SQLite file `backend/data/fabricops.db` | Postgres (`DATABASE_URL`) |
| Running an investigation | In the server process, after the start request returns | In its own request, `POST /api/runs/{id}/execute`, which the browser sends right after starting. A serverless function may not keep working after it has answered |
| A run whose worker stopped | Closed when the server next starts | Closed as `interrupted` when someone looks at it more than 3 minutes after it started (its 2-minute time limit plus a margin) |
| Client address for the sign-in lockout | The connection's address | The `x-real-ip` header that Vercel sets |
| API address in the browser | `http://localhost:8000` | The same site (`/api/...`), so no CORS is needed |

## 1. Before you start

- A GitHub account with this repository pushed to it, and a free Vercel account (sign in to Vercel with GitHub).
- Your OpenAI API key, or nothing at all if you want to try it with the scripted demo model first.
- Python and the backend's virtual environment on your own computer (from the README), to create the first account.

## 2. Import the repository

1. In Vercel: **Add New... > Project**, pick this repository and **Import**.
2. Leave **Root Directory** as the repository root and **Framework Preset** as *Other*. `vercel.json` supplies the
   install command, build command and output folder, so leave those fields empty.
3. Do not deploy yet if Vercel lets you skip it; if it deploys straight away, the site will answer with an error
   about the database until step 3 is done. That is expected.

## 3. Add a Postgres database

1. In the project: **Storage > Create Database > Neon** (Serverless Postgres), accept the defaults, and connect it
   to the project for all environments.
2. This sets `DATABASE_URL` (and `POSTGRES_URL`) in the project. FabricOps reads either. Nothing else is needed:
   the tables are created on the first request.

## 4. Set the environment variables

**Settings > Environment Variables.** Mark the key as *Sensitive*. Never put any of these in the repository.

| Name | Value | Why |
|---|---|---|
| `FABRICOPS_RUN_EXECUTION` | `request` | **Required.** Runs each investigation in its own request (see above) |
| `FABRICOPS_CLIENT_IP_HEADER` | `x-real-ip` | So the sign-in lockout counts each visitor separately |
| `FABRICOPS_LLM_PROVIDER` | `openai` (or `demo` to try it without a key) | Which model answers |
| `OPENAI_API_KEY` | your key | Only with `openai`. Backend only; never sent to the browser |
| `FABRICOPS_EXPOSE_API_DOCS` | `false` | Hides `/docs` and `/openapi.json` on a public site |
| `FABRICOPS_ENVIRONMENT` | `production` | Shown in the health check |

Optional: the usage limits (`FABRICOPS_RUNS_PER_USER_PER_HOUR`, `FABRICOPS_MODEL_RUNS_PER_DAY`,
`FABRICOPS_TOKENS_PER_DAY` and the others in the README). The defaults are deliberately low. Do **not** set
`VITE_API_BASE_URL`: the build leaves it empty on purpose so the browser calls the same site.

Then **Deployments > Redeploy** (or push a commit) so the variables take effect.

## 5. Create the first account

There is no sign-up page. Create your account from your own computer, pointed at the hosted database:

1. Copy the database URL: **Storage >** your database **> .env.local** tab, the `DATABASE_URL` line.
2. In PowerShell, from `backend/` (install the Postgres driver once):

```powershell
.venv\Scripts\python -m pip install "psycopg[binary]==3.3.9" "psycopg-pool==3.3.3"
```

```powershell
$env:DATABASE_URL = "postgresql://...paste it here..."
```

```powershell
.venv\Scripts\python -m app.admin create-user yourname --role reviewer
```

```powershell
Remove-Item Env:DATABASE_URL
```

The command prints `Database: Postgres at <host>/<name>` first, so you can see it is writing to the hosted
database and not your local file. It asks for a password of at least 12 characters. Add more people the same way
(`--role viewer` to read only, `--role operator` to also run investigations). Close the PowerShell window
afterwards; the URL contains the database password.

## 6. Check it

1. Open `https://<your-project>.vercel.app/health`. It should say `"status": "ok"`.
2. Open the site and sign in.
3. Create a *Stale or missing telemetry* incident and start it. It should end **Abstained** without calling any
   model (free).
4. With `openai` set, run *Inference slowdown*. Before that, you can check the key for free on your own
   computer with `python -m evals.live --check` (see the README).

## Costs and plan limits

- **Vercel Hobby** is free and for personal, non-commercial use. The function may run up to 300 seconds per
  request (`maxDuration` in `vercel.json`); an investigation stops itself after 120. If your plan allows less,
  the deploy fails with a clear message: lower `maxDuration`, keeping it above about 150.
- **Neon's free plan** suspends the database when idle, so the first request after a quiet spell takes a few
  seconds longer.
- **OpenAI** bills each model call. The daily caps (`FABRICOPS_MODEL_RUNS_PER_DAY`, `FABRICOPS_TOKENS_PER_DAY`)
  are the guard; also set a monthly budget limit in your OpenAI account.

## Security notes

- Secrets live only in Vercel's environment variables. `.vercelignore` keeps `.env` files and local databases
  out of CLI uploads; a GitHub deploy only sees committed files, and `.env` is never committed.
- The database URL, and the password inside it, are registered for redaction from the logs like the API keys.
- `vercel.json` adds a strict Content-Security-Policy (only this site's own scripts, styles and API), HSTS and
  other headers to every response. Vercel serves the site over HTTPS.
- Everything in [security/THREAT_REVIEW.md](security/THREAT_REVIEW.md) still applies; in particular there is no
  two-factor sign-in, and the data is synthetic by design.

## Troubleshooting

| What you see | Cause and fix |
|---|---|
| Function log: *FabricOps on Vercel needs a Postgres database* | Step 3 is not done, or the database is not connected to this environment |
| Every page asks you to sign in, and your password is refused | The account was created in your local SQLite file: the admin command must print `Database: Postgres at ...` |
| A run stays *Queued*, then turns *Failed (interrupted)* | The execute request did not finish: check the function log for that request. Usually a missing `FABRICOPS_RUN_EXECUTION=request` (then nothing runs the work) or a function time limit below the run's |
| *Today's token budget has been used up* (429) | The daily caps did their job. Raise them deliberately, or wait until midnight UTC |
| *No API credentials* in a run | `OPENAI_API_KEY` is not set for this environment, or the project was not redeployed after setting it |

## Running the test suite against Postgres

Any Postgres you can reach works (for example a separate Neon branch). Each test gets its own schema, which is
dropped afterwards:

```powershell
$env:FABRICOPS_TEST_POSTGRES_URL = "postgresql://..."; .venv\Scripts\python -m pytest -q
```
