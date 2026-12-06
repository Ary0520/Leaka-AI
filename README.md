<div align="center">

# Leaka AI

**Open-source AI QA agent for web apps.**
Describe a test in plain English. An agent logs into your app, clicks through it like a user,
and reports back with screenshots to Slack, Jira or Linear.

[Website](https://www.leaka.live) · [Report a bug](https://github.com/Ary0520/Leaka-AI/issues/new?template=bug_report.yml) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue)
![Status: alpha](https://img.shields.io/badge/status-alpha-orange)

</div>

> **Status: alpha.** Leaka works end to end, but it is young. Expect rough edges and breaking changes,
> and point it at **staging with a test account**, never production or a real admin login.

## What it does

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

## Architecture

| Part | Stack | Path |
|---|---|---|
| Dashboard | Next.js 14, React Query, Tailwind, Supabase auth | `frontend/` |
| API | FastAPI, SQLAlchemy | `backend/app/main.py` |
| Agent workers | Celery + Redis, [browser-use](https://github.com/browser-use/browser-use) + Playwright Chromium | `backend/app/worker.py`, `explore_worker.py` |
| App intelligence | App graph, coverage, risk, PR mapping, memory (pgvector on Postgres) | `backend/app/intelligence/`, `graph_worker.py`, `memory.py` |
| Integrations | Slack, Jira, Linear, GitHub, Resend email | `backend/app/integrations/` |
| MCP server | FastMCP over SSE at `/api/mcp` | `backend/app/mcp_server.py` |
| Browser extension | Chrome MV3: session sync and flow recorder | `extension/` |

Database: PostgreSQL (with pgvector) in Docker Compose; SQLite works for local development.

## Run it yourself

**You need:** Python 3.11, Node 20, a model API key (or [Ollama](https://ollama.com)), and a free
[Supabase](https://supabase.com) project for sign-in. A single-user local mode without Supabase, and a
one-command Docker Compose setup, are in progress.

**1. Supabase (sign-in).** Create a project, enable the Google auth provider (the login page uses Google),
and add `http://localhost:3000/auth/callback` as a redirect URL.

**2. Backend.** Runs on SQLite with no Redis needed in `sync_demo` mode:

```bash
git clone https://github.com/Ary0520/Leaka-AI.git && cd Leaka-AI/backend
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env
```

In `backend/.env` set:

```bash
RUN_MODE=sync_demo                 # run tests in the API process; use "celery" + Redis for real workloads
SUPABASE_URL=https://<project>.supabase.co
SUPABASE_JWKS_URL=https://<project>.supabase.co/auth/v1/.well-known/jwks.json
LLM_PROVIDER=openai                # or anthropic | openrouter | ollama
OPENAI_API_KEY=sk-...              # the key for the provider you chose
```

Then start the API (and leave it running in that terminal):

```bash
uvicorn app.main:app --reload --port 8000
```

**3. Frontend.**

```bash
cd ../frontend
npm ci
cp .env.example .env.local
# add NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_ANON_KEY to .env.local
npm run dev
```

**4. Use it.** Open http://localhost:3000, sign in, and onboarding walks you through adding your app's staging URL,
a way to log in, and your first test run. API docs are at http://localhost:8000/docs.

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
