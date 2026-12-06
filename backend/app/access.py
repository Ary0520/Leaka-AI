"""
Shared tenant-access helpers.

Every endpoint (and worker) that accepts a foreign id from the client (workspace,
application, environment, fixture, suite, test case) must prove the caller owns
the object or is a member of its workspace before using it. Doing that in one
place stops each endpoint from re-implementing (and forgetting) the check.

All failures are 404, never 403, so a caller cannot probe which ids exist in
other tenants.
"""

from __future__ import annotations

from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from .models import (
    Application,
    Environment,
    TestCase,
    TestFixture,
    TestSuite,
    WorkspaceMember,
)


def _uid(user: dict) -> Optional[str]:
    return user.get("sub") if user else None


def is_workspace_member(db: Session, workspace_id: Optional[int], user: dict) -> bool:
    if not workspace_id or not _uid(user):
        return False
    return (
        db.query(WorkspaceMember.id)
        .filter(WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == _uid(user))
        .first()
        is not None
    )


def assert_workspace_member(db: Session, workspace_id: Optional[int], user: dict) -> None:
    """No-op for None (personal scope); 404 unless the caller is a member."""
    if workspace_id is None:
        return
    if not is_workspace_member(db, workspace_id, user):
        raise HTTPException(404, "Workspace not found or access denied")


def can_access(db: Session, obj, user: dict) -> bool:
    """Owner of the object, or member of the workspace it lives in."""
    uid = _uid(user)
    if uid and getattr(obj, "owner_id", None) == uid:
        return True
    return is_workspace_member(db, getattr(obj, "workspace_id", None), user)


def get_accessible_application(db: Session, app_id: int, user: dict) -> Application:
    app_row = db.query(Application).filter(Application.id == app_id).first()
    if not app_row:
        raise HTTPException(404, "Application not found")
    # Legacy fallback: a pre-ownership application (no owner, no workspace).
    if not app_row.owner_id and not app_row.workspace_id:
        return app_row
    if can_access(db, app_row, user):
        return app_row
    raise HTTPException(404, "Application not found")


def get_accessible_environment(db: Session, env_id: int, user: dict) -> Environment:
    env = db.query(Environment).filter(Environment.id == env_id).first()
    if not env:
        raise HTTPException(404, "Environment not found")
    get_accessible_application(db, env.application_id, user)  # 404 if foreign
    return env


def get_accessible_fixture(db: Session, fixture_id: int, user: dict) -> TestFixture:
    fix = db.query(TestFixture).filter(TestFixture.id == fixture_id).first()
    if not fix:
        raise HTTPException(404, "Fixture not found")
    get_accessible_application(db, fix.application_id, user)
    return fix


def get_accessible_test_case(db: Session, tc_id: int, user: dict) -> TestCase:
    tc = db.query(TestCase).filter(TestCase.id == tc_id).first()
    if not tc or not can_access(db, tc, user):
        raise HTTPException(404, "Test case not found")
    return tc


def get_accessible_suite(db: Session, suite_id: int, user: dict) -> TestSuite:
    s = db.query(TestSuite).filter(TestSuite.id == suite_id).first()
    if not s or not can_access(db, s, user):
        raise HTTPException(404, "Suite not found")
    return s


def validate_run_references(
    db: Session,
    user: dict,
    *,
    workspace_id: Optional[int] = None,
    environment_id: Optional[int] = None,
    fixture_id: Optional[int] = None,
    suite_id: Optional[int] = None,
    test_case_id: Optional[int] = None,
) -> None:
    """Assert the caller may use every foreign id supplied (None ids are skipped)."""
    assert_workspace_member(db, workspace_id, user)
    if environment_id:
        get_accessible_environment(db, environment_id, user)
    if fixture_id:
        get_accessible_fixture(db, fixture_id, user)
    if suite_id:
        get_accessible_suite(db, suite_id, user)
    if test_case_id:
        get_accessible_test_case(db, test_case_id, user)
