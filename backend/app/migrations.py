"""
Idempotent, additive migrations for Application Intelligence.

Design contract (R11.1):
  - Every migration is idempotent: safe to run any number of times.
  - Every migration is additive: it only CREATEs extensions/tables/columns
    IF NOT EXISTS. It NEVER drops or destructively alters existing objects.
  - Migrations run against the shared Supabase Postgres. Because local and
    Azure share that database, a migration applies once for both.

This module is intentionally simple (no Alembic): the project already uses
`Base.metadata.create_all` + occasional raw ALTERs. We keep that spirit but
centralize the raw DDL that create_all cannot express (extensions, pgvector
columns, HNSW indexes) into explicitly-numbered, idempotent steps.

Run all pending migrations via `run_migrations()`. Each step is guarded so a
failure in one (e.g. lacking privileges to CREATE EXTENSION) is logged and
does not abort the others or crash app startup.
"""

from __future__ import annotations

import logging

from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from .database import engine
from .config import settings

logger = logging.getLogger("revguard.migrations")


def _is_postgres() -> bool:
    return settings.DATABASE_URL.startswith("postgres")


def _safe_add_column(table: str, column: str, col_def: str) -> None:
    """
    Add a column to a table, idempotently, using a fresh transaction each time.

    On Postgres we use `ADD COLUMN IF NOT EXISTS` which is a single atomic no-op
    when the column exists — no error, no failed transaction state.
    On SQLite there is no IF NOT EXISTS for ALTER TABLE, so we catch the
    duplicate-column error by message string (SQLite-specific).

    Each call gets its own `engine.begin()` so a prior failure in the same
    migration step can never poison this statement.
    """
    if _is_postgres():
        try:
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {col_def}"))
        except Exception as exc:
            logger.error("Failed to add column %s.%s: %s", table, column, exc)
    else:
        try:
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {col_def}"))
        except Exception as exc:
            if "duplicate column name" not in str(exc).lower() and "already exists" not in str(exc).lower():
                logger.error("Failed to add column %s.%s: %s", table, column, exc)


def _m17_slack_bot_token() -> None:
    """Add slack_bot_token and slack_channel_id to user_settings."""
    _safe_add_column("user_settings", "slack_bot_token", "VARCHAR(256)")
    _safe_add_column("user_settings", "slack_channel_id", "VARCHAR(32)")
    logger.info("M17 applied: user_settings.slack_bot_token ready.")


def _m18_slack_oauth_metadata() -> None:
    """Add slack_team_name and slack_channel_name to user_settings."""
    _safe_add_column("user_settings", "slack_team_name", "VARCHAR(128)")
    _safe_add_column("user_settings", "slack_channel_name", "VARCHAR(128)")
    logger.info("M18 applied: user_settings.slack_oauth_metadata ready.")


def _m19_jira_settings_and_issues() -> None:
    """Add Jira configuration columns to user_settings and ensure jira_issues table exists."""
    _safe_add_column("user_settings", "jira_domain", "VARCHAR(512)")
    _safe_add_column("user_settings", "jira_email", "VARCHAR(256)")
    _safe_add_column("user_settings", "jira_api_token", "TEXT")
    _safe_add_column("user_settings", "jira_project_key", "VARCHAR(32)")
    _safe_add_column("user_settings", "jira_issue_type", "VARCHAR(64) DEFAULT 'Bug'")
    _safe_add_column("user_settings", "jira_auto_file_on_failure", "BOOLEAN DEFAULT FALSE")

    from .models import JiraIssue
    from .database import engine, Base
    Base.metadata.create_all(bind=engine, tables=[JiraIssue.__table__], checkfirst=True)
    logger.info("M19 applied: Jira settings and jira_issues table ready.")

# ---------------------------------------------------------------------------
# M1 — pgvector extension + embeddings table
# ---------------------------------------------------------------------------
def _m1_pgvector_and_embeddings() -> None:
    """
    Enable the pgvector extension and create the `embeddings` table.

    The `embeddings` table is the shared vector store for Application
    Intelligence (memory + coverage semantic signals). It is keyed by
    (content_hash, model_id) so identical content is never re-embedded
    (cost governance, R5.11). `dim` is stored per row so mixed-provider
    vectors never collide, and similarity queries always filter by model_id.
    """
    if not _is_postgres():
        # SQLite fallback (local dev without Postgres): skip vector features.
        logger.info("M1 skipped: DATABASE_URL is not Postgres; vector features disabled.")
        return

    with engine.begin() as conn:
        # 1. Extension (requires the DB role to have privilege; Supabase allows it).
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))

        # 2. embeddings table. We create the vector column with a fixed max the
        #    providers we support fit within. pgvector `vector` without a fixed
        #    dimension is allowed, but we store dim explicitly for clarity and
        #    to filter by (model_id, dim) at query time. Use vector(1536) as the
        #    widest supported (OpenAI text-embedding-3-small); the local
        #    sentence-transformers model (384) fits by storing shorter vectors
        #    — pgvector requires matching dim per column, so we DO NOT fix the
        #    column dimension and instead use an unbounded `vector` column.
        conn.execute(text(
            """
            CREATE TABLE IF NOT EXISTS embeddings (
                id            BIGSERIAL PRIMARY KEY,
                owner_id      VARCHAR(64),
                application_id INTEGER,
                content_hash  VARCHAR(64) NOT NULL,
                model_id      VARCHAR(128) NOT NULL,
                dim           INTEGER NOT NULL,
                embedding     vector NOT NULL,
                token_cost    INTEGER DEFAULT 0,
                created_at    TIMESTAMP DEFAULT (now() AT TIME ZONE 'utc')
            )
            """
        ))

        # 3. Uniqueness for cost-governance dedup: one row per (content_hash, model_id).
        conn.execute(text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_embeddings_content_model
            ON embeddings (content_hash, model_id)
            """
        ))

        # 4. Owner/application scoping index for fast tenant-scoped reads.
        conn.execute(text(
            """
            CREATE INDEX IF NOT EXISTS ix_embeddings_owner_app
            ON embeddings (owner_id, application_id)
            """
        ))

    logger.info("M1 applied: pgvector extension + embeddings table ready.")


# ---------------------------------------------------------------------------
# M2 — Application Graph tables (Layer 1)
# ---------------------------------------------------------------------------
def _m2_graph_tables() -> None:
    """
    Create the Application Graph tables (graph_nodes, graph_edges,
    node_fingerprints, graph_snapshots, snapshot_members).

    These are ORM models, so we let SQLAlchemy emit `CREATE TABLE IF NOT EXISTS`
    for exactly these tables (checkfirst=True). This is idempotent and additive
    — it never touches existing tables.
    """
    from .database import Base
    from . import models  # ensure models are imported/registered on Base

    graph_tables = [
        models.GraphNode.__table__,
        models.GraphEdge.__table__,
        models.NodeFingerprint.__table__,
        models.GraphSnapshot.__table__,
        models.SnapshotMember.__table__,
    ]
    Base.metadata.create_all(bind=engine, tables=graph_tables, checkfirst=True)
    logger.info("M2 applied: application graph tables ready.")


# ---------------------------------------------------------------------------
# M3 — Coverage Intelligence tables (Layer 2)
# ---------------------------------------------------------------------------
def _m3_coverage_tables() -> None:
    """
    Create the Coverage Intelligence tables (coverage_verdicts, coverage_links).

    ORM models → SQLAlchemy emits `CREATE TABLE IF NOT EXISTS` for exactly these
    tables (checkfirst=True). Idempotent and additive; never touches existing
    tables. Runs after M2 because these tables FK to graph_nodes.
    """
    from .database import Base
    from . import models  # ensure models are imported/registered on Base

    coverage_tables = [
        models.CoverageVerdict.__table__,
        models.CoverageLink.__table__,
    ]
    Base.metadata.create_all(bind=engine, tables=coverage_tables, checkfirst=True)
    logger.info("M3 applied: coverage intelligence tables ready.")


# ---------------------------------------------------------------------------
# M4 — Memory tables (Layer 3)
# ---------------------------------------------------------------------------
def _m4_memory_tables() -> None:
    """
    Create the Memory tables (memory_items, memory_write_queue).

    ORM models → SQLAlchemy emits `CREATE TABLE IF NOT EXISTS` for exactly these
    tables (checkfirst=True). Idempotent and additive; never touches existing
    tables. Runs after M2 because memory_items FKs to graph_nodes.
    """
    from .database import Base
    from . import models  # ensure models are imported/registered on Base

    memory_tables = [
        models.MemoryItem.__table__,
        models.MemoryWriteQueue.__table__,
    ]
    Base.metadata.create_all(bind=engine, tables=memory_tables, checkfirst=True)
    logger.info("M4 applied: memory tables ready.")


# ---------------------------------------------------------------------------
# M5 — PR Intelligence tables (Layer 4)
# ---------------------------------------------------------------------------
def _m5_repo_tables() -> None:
    """
    Create the PR Intelligence tables (repo_connections, code_diffs,
    flow_mappings).

    ORM models → SQLAlchemy emits `CREATE TABLE IF NOT EXISTS` for exactly these
    tables (checkfirst=True). Idempotent and additive; never touches existing
    tables. Runs after M2 because flow_mappings FKs to graph_nodes.

    Secret columns on repo_connections store references only (R9.3) — the schema
    has no plaintext token column by design.
    """
    from .database import Base
    from . import models  # ensure models are imported/registered on Base

    repo_tables = [
        models.RepoConnection.__table__,
        models.CodeDiff.__table__,
        models.FlowMapping.__table__,
    ]
    Base.metadata.create_all(bind=engine, tables=repo_tables, checkfirst=True)
    logger.info("M5 applied: PR intelligence tables ready.")


# ---------------------------------------------------------------------------
# M6 — enrich app_map_nodes with business_category + connects_to
# ---------------------------------------------------------------------------
def _m6_app_map_node_enrichment() -> None:
    """
    Add relationship/category columns to the EXISTING `app_map_nodes` table so
    the explorer can persist observed categories, navigation, DEPENDENCIES, and
    flow composition — which feed graph edges + centrality-based risk.

    create_all cannot add columns to an existing table, so we emit guarded
    ADD COLUMNs. Idempotent + additive on both Postgres and SQLite:
      - Postgres supports `ADD COLUMN IF NOT EXISTS`.
      - SQLite has no IF NOT EXISTS for columns, so we check pragma first.
    Never drops or alters existing columns.
    """
    from sqlalchemy import inspect

    cols_to_add = {
        "business_category": "VARCHAR(64)",
        "connects_to": "TEXT",
        "depends_on": "TEXT",
        "flow_steps": "TEXT",
    }

    if _is_postgres():
        with engine.begin() as conn:
            for name, ddl in cols_to_add.items():
                conn.execute(text(
                    f"ALTER TABLE app_map_nodes ADD COLUMN IF NOT EXISTS {name} {ddl}"
                ))
    else:
        # SQLite (local dev): check existing columns, add only if missing.
        insp = inspect(engine)
        existing = {c["name"] for c in insp.get_columns("app_map_nodes")}
        with engine.begin() as conn:
            for name, ddl in cols_to_add.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE app_map_nodes ADD COLUMN {name} {ddl}"))
    logger.info("M6 applied: app_map_nodes enriched (business_category, connects_to).")


def ensure_embeddings_hnsw_index(dim: int, threshold: int = 1000) -> None:
    """
    Lazily create an HNSW cosine index on `embeddings.embedding` once the table
    is large enough to benefit (design: avoid indexing overhead on tiny sets).

    HNSW requires a fixed dimension, so the index is created over a dimension-
    cast expression and filtered by that dim at query time. This is a helper
    called by the vector-search path when it detects scale, NOT part of the
    boot migrations. No-op on non-Postgres.
    """
    if not _is_postgres():
        return
    try:
        with engine.begin() as conn:
            count = conn.execute(text("SELECT count(*) FROM embeddings WHERE dim = :d"), {"d": dim}).scalar()
            if (count or 0) < threshold:
                return
            index_name = f"ix_embeddings_hnsw_cosine_{dim}"
            # Expression index over vectors cast to the fixed dim, cosine ops.
            conn.execute(text(
                f"""
                CREATE INDEX IF NOT EXISTS {index_name}
                ON embeddings USING hnsw ((embedding::vector({dim})) vector_cosine_ops)
                WHERE dim = {dim}
                """
            ))
        logger.info("HNSW index ensured for embeddings dim=%s", dim)
    except Exception as exc:  # index is an optimization; never fail the caller
        logger.warning("HNSW index creation skipped (dim=%s): %s", dim, exc)


# ---------------------------------------------------------------------------
# B1 — Backfill existing AppMapNodes into the Application Graph
# ---------------------------------------------------------------------------
def _b1_backfill_graph() -> None:
    """
    Upgrade already-explored applications into the persistent graph (R11.2).

    Idempotent + additive: only applications that have AppMapNodes but NO graph
    nodes are processed; each uses the same pure reconcile() engine + persist
    path as a live explore, so a re-run is a no-op. It never drops or mutates
    existing AppMapNode / ExploreRun rows, so the existing `/map` endpoint keeps
    working throughout. Guarded by run_migrations() so a failure never blocks
    boot and leaves prior state intact.

    Runs only after M2 (graph tables) has created the tables. On a non-Postgres
    local DB the graph tables still exist (create_all), so backfill also works
    there for dev parity.
    """
    from .graph_worker import backfill_all_pending
    summary = backfill_all_pending()
    logger.info(
        "B1 applied: backfilled=%s skipped=%s failed=%s",
        len(summary.get("backfilled", [])),
        len(summary.get("skipped", [])),
        len(summary.get("failed", [])),
    )


def _m7_test_run_forensics() -> None:
    """Add forensic evidence and RCA columns to test_runs."""
    _safe_add_column("test_runs", "console_logs", "TEXT")
    _safe_add_column("test_runs", "har_data", "TEXT")
    _safe_add_column("test_runs", "rca_category", "VARCHAR(64)")
    logger.info("M7 applied: test_run forensics columns ready.")

def _m8_test_data_management() -> None:
    """Add environments and test_fixtures tables, plus foreign key columns."""
    # CREATE TABLE IF NOT EXISTS is safe in one transaction block
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS environments (
                id SERIAL PRIMARY KEY,
                application_id INTEGER NOT NULL,
                name VARCHAR(128) NOT NULL,
                base_url VARCHAR(2048) NOT NULL,
                variables TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(application_id) REFERENCES applications(id) ON DELETE CASCADE
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS test_fixtures (
                id SERIAL PRIMARY KEY,
                application_id INTEGER NOT NULL,
                name VARCHAR(128) NOT NULL,
                setup_api_url VARCHAR(2048) NOT NULL,
                setup_payload TEXT,
                teardown_api_url VARCHAR(2048),
                teardown_payload TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(application_id) REFERENCES applications(id) ON DELETE CASCADE
            )
        """))
    # Each ALTER TABLE in its own transaction to avoid poisoning on duplicate column
    for tbl in ["test_runs", "test_cases"]:
        for col in ["environment_id", "fixture_id"]:
            _safe_add_column(tbl, col, "INTEGER")
    logger.info("M8 applied: test data management tables ready.")


def _m9_flakiness_intelligence() -> None:
    """Add quarantine and validation tracking columns."""
    _safe_add_column("test_cases", "is_quarantined", "BOOLEAN DEFAULT FALSE")
    _safe_add_column("test_runs", "validation_for_job_id", "VARCHAR(64)")
    logger.info("M9 applied: flakiness intelligence columns ready.")

def _m10_ci_commit_status() -> None:
    """Add commit_sha and repo_full_name tracking columns."""
    _safe_add_column("test_runs", "commit_sha", "VARCHAR(64)")
    _safe_add_column("test_runs", "repo_full_name", "VARCHAR(255)")
    logger.info("M10 applied: ci commit status columns ready.")

def _m11_governable_ai() -> None:
    """Add policies column to environments."""
    _safe_add_column("environments", "policies", "TEXT")
    logger.info("M11 applied: governable AI policies ready.")

def _m12_user_settings_onboarding() -> None:
    """Add onboarding_completed to user_settings."""
    _safe_add_column("user_settings", "onboarding_completed", "BOOLEAN NOT NULL DEFAULT FALSE")
    logger.info("M12 applied: onboarding_completed ready.")

def _m13_application_openapi_spec() -> None:
    """Add openapi_spec column to applications for Company Brain onboarding step."""
    _safe_add_column("applications", "openapi_spec", "TEXT")
    logger.info("M13 applied: applications.openapi_spec ready.")


def _m14_byok_llm_settings() -> None:
    """Add LLM Bring Your Own Key columns to user_settings."""
    _safe_add_column("user_settings", "llm_provider", "VARCHAR(32)")
    _safe_add_column("user_settings", "llm_api_key", "TEXT")
    _safe_add_column("user_settings", "llm_model", "VARCHAR(128)")
    logger.info("M14 applied: user_settings.llm_* ready.")


def _m15_environment_auth_headers() -> None:
    """Add auth_api_headers column to environments table."""
    _safe_add_column("environments", "auth_api_headers", "TEXT")
    logger.info("M15 applied: environments.auth_api_headers ready.")

def _m16_api_key_scopes() -> None:
    """Add scope and expires_at to api_keys table."""
    _safe_add_column("api_keys", "scope", "VARCHAR(32) DEFAULT 'developer'")
    _safe_add_column("api_keys", "expires_at", "TIMESTAMP")
    logger.info("M16 applied: api_keys.scope and expires_at ready.")


# Columns holding credentials that are encrypted at rest (models.EncryptedText).
_ENCRYPTED_COLUMNS = [
    ("user_settings", "slack_webhook_url"),
    ("user_settings", "slack_bot_token"),
    ("user_settings", "jira_api_token"),
    ("user_settings", "llm_api_key"),
    ("environments", "auth_api_headers"),
    ("environments", "auth_payload"),
    ("environments", "auth_state_template"),
]


def _m20_encrypt_secrets_at_rest() -> None:
    """
    Encrypt credentials at rest.

    1. Widen the two VARCHAR secret columns to TEXT on Postgres (ciphertext is longer
       than the plaintext; SQLite does not enforce VARCHAR length).
    2. Re-encrypt every legacy plaintext row in place. Idempotent: rows already
       carrying the `enc:v1:` prefix are skipped, so it is safe on every boot. The
       ORM type already reads legacy plaintext transparently, so this only closes
       the at-rest gap.
    """
    from .secrets_store import encrypt_value, is_ref

    if _is_postgres():
        for table, col in (("user_settings", "slack_webhook_url"), ("user_settings", "slack_bot_token")):
            try:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE {table} ALTER COLUMN {col} TYPE TEXT"))
            except Exception as exc:  # noqa: BLE001
                logger.error("M20 could not widen %s.%s: %s", table, col, exc)

    migrated = 0
    for table, col in _ENCRYPTED_COLUMNS:
        try:
            with engine.begin() as conn:
                rows = conn.execute(
                    text(f"SELECT id, {col} FROM {table} WHERE {col} IS NOT NULL AND {col} <> ''")
                ).fetchall()
                for row_id, value in rows:
                    if is_ref(value):
                        continue
                    conn.execute(
                        text(f"UPDATE {table} SET {col} = :v WHERE id = :id"),
                        {"v": encrypt_value(value), "id": row_id},
                    )
                    migrated += 1
        except Exception as exc:  # noqa: BLE001 - table may not exist yet on a fresh DB
            logger.warning("M20 skipped %s.%s: %s", table, col, exc)
    logger.info("M20 applied: %d plaintext secret value(s) encrypted at rest.", migrated)

# ---------------------------------------------------------------------------
# Public runner
# ---------------------------------------------------------------------------
_MIGRATIONS = [
    ("M1_pgvector_and_embeddings", _m1_pgvector_and_embeddings),
    ("M2_graph_tables", _m2_graph_tables),
    ("M3_coverage_tables", _m3_coverage_tables),
    ("M4_memory_tables", _m4_memory_tables),
    ("M5_repo_tables", _m5_repo_tables),
    ("M6_app_map_node_enrichment", _m6_app_map_node_enrichment),
    ("M7_test_run_forensics", _m7_test_run_forensics),
    ("M8_test_data_management", _m8_test_data_management),
    ("M9_flakiness_intelligence", _m9_flakiness_intelligence),
    ("M10_ci_commit_status", _m10_ci_commit_status),
    ("M11_governable_ai", _m11_governable_ai),
    ("M12_user_settings_onboarding", _m12_user_settings_onboarding),
    ("M13_application_openapi_spec", _m13_application_openapi_spec),
    ("M14_byok_llm_settings", _m14_byok_llm_settings),
    ("M15_environment_auth_headers", _m15_environment_auth_headers),
    ("M16_api_key_scopes", _m16_api_key_scopes),
    ("M17_slack_bot_token", _m17_slack_bot_token),
    ("M18_slack_oauth_metadata", _m18_slack_oauth_metadata),
    ("M19_jira_settings_and_issues", _m19_jira_settings_and_issues),
    ("M20_encrypt_secrets_at_rest", _m20_encrypt_secrets_at_rest),
    ("B1_backfill_graph", _b1_backfill_graph),
]


def run_migrations() -> None:
    """Run all migrations, each guarded so one failure never blocks the rest."""
    for name, fn in _MIGRATIONS:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 — never crash boot on a migration
            logger.error("Migration %s failed (continuing): %s", name, exc)
