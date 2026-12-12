"""Test cases CRUD."""
import json
import logging
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    status,
)
from sqlalchemy.orm import Session

from ..deps import _get_owned_test_case
from ..database import get_db
from ..auth import (
    get_current_user,
)
from ..access import (
    validate_run_references,
)
from ..models import (
    Application,
    GraphNode,
    CoverageLink,
    TestCase,
)
from ..schemas import (
    TestCaseCreate,
    TestCaseOut,
    TestCaseUpdate,
)

logger = logging.getLogger("revguard")

router = APIRouter()


# ---------------------------------------------------------------------------
# Test Cases CRUD
# ---------------------------------------------------------------------------
@router.post("/api/test-cases", response_model=TestCaseOut)
def create_test_case(body: TestCaseCreate, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    # Foreign ids from the client must belong to the caller (404 otherwise).
    validate_run_references(
        db, user, workspace_id=body.workspace_id, suite_id=body.suite_id,
        environment_id=body.environment_id, fixture_id=body.fixture_id,
    )
    data = body.model_dump()
    # assertions is a list of Assertion models → serialize to JSON string column
    assertions = data.pop("assertions", None)
    # Optional coverage linkage fields are NOT columns on TestCase — pop them.
    link_app_id = data.pop("application_id", None)
    link_node_id = data.pop("node_id", None)

    tc = TestCase(**data, owner_id=user["sub"])
    if assertions:
        tc.assertions = json.dumps(assertions)
    db.add(tc)
    db.commit()
    db.refresh(tc)

    # Authoritative coverage link (R4.3, R11.5): record generated-from-node.
    # Best-effort + owner-scoped; a link failure must NOT fail test creation.
    if link_app_id and link_node_id:
        try:
            app_row = db.query(Application).filter(Application.id == link_app_id).first()
            if app_row and (not app_row.owner_id or app_row.owner_id == user.get("sub")):
                node = (
                    db.query(GraphNode)
                    .filter(GraphNode.id == link_node_id,
                            GraphNode.application_id == link_app_id)
                    .first()
                )
                if node is not None:
                    exists = (
                        db.query(CoverageLink)
                        .filter(CoverageLink.application_id == link_app_id,
                                CoverageLink.node_id == link_node_id,
                                CoverageLink.test_case_id == tc.id)
                        .first()
                    )
                    if exists is None:
                        db.add(CoverageLink(
                            owner_id=user.get("sub"),
                            application_id=link_app_id,
                            node_id=link_node_id,
                            test_case_id=tc.id,
                            source="generated",
                        ))
                        db.commit()
                    # Coverage changed → refresh verdicts.
                    from ..graph_worker import _dispatch_recompute_coverage
                    _dispatch_recompute_coverage(link_app_id, reason="coverage_link_created")
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.warning("Coverage link creation skipped for test %s: %s", tc.id, exc)

    return tc


@router.get("/api/test-cases", response_model=list[TestCaseOut])
def list_test_cases(
    suite_id: Optional[int] = None,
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
        q = db.query(TestCase).filter(TestCase.workspace_id == workspace_id)
    else:
        q = db.query(TestCase).filter(TestCase.workspace_id == None, TestCase.owner_id == user["sub"])
    if suite_id:
        q = q.filter(TestCase.suite_id == suite_id)
    return q.order_by(TestCase.created_at.desc()).offset(skip).limit(limit).all()


@router.get("/api/test-cases/{id}", response_model=TestCaseOut)
def get_test_case(id: int, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    return _get_owned_test_case(db, id, user)


@router.put("/api/test-cases/{id}", response_model=TestCaseOut)
def update_test_case(
    id: int,
    body: TestCaseUpdate,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    tc = _get_owned_test_case(db, id, user)
    validate_run_references(
        db, user, suite_id=body.suite_id, environment_id=body.environment_id, fixture_id=body.fixture_id,
    )
    for field, value in body.model_dump(exclude_unset=True).items():
        if field == "assertions":
            # Serialize list → JSON string; empty list / None clears it
            tc.assertions = json.dumps(value) if value else None
        else:
            setattr(tc, field, value)
    db.commit()
    db.refresh(tc)
    return tc


@router.delete("/api/test-cases/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_test_case(id: int, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    tc = _get_owned_test_case(db, id, user)
    db.delete(tc)
    db.commit()
    return None
