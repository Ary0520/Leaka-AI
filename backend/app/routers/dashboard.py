"""Dashboard KPIs and health."""
import logging
from datetime import datetime
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
)
from sqlalchemy.orm import Session

from ..database import get_db
from ..auth import (
    get_current_user,
)
from ..models import (
    TestCase,
    TestRun,
    TestRunStatus,
)

logger = logging.getLogger("revguard")

router = APIRouter()


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Dashboard KPIs
@router.get("/api/dashboard/kpis")
def dashboard_kpis(
    workspace_id: Optional[int] = None,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    owner = user["sub"]
    if workspace_id:
        from ..models import WorkspaceMember
        member = db.query(WorkspaceMember).filter(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user["sub"]
        ).first()
        if not member:
            raise HTTPException(404, "Workspace not found or access denied")

    
    # Query builder
    def apply_filters(query, model):
        if workspace_id:
            return query.filter(model.workspace_id == workspace_id)
        else:
            return query.filter(model.workspace_id == None, model.owner_id == owner)

    def apply_testcase_filters(query):
        if workspace_id:
            return query.filter(TestCase.workspace_id == workspace_id)
        else:
            return query.filter(TestCase.workspace_id == None, TestCase.owner_id == owner)

    # All-time stats
    total_runs = apply_filters(db.query(TestRun), TestRun).filter(TestRun.status != TestRunStatus.PENDING).count()
    passed_runs = apply_filters(db.query(TestRun), TestRun).filter(TestRun.is_successful == True).count()
    pass_rate = round((passed_runs / total_runs) * 100, 1) if total_runs > 0 else None

    # Flake Rate
    flaky_runs = apply_filters(db.query(TestRun), TestRun).filter(TestRun.is_flaky == True).count()
    flake_rate = round((flaky_runs / total_runs) * 100, 1) if total_runs > 0 else 0

    # Quarantined Tests
    quarantined_tests = apply_testcase_filters(db.query(TestCase)).filter(TestCase.is_quarantined == True).count()

    # Auto-healed Runs
    # Dynamic LLM agents self-heal by scrolling, retrying, and falling back automatically.
    auto_healed = apply_filters(db.query(TestRun), TestRun).filter(
        TestRun.is_successful == True,
        (TestRun.live_steps.ilike('%"scroll"%')) | (TestRun.live_steps.ilike('%retry%'))
    ).count()

    # Failure Categories
    from sqlalchemy import func
    failures = apply_filters(db.query(TestRun.rca_category, func.count(TestRun.id)), TestRun).filter(
        TestRun.is_successful == False, TestRun.rca_category != None
    ).group_by(TestRun.rca_category).all()
    failure_categories = [{"category": str(f[0]), "count": f[1]} for f in failures]

    return {
        "pass_rate": pass_rate,
        "flake_rate": flake_rate,
        "quarantined_tests": quarantined_tests,
        "failure_categories": failure_categories,
        "total_runs": total_runs,
        "passed_runs": passed_runs,
        "failed_runs": total_runs - passed_runs,
        "auto_healed": auto_healed
    }


# Dashboard health overview — test cases with run history
@router.get("/api/dashboard/health")
def dashboard_health(
    workspace_id: Optional[int] = None,
    limit: int = 14,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    owner = user["sub"]
    result = []
    
    if workspace_id:
        from ..models import WorkspaceMember
        member = db.query(WorkspaceMember).filter(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user["sub"]
        ).first()
        if not member:
            raise HTTPException(404, "Workspace not found or access denied")

    # 1. Test cases that have associated runs
    if workspace_id:
        cases = (
            db.query(TestCase)
            .filter(TestCase.workspace_id == workspace_id)
            .order_by(TestCase.created_at.asc())
            .all()
        )
    else:
        cases = (
            db.query(TestCase)
            .filter(TestCase.workspace_id == None, TestCase.owner_id == owner)
            .order_by(TestCase.created_at.asc())
            .all()
        )
    for tc in cases:
        if workspace_id:
            runs = (
                db.query(TestRun)
                .filter(TestRun.test_case_id == tc.id, TestRun.workspace_id == workspace_id)
                .order_by(TestRun.created_at.desc())
                .limit(limit)
                .all()
            )
        else:
            runs = (
                db.query(TestRun)
                .filter(TestRun.test_case_id == tc.id, TestRun.workspace_id == None, TestRun.owner_id == owner)
                .order_by(TestRun.created_at.desc())
                .limit(limit)
                .all()
            )
        runs_data = [
            {
                "job_id": r.job_id,
                "status": r.status.value,
                "is_successful": r.is_successful,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "duration_seconds": r.duration_seconds,
            }
            for r in reversed(runs)
        ]
        last = runs[0] if runs else None
        total = len(runs)
        passed = sum(1 for r in runs if r.is_successful is True)
        result.append({
            "id": tc.id,
            "name": tc.name,
            "target_url": tc.target_url,
            "last_status": last.status.value if last else None,
            "last_successful": last.is_successful if last else None,
            "pass_rate": round(passed * 100 / total) if total > 0 else None,
            "total_runs": total,
            "runs": runs_data,
        })

    # 2. Ad-hoc runs (no test_case_id) — group by name, show as anonymous rows
    adhoc_runs = (
        db.query(TestRun)
        .filter(
            TestRun.owner_id == owner,
            TestRun.test_case_id.is_(None),
        )
        .order_by(TestRun.created_at.desc())
        .limit(limit * 5)  # fetch more to group
        .all()
    )

    # Group by name
    from collections import defaultdict
    adhoc_groups: dict = defaultdict(list)
    for r in adhoc_runs:
        adhoc_groups[r.name].append(r)

    for name, group_runs in adhoc_groups.items():
        # Keep only the most recent `limit` runs per group
        group_runs = sorted(group_runs, key=lambda r: r.created_at or datetime.min)[-limit:]
        runs_data = [
            {
                "job_id": r.job_id,
                "status": r.status.value,
                "is_successful": r.is_successful,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "duration_seconds": r.duration_seconds,
            }
            for r in group_runs
        ]
        last = group_runs[-1]
        total = len(group_runs)
        passed = sum(1 for r in group_runs if r.is_successful is True)
        result.append({
            "id": None,
            "name": name,
            "target_url": last.target_url,
            "last_status": last.status.value,
            "last_successful": last.is_successful,
            "pass_rate": round(passed * 100 / total) if total > 0 else None,
            "total_runs": total,
            "runs": runs_data,
        })

    return result
