"""
Single-user local auth mode (LEAKA_AUTH_MODE=local): the default when Supabase is not
configured. Covers the fixed local admin user, the admin rules, the refuse-remote-bind
rule, no silent fallback from a half-configured Supabase, the SSRF host allowlist and
the demo seed.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.auth import AuthConfigError, LOCAL_USER_EMAIL, LOCAL_USER_ID
from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import Application, Environment, TestCase, TestSuite

Base.metadata.create_all(bind=engine)

client = TestClient(app)


@pytest.fixture
def local_mode(monkeypatch):
    monkeypatch.setenv("LEAKA_AUTH_MODE", "local")
    monkeypatch.delenv("SUPABASE_JWKS_URL", raising=False)
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("LEAKA_ADMIN_EMAILS", raising=False)
    monkeypatch.delenv("LEAKA_ADMIN_USER_IDS", raising=False)
    monkeypatch.setenv("LEAKA_BIND_HOST", "127.0.0.1")


# ── mode resolution ──────────────────────────────────────────────────────────
def test_default_without_supabase_is_local(monkeypatch):
    for k in ("LEAKA_AUTH_MODE", "SUPABASE_JWKS_URL", "SUPABASE_URL"):
        monkeypatch.delenv(k, raising=False)
    assert auth.auth_mode() == "local"


def test_jwks_alone_selects_supabase(monkeypatch):
    monkeypatch.delenv("LEAKA_AUTH_MODE", raising=False)
    monkeypatch.setenv("SUPABASE_JWKS_URL", "https://x.supabase.co/auth/v1/.well-known/jwks.json")
    assert auth.auth_mode() == "supabase"


def test_half_configured_supabase_fails_loudly_not_local(monkeypatch):
    monkeypatch.delenv("LEAKA_AUTH_MODE", raising=False)
    monkeypatch.delenv("SUPABASE_JWKS_URL", raising=False)
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    with pytest.raises(AuthConfigError, match="half-configured"):
        auth.auth_mode()
    with pytest.raises(AuthConfigError):
        auth.validate_auth_config()
    # and a request does not become the local admin
    assert auth.is_local_mode() is False
    with pytest.raises(AuthConfigError):
        auth.get_current_user(None)


def test_explicit_supabase_without_jwks_fails(monkeypatch):
    monkeypatch.setenv("LEAKA_AUTH_MODE", "supabase")
    monkeypatch.delenv("SUPABASE_JWKS_URL", raising=False)
    with pytest.raises(AuthConfigError):
        auth.auth_mode()


def test_explicit_local_with_supabase_vars_is_ambiguous(monkeypatch):
    monkeypatch.setenv("LEAKA_AUTH_MODE", "local")
    monkeypatch.setenv("SUPABASE_JWKS_URL", "https://x.supabase.co/auth/v1/.well-known/jwks.json")
    with pytest.raises(AuthConfigError, match="also set"):
        auth.auth_mode()


def test_unknown_mode_rejected(monkeypatch):
    monkeypatch.setenv("LEAKA_AUTH_MODE", "none")
    with pytest.raises(AuthConfigError):
        auth.auth_mode()


# ── bind safety ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1", "127.0.1.1"])
def test_local_mode_allows_loopback_bind(local_mode, monkeypatch, host):
    monkeypatch.setenv("LEAKA_BIND_HOST", host)
    assert auth.validate_auth_config() == "local"


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.20", "example.com"])
def test_local_mode_refuses_remote_bind(local_mode, monkeypatch, host):
    monkeypatch.setenv("LEAKA_BIND_HOST", host)
    with pytest.raises(AuthConfigError, match="not localhost"):
        auth.validate_auth_config()


def test_remote_bind_allowed_with_explicit_opt_in(local_mode, monkeypatch, caplog):
    monkeypatch.setenv("LEAKA_BIND_HOST", "0.0.0.0")
    monkeypatch.setenv("LEAKA_LOCAL_MODE_ALLOW_REMOTE", "true")
    with caplog.at_level("WARNING", logger="revguard.auth"):
        assert auth.validate_auth_config() == "local"
    assert "LOCAL AUTH MODE" in caplog.text and "REMOTE ACCESS" in caplog.text


def test_bind_host_read_from_uvicorn_argv(local_mode, monkeypatch):
    monkeypatch.delenv("LEAKA_BIND_HOST", raising=False)
    monkeypatch.setattr(auth.sys, "argv", ["uvicorn", "app.main:app", "--host", "0.0.0.0"])
    with pytest.raises(AuthConfigError):
        auth.validate_auth_config()
    monkeypatch.setattr(auth.sys, "argv", ["uvicorn", "app.main:app"])
    assert auth.validate_auth_config() == "local"


def test_supabase_mode_skips_bind_check(monkeypatch):
    monkeypatch.setenv("LEAKA_AUTH_MODE", "supabase")
    monkeypatch.setenv("SUPABASE_JWKS_URL", "https://x.supabase.co/auth/v1/.well-known/jwks.json")
    monkeypatch.setenv("LEAKA_BIND_HOST", "0.0.0.0")
    assert auth.validate_auth_config() == "supabase"


# ── the local user ───────────────────────────────────────────────────────────
def test_every_request_is_the_local_user(local_mode):
    r = client.get("/api/user/onboarding")  # no credentials
    assert r.status_code == 200
    r = client.get("/api/user/onboarding", headers={"Authorization": "Bearer junk"})
    assert r.status_code == 200
    u = auth.get_current_user(None)
    assert u["sub"] == LOCAL_USER_ID and u["email"] == LOCAL_USER_EMAIL


def test_local_user_is_admin_without_env(local_mode):
    assert auth.is_server_admin(auth.local_user()) is True
    assert auth.is_server_admin({"sub": "someone-else", "email": "x@y.z"}) is False
    assert auth.global_integrations_allowed(LOCAL_USER_ID) is True
    body = client.get("/api/settings/integrations").json()
    assert body["is_admin"] is True


def test_local_admin_does_not_leak_into_supabase_mode(monkeypatch):
    monkeypatch.setenv("LEAKA_AUTH_MODE", "supabase")
    monkeypatch.setenv("SUPABASE_JWKS_URL", "https://x.supabase.co/auth/v1/.well-known/jwks.json")
    assert auth.is_server_admin({"sub": LOCAL_USER_ID, "email": LOCAL_USER_EMAIL}) is False


def test_admin_env_lists_still_work_in_local_mode(local_mode, monkeypatch):
    monkeypatch.setenv("LEAKA_ADMIN_EMAILS", "boss@example.com")
    assert auth.is_server_admin({"sub": "x", "email": "Boss@Example.com"}) is True


def test_jwt_sign_in_is_disabled_in_local_mode(local_mode):
    with pytest.raises(Exception) as exc:
        auth.verify_token("a.b.c")
    assert getattr(exc.value, "status_code", None) == 401


def test_supabase_mode_still_requires_credentials(monkeypatch):
    monkeypatch.setenv("LEAKA_AUTH_MODE", "supabase")
    monkeypatch.setenv("SUPABASE_JWKS_URL", "https://x.supabase.co/auth/v1/.well-known/jwks.json")
    assert client.get("/api/user/onboarding").status_code == 401


def test_ci_webhook_local_mode_no_creds_ok_wrong_token_refused(local_mode, monkeypatch):
    monkeypatch.setenv("CI_WEBHOOK_TOKEN", "a-real-long-random-ci-token")
    monkeypatch.setattr("app.routers.ci_webhook._dispatch_run_task", lambda *a, **k: "task-x")
    bad = client.post("/api/webhooks/ci", json={"test_case_ids": [1]}, headers={"X-CI-Token": "nope"})
    assert bad.status_code == 401
    ok = client.post("/api/webhooks/ci", json={"test_case_ids": [999999]})
    assert ok.status_code != 401  # authorised as the local user (404/400 for the unknown id)


def test_extension_user_local_mode(local_mode):
    db = SessionLocal()
    try:
        assert auth.get_extension_user(None, db)["sub"] == LOCAL_USER_ID
        assert auth.get_extension_user("Bearer not-a-key", db)["sub"] == LOCAL_USER_ID
    finally:
        db.close()


def test_api_keys_work_in_local_mode(local_mode):
    created = client.post("/api/settings/api-keys", json={"name": "mcp", "scope": "developer"})
    assert created.status_code in (200, 201), created.text
    raw = created.json().get("key")
    assert raw
    db = SessionLocal()
    try:
        assert auth.lookup_api_key(db, raw, required_scope="developer").owner_id == LOCAL_USER_ID
    finally:
        db.close()


# ── SSRF allowlist ───────────────────────────────────────────────────────────
def test_ssrf_allowlist_is_exact_host_only(monkeypatch):
    from app.net_guard import UnsafeURLError, assert_public_url

    monkeypatch.delenv("LEAKA_ALLOW_PRIVATE_NETWORK", raising=False)
    with pytest.raises(UnsafeURLError):
        assert_public_url("http://127.0.0.1:8080/x")
    monkeypatch.setenv("LEAKA_SSRF_ALLOW_HOSTS", "127.0.0.1, demo-app")
    assert assert_public_url("http://127.0.0.1:8080/x")
    assert assert_public_url("http://demo-app:8080/x")
    with pytest.raises(UnsafeURLError):  # other private hosts stay blocked
        assert_public_url("http://10.0.0.5/x")
    with pytest.raises(UnsafeURLError):
        assert_public_url("http://169.254.169.254/latest/meta-data")


# ── demo seed ────────────────────────────────────────────────────────────────
def test_sample_app_seed_is_idempotent_and_owner_scoped(local_mode, monkeypatch):
    monkeypatch.setenv("LEAKA_DEMO_APP_URL", "http://demo-app:8080")
    db = SessionLocal()
    try:
        for a in db.query(Application).filter_by(owner_id=LOCAL_USER_ID).all():
            db.delete(a)  # cascades to environments
        db.query(TestCase).filter_by(owner_id=LOCAL_USER_ID).delete()
        db.query(TestSuite).filter_by(owner_id=LOCAL_USER_ID).delete()
        db.commit()
    finally:
        db.close()

    first = client.post("/api/demo/sample-app")
    assert first.status_code == 201 and first.json()["created"] == 3
    second = client.post("/api/demo/sample-app")
    assert second.json()["created"] == 0

    db = SessionLocal()
    try:
        app_row = db.query(Application).filter_by(owner_id=LOCAL_USER_ID).one()
        assert app_row.base_url == "http://demo-app:8080"
        env = db.query(Environment).filter_by(application_id=app_row.id).one()
        assert "demo-password-123" in env.variables
        cases = db.query(TestCase).filter_by(owner_id=LOCAL_USER_ID, environment_id=env.id).all()
        assert len(cases) == 3
    finally:
        db.close()


def test_demo_prompts_do_not_give_the_answer_away(local_mode):
    """The agent must find the demo bug itself, not read about it in the prompt."""
    from app import demo_seed
    from app.database import SessionLocal
    from app.models import TestCase

    owner = "demo-no-spoilers"
    db = SessionLocal()
    try:
        demo_seed.seed_sample_app(db, owner)
        text = " ".join(
            f"{t.name} {t.prompt} {t.success_criteria}" for t in db.query(TestCase).filter(TestCase.owner_id == owner)
        ).lower()
    finally:
        db.close()
    assert "save10" in text
    assert not [w for w in ("110", "bug", "on purpose", "fails") if w in text]


def test_seed_on_startup_flag(local_mode, monkeypatch):
    from app import demo_seed

    called = []
    monkeypatch.setattr(demo_seed, "seed_sample_app", lambda db, owner: called.append(owner) or {})
    monkeypatch.delenv("LEAKA_SEED_DEMO", raising=False)
    demo_seed.maybe_seed_on_startup()
    assert called == []
    monkeypatch.setenv("LEAKA_SEED_DEMO", "true")
    demo_seed.maybe_seed_on_startup()
    assert called == [LOCAL_USER_ID]
