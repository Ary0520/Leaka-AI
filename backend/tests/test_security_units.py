"""
Regression tests for the security-hardening pass (libraries, worker, MCP).

Covers: encryption at rest + legacy-plaintext migration, the SSRF guard, the
worker (credentials kept out of the LLM prompt, temp-file cleanup, SSRF-restricted
API action, ownership of env/fixture ids, no cross-tenant global alerts) and the
MCP server (expired keys, suite ownership).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import socket
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from app.database import SessionLocal, engine, Base
from app.models import (
    ApiKey, Application, Environment, TestCase, TestFixture, TestRun, TestRunStatus,
    TestSuite, UserSettings,
)

Base.metadata.create_all(bind=engine)


def _uid(tag: str) -> str:
    return f"SECU_{tag}_{uuid.uuid4().hex[:8]}"


# ---------------------------------------------------------------------------
# 8. Encryption at rest
# ---------------------------------------------------------------------------
def _raw(table: str, col: str, row_id: int):
    with engine.connect() as c:
        return c.execute(text(f"SELECT {col} FROM {table} WHERE id = :i"), {"i": row_id}).scalar()


def test_secret_columns_are_encrypted_in_the_database_and_transparent_in_orm():
    owner = _uid("enc")
    db = SessionLocal()
    us = UserSettings(owner_id=owner, llm_api_key="sk-live-abc", jira_api_token="jira-tok",
                      slack_bot_token="xoxb-1", slack_webhook_url="https://hooks.slack.com/services/T/B/C")
    application = Application(owner_id=owner, name="a", base_url="https://a.example.com")
    db.add_all([us, application])
    db.flush()
    env = Environment(application_id=application.id, name="e", base_url="https://a.example.com",
                      auth_payload='{"password":"hunter2"}', auth_state_template='{"cookies":[{"value":"sess"}]}',
                      auth_api_headers='{"apikey":"k"}')
    db.add(env)
    db.commit()
    us_id, env_id = us.id, env.id
    db.close()

    for table, col, rid, secret in [
        ("user_settings", "llm_api_key", us_id, "sk-live-abc"),
        ("user_settings", "jira_api_token", us_id, "jira-tok"),
        ("user_settings", "slack_bot_token", us_id, "xoxb-1"),
        ("user_settings", "slack_webhook_url", us_id, "hooks.slack.com"),
        ("environments", "auth_payload", env_id, "hunter2"),
        ("environments", "auth_state_template", env_id, "sess"),
        ("environments", "auth_api_headers", env_id, "apikey"),
    ]:
        stored = _raw(table, col, rid)
        assert stored.startswith("enc:v1:"), f"{table}.{col} stored in plaintext"
        assert secret not in stored

    db = SessionLocal()
    us = db.query(UserSettings).filter(UserSettings.id == us_id).first()
    env = db.query(Environment).filter(Environment.id == env_id).first()
    assert us.llm_api_key == "sk-live-abc" and us.jira_api_token == "jira-tok"
    assert us.slack_webhook_url.startswith("https://hooks.slack.com")
    assert json.loads(env.auth_payload)["password"] == "hunter2"
    db.close()


def test_legacy_plaintext_rows_still_read_and_are_migrated():
    from app.migrations import _m20_encrypt_secrets_at_rest
    owner = _uid("legacy")
    db = SessionLocal()
    us = UserSettings(owner_id=owner)
    db.add(us)
    db.commit()
    uid = us.id
    db.close()
    with engine.begin() as c:  # simulate a row written before encryption existed
        c.execute(text("UPDATE user_settings SET llm_api_key = 'sk-old-plain' WHERE id = :i"), {"i": uid})

    db = SessionLocal()
    assert db.query(UserSettings).filter(UserSettings.id == uid).first().llm_api_key == "sk-old-plain"
    db.close()

    _m20_encrypt_secrets_at_rest()
    assert _raw("user_settings", "llm_api_key", uid).startswith("enc:v1:")
    db = SessionLocal()
    assert db.query(UserSettings).filter(UserSettings.id == uid).first().llm_api_key == "sk-old-plain"
    db.close()
    first = _raw("user_settings", "llm_api_key", uid)
    _m20_encrypt_secrets_at_rest()  # idempotent: no double encryption
    assert _raw("user_settings", "llm_api_key", uid) == first


def test_dev_key_fallback_warns_loudly_and_can_be_forbidden(monkeypatch, caplog):
    import app.secrets_store as ss
    monkeypatch.delenv("SECRET_STORE_KEY", raising=False)
    monkeypatch.setattr(ss, "_fernet", None)
    monkeypatch.setattr(ss, "_fernet_key_src", None)
    with caplog.at_level("CRITICAL", logger="revguard.secrets"):
        ss.store_secret("x")
    assert any("SECRET_STORE_KEY" in r.message and r.levelname == "CRITICAL" for r in caplog.records)

    monkeypatch.setattr(ss, "_fernet", None)
    monkeypatch.setattr(ss, "_fernet_key_src", None)
    monkeypatch.setenv("LEAKA_REQUIRE_SECRET_KEY", "true")
    with pytest.raises(RuntimeError):
        ss.store_secret("x")
    monkeypatch.setattr(ss, "_fernet", None)
    monkeypatch.setattr(ss, "_fernet_key_src", None)


def test_signing_secret_has_no_constant_fallback(monkeypatch):
    from app.secrets_store import derive_signing_secret
    monkeypatch.delenv("SECRET_STORE_KEY", raising=False)
    monkeypatch.delenv("X_DEDICATED", raising=False)
    with pytest.raises(RuntimeError):
        derive_signing_secret("p", "X_DEDICATED")
    monkeypatch.setenv("SECRET_STORE_KEY", "k1")
    a = derive_signing_secret("p", "X_DEDICATED")
    assert derive_signing_secret("other", "X_DEDICATED") != a  # purpose-bound


# ---------------------------------------------------------------------------
# 10. SSRF guard
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://localhost:8000/x", "http://169.254.169.254/latest/meta-data/",
    "http://10.0.0.5/", "http://192.168.1.10/", "http://172.16.0.1/", "http://[::1]/",
    "http://[::ffff:127.0.0.1]/", "http://0.0.0.0/", "http://[fd00:ec2::254]/",
    "file:///etc/passwd", "gopher://example.com/", "http://user:pw@example.com/", "http:///nohost",
])
def test_ssrf_guard_blocks_internal_targets(url, monkeypatch):
    from app.net_guard import UnsafeURLError, assert_public_url
    monkeypatch.delenv("LEAKA_ALLOW_PRIVATE_NETWORK", raising=False)
    with pytest.raises(UnsafeURLError):
        assert_public_url(url)


def test_ssrf_guard_checks_every_resolved_address(monkeypatch):
    from app.net_guard import UnsafeURLError, assert_public_url
    monkeypatch.delenv("LEAKA_ALLOW_PRIVATE_NETWORK", raising=False)

    def fake(host, port, **kw):
        return [(socket.AF_INET, 0, 0, "", ("93.184.216.34", port)), (socket.AF_INET, 0, 0, "", ("10.1.2.3", port))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)
    with pytest.raises(UnsafeURLError):
        assert_public_url("https://rebind.example.com/")  # one public + one private => blocked

    monkeypatch.setattr(socket, "getaddrinfo", lambda h, p, **k: [(socket.AF_INET, 0, 0, "", ("93.184.216.34", p))])
    assert assert_public_url("https://ok.example.com/path") == "https://ok.example.com/path"


def test_ssrf_guard_override_for_self_hosters(monkeypatch):
    from app.net_guard import assert_public_url, UnsafeURLError
    monkeypatch.setenv("LEAKA_ALLOW_PRIVATE_NETWORK", "true")
    assert assert_public_url("http://localhost:3000/api")
    with pytest.raises(UnsafeURLError):  # scheme check still applies
        assert_public_url("file:///etc/passwd")


def test_origin_restriction():
    from app.net_guard import assert_allowed_origin, UnsafeURLError
    allowed = ["https://app.example.com/start", "https://staging.example.com"]
    assert assert_allowed_origin("https://app.example.com/api/x?y=1", allowed)
    for bad in ["https://evil.example.com/", "http://app.example.com/", "https://app.example.com:8443/",
                "https://app.example.com.evil.io/"]:
        with pytest.raises(UnsafeURLError):
            assert_allowed_origin(bad, allowed)
    with pytest.raises(UnsafeURLError):
        assert_allowed_origin("https://app.example.com/", [None, ""])


def test_safe_request_revalidates_redirect_hops(monkeypatch):
    import requests
    from app import net_guard
    from app.net_guard import UnsafeURLError, safe_request
    monkeypatch.delenv("LEAKA_ALLOW_PRIVATE_NETWORK", raising=False)
    monkeypatch.setattr(socket, "getaddrinfo", lambda h, p, **k: [(socket.AF_INET, 0, 0, "", ("93.184.216.34", p))])

    calls = []

    class R:
        status_code = 302
        is_redirect = True
        headers = {"Location": "http://169.254.169.254/latest/meta-data/"}

    def fake_request(method, url, **kw):
        calls.append(url)
        assert kw["allow_redirects"] is False
        return R()

    monkeypatch.setattr(requests, "request", fake_request)
    with pytest.raises(UnsafeURLError):
        safe_request("POST", "https://ok.example.com/start", json={})
    assert calls == ["https://ok.example.com/start"]  # the metadata hop was never requested


# ---------------------------------------------------------------------------
# 15. Cross-tenant global fallbacks
# ---------------------------------------------------------------------------
def test_global_integrations_gate(monkeypatch):
    from app.auth import global_integrations_allowed, is_server_admin
    for k in ("LEAKA_SINGLE_USER", "LEAKA_ADMIN_USER_IDS", "LEAKA_ADMIN_EMAILS"):
        monkeypatch.delenv(k, raising=False)
    assert global_integrations_allowed("tenant-1") is False
    assert global_integrations_allowed(None) is True  # legacy ownerless run: nobody else's data
    monkeypatch.setenv("LEAKA_ADMIN_USER_IDS", "Admin-1")
    assert global_integrations_allowed("admin-1") is True
    assert global_integrations_allowed("tenant-1") is False
    monkeypatch.setenv("LEAKA_SINGLE_USER", "true")
    assert global_integrations_allowed("tenant-1") is True
    monkeypatch.setenv("LEAKA_ADMIN_EMAILS", "a@x.io")
    assert is_server_admin({"sub": "z", "email": "A@X.io"}) and not is_server_admin({"sub": "z"})


def test_slack_email_linear_endpoints_do_not_use_global_config_for_other_tenants(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main
    from app.auth import get_current_user
    for k in ("LEAKA_SINGLE_USER", "LEAKA_ADMIN_USER_IDS", "LEAKA_ADMIN_EMAILS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/GLOBAL/GLOBAL/x")
    owner = _uid("t")
    main.app.dependency_overrides[get_current_user] = lambda: {"sub": owner, "email": "t@example.com"}
    try:
        c = TestClient(main.app)
        assert c.post("/api/user/slack-settings/test-ping").status_code == 400  # no global fallback
        db = SessionLocal()
        run = TestRun(job_id=uuid.uuid4().hex, owner_id=owner, name="r", prompt="p")
        db.add(run)
        db.commit()
        job = run.job_id
        db.close()
        assert c.post(f"/api/integrations/slack/alert-failure/{job}").status_code == 400
        assert c.post(f"/api/integrations/email/alert-failure/{job}").status_code == 403
        assert c.post("/api/integrations/linear/issue", json={"job_id": job}).status_code == 403
    finally:
        main.app.dependency_overrides.pop(get_current_user, None)


# ---------------------------------------------------------------------------
# Worker: helpers + end-to-end with a fake browser-use Agent
# ---------------------------------------------------------------------------
def test_environment_variable_redaction():
    from app.worker import _redact_environment_variables
    text_out, secrets = _redact_environment_variables(json.dumps({"base": "x", "admin_password": "p@ss", "API_TOKEN": "t0k"}))
    assert "p@ss" not in text_out and "t0k" not in text_out and "x" in text_out
    assert secrets == {"env_admin_password": "p@ss", "env_API_TOKEN": "t0k"}
    assert "<secret>env_admin_password</secret>" in text_out
    assert _redact_environment_variables("free text") == ("free text", {})
    assert _redact_environment_variables(None) == ("", {})


def test_sensitive_data_is_scoped_to_origins():
    from app.worker import _scope_sensitive_data
    scoped = _scope_sensitive_data({"k": "v"}, ["https://a.example.com/login", None, "https://a.example.com/x"])
    assert scoped == {"https://a.example.com": {"k": "v"}}


class _Capture:
    agent_kwargs: dict = {}
    session_kwargs: dict = {}
    api_action = None


@pytest.fixture
def fake_browser(monkeypatch):
    """Replace browser-use's Agent/BrowserSession so a run aborts right after construction."""
    import browser_use
    import browser_use.browser.session as sess
    import browser_use.controller as ctl
    import app.worker as worker

    _Capture.agent_kwargs, _Capture.session_kwargs, _Capture.api_action = {}, {}, None

    class FakeSession(sess.BrowserSession):  # subclass: browser-use type-checks injected params
        def __init__(self, **kw):
            _Capture.session_kwargs = kw

        async def stop(self):
            pass

    class FakeAgent:
        def __init__(self, **kw):
            _Capture.agent_kwargs = kw
            ctrl = kw["controller"]
            _Capture.api_action = ctrl.registry.registry.actions["execute_api_request"].function

        async def run(self, max_steps=0):
            raise RuntimeError("stop here")

    monkeypatch.setattr(browser_use, "Agent", FakeAgent)
    monkeypatch.setattr(sess, "BrowserSession", FakeSession)
    monkeypatch.setattr(worker, "get_llm", lambda owner_id=None: object())
    return worker


def _seed_run_env(owner: str, **env_kwargs):
    db = SessionLocal()
    application = Application(owner_id=owner, name="a", base_url="https://app.example.com")
    db.add(application)
    db.flush()
    env = Environment(application_id=application.id, name="e", base_url="https://app.example.com", **env_kwargs)
    db.add(env)
    job = uuid.uuid4().hex
    db.add(TestRun(job_id=job, owner_id=owner, name="r", prompt="p", status=TestRunStatus.PENDING))
    db.commit()
    ids = (job, env.id, application.id)
    db.close()
    return ids


def _run(worker, job, **kw):
    with pytest.raises(RuntimeError):
        worker.run_browser_test.run(job_id=job, name="n", prompt="log in and check the dashboard",
                                    target_url="https://app.example.com", **kw)


def test_visual_login_credentials_never_reach_the_llm_prompt(fake_browser):
    owner = _uid("vl")
    job, env_id, _ = _seed_run_env(
        owner, auth_strategy="visual_login",
        auth_payload=json.dumps({"login_url": "https://app.example.com/login", "username": "alice@example.com",
                                 "password": "Sup3rS3cret!"}),
        variables=json.dumps({"region": "eu", "admin_api_key": "KEY-123"}),
    )
    _run(fake_browser, job, environment_id=env_id, owner_id=owner)
    task = _Capture.agent_kwargs["task"]
    assert "Sup3rS3cret!" not in task and "alice@example.com" not in task and "KEY-123" not in task
    assert "<secret>leaka_login_password</secret>" in task and "eu" in task
    sd = _Capture.agent_kwargs["sensitive_data"]
    assert sd["https://app.example.com"]["leaka_login_password"] == "Sup3rS3cret!"
    assert sd["https://app.example.com"]["env_admin_api_key"] == "KEY-123"


def test_state_cache_temp_file_is_deleted_after_run(fake_browser):
    owner = _uid("sc")
    job, env_id, _ = _seed_run_env(owner, auth_strategy="state_cache",
                                   auth_state_template='{"cookies":[{"name":"s","value":"live-session"}],"origins":[]}')
    _run(fake_browser, job, environment_id=env_id, owner_id=owner)
    path = _Capture.session_kwargs["storage_state"]
    assert path and not os.path.exists(path)


def test_failed_auth_provisioning_also_removes_temp_file_and_blocks_ssrf(fake_browser, monkeypatch):
    monkeypatch.delenv("LEAKA_ALLOW_PRIVATE_NETWORK", raising=False)
    owner = _uid("api")
    job, env_id, _ = _seed_run_env(owner, auth_strategy="api_injection",
                                   auth_api_url="http://169.254.169.254/latest/api/token",
                                   auth_state_template='{"cookies":[{"value":"{{token}}"}]}')
    _run(fake_browser, job, environment_id=env_id, owner_id=owner)
    db = SessionLocal()
    run = db.query(TestRun).filter(TestRun.job_id == job).first()
    assert run.status == TestRunStatus.FAILED and "private" in run.error_message
    assert not _Capture.agent_kwargs  # the agent never started
    db.close()


def test_llm_api_action_is_origin_restricted_and_ssrf_guarded(fake_browser, monkeypatch):
    import requests
    monkeypatch.delenv("LEAKA_ALLOW_PRIVATE_NETWORK", raising=False)
    monkeypatch.setattr(socket, "getaddrinfo", lambda h, p, **k: [(socket.AF_INET, 0, 0, "", ("93.184.216.34", p))])
    owner = _uid("act")
    job, env_id, _ = _seed_run_env(owner)
    _run(fake_browser, job, environment_id=env_id, owner_id=owner)
    action = _Capture.api_action
    seen = []

    class Resp:
        status_code, text, is_redirect, headers = 200, "ok", False, {}

    monkeypatch.setattr(requests, "request", lambda m, u, **k: (seen.append(u), Resp())[1])
    for bad in ("http://169.254.169.254/latest/meta-data/", "https://evil.example.com/steal",
                "http://127.0.0.1:6379/"):
        out = asyncio.run(action(method="GET", url=bad))
        assert out.startswith("API Request Blocked"), out
    assert seen == []
    assert "Status Code: 200" in asyncio.run(action(method="GET", url="https://app.example.com/api/health"))
    assert seen == ["https://app.example.com/api/health"]


def test_worker_refuses_foreign_environment_and_fixture(fake_browser):
    owner_a, owner_b = _uid("a"), _uid("b")
    job_a, env_a, app_a = _seed_run_env(owner_a, auth_strategy="visual_login",
                                        auth_payload='{"username":"u","password":"p"}')
    db = SessionLocal()
    fx = TestFixture(application_id=app_a, name="f", setup_api_url="https://app.example.com/s")
    db.add(fx)
    victim_job = uuid.uuid4().hex
    db.add(TestRun(job_id=victim_job, owner_id=owner_b, name="r", prompt="p", status=TestRunStatus.PENDING))
    db.commit()
    fx_id = fx.id
    db.close()

    out = fake_browser.run_browser_test.run(job_id=victim_job, name="n", prompt="p", environment_id=env_a, owner_id=owner_b)
    assert out["status"] == "failed"
    assert not _Capture.agent_kwargs
    out = fake_browser.run_browser_test.run(job_id=victim_job, name="n", prompt="p", fixture_id=fx_id, owner_id=owner_b)
    assert out["status"] == "failed"


def test_crash_alert_does_not_use_global_slack_for_other_tenants(fake_browser, monkeypatch):
    from app.integrations import slack_client
    for k in ("LEAKA_SINGLE_USER", "LEAKA_ADMIN_EMAILS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/services/GLOBAL/GLOBAL/x")
    sent = []
    monkeypatch.setattr(slack_client, "send_qa_incident", lambda **kw: (sent.append(kw), {"ok": True})[1])

    tenant = _uid("tenant")
    job, env_id, _ = _seed_run_env(tenant)
    monkeypatch.setenv("LEAKA_ADMIN_USER_IDS", "somebody-else")
    _run(fake_browser, job, environment_id=env_id, owner_id=tenant)
    assert sent == []  # tenant failure NOT posted to the operator's channel

    admin = _uid("admin")
    monkeypatch.setenv("LEAKA_ADMIN_USER_IDS", admin)
    job2, env2, _ = _seed_run_env(admin)
    _run(fake_browser, job2, environment_id=env2, owner_id=admin)
    assert len(sent) == 1 and sent[0]["webhook_url"].endswith("/x")


# ---------------------------------------------------------------------------
# 13. MCP server
# ---------------------------------------------------------------------------
def _mcp_key(owner: str, expires=None, scope="developer") -> str:
    raw = "leaka_dev_" + uuid.uuid4().hex
    db = SessionLocal()
    db.add(ApiKey(owner_id=owner, name="k", key_hash=hashlib.sha256(raw.encode()).hexdigest(),
                  scope=scope, expires_at=expires))
    db.commit()
    db.close()
    return raw


def test_mcp_rejects_expired_and_runner_keys_but_accepts_valid():
    from app import mcp_server
    owner = _uid("m")
    db = SessionLocal()
    try:
        assert mcp_server._verify_api_key(db, _mcp_key(owner)) == owner
        with pytest.raises(ValueError):
            mcp_server._verify_api_key(db, _mcp_key(owner, expires=datetime.utcnow() - timedelta(minutes=1)))
        with pytest.raises(ValueError):
            mcp_server._verify_api_key(db, _mcp_key(owner, scope="runner"))
        assert mcp_server._verify_api_key(db, _mcp_key(owner, expires=datetime.utcnow() + timedelta(days=1))) == owner
    finally:
        db.close()


def test_mcp_create_test_case_checks_suite_ownership():
    from app import mcp_server
    a, b = _uid("ma"), _uid("mb")
    db = SessionLocal()
    suite = TestSuite(owner_id=a, name="s")
    db.add(suite)
    db.commit()
    suite_id = suite.id
    db.close()
    key_b = _mcp_key(b)
    out = asyncio.run(mcp_server.create_test_case("n", "https://x.example.com", "p", "c", api_key=key_b, suite_id=suite_id))
    assert out.startswith("Error") and "not found" in out
    db = SessionLocal()
    assert db.query(TestCase).filter(TestCase.suite_id == suite_id).count() == 0
    db.close()
    ok = asyncio.run(mcp_server.create_test_case("n", "https://x.example.com", "p", "c", api_key=_mcp_key(a), suite_id=suite_id))
    assert ok.startswith("Successfully")


def test_mcp_trigger_rejects_foreign_environment(monkeypatch):
    from app import mcp_server
    import app.dispatch as main  # mcp_server resolves _dispatch_run_task from app.dispatch
    monkeypatch.setattr(main, "_dispatch_run_task", lambda *a, **k: "t-" + uuid.uuid4().hex)
    a, b = _uid("ta"), _uid("tb")
    _, env_a, _ = _seed_run_env(a)
    db = SessionLocal()
    suite = TestSuite(owner_id=b, name="s")
    db.add(suite)
    db.flush()
    db.add(TestCase(owner_id=b, name="c", prompt="p", suite_id=suite.id))
    db.commit()
    suite_id = suite.id
    db.close()
    out = asyncio.run(mcp_server.trigger_test_suite(suite_id, api_key=_mcp_key(b), environment_id=env_a))
    assert "Environment" in out and "not found" in out
