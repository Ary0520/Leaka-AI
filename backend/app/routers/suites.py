"""Test suites CRUD and suite runs."""
import logging
import uuid
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    status,
)
from sqlalchemy.orm import Session

from ..deps import _get_owned_suite
from ..dispatch import _dispatch_run_task
from ..database import get_db
from ..auth import (
    get_current_user,
)
from ..access import (
    assert_workspace_member,
)
from ..models import (
    TestCase,
    TestRun,
    TestRunStatus,
    TestSuite,
)
from ..schemas import (
    TestSuiteCreate,
    TestSuiteOut,
    TestSuiteRunResponse,
    TestSuiteUpdate,
)

logger = logging.getLogger("revguard")

router = APIRouter()


# ---------------------------------------------------------------------------
# Test Suites CRUD
# ---------------------------------------------------------------------------
@router.post("/api/test-suites", response_model=TestSuiteOut)
def create_suite(body: TestSuiteCreate, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    assert_workspace_member(db, body.workspace_id, user)
    s = TestSuite(**body.model_dump(), owner_id=user["sub"])
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


@router.get("/api/test-suites", response_model=list[TestSuiteOut])
def list_suites(skip: int = 0, limit: int = 100, workspace_id: Optional[int] = None, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    if workspace_id:
        from ..models import WorkspaceMember
        member = db.query(WorkspaceMember).filter(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user["sub"]
        ).first()
        if not member:
            raise HTTPException(404, "Workspace not found or access denied")

    if workspace_id:
        return (
            db.query(TestSuite).filter(TestSuite.workspace_id == workspace_id)
            .order_by(TestSuite.created_at.desc())
            .offset(skip).limit(limit).all()
        )
    else:
        return (
            db.query(TestSuite).filter(TestSuite.workspace_id == None, TestSuite.owner_id == user["sub"])
            .order_by(TestSuite.created_at.desc())
            .offset(skip).limit(limit).all()
        )


@router.get("/api/test-suites/{id}", response_model=TestSuiteOut)
def get_suite(id: int, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    return _get_owned_suite(db, id, user)


@router.put("/api/test-suites/{id}", response_model=TestSuiteOut)
def update_suite(id: int, body: TestSuiteUpdate, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    s = _get_owned_suite(db, id, user)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(s, field, value)
    db.commit()
    db.refresh(s)
    return s


@router.delete("/api/test-suites/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_suite(id: int, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    s = _get_owned_suite(db, id, user)
    db.delete(s)
    db.commit()
    return None


@router.post("/api/test-suites/{id}/run", response_model=TestSuiteRunResponse)
def run_suite(
    id: int,
    use_vision: bool = True,
    max_steps: int = 50,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    suite = _get_owned_suite(db, id, user)

    cases = db.query(TestCase).filter(TestCase.suite_id == id).all()
    if not cases:
        raise HTTPException(400, "Suite has no test cases — add test cases first.")

    run_group_id = str(uuid.uuid4())
    job_ids: list[str] = []
    for tc in cases:
        job_id = uuid.uuid4().hex
        run_name = f"[Suite] {suite.name} — {tc.name}"
        run = TestRun(
            job_id=job_id,
            run_group_id=run_group_id,
            owner_id=user["sub"],
            test_case_id=tc.id,
            workspace_id=tc.workspace_id,
            environment_id=tc.environment_id,
            fixture_id=tc.fixture_id,
            name=run_name,
            prompt=tc.prompt,
            target_url=tc.target_url,
            success_criteria=tc.success_criteria,
            assertions=tc.assertions,  # inherit deterministic assertions
            status=TestRunStatus.PENDING,
        )
        db.add(run)
        db.flush()
        task_id = _dispatch_run_task(
            job_id=job_id,
            name=run_name,
            prompt=tc.prompt,
            target_url=tc.target_url or "",
            success_criteria=tc.success_criteria,
            use_vision=use_vision,
            max_steps=max_steps,
            test_case_id=tc.id,
            owner_id=user["sub"],
        )
        run.task_id = task_id
        job_ids.append(job_id)

    db.commit()
    return TestSuiteRunResponse(
        message=f"Enqueued {len(job_ids)} test run(s) for suite '{suite.name}'.",
        suite_id=suite.id,
        count=len(job_ids),
        job_ids=job_ids,
    )
