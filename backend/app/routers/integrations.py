"""Linear, Jira, email and Slack alert actions."""
import logging
import os
from datetime import datetime
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    Form,
    HTTPException,
)
from sqlalchemy.orm import Session

from ..deps import (
    SCREENSHOT_ROOT,
    _get_owned_run,
    _may_use_global_integrations,
    _require_global_integrations,
)
from ..config import settings
from ..database import get_db
from ..auth import (
    get_current_user,
)
from ..integrations import linear_client, email_client, slack_client, jira_client
from ..models import (
    LinearIssue,
    JiraIssue,
    TestScreenshot,
    UserSettings,
)
from ..schemas import (
    CreateLinearTicketRequest,
    CreateJiraIssueRequest,
    JiraIssueResponse,
    JiraSettingsResponse,
    JiraSettingsUpdate,
    LinearTicketResponse,
)

logger = logging.getLogger("revguard")

router = APIRouter()


# ---------------------------------------------------------------------------
# Linear Integration
# ---------------------------------------------------------------------------
@router.post("/api/integrations/linear/issue", response_model=LinearTicketResponse)
def create_linear_ticket(body: CreateLinearTicketRequest, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    run = _get_owned_run(db, body.job_id, user)
    _require_global_integrations(user, "Linear")

    screenshots = (
        db.query(TestScreenshot)
        .filter(TestScreenshot.test_run_id == run.id)
        .order_by(TestScreenshot.step_index.asc())
        .all()
    )
    shot_count = len(screenshots)

    title = body.title or (
        f"[QA FAILURE] {run.name} — {run.job_id[:8]}"
    )
    description = body.description or (
        f"### Test run failed\n\n"
        f"- **Name:** {run.name}\n"
        f"- **Job ID:** `{run.job_id}`\n"
        f"- **Target URL:** {run.target_url or 'N/A'}\n"
        f"- **Duration:** {run.duration_seconds or 0}s over {run.total_steps or 0} steps\n"
        f"- **Success criteria:** {run.success_criteria or 'N/A'}\n\n"
        f"### Prompt executed\n\n```\n{run.prompt}\n```\n\n"
        f"### Agent result\n\n```\n{run.final_result or '(empty)'}\n```\n\n"
        f"### Error\n\n```\n{run.error_message or '(none)'}\n```\n\n"
        f"Screenshots captured: {shot_count}. "
        f"View failure screenshots in the Leaka AI dashboard (job {run.job_id})."
    )

    existing = db.query(LinearIssue).filter(LinearIssue.test_run_id == run.id).first()
    if existing:
        return LinearTicketResponse(
            success=True,
            issue_id=existing.issue_id,
            identifier=existing.identifier,
            title=existing.title,
        )

    result = linear_client.create_issue(title=title, description_md=description)
    if not result.get("success"):
        return LinearTicketResponse(success=False)

    issue = LinearIssue(
        test_run_id=run.id,
        issue_id=result["issue_id"],
        identifier=result.get("identifier"),
        title=result.get("title") or title,
        url=result.get("url"),
    )
    db.add(issue)
    db.commit()
    return LinearTicketResponse(
        success=True,
        issue_id=issue.issue_id,
        identifier=issue.identifier,
        title=issue.title,
    )


# ---------------------------------------------------------------------------
# Jira Integration
# ---------------------------------------------------------------------------
@router.get("/api/user/jira-settings", response_model=JiraSettingsResponse)
def get_user_jira_settings(
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    owner = user["sub"]
    cfg = db.query(UserSettings).filter(UserSettings.owner_id == owner).first()
    if not cfg:
        return JiraSettingsResponse()

    masked = ""
    if cfg.jira_api_token:
        t = cfg.jira_api_token
        masked = f"{t[:4]}••••••••{t[-4:]}" if len(t) >= 8 else "••••••••"

    return JiraSettingsResponse(
        jira_domain=cfg.jira_domain,
        jira_email=cfg.jira_email,
        jira_api_token_set=bool(cfg.jira_api_token),
        jira_api_token_masked=masked,
        jira_project_key=cfg.jira_project_key,
        jira_issue_type=cfg.jira_issue_type or "Bug",
        jira_auto_file_on_failure=cfg.jira_auto_file_on_failure,
    )


@router.patch("/api/user/jira-settings")
def update_user_jira_settings(
    body: JiraSettingsUpdate,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    owner = user["sub"]
    cfg = db.query(UserSettings).filter(UserSettings.owner_id == owner).first()
    if not cfg:
        cfg = UserSettings(owner_id=owner)
        db.add(cfg)

    if body.jira_domain is not None:
        cfg.jira_domain = body.jira_domain.strip() if body.jira_domain else None
    if body.jira_email is not None:
        cfg.jira_email = body.jira_email.strip() if body.jira_email else None
    if body.jira_api_token is not None:
        cfg.jira_api_token = body.jira_api_token.strip() if body.jira_api_token else None
    if body.jira_project_key is not None:
        cfg.jira_project_key = body.jira_project_key.strip().upper() if body.jira_project_key else None
    if body.jira_issue_type is not None:
        cfg.jira_issue_type = body.jira_issue_type.strip() if body.jira_issue_type else "Bug"
    if body.jira_auto_file_on_failure is not None:
        cfg.jira_auto_file_on_failure = body.jira_auto_file_on_failure

    db.commit()
    return {"message": "Jira settings saved successfully."}


@router.post("/api/user/jira-settings/test-connection")
def test_jira_connection(
    body: Optional[JiraSettingsUpdate] = None,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    owner = user["sub"]
    cfg = db.query(UserSettings).filter(UserSettings.owner_id == owner).first()

    domain = (body and body.jira_domain) or (cfg and cfg.jira_domain)
    email = (body and body.jira_email) or (cfg and cfg.jira_email)
    api_token = (body and body.jira_api_token) or (cfg and cfg.jira_api_token)

    if not domain or not email or not api_token:
        raise HTTPException(400, "Please provide Jira Domain, Account Email, and API Token to test connection.")

    try:
        res = jira_client.verify_connection(domain, email, api_token)
        return {
            "ok": True,
            "message": f"Successfully connected to Jira as {res.get('display_name')} ({res.get('email_address')})",
            "profile": res,
        }
    except Exception as e:
        raise HTTPException(400, f"Jira Connection Failed: {str(e)}")


@router.get("/api/integrations/jira/projects")
def get_jira_projects(
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    owner = user["sub"]
    cfg = db.query(UserSettings).filter(UserSettings.owner_id == owner).first()
    if not cfg or not cfg.jira_domain or not cfg.jira_email or not cfg.jira_api_token:
        raise HTTPException(400, "Jira credentials are not configured yet.")

    try:
        projects = jira_client.list_projects(cfg.jira_domain, cfg.jira_email, cfg.jira_api_token)
        return {"projects": projects}
    except Exception as e:
        raise HTTPException(400, f"Failed to list Jira projects: {str(e)}")


@router.get("/api/integrations/jira/issue-types")
def get_jira_issue_types(
    project_key: Optional[str] = None,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    owner = user["sub"]
    cfg = db.query(UserSettings).filter(UserSettings.owner_id == owner).first()
    if not cfg or not cfg.jira_domain or not cfg.jira_email or not cfg.jira_api_token:
        raise HTTPException(400, "Jira credentials are not configured yet.")

    try:
        types = jira_client.list_issue_types(
            cfg.jira_domain, cfg.jira_email, cfg.jira_api_token, project_key=project_key
        )
        return {"issue_types": types}
    except Exception as e:
        raise HTTPException(400, f"Failed to list Jira issue types: {str(e)}")


@router.post("/api/integrations/jira/issue", response_model=JiraIssueResponse)
def create_jira_issue_endpoint(
    body: CreateJiraIssueRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    run = _get_owned_run(db, body.job_id, user)
    owner = user["sub"]
    cfg = db.query(UserSettings).filter(UserSettings.owner_id == owner).first()

    if not cfg or not cfg.jira_domain or not cfg.jira_email or not cfg.jira_api_token or not cfg.jira_project_key:
        raise HTTPException(400, "Jira integration is not fully configured. Please configure your domain, email, API token, and project key in Settings.")

    # Check if already filed for this run
    existing = db.query(JiraIssue).filter(JiraIssue.test_run_id == run.id).first()
    if existing:
        return JiraIssueResponse(
            success=True,
            issue_id=existing.issue_id,
            issue_key=existing.issue_key,
            url=existing.url,
            is_duplicate=True,
        )

    # Resolve screenshot
    screenshot_shot = (
        db.query(TestScreenshot)
        .filter(TestScreenshot.test_run_id == run.id)
        .order_by(TestScreenshot.is_failure_point.desc(), TestScreenshot.step_index.desc())
        .first()
    )
    shot_abs = None
    if screenshot_shot and screenshot_shot.file_path:
        fp = screenshot_shot.file_path
        candidate = (
            fp if os.path.isabs(fp)
            else os.path.normpath(os.path.join(os.path.dirname(SCREENSHOT_ROOT), fp))
        )
        if os.path.isfile(candidate):
            shot_abs = candidate

    dashboard_run_url = None
    if cfg.dashboard_base_url:
        dashboard_run_url = f"{cfg.dashboard_base_url.rstrip('/')}/runs/{run.job_id}"
    elif settings.DASHBOARD_BASE_URL:
        dashboard_run_url = f"{settings.DASHBOARD_BASE_URL.rstrip('/')}/runs/{run.job_id}"

    test_identifier = str(run.test_case_id or run.job_id[:12])
    res = jira_client.file_or_update_defect(
        domain=cfg.jira_domain,
        email=cfg.jira_email,
        api_token=cfg.jira_api_token,
        project_key=cfg.jira_project_key,
        test_name=run.name,
        job_id=run.job_id,
        test_identifier=test_identifier,
        target_url=run.target_url,
        duration_seconds=run.duration_seconds or 0,
        total_steps=run.total_steps or 0,
        rca_category=run.rca_category,
        error_message=run.error_message,
        prompt=run.prompt,
        final_result=run.final_result,
        screenshot_path=shot_abs,
        dashboard_run_url=dashboard_run_url,
        issue_type=body.issue_type or cfg.jira_issue_type or "Bug",
    )

    if not res.get("success"):
        return JiraIssueResponse(success=False, error=res.get("error", "Failed to file defect in Jira."))

    issue = JiraIssue(
        test_run_id=run.id,
        issue_id=res.get("id") or res["key"],
        issue_key=res["key"],
        project_key=cfg.jira_project_key,
        summary=body.summary or f"[QA BUG] {run.name} — {run.job_id[:8]}",
        url=res.get("url"),
    )
    db.add(issue)
    db.commit()

    return JiraIssueResponse(
        success=True,
        issue_id=issue.issue_id,
        issue_key=issue.issue_key,
        url=issue.url,
        is_duplicate=res.get("is_duplicate", False),
    )


# ---------------------------------------------------------------------------
# Resend Email Alert
# ---------------------------------------------------------------------------
@router.post("/api/integrations/email/alert-failure/{job_id}")
def email_failure_alert(
    job_id: str,
    dashboard_base_url: Optional[str] = Form(default=None),
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    run = _get_owned_run(db, job_id, user)
    _require_global_integrations(user, "Email alerts")

    shots = (
        db.query(TestScreenshot)
        .filter(
            TestScreenshot.test_run_id == run.id,
            TestScreenshot.is_failure_point == True,
        )
        .order_by(TestScreenshot.step_index.desc())
        .all()
    )
    if not shots:
        shots = (
            db.query(TestScreenshot)
            .filter(TestScreenshot.test_run_id == run.id)
            .order_by(TestScreenshot.step_index.desc())
            .limit(1)
            .all()
        )

    screenshot_path = None
    if shots:
        fp = shots[0].file_path
        screenshot_path = fp if os.path.isabs(fp) else os.path.normpath(
            os.path.join(os.path.dirname(SCREENSHOT_ROOT), fp)
        )
        if not os.path.isfile(screenshot_path):
            screenshot_path = None

    steps_summary = run.steps_log or "(steps log unavailable)"
    dashboard_url = None
    if dashboard_base_url:
        dashboard_url = f"{dashboard_base_url.rstrip('/')}/runs/{job_id}"

    result = email_client.send_test_failure_alert(
        test_name=run.name,
        job_id=job_id,
        steps_summary=steps_summary,
        screenshot_path=screenshot_path,
        dashboard_url=dashboard_url,
    )
    return {"sent": True, "result": result}


# ---------------------------------------------------------------------------
# Slack Webhook Alert
# ---------------------------------------------------------------------------
@router.post("/api/integrations/slack/alert-failure/{job_id}")
def slack_failure_alert(
    job_id: str,
    dashboard_base_url: Optional[str] = Form(default=None),
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    run = _get_owned_run(db, job_id, user)

    cfg = db.query(UserSettings).filter(UserSettings.owner_id == user["sub"]).first()
    webhook = (cfg.slack_webhook_url if cfg else None) or (
        settings.SLACK_WEBHOOK_URL if _may_use_global_integrations(user) else None
    )
    if not webhook:
        raise HTTPException(400, "No Slack webhook URL configured.")

    dash_base = (
        (cfg.dashboard_base_url if cfg and cfg.dashboard_base_url else None)
        or (dashboard_base_url.strip() if dashboard_base_url else None)
        or settings.DASHBOARD_BASE_URL
    )

    lin = db.query(LinearIssue).filter(LinearIssue.test_run_id == run.id).first()

    # Reuse the same incident builder as the worker auto-alert path
    from ..worker import _build_incident_context

    ctx = _build_incident_context(
        name=run.name,
        job_id=job_id,
        prompt=run.prompt,
        target_url=run.target_url,
        success_criteria=run.success_criteria,
        steps_log_json=run.steps_log or "[]",
        final_result_text=run.final_result,
        error_message=run.error_message,
        total_steps_count=run.total_steps or 0,
        duration=run.duration_seconds or 0,
        screenshots_persisted=[],
        final_failure_shot_rel=None,
        completed_at=run.completed_at or datetime.utcnow(),
        dashboard_base_url=dash_base,
        linear_issue_url=lin.url if lin else None,
        linear_identifier=lin.identifier if lin else None,
    )
    result = slack_client.send_qa_incident(webhook_url=webhook, **ctx)
    return {"sent": bool(result.get("ok")), "result": result}
