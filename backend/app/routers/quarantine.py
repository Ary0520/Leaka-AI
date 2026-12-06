"""Quarantine and run groups."""
import logging
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
)
from sqlalchemy.orm import Session

from ..deps import _get_owned_test_case
from ..database import get_db
from ..auth import (
    get_current_user,
)
from ..models import (
    TestCase,
    TestRun,
)
from ..schemas import (
    TestCaseOut,
)

logger = logging.getLogger("revguard")

router = APIRouter()


@router.get("/api/quarantine", response_model=list[TestCaseOut])
def list_quarantined_tests(workspace_id: Optional[int] = None, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    if workspace_id:
        from ..models import WorkspaceMember
        member = db.query(WorkspaceMember).filter(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user["sub"]
        ).first()
        if not member:
            raise HTTPException(404, "Workspace not found or access denied")

    if workspace_id:
        return db.query(TestCase).filter(TestCase.workspace_id == workspace_id, TestCase.is_quarantined == True).order_by(TestCase.updated_at.desc()).all()
    else:
        return db.query(TestCase).filter(TestCase.workspace_id == None, TestCase.owner_id == user["sub"], TestCase.is_quarantined == True).order_by(TestCase.updated_at.desc()).all()

@router.post("/api/tests/{id}/toggle-quarantine")
def toggle_quarantine(id: int, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    tc = _get_owned_test_case(db, id, user)
    tc.is_quarantined = not tc.is_quarantined
    db.commit()
    return {"success": True, "is_quarantined": tc.is_quarantined}

@router.get("/api/run-groups")
def list_run_groups(workspace_id: Optional[int] = None, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    if workspace_id:
        from ..models import WorkspaceMember
        member = db.query(WorkspaceMember).filter(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user["sub"]
        ).first()
        if not member:
            raise HTTPException(404, "Workspace not found or access denied")

    # Group runs by run_group_id
    from sqlalchemy import func, Integer
    
    base_q = db.query(
        TestRun.run_group_id,
        func.count(TestRun.id).label("total"),
        func.sum(func.cast(TestRun.is_successful, Integer)).label("passed"),
        func.max(TestRun.created_at).label("created_at")
    ).filter(TestRun.run_group_id != None)
    
    if workspace_id:
        base_q = base_q.filter(TestRun.workspace_id == workspace_id)
    else:
        base_q = base_q.filter(TestRun.workspace_id == None, TestRun.owner_id == user["sub"])
    
    rows = base_q.group_by(TestRun.run_group_id).order_by(func.max(TestRun.created_at).desc()).limit(50).all()
    
    results = []
    for r in rows:
        results.append({
            "id": r[0],
            "total_runs": r[1],
            "passed_runs": r[2] or 0,
            "failed_runs": r[1] - (r[2] or 0),
            "created_at": r[3]
        })
    return results
