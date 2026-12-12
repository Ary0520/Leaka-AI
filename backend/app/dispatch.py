"""Dispatch of test and explore runs to Celery or the in-process demo executor.

Shared by the HTTP routers, the MCP server and the worker, so it must never import ``app.main``.
"""
import atexit
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from .config import settings
from .worker import run_browser_test
from .explore_worker import explore_application

logger = logging.getLogger("revguard")

_SYNC_DEMO_EXECUTOR: Optional[ThreadPoolExecutor] = None
_EXECUTOR_LOCK = threading.Lock()


def _get_sync_executor() -> ThreadPoolExecutor:
    global _SYNC_DEMO_EXECUTOR
    with _EXECUTOR_LOCK:
        if _SYNC_DEMO_EXECUTOR is None:
            _SYNC_DEMO_EXECUTOR = ThreadPoolExecutor(
                max_workers=2, thread_name_prefix="revguard_sync_demo"
            )
            atexit.register(lambda: _SYNC_DEMO_EXECUTOR.shutdown(wait=False))
    return _SYNC_DEMO_EXECUTOR


def _inherit_from_test_case(
    test_case_id: int, environment_id: Optional[int], fixture_id: Optional[int]
) -> tuple[Optional[int], Optional[int]]:
    """Use the saved test's environment and fixture unless the run names its own.

    Suite, CI and pull request runs only pass the test, so without this they ran signed out.
    The worker still checks that the run's owner may use what it is given.
    """
    from .database import SessionLocal
    from .models import TestCase

    db = SessionLocal()
    try:
        tc = db.query(TestCase).filter(TestCase.id == test_case_id).first()
        if not tc:
            return environment_id, fixture_id
        return environment_id or tc.environment_id, fixture_id or tc.fixture_id
    finally:
        db.close()


def _dispatch_run_task(
    job_id: str,
    *,
    name: str,
    prompt: str,
    target_url: str,
    success_criteria: Optional[str],
    use_vision: bool,
    max_steps: int,
    test_case_id: Optional[int],
    environment_id: Optional[int] = None,
    fixture_id: Optional[int] = None,
    owner_id: Optional[str] = None,
) -> str:
    """Dispatch a test run.

    - RUN_MODE=celery    → push to Redis via run_browser_test.delay() (async, separate worker)
    - RUN_MODE=sync_demo → run the EXACT SAME Celery task locally via .apply() in a
                           background thread. No mocking. All DB writes, screenshots,
                           DOM snapshots, and auto-integrations run identically.
    """
    if test_case_id and not (environment_id and fixture_id):
        environment_id, fixture_id = _inherit_from_test_case(test_case_id, environment_id, fixture_id)

    if environment_id:
        from .database import SessionLocal
        from .models import Environment
        db = SessionLocal()
        try:
            env = db.query(Environment).filter(Environment.id == environment_id).first()
            if env and env.execution_location == "self_hosted":
                import logging
                logging.info(f"Job {job_id} is marked for self-hosted execution. Not dispatching to cloud.")
                return f"queued-for-runner-{job_id}"
        finally:
            db.close()

    kwargs = dict(
        job_id=job_id,
        name=name,
        prompt=prompt,
        target_url=target_url,
        success_criteria=success_criteria,
        use_vision=use_vision,
        max_steps=max_steps,
        test_case_id=test_case_id,
        environment_id=environment_id,
        fixture_id=fixture_id,
        owner_id=owner_id,
    )

    if settings.RUN_MODE == "sync_demo":
        task_id = f"sync-{job_id}"

        def _run_local():
            try:
                # run_browser_test.run is the raw underlying Python function
                # with no Celery task binding — no self.update_state(), no
                # self.retry(), no broker touched. 100% same worker logic:
                # browser-use Agent, DB writes, screenshots, integrations.
                run_browser_test.run(**kwargs)
            except Exception as exc:  # noqa: BLE001 - worker already wrote FAILED to DB
                logger.exception("sync_demo worker raised (job_id=%s): %s", job_id, exc)

        _get_sync_executor().submit(_run_local)
        return task_id

    task = run_browser_test.delay(**kwargs)
    return task.id


def _dispatch_explore_task(
    job_id: str,
    *,
    application_id: int,
    owner_id: Optional[str],
    base_url: str,
    login_hint: Optional[str],
    max_steps: int,
    environment_id: Optional[int] = None,
) -> str:
    """Dispatch an application explore run — mirrors _dispatch_run_task.

    - RUN_MODE=sync_demo → run explore_application in a background thread
    - RUN_MODE=celery    → push to Redis via .delay()
    """
    kwargs = dict(
        job_id=job_id,
        application_id=application_id,
        owner_id=owner_id,
        base_url=base_url,
        login_hint=login_hint,
        max_steps=max_steps,
        environment_id=environment_id,
    )

    if settings.RUN_MODE == "sync_demo":
        task_id = f"sync-explore-{job_id}"

        def _run_local():
            try:
                explore_application.run(**kwargs)
            except Exception as exc:  # noqa: BLE001 - worker already wrote FAILED to DB
                logger.exception("sync_demo explore raised (job_id=%s): %s", job_id, exc)

        _get_sync_executor().submit(_run_local)
        return task_id

    task = explore_application.delay(**kwargs)
    return task.id
