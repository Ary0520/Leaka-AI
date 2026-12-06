"""FastAPI app: creation, middleware, startup and router registration.

Endpoints live in ``app/routers/`` (one module per feature). Shared helpers are in
``app/deps.py``; run dispatch is in ``app/dispatch.py``. Routers, the MCP server and the
workers must never import this module.
"""
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .database import init_db

logger = logging.getLogger("revguard")


app = FastAPI(
    title="Leaka AI — RevGuard QA API",
    version="0.1.0",
    description="Autonomous QA agent for revenue flows using browser-use.",
)

from .routers import (
    api_keys,
    applications,
    ci_webhook,
    coverage,
    dashboard,
    demo,
    environments,
    explore,
    graph,
    integrations,
    memory,
    onboarding,
    quarantine,
    repos,
    runner,
    runs,
    settings as settings_router,
    slack,
    suites,
    system,
    test_cases,
    vault,
    workspaces,
)

class MCPCompatASGIMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http':
            if scope['method'] == 'POST' and scope['path'] == '/api/mcp/sse':
                # Rewrite the path to /api/mcp/messages so the Mount can handle it
                # We do not append a trailing slash because we want Starlette to handle it natively if needed,
                # or we append the trailing slash so it skips the 307 redirect!
                scope['path'] = '/api/mcp/messages/'
                scope['raw_path'] = b'/api/mcp/messages/'
        await self.app(scope, receive, send)

app.add_middleware(MCPCompatASGIMiddleware)

app.include_router(runner.router)
app.include_router(api_keys.router)

from .mcp_server import leaka_mcp
app.mount("/api/mcp", leaka_mcp.sse_app())

# Never fall back to "*" with credentials. Unset/empty CORS_ORIGINS means the local
# dashboard only; an explicit "*" is honoured but without credentials.
_cors_origins = settings.CORS_ORIGINS or ["http://localhost:3000"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials="*" not in _cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Registration order matters where paths overlap (e.g. /api/tests/status/{job_id} before
# /api/tests/{job_id}); it matches the order the endpoints had when they lived in this file.
app.include_router(settings_router.router)
app.include_router(dashboard.router)
app.include_router(system.router)
app.include_router(demo.router)
app.include_router(test_cases.router)
app.include_router(suites.router)
app.include_router(runs.router)
app.include_router(ci_webhook.router)
app.include_router(integrations.router)
app.include_router(slack.router)
app.include_router(onboarding.router)
app.include_router(applications.router)
app.include_router(environments.router)
app.include_router(explore.router)
app.include_router(graph.router)
app.include_router(coverage.router)
app.include_router(memory.router)
app.include_router(repos.router)
app.include_router(quarantine.router)
app.include_router(workspaces.router)
app.include_router(vault.router)


def _redacted_db_url() -> str:
    """DATABASE_URL with the password masked, safe to log."""
    try:
        from sqlalchemy.engine import make_url
        return make_url(settings.DATABASE_URL).render_as_string(hide_password=True)
    except Exception:
        return "<unparseable DATABASE_URL>"


@app.on_event("startup")
def _startup():
    # Refuse to start on an inconsistent auth config (e.g. half-configured Supabase,
    # or local no-login mode on a non-local bind) before touching the database.
    from .auth import validate_auth_config
    validate_auth_config()
    init_db()
    # Run idempotent, additive migrations (pgvector extension, embeddings table,
    # and later Application Intelligence schema). Guarded internally so a
    # migration failure never blocks API startup.
    from .migrations import run_migrations
    run_migrations()
    from .demo_seed import maybe_seed_on_startup
    maybe_seed_on_startup()
    pb = settings.PLAYWRIGHT_BROWSERS_PATH
    logger.info(
        "Leaka AI RevGuard API starting — RUN_MODE=%s LLM=%s DB=%s PB=%s",
        settings.RUN_MODE,
        settings.LLM_PROVIDER,
        _redacted_db_url(),
        pb,
    )
    if settings.RUN_MODE == "sync_demo":
        logger.warning(
            "RUN_MODE=sync_demo: using in-process thread pool (no Redis/Celery broker). "
            "This is for local demo/dev only. Set RUN_MODE=celery with Redis for production."
        )
    if settings.LLM_PROVIDER == "ollama":
            logger.warning(
                "LLM_PROVIDER=ollama: ensure Ollama is running locally on %s "
                "with model '%s' pulled (run: ollama pull %s). "
                "Otherwise agent tasks will fail with a connection error until Ollama is available.",
                settings.OLLAMA_BASE_URL,
                settings.OLLAMA_MODEL,
                settings.OLLAMA_MODEL,
            )
