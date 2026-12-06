from fastapi import APIRouter, Depends, HTTPException, Body, BackgroundTasks
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import TestRun, TestRunStatus, Environment, TestFixture, TestScreenshot
from ..auth import get_runner_user
from ..access import get_accessible_environment, get_accessible_fixture
import json
from datetime import datetime

router = APIRouter(prefix="/api/runner/v1/jobs", tags=["Runner"])

@router.post("/{job_id}/pull")
def pull_job(job_id: str, db: Session = Depends(get_db), runner_user: dict = Depends(get_runner_user),
    background_tasks: BackgroundTasks = None):
    run = db.query(TestRun).filter(TestRun.job_id == job_id, TestRun.owner_id == runner_user["sub"]).first()
    if not run:
        raise HTTPException(404, "Job not found")
        
    env = None
    if run.environment_id:
        # Defense in depth: the run's owner must actually own this environment.
        env = get_accessible_environment(db, run.environment_id, runner_user)
        
    fixture = None
    if run.fixture_id:
        fixture = get_accessible_fixture(db, run.fixture_id, runner_user)
        
    return {
        "job_id": run.job_id,
        "name": run.name,
        "prompt": run.prompt,
        "target_url": run.target_url,
        "success_criteria": run.success_criteria,
        "assertions": json.loads(run.assertions) if run.assertions else None,
        "environment": {
            "auth_strategy": env.auth_strategy if env else "none",
            "auth_api_url": env.auth_api_url if env else None,
            "auth_payload": env.auth_payload if env else None,
            "auth_token_path": env.auth_token_path if env else None,
            "auth_state_template": env.auth_state_template if env else None,
            "variables": env.variables if env else None,
            "policies": env.policies if env else None
        } if env else None,
        "fixture": {
            "setup_api_url": fixture.setup_api_url if fixture else None,
            "setup_payload": fixture.setup_payload if fixture else None,
            "teardown_api_url": fixture.teardown_api_url if fixture else None,
            "teardown_payload": fixture.teardown_payload if fixture else None,
        } if fixture else None
    }

_RCA_CATEGORIES = [
    "App Bug: 404 Not Found",
    "App Bug: UI Changed",
    "App Bug: Assertion Failed",
    "Infra: DNS Resolution Failed",
    "Infra: Timeout",
    "Test Flake: Unknown",
]


def categorize_failure_bg(run_id: int):
    """Background task: classify a failed runner job's root cause with the owner's LLM."""
    import asyncio
    import logging

    from ..database import SessionLocal
    from ..llm import get_llm

    log = logging.getLogger("revguard.runner")
    db = SessionLocal()
    try:
        run = db.query(TestRun).filter(TestRun.id == run_id).first()
        if not run or run.status != TestRunStatus.FAILED or run.rca_category:
            return

        llm = get_llm(owner_id=run.owner_id)

        prompt = (
            "You are an expert QA engineer. Analyze the following end-to-end test failure and "
            "categorize the root cause.\n"
            "Return ONLY ONE of the following exact strings as your entire response. Do not add any "
            "markdown, punctuation, or explanation.\n\nCategories:\n"
            + "\n".join(f'- "{c}"' for c in _RCA_CATEGORIES)
            + f"\n\nTest Final Result:\n{run.final_result}\n\nError Message:\n{run.error_message}\n"
        )

        from browser_use.llm.messages import UserMessage

        response = asyncio.run(llm.ainvoke([UserMessage(content=prompt)]))
        completion = getattr(response, "completion", response)
        category = str(getattr(completion, "content", completion)).strip()

        matched = "Test Flake: Unknown"
        for vc in _RCA_CATEGORIES:
            if vc.lower() in category.lower():
                matched = vc
                break

        run.rca_category = matched
        db.commit()
    except Exception as exc:  # noqa: BLE001 - best-effort enrichment, never fails the job
        log.warning("RCA categorization failed for run %s: %s", run_id, exc)
    finally:
        db.close()


_RUNNER_STATUSES = {
    "RUNNING": TestRunStatus.RUNNING,
    "COMPLETED": TestRunStatus.COMPLETED,
    "FAILED": TestRunStatus.FAILED,
}


@router.post("/{job_id}/status")
def update_job_status(
    job_id: str, 
    status: str = Body(...), 
    live_steps: list = Body(default=[]),
    result_summary: str = Body(default=None),
    final_result: str = Body(default=None),
    error_message: str = Body(default=None),
    is_successful: bool = Body(default=None),
    has_visual_proof: bool = Body(default=None),
    db: Session = Depends(get_db), 
    runner_user: dict = Depends(get_runner_user),
    background_tasks: BackgroundTasks = None
):
    run = db.query(TestRun).filter(TestRun.job_id == job_id, TestRun.owner_id == runner_user["sub"]).first()
    if not run:
        raise HTTPException(404, "Job not found")
        
    new_status = _RUNNER_STATUSES.get(str(status).upper())
    if new_status is None:
        raise HTTPException(422, f"Unsupported status '{status}'. Use RUNNING, COMPLETED or FAILED.")
    status = new_status.name
    run.status = new_status
    if status == "RUNNING" and not run.started_at:
        run.started_at = datetime.utcnow()
    elif status in ["COMPLETED", "FAILED"]:
        run.completed_at = datetime.utcnow()
        if run.started_at:
            run.duration_seconds = int((run.completed_at - run.started_at).total_seconds())
            
    if live_steps:
        run.live_steps = json.dumps(live_steps)
        run.total_steps = len(live_steps)
        
    if result_summary is not None: run.result_summary = result_summary
    if final_result is not None: run.final_result = final_result
    if error_message is not None: run.error_message = error_message
    if is_successful is not None: run.is_successful = is_successful
    if has_visual_proof is not None: run.has_visual_proof = has_visual_proof
    
    db.commit()
    

    # If completed/failed, we could trigger RCA/Linear auto-ticketing asynchronously here.
    if new_status == TestRunStatus.FAILED and background_tasks:
        background_tasks.add_task(categorize_failure_bg, run.id)

    return {"success": True}