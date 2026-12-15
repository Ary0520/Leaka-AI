<div align="center">

# Leaka

### A free, open-source alternative to paid AI testing platforms

Describe a test in plain English. An AI uses your web app like a person would,
then shows you what broke, with screenshots, in your own dashboard.

<img src="docs/dashboard.png" alt="Leaka's map of an app, warning that the login page is high risk and has no test" width="900">

[Website](https://www.leaka.live) · [Run it](#run-it-yourself) · [Compare](https://www.leaka.live/alternatives) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

[![Leaka MCP server](https://mcprush.com/badge/leaka-mcp/card.svg)](https://mcprush.com/to/leaka-mcp?ref=badge)

![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue)
![Status: alpha](https://img.shields.io/badge/status-alpha-orange)

</div>

| | Leaka | Paid platforms |
|---|---|---|
| **Price** | Free. You pay your own model provider, about 2 to 5 cents a test run on small models | Often by quote. [Median mabl contract: $36,000 a year](https://www.vendr.com/marketplace/mabl) |
| **Where your data lives** | Your machine. Screenshots and test logins stay there; the model provider you pick sees the pages | Their cloud |
| **Code** | Yours to read and change | Closed |
| **Support, certifications, mobile** | None yet. One maintainer, alpha | Yes, and worth paying for if you need them |

## Try it in one minute

No dashboard, no Docker, and no API key if you have Claude Code:

```bash
npx github:Ary0520/Leaka-AI localhost:3000
```

It tries to break your app, then shows only the bugs it can reproduce a second time in a fresh browser.

<img src="docs/demo.gif" alt="Leaka testing a demo shop from the terminal and finding two bugs" width="760">

Real ones it has found: typing `1 1/2` in [Mealie](https://github.com/mealie-recipes/mealie/issues/9458) becomes 112, and
[Vikunja](https://github.com/go-vikunja/vikunja/issues/4687) loses a due date if you type a label after it.
[What it misses](benchmark/README.md).

## What the platform does

```
"Sign in, add the Pro plan to the cart and check out with the test card."
        │
        ▼
 browser agent runs the flow on your staging app (reads the screen, no CSS selectors)
        │
        ▼
 pass / fail + screenshots of every step + network log + console errors + likely cause
        │
        ▼
 Slack alert with the screenshot · Jira or Linear ticket · GitHub commit status
```

- **Tests in plain English**, with optional hard assertions (text on the page, final URL, regex)
  so the AI can't wave a real failure through.
- **Gets past the login screen** in three ways: sign in with a test account, reuse a session synced from your
  browser by the Leaka extension, or call your auth API for a fresh token before each run.
- **A living map of your app.** *Explore* crawls your app into a graph of pages, forms and flows. Leaka keeps it
  between runs, shows what changed, weights flows by business risk and highlights the important ones with no test yet.
- **Knows what a pull request touches.** Connect a GitHub repo and Leaka maps each PR's changed files to the flows they
  affect and recommends which tests to run.
- **Evidence, not just red or green.** Screenshots, network (HAR) log and console errors, plus an AI label for the
  likely cause: product bug, flaky test, environment, or the test itself. Tests judged flaky are quarantined.
- **Works with your coding agent.** An MCP server lets Claude Code, Cursor or any MCP client trigger suites
  and read failures.
- **Self-hosted, bring your own model:** OpenAI, Anthropic, OpenRouter, or a local model through Ollama.

## Use it without the dashboard

**In your terminal**

```bash
npx github:Ary0520/Leaka-AI localhost:3000 --focus "checkout and refunds"
npx github:Ary0520/Leaka-AI staging.example.com --login you@test.com:password
```

The password goes straight to the browser. The AI only ever sees a placeholder. Without Claude Code, set
`OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` instead. `--help` lists the rest.

**In Claude Code:** find the bugs, fix them, then replay them to prove they're gone.

```
/plugin install leaka --marketplace Ary0520/Leaka-AI
/leaka
```

**In Cursor, Codex or any MCP client:** add this server, then ask it to test your app.

```json
{ "mcpServers": { "leaka": { "command": "npx", "args": ["-y", "github:Ary0520/Leaka-AI", "mcp"] } } }
```

**On every pull request:** a comment with the bugs it reproduced on your preview deployment.

```yaml
# .github/workflows/leaka.yml
on: pull_request
permissions: { contents: read, pull-requests: write }
jobs:
  leaka:
    runs-on: ubuntu-latest
    steps:
      - uses: Ary0520/Leaka-AI@v0.1.1
        with:
          url: https://your-preview-url.example.com
        env:
          ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
```

> Test apps you own, on localhost or staging, with a test account. Leaka clicks real buttons.

## Architecture

| Part | Stack | Path |
|---|---|---|
| Dashboard | Next.js 14, React Query, Tailwind, Supabase auth | `frontend/` |
| API | FastAPI, SQLAlchemy | `backend/app/main.py` (app setup), `backend/app/routers/` (endpoints by feature) |
| Agent workers | Celery + Redis, [browser-use](https://github.com/browser-use/browser-use) + Playwright Chromium | `backend/app/worker.py`, `explore_worker.py` |
| App intelligence | App graph, coverage, risk, PR mapping, memory (pgvector on Postgres) | `backend/app/intelligence/`, `graph_worker.py`, `memory.py` |
| Integrations | Slack, Jira, Linear, GitHub, Resend email | `backend/app/integrations/` |
| MCP server | FastMCP over SSE at `/api/mcp` | `backend/app/mcp_server.py` |
| Browser extension | Chrome MV3: session sync and flow recorder | `extension/` |

Database: PostgreSQL (with pgvector) in Docker Compose; SQLite works for local development.

## Run it yourself

### Quickstart with Docker (no Supabase, no account)

You need Docker with Compose, and a model API key (or [Ollama](https://ollama.com) on the same machine).

Nothing to clone or build:

```bash
mkdir leaka && cd leaka
curl -O https://raw.githubusercontent.com/Ary0520/Leaka-AI/main/deploy/docker-compose.yml
printf 'SECRET_STORE_KEY=%s\nLEAKA_PASSWORD=%s\n' "$(openssl rand -base64 32 | tr '+/' '-_')" "$(openssl rand -hex 8)" > .env
docker compose up -d
cat .env   # your password is in here
```

Open **http://localhost:3000**, sign in as `leaka` with that password, and add your model key in **Settings**. It
downloads a few GB the first time (Chromium and the embedding libraries), for Intel and ARM. Keep `.env`: stored
keys and passwords can't be read without `SECRET_STORE_KEY`.

**On a server:** also put `LEAKA_PUBLISH_HOST=0.0.0.0` in `.env`, and HTTPS in front before you use it over the
internet. Anyone with the password is the admin.

### Build it from source

```bash
git clone https://github.com/Ary0520/Leaka-AI.git && cd Leaka-AI
cp .env.example .env
# edit .env: set SECRET_STORE_KEY (the file shows a one-line command to generate it)
#            and one model key, e.g. LLM_PROVIDER=openai + OPENAI_API_KEY=sk-...
docker compose up --build
```

Then open **http://localhost:3000**. This version has no password: Leaka runs in single-user local mode, and you
are the admin. The API docs are at http://localhost:8000/docs.

If `SECRET_STORE_KEY` is missing, Compose stops with a message telling you to set it. This Compose file publishes every
port on `127.0.0.1` only, because local mode has no login: anyone who can reach the port is the admin. The
API refuses to start in local mode on a non-local address unless you set `LEAKA_LOCAL_MODE_ALLOW_REMOTE=true`
(only do that behind your own authentication).

### Try the demo app

Compose also starts a small sample shop (`demo-app`) and, on first start, creates an
application, an environment holding its demo login, and three example tests for you
(set `LEAKA_SEED_DEMO=false` to skip, or create them later with `POST /api/demo/sample-app`).

1. Open http://localhost:3000, go to **Test Cases & Suites**, and run **Sign in and see the dashboard**. It should pass.
2. Run **Create a new order**. It should pass.
3. Run **Checkout: promo code SAVE10 takes $10 off**. It **fails on purpose**: the demo app adds $10 instead
   of subtracting it, so the total is $110.00, not $90.00. Open the run to see the screenshots, the steps and
   the likely cause.

The demo app's login is `demo@leaka.test` / `demo-password-123`. It is only a throwaway container. Compose lists
`demo-app` in `LEAKA_SSRF_ALLOW_HOSTS`, so the guard that blocks private addresses lets that one host through
(and nothing else).

### Manual development setup

**You need:** Python 3.11+, Node 20, a model API key (or Ollama). With no `SUPABASE_*` variables set, both
the backend and the frontend start in local mode.

```bash
# Backend (SQLite, no Redis in sync_demo mode)
cd backend
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env     # set LLM_PROVIDER and the matching key, add RUN_MODE=sync_demo,
                         # and comment out DATABASE_URL to use SQLite instead of Postgres
uvicorn app.main:app --reload --port 8000
```

In local mode `uvicorn` must bind to localhost (its default).

```bash
# Frontend (second terminal)
cd frontend
npm ci --legacy-peer-deps
cp .env.example .env.local   # delete or blank the two Supabase lines for local mode
npm run dev
```

Open http://localhost:3000. For the sample app without Docker, run
`cd demo-app && pip install fastapi uvicorn python-multipart && uvicorn app:app --port 8080`, set
`LEAKA_DEMO_APP_URL=http://localhost:8080` and `LEAKA_SSRF_ALLOW_HOSTS=localhost` for the backend, and call
`POST /api/demo/sample-app`.

### Optional: multi-user mode with Supabase

For a shared instance with Google sign-in, set these (in `.env` for Docker, or `backend/.env` and
`frontend/.env.local` by hand):

```bash
LEAKA_AUTH_MODE=supabase                # optional; chosen automatically when Supabase is fully configured
SUPABASE_URL=https://<project>.supabase.co
SUPABASE_JWKS_URL=https://<project>.supabase.co/auth/v1/.well-known/jwks.json
NEXT_PUBLIC_SUPABASE_URL=https://<project>.supabase.co
NEXT_PUBLIC_SUPABASE_ANON_KEY=<anon key>
LEAKA_ADMIN_EMAILS=you@example.com      # who may change server-wide settings (Slack, Linear, email)
```

Create the Supabase project, enable the Google provider and add `http://localhost:3000/auth/callback` as a
redirect URL. The `NEXT_PUBLIC_*` values are built into the frontend, so rebuild after changing them
(`docker compose up --build`). A half-filled Supabase config is an error and never falls back to local
mode silently.

How the mode is chosen (backend `LEAKA_AUTH_MODE`, frontend `NEXT_PUBLIC_LEAKA_AUTH_MODE`; keep them the same):

| Setting | Result |
|---|---|
| nothing set | local mode |
| Supabase fully configured | Supabase mode |
| Supabase half configured | startup / build error |
| `LEAKA_AUTH_MODE=local` plus any `SUPABASE_*` | error (ambiguous) |

In local mode the single user is `admin@localhost` and is the server admin, so Settings can edit the
server-wide Slack, Linear and email integrations. API keys for the MCP server, the extension and CI work as usual.

## Use it from Claude Code (MCP)

Create an API key in **Settings → Developer API keys**, then add the server to your MCP client, for example:

```bash
claude mcp add --transport sse leaka http://localhost:8000/api/mcp/sse
```

Tools: `trigger_test_suite`, `get_test_status`, `analyze_failure`, `quarantine_test`, `create_test_case`
(each takes your Leaka API key as an argument).

## A note on security

Leaka logs into your app and drives a real browser with an LLM, so treat it like any other tool you give
credentials to:

- Use a **dedicated test account on staging**. The model provider you choose sees page content and the agent's steps.
- Set `SECRET_STORE_KEY` in production so stored secrets are encrypted with your own key.
- Report vulnerabilities privately; see [SECURITY.md](SECURITY.md).

## Contributing

Contributions are welcome, including from people who use AI coding tools. Please read
[CONTRIBUTING.md](CONTRIBUTING.md) first, especially the AI-assisted contributions section. Coding agents should
start from [AGENTS.md](AGENTS.md).

## License

[AGPL-3.0](LICENSE). You can use, self-host and modify Leaka freely. If you run a modified version as a network
service for others, you must publish your changes under the same license.
