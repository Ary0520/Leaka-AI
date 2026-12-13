"""A product bug is checked by a second run before anyone is alerted.

That run was sent without its owner, so it was refused the test's environment and always
failed, and the Slack, Jira and Linear alerts that wait for it never went out.
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytest.importorskip("browser_use")

import app.worker as worker  # noqa: E402
from app import dispatch  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.intelligence import rca  # noqa: E402
from app.models import Application, Environment, TestCase, TestRun, TestRunStatus  # noqa: E402

Base.metadata.create_all(bind=engine)


@pytest.fixture
def failing_agent(monkeypatch):
    """An agent that finishes normally and reports a wrong total."""
    import browser_use
    import browser_use.browser.session as sess

    history = MagicMock()
    history.is_done.return_value = True
    history.is_successful.return_value = False
    history.has_errors.return_value = False
    history.final_result.return_value = "The total is $110, expected $90."
    for name in ("errors", "screenshots", "screenshot_paths", "urls", "model_actions", "action_results", "model_thoughts"):
        getattr(history, name).return_value = []
    history.number_of_steps.return_value = 3
    history.history = []

    class FakeSession(sess.BrowserSession):
        def __init__(self, **_):
            pass

        async def stop(self):
            pass

        async def get_current_page(self):
            return None

    class FakeAgent:
        def __init__(self, **_):
            pass

        async def run(self, max_steps=0):
            return history

    monkeypatch.setattr(browser_use, "Agent", FakeAgent)
    monkeypatch.setattr(sess, "BrowserSession", FakeSession)
    monkeypatch.setattr(worker, "get_llm", lambda owner_id=None: object())
    monkeypatch.setattr(rca, "analyze_failure", lambda *a, **k: SimpleNamespace(category="PRODUCT_BUG", explanation="Wrong total"))


def test_the_second_check_keeps_the_owner_and_environment(failing_agent, monkeypatch):
    sent = []
    monkeypatch.setattr(dispatch, "_dispatch_run_task", lambda **kw: sent.append(kw) or f"task-{uuid.uuid4().hex}")
    owner = f"VAL_{uuid.uuid4().hex[:8]}"
    db = SessionLocal()
    try:
        application = Application(owner_id=owner, name="Shop", base_url="https://app.example.com")
        db.add(application)
        db.flush()
        env = Environment(application_id=application.id, name="Staging", base_url="https://app.example.com")
        db.add(env)
        db.flush()
        case = TestCase(owner_id=owner, name="Checkout", prompt="Check the total", environment_id=env.id)
        db.add(case)
        db.flush()
        job = uuid.uuid4().hex
        db.add(TestRun(job_id=job, owner_id=owner, name="Checkout", prompt="Check the total", test_case_id=case.id,
                       environment_id=env.id, assertions="[]", status=TestRunStatus.PENDING))
        db.commit()
        env_id, case_id = env.id, case.id

        worker.run_browser_test.run(job_id=job, name="Checkout", prompt="Check the total", target_url="https://app.example.com",
                                    test_case_id=case_id, environment_id=env_id, owner_id=owner)

        assert len(sent) == 1
        assert sent[0]["owner_id"] == owner
        assert sent[0]["environment_id"] == env_id
        second = db.query(TestRun).filter_by(job_id=sent[0]["job_id"]).one()
        assert second.validation_for_job_id == job and second.owner_id == owner
    finally:
        db.close()
