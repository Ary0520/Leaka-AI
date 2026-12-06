"""
Regression tests for the security-hardening pass (API surface).

Each test pins one finding from the pre-launch audit: admin-only global settings,
ownership checks on every foreign id, the runner router binding, shadowed routes,
secret redaction, CI webhook scoping, CORS, and the Slack OAuth state secret.
Auth is injected with FastAPI dependency_overrides (same pattern as test_graph_api).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
import hashlib

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.routers import settings as settings_router, slack as slack_router
from app.main import app
from app.auth import get_current_user, get_extension_user
from app.database import SessionLocal, engine, Base
from app.models import (
    ApiKey,
    Application,
    Environment,
    Organization,
    TestCase,
    TestFixture,
    TestRun,
    TestRunStatus,
    TestSuite,
    Workspace,
    WorkspaceMember,
    RoleEnum,
)

Base.metadata.create_all(bind=engine)

client = TestClient(app)
_user = {"sub": "x", "email": "x@example.com"}


def _uid(tag: str) -> str:
    return f"SEC_{tag}_{uuid.uuid4().hex[:8]}"


@pytest.fixture(autouse=True)
def _auth():
    app.dependency_overrides[get_current_user] = lambda: dict(_user)
    app.dependency_overrides[get_extension_user] = lambda: dict(_user)
    yield
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_extension_user, None)


@pytest.fixture(autouse=True)
def _no_dispatch(monkeypatch):
    """Never start a real worker / Celery task from these tests."""
    from app import dispatch
    from app.routers import ci_webhook, repos, runs, suites
    # Each router binds _dispatch_run_task at import, so patch every module that uses it.
    for mod in (dispatch, ci_webhook, repos, runs, suites):
        monkeypatch.setattr(mod, "_dispatch_run_task", lambda *a, **k: "task-" + uuid.uuid4().hex)


def _as(sub: str, email: str | None = None):
    _user.clear()
    _user.update({"sub": sub, "email": email or f"{sub}@example.com"})


def _seed_world():
    """Two tenants: A owns an app+env+fixture+suite+case+workspace; B owns nothing."""
    a, b = _uid("A"), _uid("B")
    db = SessionLocal()
    try:
        org = Organization(name="o")
        db.add(org)
        db.flush()
        ws = Workspace(name="wsA", organization_id=org.id)
        db.add(ws)
        db.flush()
        db.add(WorkspaceMember(workspace_id=ws.id, user_id=a, role=RoleEnum.ADMIN))
        application = Application(owner_id=a, name="appA", base_url="https://a.example.com")
        db.add(application)
        db.flush()
        env = Environment(
            application_id=application.id, name="envA", base_url="https://a.example.com",
            auth_strategy="api_injection", auth_payload='{"password": "hunter2"}',
            auth_state_template='{"cookies":[{"name":"s","value":"{{token}}"}],"origins":[]}',
        )
        fix = TestFixture(application_id=application.id, name="fx", setup_api_url="https://a.example.com/setup")
        suite = TestSuite(owner_id=a, name="suiteA")
        db.add_all([env, fix, suite])
        db.flush()
        case = TestCase(owner_id=a, name="caseA", prompt="do a thing", suite_id=suite.id)
        db.add(case)
        db.commit()
        return {
            "a": a, "b": b, "ws": ws.id, "app": application.id, "env": env.id,
            "fix": fix.id, "suite": suite.id, "case": case.id,
        }
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 1. Global integration settings are admin-only; secrets are masked
# ---------------------------------------------------------------------------
@pytest.fixture
def env_file(monkeypatch, tmp_path):
    path = tmp_path / ".env"
    path.write_text("CI_WEBHOOK_TOKEN=supersecret-ci-token-value\nSLACK_WEBHOOK_URL=https://hooks.slack.com/services/T/B/zzz\n")
    monkeypatch.setattr(settings_router, "_ENV_PATH", str(path))
    for key in ("SLACK_WEBHOOK_URL", "LINEAR_API_KEY", "CI_WEBHOOK_TOKEN"):
        monkeypatch.setenv(key, "orig")
    return path


def test_non_admin_cannot_rewrite_global_settings(env_file, monkeypatch):
    monkeypatch.delenv("LEAKA_ADMIN_EMAILS", raising=False)
    _as(_uid("u"), "someone@example.com")
    before = env_file.read_text()
    r = client.patch("/api/settings/integrations", json={"slack_webhook_url": "https://evil.example/hook"})
    assert r.status_code == 403
    assert env_file.read_text() == before  # nothing written to .env
    import os
    assert os.environ["SLACK_WEBHOOK_URL"] == "orig"  # nor to os.environ


def test_nobody_is_admin_when_env_unset_but_admin_email_works(env_file, monkeypatch):
    monkeypatch.setenv("LEAKA_ADMIN_EMAILS", "Boss@Example.com, other@example.com")
    _as(_uid("u"), "someone@example.com")
    assert client.patch("/api/settings/integrations", json={"linear_team_id": "T"}).status_code == 403
    _as(_uid("boss"), "boss@example.com")
    r = client.patch("/api/settings/integrations", json={"linear_team_id": "T"})
    assert r.status_code == 200, r.text
    assert "LINEAR_TEAM_ID=T" in env_file.read_text()
    monkeypatch.delenv("LINEAR_TEAM_ID", raising=False)


def test_admin_cannot_inject_env_lines(env_file, monkeypatch):
    monkeypatch.setenv("LEAKA_ADMIN_EMAILS", "boss@example.com")
    _as(_uid("boss"), "boss@example.com")
    r = client.patch("/api/settings/integrations", json={"email_from": "a\nCI_WEBHOOK_TOKEN=pwned"})
    assert r.status_code == 400
    assert "pwned" not in env_file.read_text()


def test_non_admin_can_still_save_own_llm_key(env_file, monkeypatch):
    monkeypatch.delenv("LEAKA_ADMIN_EMAILS", raising=False)
    _as(_uid("u"))
    r = client.patch(
        "/api/settings/integrations",
        json={"llm_provider": "openai", "openai_api_key": "sk-user-own-key-123"},
    )
    assert r.status_code == 200, r.text


def test_get_integrations_masks_ci_token(env_file):
    _as(_uid("u"))
    body = client.get("/api/settings/integrations").json()
    assert "supersecret-ci-token-value" not in str(body)
    assert body["ci"]["webhook_token"].endswith("***")
    assert body["ci"]["webhook_token_set"] is True


# ---------------------------------------------------------------------------
# 2. CI webhook ownership + token handling
# ---------------------------------------------------------------------------
def _fake_jwt(monkeypatch, claims_by_token: dict):
    import app.auth as auth

    def fake_verify(token):
        if token in claims_by_token:
            return claims_by_token[token]
        raise Exception("bad token")

    monkeypatch.setattr(auth, "verify_token", fake_verify)


def test_ci_webhook_user_cannot_run_foreign_cases(monkeypatch):
    w = _seed_world()
    monkeypatch.setenv("CI_WEBHOOK_TOKEN", "a-real-long-random-ci-token")
    _fake_jwt(monkeypatch, {"jwt-b": {"sub": w["b"]}, "jwt-a": {"sub": w["a"]}})

    r = client.post("/api/webhooks/ci", json={"test_case_ids": [w["case"]]}, headers={"Authorization": "Bearer jwt-b"})
    assert r.status_code == 404
    r = client.post("/api/webhooks/ci", json={"suite_id": w["suite"]}, headers={"Authorization": "Bearer jwt-b"})
    assert r.status_code == 404

    r = client.post("/api/webhooks/ci", json={"test_case_ids": [w["case"]]}, headers={"Authorization": "Bearer jwt-a"})
    assert r.status_code == 200, r.text
    assert len(r.json()["job_ids"]) == 1


def test_ci_webhook_per_user_api_key_is_scoped(monkeypatch):
    w = _seed_world()
    monkeypatch.setenv("CI_WEBHOOK_TOKEN", "a-real-long-random-ci-token")
    raw = "leaka_dev_" + uuid.uuid4().hex
    db = SessionLocal()
    db.add(ApiKey(owner_id=w["b"], name="k", key_hash=hashlib.sha256(raw.encode()).hexdigest(), scope="developer"))
    db.commit()
    db.close()
    r = client.post("/api/webhooks/ci", json={"test_case_ids": [w["case"]]}, headers={"X-CI-Token": raw})
    assert r.status_code == 404


def test_ci_webhook_rejects_placeholder_and_wrong_tokens(monkeypatch):
    w = _seed_world()
    monkeypatch.setenv("CI_WEBHOOK_TOKEN", "revguard-ci-token-change-me")
    r = client.post("/api/webhooks/ci", json={"test_case_ids": [w["case"]]},
                    headers={"X-CI-Token": "revguard-ci-token-change-me"})
    assert r.status_code == 401
    monkeypatch.setenv("CI_WEBHOOK_TOKEN", "a-real-long-random-ci-token")
    assert client.post("/api/webhooks/ci", json={"test_case_ids": [w["case"]]},
                       headers={"X-CI-Token": "nope"}).status_code == 401
    ok = client.post("/api/webhooks/ci", json={"test_case_ids": [w["case"]]},
                     headers={"X-CI-Token": "a-real-long-random-ci-token"})
    assert ok.status_code == 200


# ---------------------------------------------------------------------------
# 3. Foreign ids on run / create / vault endpoints
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("field", ["environment_id", "fixture_id", "workspace_id", "test_case_id"])
def test_run_rejects_foreign_ids(field):
    w = _seed_world()
    _as(w["b"])
    key = {"environment_id": "env", "fixture_id": "fix", "workspace_id": "ws", "test_case_id": "case"}[field]
    r = client.post("/api/tests/run", json={"prompt": "click the thing", field: w[key]})
    assert r.status_code == 404, r.text


def test_run_accepts_own_ids():
    w = _seed_world()
    _as(w["a"])
    r = client.post("/api/tests/run", json={
        "prompt": "click the thing", "environment_id": w["env"], "fixture_id": w["fix"],
        "workspace_id": w["ws"], "test_case_id": w["case"],
    })
    assert r.status_code == 200, r.text


def test_create_case_suite_app_reject_foreign_workspace_and_suite():
    w = _seed_world()
    _as(w["b"])
    assert client.post("/api/test-cases", json={"name": "n", "prompt": "p", "workspace_id": w["ws"]}).status_code == 404
    assert client.post("/api/test-cases", json={"name": "n", "prompt": "p", "suite_id": w["suite"]}).status_code == 404
    assert client.post("/api/test-suites", json={"name": "n", "workspace_id": w["ws"]}).status_code == 404
    assert client.post("/api/applications", json={"name": "n", "base_url": "https://x.example.com", "workspace_id": w["ws"]}).status_code == 404
    # own personal scope still works
    assert client.post("/api/test-cases", json={"name": "n", "prompt": "p"}).status_code == 200


def test_update_case_rejects_foreign_suite():
    w = _seed_world()
    _as(w["b"])
    own = client.post("/api/test-cases", json={"name": "n", "prompt": "p"}).json()["id"]
    assert client.put(f"/api/test-cases/{own}", json={"suite_id": w["suite"]}).status_code == 404


def _cookie_body(env_id):
    return {
        "environment_id": env_id, "domain": "a.example.com",
        "cookies": [{"name": "s", "value": "v", "domain": "a.example.com", "path": "/",
                     "expires": 0, "httpOnly": True, "secure": True, "sameSite": "Lax"}],
    }


def test_vault_cookies_reject_foreign_environment_and_do_not_write():
    w = _seed_world()
    _as(w["b"])
    r = client.post("/api/vault/cookies", json=_cookie_body(w["env"]))
    assert r.status_code == 404
    db = SessionLocal()
    env = db.query(Environment).filter(Environment.id == w["env"]).first()
    assert env.auth_strategy == "api_injection" and "{{token}}" in env.auth_state_template
    db.close()
    _as(w["a"])
    assert client.post("/api/vault/cookies", json=_cookie_body(w["env"])).status_code == 200


def test_vault_prompts_no_name_error_and_rejects_foreign_environment():
    w = _seed_world()
    _as(w["b"])
    # Previously a NameError (WorkspaceMember was never imported) -> 500.
    r = client.post("/api/vault/prompts", json={"prompts": ["Navigate to https://x.example.com"]})
    assert r.status_code == 200, r.text
    r = client.post("/api/vault/prompts", json={"prompts": ["step"], "environment_id": w["env"]})
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# 5/6. Shadowed dashboard route, duplicate delete
# ---------------------------------------------------------------------------
def test_dashboard_health_is_routed():
    _as(_uid("u"))
    r = client.get("/api/dashboard/health")
    assert r.status_code == 200
    assert isinstance(r.json(), list)
    kpis = client.get("/api/dashboard/kpis")
    assert kpis.status_code == 200 and isinstance(kpis.json(), dict)


def test_delete_test_case_registered_once():
    def _flat(routes):
        # Newer FastAPI keeps included routers as lazy nodes; older versions flatten them.
        for r in routes:
            if hasattr(r, "effective_candidates"):
                yield from _flat(r.effective_candidates())
            else:
                yield r

    hits = [r for r in _flat(app.routes) if getattr(r, "path", None) == "/api/test-cases/{id}" and "DELETE" in r.methods]
    assert len(hits) == 1
    _as(_uid("u"))
    cid = client.post("/api/test-cases", json={"name": "n", "prompt": "p"}).json()["id"]
    assert client.delete(f"/api/test-cases/{cid}").status_code == 204


# ---------------------------------------------------------------------------
# 9. Environment responses never carry secrets
# ---------------------------------------------------------------------------
def test_environment_out_is_redacted():
    w = _seed_world()
    _as(w["a"])
    # api_injection template ({{token}} placeholder only) is returned; creds are not.
    envs = client.get(f"/api/applications/{w['app']}/environments").json()
    e = envs[0]
    assert "hunter2" not in str(e)
    assert e["auth_payload"] is None and e["auth_payload_set"] is True
    assert "{{token}}" in e["auth_state_template"]

    # a captured session (real cookies) is never returned, only counts
    r = client.post("/api/vault/cookies", json=_cookie_body(w["env"]))
    assert r.status_code == 200
    e = client.get(f"/api/applications/{w['app']}/environments").json()[0]
    assert e["auth_state_template"] is None
    assert e["auth_state_set"] is True and e["auth_state_cookie_count"] == 1
    assert "'v'" not in str(e)

    created = client.post(
        f"/api/applications/{w['app']}/environments",
        json={"name": "n", "base_url": "https://x.example.com", "auth_strategy": "visual_login",
              "auth_payload": '{"username":"u","password":"s3cret"}'},
    ).json()
    assert "s3cret" not in str(created)
    upd = client.put(f"/api/applications/{w['app']}/environments/{created['id']}", json={"name": "n2"}).json()
    assert "s3cret" not in str(upd) and upd["auth_payload_set"] is True


# ---------------------------------------------------------------------------
# 4. Runner router: the status route is bound to update_job_status and authenticated
# ---------------------------------------------------------------------------
def _runner_key(owner: str, scope="runner", expires=None) -> str:
    raw = f"leaka_run_{uuid.uuid4().hex}"
    db = SessionLocal()
    db.add(ApiKey(owner_id=owner, name="r", key_hash=hashlib.sha256(raw.encode()).hexdigest(),
                  scope=scope, expires_at=expires))
    db.commit()
    db.close()
    return raw


def _seed_run(owner: str) -> str:
    job = uuid.uuid4().hex
    db = SessionLocal()
    db.add(TestRun(job_id=job, owner_id=owner, name="r", prompt="p", status=TestRunStatus.PENDING))
    db.commit()
    db.close()
    return job


def test_runner_status_route_bound_to_update_and_requires_key(monkeypatch):
    from app.routers import runner
    route = [r for r in runner.router.routes if getattr(r, "path", "") == "/api/runner/v1/jobs/{job_id}/status"]
    assert len(route) == 1 and route[0].endpoint is runner.update_job_status

    owner = _uid("R")
    job = _seed_run(owner)
    # unauthenticated: rejected (was open before)
    assert client.post(f"/api/runner/v1/jobs/{job}/status", json={"status": "RUNNING"}).status_code in (401, 422)
    assert client.post(f"/api/runner/v1/jobs/{job}/status", json={"status": "RUNNING"},
                       headers={"X-Runner-Token": "bogus"}).status_code == 401

    key = _runner_key(owner)
    r = client.post(f"/api/runner/v1/jobs/{job}/status", headers={"X-Runner-Token": key},
                    json={"status": "COMPLETED", "final_result": "ok", "is_successful": True})
    assert r.status_code == 200, r.text
    db = SessionLocal()
    run = db.query(TestRun).filter(TestRun.job_id == job).first()
    assert run.status == TestRunStatus.COMPLETED and run.final_result == "ok"
    db.close()

    # another tenant's runner key cannot touch it
    other = _runner_key(_uid("R2"))
    assert client.post(f"/api/runner/v1/jobs/{job}/status", headers={"X-Runner-Token": other},
                       json={"status": "FAILED"}).status_code == 404
    # junk statuses are refused
    assert client.post(f"/api/runner/v1/jobs/{job}/status", headers={"X-Runner-Token": key},
                       json={"status": "banana"}).status_code == 422


def test_runner_rejects_expired_and_wrong_scope_keys():
    owner = _uid("R")
    job = _seed_run(owner)
    expired = _runner_key(owner, expires=datetime.utcnow() - timedelta(days=1))
    dev = _runner_key(owner, scope="developer")
    for key in (expired, dev):
        r = client.post(f"/api/runner/v1/jobs/{job}/status", headers={"X-Runner-Token": key}, json={"status": "RUNNING"})
        assert r.status_code == 401


def test_categorize_failure_bg_runs_and_sets_category(monkeypatch):
    from app.routers import runner
    import app.llm as llm_mod

    class _Resp:
        completion = "App Bug: UI Changed"

    class _LLM:
        async def ainvoke(self, messages, **kw):
            return _Resp()

    monkeypatch.setattr(llm_mod, "get_llm", lambda owner_id=None: _LLM())
    owner = _uid("R")
    job = uuid.uuid4().hex
    db = SessionLocal()
    run = TestRun(job_id=job, owner_id=owner, name="r", prompt="p", status=TestRunStatus.FAILED,
                  error_message="element missing")
    db.add(run)
    db.commit()
    rid = run.id
    db.close()
    runner.categorize_failure_bg(rid)  # was: enum != "FAILED" always true + llm.invoke missing
    db = SessionLocal()
    assert db.query(TestRun).filter(TestRun.id == rid).first().rca_category == "App Bug: UI Changed"
    db.close()


# ---------------------------------------------------------------------------
# 11. Slack OAuth state secret
# ---------------------------------------------------------------------------
def test_oauth_state_requires_real_secret_and_rejects_old_constant(monkeypatch):
    import base64, hmac, json, time
    monkeypatch.delenv("SECRET_STORE_KEY", raising=False)
    monkeypatch.delenv("LEAKA_OAUTH_STATE_SECRET", raising=False)
    with pytest.raises(RuntimeError):
        slack_router._generate_slack_oauth_state("victim")
    # no secret -> nothing can verify, including a state forged with the old hardcoded secret
    payload = base64.urlsafe_b64encode(json.dumps({"sub": "victim", "ts": int(time.time())}, separators=(",", ":")).encode()).decode()
    sig = hmac.new(b"leaka-oauth-state-secret-2026", payload.encode(), "sha256").hexdigest()[:32]
    assert slack_router._verify_slack_oauth_state(f"{payload}.{sig}") is None

    monkeypatch.setenv("SLACK_CLIENT_ID", "cid")
    _as(_uid("u"))
    assert client.get("/api/integrations/slack/authorize").status_code == 503

    monkeypatch.setenv("LEAKA_OAUTH_STATE_SECRET", "a-dedicated-oauth-secret")
    state = slack_router._generate_slack_oauth_state("owner-1")
    assert slack_router._verify_slack_oauth_state(state) == "owner-1"
    assert slack_router._verify_slack_oauth_state(f"{payload}.{sig}") is None
    assert client.get("/api/integrations/slack/authorize").status_code == 200


# ---------------------------------------------------------------------------
# 12. CORS: no wildcard-with-credentials fallback
# ---------------------------------------------------------------------------
def test_cors_defaults_to_localhost_and_rejects_other_origins():
    assert "*" not in main._cors_origins
    ok = client.options("/api/health", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    bad = client.options("/api/health", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert bad.headers.get("access-control-allow-origin") is None
