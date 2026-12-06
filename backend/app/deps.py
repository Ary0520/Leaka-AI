"""Helpers shared by several routers.

Kept out of the router modules so routers never import each other (or ``app.main``).
"""
import json
import logging
import os
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from .access import (
    get_accessible_application,
    get_accessible_suite,
    get_accessible_test_case,
)
from .auth import global_integrations_allowed, is_server_admin
from .config import settings
from .models import Application, TestCase, TestRun, TestSuite

logger = logging.getLogger("revguard")


# ---------------------------------------------------------------------------
# Ownership helper — enforce tenant isolation on TestRun lookups
# ---------------------------------------------------------------------------
def _get_owned_test_case(db: Session, tc_id: int, user: dict) -> "TestCase":
    return get_accessible_test_case(db, tc_id, user)


def _get_owned_suite(db: Session, suite_id: int, user: dict) -> "TestSuite":
    return get_accessible_suite(db, suite_id, user)


def _get_owned_run(
    db: Session,
    job_id: str,
    user: Optional[dict],
) -> "TestRun":
    run = db.query(TestRun).filter(TestRun.job_id == job_id).first()
    if not run:
        raise HTTPException(404, "Job not found")

    if user is not None:
        user_id = user.get("sub")
        if run.workspace_id:
            from .models import WorkspaceMember
            member = db.query(WorkspaceMember).filter(
                WorkspaceMember.workspace_id == run.workspace_id,
                WorkspaceMember.user_id == user_id
            ).first()
            if not member:
                raise HTTPException(404, "Job not found")
        elif run.owner_id and run.owner_id != user_id:
            raise HTTPException(404, "Job not found")

    return run


def _get_owned_application(db: Session, app_id: int, user: dict) -> "Application":
    """Fetch an Application enforcing ownership or workspace membership (404 on mismatch)."""
    return get_accessible_application(db, app_id, user)


# ---------------------------------------------------------------------------
# Screenshot file serving root
# ---------------------------------------------------------------------------
SCREENSHOT_ROOT = os.path.abspath(settings.SCREENSHOT_DIR)


# ---------------------------------------------------------------------------
# Server-wide (env) integrations
# ---------------------------------------------------------------------------
def _may_use_global_integrations(user: dict) -> bool:
    """Server-wide (env) Slack / Linear / email belong to the operator, not every tenant."""
    return is_server_admin(user) or global_integrations_allowed(user.get("sub"))


def _require_global_integrations(user: dict, what: str) -> None:
    if not _may_use_global_integrations(user):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"{what} is configured server-wide and is not available to this account.",
        )


# ---------------------------------------------------------------------------
# Misc
# ---------------------------------------------------------------------------
def _parse_json_field(val, default=None):
    """Parse a JSON-as-text ORM column defensively; return default on any error."""
    if not val:
        return default
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return default


def _audit(action: str, *, owner_id: Optional[str], **fields) -> None:
    """Emit a security audit log line (R9.6). Structured, greppable, no secrets."""
    detail = " ".join(f"{k}={v}" for k, v in fields.items())
    logger.info("AUDIT action=%s owner=%s %s", action, owner_id, detail)
