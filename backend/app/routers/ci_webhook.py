"""CI webhook (GitHub Actions etc.)."""
import hmac
import logging
import uuid
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    status,
)
from sqlalchemy.orm import Session

from ..dispatch import _dispatch_run_task
from ..config import settings
from ..database import get_db
from ..auth import (
    is_local_mode,
    local_user,
    lookup_api_key,
)
from ..access import (
    get_accessible_suite,
    get_accessible_test_case,
)
from ..models import (
    TestCase,
    TestRun,
    TestRunStatus,
)
from ..schemas import (
    CIWebhookRequest,
    CIWebhookResponse,
)

logger = logging.getLogger("revguard")

router = APIRouter()


# ---------------------------------------------------------------------------
# CI Webhook (GitHub Actions etc.)
# ---------------------------------------------------------------------------
_CI_TOKEN_PLACEHOLDER = "revguard-ci-token-change-me"  # shipped default; never accepted


def _can_access_case(db: Session, tc: TestCase, user: dict) -> bool:
    from ..access import can_access
    return can_access(db, tc, user)


@router.post("/api/webhooks/ci", response_model=CIWebhookResponse)
def ci_webhook(
    body: CIWebhookRequest,
    x_ci_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    # Three accepted auth modes:
    #   1. The server-wide CI token (X-CI-Token or Bearer = CI_WEBHOOK_TOKEN). It is an
    #      operator credential, so it may run any test case on this server. The
    #      shipped placeholder value is refused so a default install is never open.
    #   2. A per-user API key (X-CI-Token or Bearer) or a Supabase user JWT (the
    #      dashboard "trigger now" button). Runs are scoped to that user: every
    #      suite / test case must be theirs or in one of their workspaces.
    # The CI secret NEVER needs to ship to the browser.
    caller: Optional[dict] = None  # None => server-wide CI token (operator)
    authorized = False

    bearer_token: Optional[str] = None
    if authorization and authorization.lower().startswith("bearer "):
        bearer_token = authorization.split(" ", 1)[1].strip()

    ci_secret = settings.CI_WEBHOOK_TOKEN
    ci_secret_usable = bool(ci_secret) and ci_secret != _CI_TOKEN_PLACEHOLDER

    def _is_ci_secret(candidate: Optional[str]) -> bool:
        return bool(candidate) and ci_secret_usable and hmac.compare_digest(candidate, ci_secret)

    if _is_ci_secret(x_ci_token) or _is_ci_secret(bearer_token):
        authorized = True
    else:
        for candidate in (bearer_token, x_ci_token):
            if not candidate or authorized:
                continue
            try:
                from ..auth import verify_token
                claims = verify_token(candidate)
                if claims.get("sub"):
                    caller, authorized = claims, True
                    continue
            except Exception:
                pass
            api_key = lookup_api_key(db, candidate)
            if api_key:
                caller, authorized = {"sub": api_key.owner_id}, True

    if not authorized and is_local_mode() and not (bearer_token or x_ci_token):
        # Local auth mode has no sign-in: the dashboard's "trigger now" button sends
        # no credentials and runs as the local user. A WRONG token is still refused.
        caller, authorized = local_user(), True

    if not authorized:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Invalid CI webhook token or user session.",
        )

    # Gather test cases. For a user caller every id is checked for ownership /
    # workspace membership BEFORE anything is queued (all-or-nothing, 404 on foreign).
    test_cases: dict[int, TestCase] = {}
    if body.suite_id:
        if caller is not None:
            get_accessible_suite(db, body.suite_id, caller)
        for tc in db.query(TestCase).filter(TestCase.suite_id == body.suite_id).all():
            if caller is None or _can_access_case(db, tc, caller):
                test_cases[tc.id] = tc
    for tc_id in set(body.test_case_ids or []):
        if caller is not None:
            test_cases[tc_id] = get_accessible_test_case(db, tc_id, caller)
        else:
            tc = db.query(TestCase).filter(TestCase.id == tc_id).first()
            if tc:
                test_cases[tc.id] = tc

    if not test_cases:
        raise HTTPException(400, "No test cases to run (suite_id empty or no test_case_ids)")
    caller_owner_id: Optional[str] = caller.get("sub") if caller else None

    job_ids: list[str] = []
    for tc in test_cases.values():
        job_id = uuid.uuid4().hex
        run = TestRun(
            job_id=job_id,
            owner_id=caller_owner_id or tc.owner_id,
            test_case_id=tc.id,
            workspace_id=tc.workspace_id,
            environment_id=tc.environment_id,
            fixture_id=tc.fixture_id,
            name=f"[CI] {tc.name}",
            prompt=tc.prompt,
            target_url=tc.target_url,
            success_criteria=tc.success_criteria,
            assertions=tc.assertions,  # inherit deterministic assertions
            status=TestRunStatus.PENDING,
            commit_sha=body.commit_sha,
            repo_full_name=body.repo_full_name,
        )
        db.add(run)
        db.flush()

        # Try to post pending commit status if repo info provided
        if body.commit_sha and body.repo_full_name:
            from app.models import RepoConnection
            from app.secrets_store import resolve_secret_ref
            from app.integrations.github_client import post_commit_status
            
            repo_conn = db.query(RepoConnection).filter(
                RepoConnection.repo_full_name == body.repo_full_name,
                RepoConnection.owner_id == run.owner_id
            ).first()
            if repo_conn and repo_conn.secret_ref:
                pat = resolve_secret_ref(repo_conn.secret_ref)
                if pat:
                    post_commit_status(
                        token=pat,
                        repo_full_name=body.repo_full_name,
                        sha=body.commit_sha,
                        state="pending",
                        description="Leaka AI test queued.",
                        context=f"leaka-ai/qa/{run.name}"
                    )

        task_id = _dispatch_run_task(
            job_id=job_id,
            name=run.name,
            prompt=tc.prompt,
            target_url=tc.target_url or "",
            success_criteria=tc.success_criteria,
            use_vision=True,
            max_steps=50,
            test_case_id=tc.id,
            owner_id=run.owner_id,
        )
        run.task_id = task_id
        job_ids.append(job_id)

    db.commit()
    return CIWebhookResponse(
        message=f"Enqueued {len(job_ids)} test run(s) from CI.",
        job_ids=job_ids,
    )
