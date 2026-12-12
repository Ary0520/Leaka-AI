# AGENTS.md

Instructions for AI coding agents (Claude Code, Codex, Cursor and others) working in this repository.
Humans: see [CONTRIBUTING.md](CONTRIBUTING.md).

## Rules for agents

- **Do not open pull requests or issues, or post comments, on your own.** Prepare the change and let the human you
  are working for review it and open the PR. See "AI-assisted contributions" in CONTRIBUTING.md.
- Keep changes small and focused on the task. Don't reformat, rename or "clean up" unrelated code.
- Don't edit source files with throwaway regex or string-replace scripts. Edit the files directly. This repo was
  previously damaged that way.
- Never commit secrets, `.env` files, databases (`*.db`) or screenshots.
- Don't add a dependency without a clear need. Say why in the PR description.

## Project map

| Path | What it is |
|---|---|
| `backend/app/main.py` | FastAPI app creation, middleware, startup (auth check, migrations, demo seed), MCP mount and `include_router` calls. No endpoints; routers must never import it |
| `backend/app/routers/` | One `APIRouter` module per feature: `settings`, `dashboard`, `system` (health, LLM test), `demo`, `test_cases`, `suites`, `runs` (enqueue, status, cancel, screenshots), `ci_webhook`, `integrations` (Linear, Jira, email, Slack alerts), `slack` (settings, OAuth), `onboarding`, `applications`, `environments` (and fixtures), `explore`, `graph`, `coverage`, `memory`, `repos` (repo connect, GitHub webhook, PR intelligence), `quarantine` (and run groups), `workspaces`, `vault` (extension), `api_keys`, `runner` (self-hosted runner API) |
| `backend/app/deps.py`, `backend/app/dispatch.py` | `deps.py`: helpers shared by routers (ownership lookups, audit log, global-integrations guard). `dispatch.py`: `_dispatch_run_task` / `_dispatch_explore_task` (Celery or in-process), also used by the MCP server and worker |
| `backend/app/worker.py` | `run_browser_test` Celery task: builds the agent prompt, runs browser-use, stores results, sends alerts |
| `backend/app/explore_worker.py` | Explore task: the agent maps an app into pages, forms and flows |
| `backend/app/graph_worker.py` | Reconciles explore results into the app graph; coverage and risk recompute |
| `backend/app/intelligence/` | Pure engines: fingerprint, reconciliation, relationships, risk, coverage, mapping, RCA, recovery |
| `backend/app/memory.py`, `intelligence/embeddings.py` | Long-term memory (locators, timings, auth patterns); pgvector on Postgres |
| `backend/app/integrations/` | Slack, Jira, GitHub clients (Linear and email live in `routers/integrations.py` / `worker.py`) |
| `backend/app/mcp_server.py` | MCP tools served at `/api/mcp` |
| `backend/app/models.py`, `schemas.py`, `migrations.py` | SQLAlchemy models, Pydantic schemas, additive boot-time migrations |
| `backend/app/auth.py`, `secrets_store.py` | Supabase JWT and API-key auth; Fernet encryption for stored secrets |
| `backend/tests/` | pytest suite (SQLite, no network, no API keys) |
| `frontend/src/app/` | Next.js App Router pages (dashboard, runs, tests, applications, settings, onboarding) |
| `frontend/src/components/intelligence/` | App graph, coverage, memory, PR intelligence tabs |
| `frontend/src/components/landing/` | Public landing page |
| `frontend/src/lib/api.ts` | Typed API client; every backend call goes through `request()` |
| `frontend/arena/`, `frontend/src/app/play/` | The "Bug or Not?" game: levels, the runner that scores Leaka on them (`arena.py`), and the page at `/play` |
| `extension/` | Chrome MV3 extension: session sync and flow recorder |

## Commands

```bash
# backend (from backend/, with the venv active)
pip install -r requirements.txt -r requirements-dev.txt
pytest                                   # whole suite
pytest tests/test_coverage_engine.py -q  # one file
uvicorn app.main:app --reload --port 8000

# frontend (from frontend/)
npm ci
npm run typecheck
npm run build
npm run dev
```

Run the relevant tests and the frontend type-check before saying a change is done.

## Conventions

- **Tenant isolation:** every endpoint that receives an id must verify that the caller owns the object or is a member
  of its workspace. Reuse the existing helper; don't write ad-hoc checks.
- **Secrets:** stored through `secrets_store`, never logged, redacted in API responses.
- **Outbound HTTP** to user- or page-controlled URLs goes through the SSRF guard.
- **Migrations:** additive only, in `migrations.py`; they run at boot and must be idempotent.
- **Intelligence engines** in `backend/app/intelligence/` are pure functions with property tests (Hypothesis).
  Keep them deterministic and free of I/O.
- **Frontend:** call the backend only through `lib/api.ts`; data fetching uses React Query.
- **Commits:** Conventional Commits (`fix(scope): …`, `feat(scope): …`).
