"""Test runs: enqueue, status, list, cancel, screenshots."""
import json
import logging
import os
import uuid
from datetime import datetime
from typing import Optional

from celery.result import AsyncResult
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    status,
)
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..deps import SCREENSHOT_ROOT, _get_owned_run, _get_owned_test_case
from ..dispatch import _dispatch_run_task
from ..celery_app import celery_app
from ..config import settings
from ..database import get_db
from ..auth import (
    get_current_user,
)
from ..access import (
    validate_run_references,
)
from ..models import (
    TestRun,
    TestRunStatus,
    TestScreenshot,
)
from ..schemas import (
    ScreenshotOut,
    TestRunEnqueueResponse,
    TestRunListResponse,
    TestRunRequest,
    TestRunStatusResponse,
)

logger = logging.getLogger("revguard")

router = APIRouter()


# ---------------------------------------------------------------------------
# Test Run Enqueue + Poll (THE CORE FLOW)
# ---------------------------------------------------------------------------
@router.post("/api/tests/run", response_model=TestRunEnqueueResponse)
def enqueue_test(body: TestRunRequest, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    job_id = uuid.uuid4().hex
    run_name = body.name or (body.prompt[:60].strip() or f"Run {job_id[:8]}")
    owner_id = user["sub"]

    prompt = body.prompt
    target_url = body.target_url
    success_criteria = body.success_criteria
    test_case_id = body.test_case_id

    environment_id = body.environment_id
    fixture_id = body.fixture_id

    # Every foreign id the client names must belong to the caller. The worker loads
    # these by id alone, so this is the gate that stops cross-tenant use.
    validate_run_references(
        db,
        user,
        workspace_id=body.workspace_id,
        environment_id=environment_id,
        fixture_id=fixture_id,
        test_case_id=test_case_id,
    )
    tc = None

    # Resolve assertions: explicit request assertions take precedence, else
    # inherit from the test case. Serialized to a JSON string for storage.
    assertions_json: Optional[str] = None
    if body.assertions:
        assertions_json = json.dumps([a.model_dump() for a in body.assertions])

    if test_case_id:
        tc = _get_owned_test_case(db, test_case_id, user)
        if tc:
            prompt = prompt or tc.prompt
            target_url = target_url or tc.target_url
            success_criteria = success_criteria or tc.success_criteria
            environment_id = environment_id or tc.environment_id
            fixture_id = fixture_id or tc.fixture_id
            if assertions_json is None and tc.assertions:
                assertions_json = tc.assertions  # already a JSON string
            if not body.name:
                run_name = tc.name
            # Ids inherited from the test case get the same ownership check.
            validate_run_references(db, user, environment_id=environment_id, fixture_id=fixture_id)

    run = TestRun(
        job_id=job_id,
        task_id=None,
        owner_id=owner_id,
        test_case_id=test_case_id,
        workspace_id=body.workspace_id if body.workspace_id else (tc.workspace_id if test_case_id and tc else None),
        environment_id=environment_id,
        fixture_id=fixture_id,
        name=run_name,
        prompt=prompt,
        target_url=target_url,
        success_criteria=success_criteria,
        assertions=assertions_json,
        status=TestRunStatus.PENDING,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    task_id = _dispatch_run_task(
        job_id=job_id,
        name=run_name,
        prompt=prompt,
        target_url=target_url or "",
        success_criteria=success_criteria,
        use_vision=bool(body.use_vision),
        max_steps=body.max_steps if body.max_steps is not None else 50,
        test_case_id=test_case_id,
        environment_id=environment_id,
        fixture_id=fixture_id,
        owner_id=user["sub"],
    )
    run.task_id = task_id
    db.commit()

    return {"job_id": job_id, "task_id": task_id, "status": TestRunStatus.PENDING.value}


@router.get("/api/tests/status/{job_id}", response_model=TestRunStatusResponse)
def get_run_status(
    job_id: str,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    run = _get_owned_run(db, job_id, user)

    # Merge live Celery state if task_id exists and task is not terminal
    stage: Optional[str] = None
    progress: Optional[dict] = None
    if run.task_id and run.status in (TestRunStatus.PENDING, TestRunStatus.RUNNING):
        try:
            result = AsyncResult(run.task_id, app=celery_app)
            if result.state == "STARTED":
                stage = "worker_started"
            elif result.state == "PROGRESS":
                info = result.info if isinstance(result.info, dict) else {}
                stage = info.get("stage", "running_agent")
                progress = info
                current_step = info.get("step")
                total = info.get("total")
                if isinstance(current_step, int) and isinstance(total, int) and total:
                    progress["pct"] = round(current_step * 100 / max(total, 1), 1)
            elif result.state == "FAILURE":
                if run.status != TestRunStatus.FAILED:
                    run.status = TestRunStatus.FAILED
                    run.error_message = str(result.info)
                    run.completed_at = datetime.utcnow()
                    run.is_successful = False
                    db.commit()
            elif result.state == "SUCCESS" and run.status in (
                TestRunStatus.PENDING,
                TestRunStatus.RUNNING,
            ):
                db.refresh(run)
        except Exception:
            pass

    screenshots = (
        db.query(TestScreenshot)
        .filter(TestScreenshot.test_run_id == run.id)
        .order_by(TestScreenshot.step_index.asc(), TestScreenshot.created_at.asc())
        .all()
    )

    jira_info = None
    if run.jira_issue:
        jira_info = {
            "id": run.jira_issue.issue_id,
            "key": run.jira_issue.issue_key,
            "url": run.jira_issue.url,
            "summary": run.jira_issue.summary,
        }
    linear_info = None
    if run.linear_issue:
        linear_info = {
            "id": run.linear_issue.issue_id,
            "identifier": run.linear_issue.identifier,
            "url": run.linear_issue.url,
            "title": run.linear_issue.title,
        }

    return TestRunStatusResponse(
        job_id=run.job_id,
        task_id=run.task_id,
        status=run.status,
        name=run.name,
        prompt=run.prompt,
        target_url=run.target_url,
        stage=stage,
        progress=progress,
        total_steps=run.total_steps,
        duration_seconds=run.duration_seconds,
        result_summary=run.result_summary,
        final_result=run.final_result,
        error_message=run.error_message,
        steps_log=run.steps_log,
        visited_urls=run.visited_urls,
        live_steps=run.live_steps,
        is_successful=run.is_successful,
        assertions=run.assertions,
        assertion_results=run.assertion_results,
        created_at=run.created_at,
        started_at=run.started_at,
        completed_at=run.completed_at,
        screenshots=[ScreenshotOut.model_validate(s) for s in screenshots],
        linear_issue=linear_info,
        jira_issue=jira_info,
    )


@router.get("/api/tests", response_model=list[TestRunListResponse])
def list_runs(
    status: Optional[TestRunStatus] = None,
    test_case_id: Optional[int] = None,
    workspace_id: Optional[int] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    if workspace_id:
        from ..models import WorkspaceMember
        member = db.query(WorkspaceMember).filter(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user["sub"]
        ).first()
        if not member:
            raise HTTPException(404, "Workspace not found or access denied")

    if workspace_id:
        q = db.query(TestRun).filter(TestRun.workspace_id == workspace_id)
    else:
        q = db.query(TestRun).filter(TestRun.workspace_id == None, TestRun.owner_id == user["sub"])
    if status:
        q = q.filter(TestRun.status == status)
    if test_case_id:
        q = q.filter(TestRun.test_case_id == test_case_id)
    rows = q.order_by(TestRun.created_at.desc()).offset(skip).limit(limit).all()
    return [
        TestRunListResponse(
            job_id=r.job_id, name=r.name, status=r.status,
            is_successful=r.is_successful, duration_seconds=r.duration_seconds,
            has_visual_proof=r.has_visual_proof or False,
            created_at=r.created_at, completed_at=r.completed_at,
        )
        for r in rows
    ]


@router.get("/api/tests/{job_id}", response_model=TestRunStatusResponse)
def get_run_detail(job_id: str, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    return get_run_status(job_id, db=db, user=user)


@router.post("/api/tests/{job_id}/cancel", response_model=TestRunStatusResponse)
def cancel_run(job_id: str, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    """
    Cancel a pending or running test run.
    For sync_demo mode this marks the DB record cancelled immediately.
    For celery mode it also revokes the task from the broker queue.
    """
    run = _get_owned_run(db, job_id, user)

    if run.status not in (TestRunStatus.PENDING, TestRunStatus.RUNNING):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Cannot cancel a run in '{run.status.value}' state.",
        )

    # Attempt broker-level revoke (no-op if no broker / sync_demo mode)
    if run.task_id and settings.RUN_MODE == "celery":
        try:
            from celery.app.control import Control
            ctrl = Control(app=celery_app)
            ctrl.revoke(run.task_id, terminate=True, signal="SIGTERM")
        except Exception:
            pass  # revoke failure must never block the DB update

    run.status = TestRunStatus.CANCELLED
    run.completed_at = datetime.utcnow()
    run.is_successful = False
    if not run.error_message:
        run.error_message = "Cancelled by user."
    db.commit()

    return get_run_status(job_id, db=db, user=user)


# ---------------------------------------------------------------------------
# Screenshot file serving
# ---------------------------------------------------------------------------
@router.get("/api/screenshots/{screenshot_id}")
def get_screenshot(
    screenshot_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """
    Serve a screenshot image — auth-gated and tenant-scoped.

    A screenshot belongs to a TestRun. We resolve the parent run and enforce
    the same ownership rule as _get_owned_run: if the run has an owner_id, it
    must match the caller. Legacy NULL-owner runs remain accessible.
    Returns 404 (not 403) on ownership mismatch so we don't leak existence.
    """
    shot = db.query(TestScreenshot).filter(TestScreenshot.id == screenshot_id).first()
    if not shot:
        raise HTTPException(404, "Screenshot not found")

    # Resolve parent run and enforce ownership
    run = db.query(TestRun).filter(TestRun.id == shot.test_run_id).first()
    if not run:
        raise HTTPException(404, "Screenshot not found")
    try:
        _get_owned_run(db, run.job_id, user)
    except HTTPException:
        raise HTTPException(404, "Screenshot not found")

    # file_path is stored relative to the parent of SCREENSHOT_ROOT, or absolute
    if os.path.isabs(shot.file_path):
        full_path = shot.file_path
    else:
        full_path = os.path.normpath(os.path.join(os.path.dirname(SCREENSHOT_ROOT), shot.file_path))

    # Defense-in-depth: ensure the resolved path stays within SCREENSHOT_ROOT
    # (prevents path traversal if a malformed file_path ever gets persisted).
    _root = os.path.abspath(os.path.dirname(SCREENSHOT_ROOT))
    if not os.path.abspath(full_path).startswith(_root):
        raise HTTPException(404, "Screenshot not found")

    if not os.path.isfile(full_path):
        raise HTTPException(404, "Screenshot file missing on disk")

    return FileResponse(full_path, media_type="image/png")
