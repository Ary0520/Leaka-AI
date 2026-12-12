"""A saved test keeps its environment (and so its login) for every later run.

The environment used to be dropped on save, and suite, CI and pull request runs never
passed one, so tests of any app behind a login ran signed out and failed.
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import dispatch
from app.auth import get_current_user
from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import Application, Environment, TestRun, TestSuite

Base.metadata.create_all(bind=engine)
client = TestClient(app)
_user = {"sub": ""}


@pytest.fixture
def world(monkeypatch):
    sent = []

    def fake_delay(**kwargs):
        sent.append(kwargs)
        return SimpleNamespace(id=f"task-{uuid.uuid4().hex}")

    monkeypatch.setenv("RUN_MODE", "celery")
    monkeypatch.setattr(dispatch, "run_browser_test", SimpleNamespace(delay=fake_delay))
    app.dependency_overrides[get_current_user] = lambda: dict(_user)
    _user["sub"] = owner = f"TCENV_{uuid.uuid4().hex[:8]}"
    db = SessionLocal()
    try:
        application = Application(owner_id=owner, name="App", base_url="https://a.example.com")
        suite = TestSuite(owner_id=owner, name="Smoke")
        db.add_all([application, suite])
        db.flush()
        envs = [Environment(application_id=application.id, name=n, base_url="https://a.example.com") for n in ("Staging", "Other")]
        db.add_all(envs)
        db.commit()
        yield SimpleNamespace(env=envs[0].id, other=envs[1].id, suite=suite.id, sent=sent)
    finally:
        db.close()
        app.dependency_overrides.pop(get_current_user, None)


def _save(world, **extra):
    body = {"name": "Checkout", "prompt": "Buy the thing", "suite_id": world.suite, "environment_id": world.env, **extra}
    return client.post("/api/test-cases", json=body)


def test_saving_a_test_keeps_its_environment(world):
    saved = _save(world)
    assert saved.status_code == 200, saved.text
    assert saved.json()["environment_id"] == world.env
    assert client.get(f"/api/test-cases/{saved.json()['id']}").json()["environment_id"] == world.env


def test_suite_runs_use_each_tests_environment(world):
    _save(world)
    assert client.post(f"/api/test-suites/{world.suite}/run").status_code == 200
    assert [s["environment_id"] for s in world.sent] == [world.env]
    db = SessionLocal()
    try:
        assert db.query(TestRun).filter_by(job_id=world.sent[0]["job_id"]).one().environment_id == world.env
    finally:
        db.close()


def test_a_run_can_still_choose_another_environment(world):
    case_id = _save(world).json()["id"]
    r = client.post("/api/tests/run", json={"prompt": "Buy the thing", "test_case_id": case_id, "environment_id": world.other})
    assert r.status_code == 200, r.text
    assert world.sent[-1]["environment_id"] == world.other


def test_someone_elses_environment_is_refused(world):
    case_id = _save(world).json()["id"]
    foreign = world.env
    _user["sub"] = "TCENV_stranger"
    assert client.post("/api/test-cases", json={"name": "x", "prompt": "do it", "environment_id": foreign}).status_code == 404
    assert client.put(f"/api/test-cases/{case_id}", json={"environment_id": foreign}).status_code == 404
