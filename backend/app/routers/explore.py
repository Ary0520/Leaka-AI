"""Explore runs and application map."""
import logging
import uuid
from datetime import datetime
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
)
from sqlalchemy.orm import Session

from ..deps import _get_owned_application
from ..dispatch import _dispatch_explore_task
from ..database import get_db
from ..auth import (
    get_current_user,
)
from ..models import (
    AppMapNode,
    ExploreRun,
    ExploreRunStatus,
    GraphNode,
    CoverageVerdict,
    TestCase,
)
from ..schemas import (
    AppMapNodeOut,
    ApplicationMapResponse,
    ApplicationOut,
    ExploreEnqueueResponse,
    ExploreRunStatusResponse,
)

logger = logging.getLogger("revguard")

router = APIRouter()


@router.post("/api/applications/{app_id}/explore", response_model=ExploreEnqueueResponse)
def explore_application_endpoint(
    app_id: int,
    max_steps: int = 40,
    environment_id: Optional[int] = None,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """
    Kick off an autonomous exploration run for an application.

    - environment_id (optional): when supplied, the explore agent is pre-authenticated
      using the Environment's configured auth strategy (api_injection, state_cache, or
      ephemeral_users). The Environment must belong to this application.
      When omitted, the agent runs unauthenticated (suitable for public-facing apps
      or the initial onboarding Step 2 where auth hasn't been configured yet).
    """
    app_row = _get_owned_application(db, app_id, user)

    # Validate the environment belongs to this application (ownership + app scoping).
    # This prevents a user from injecting an environment from a different application.
    if environment_id is not None:
        from ..models import Environment
        env_row = (
            db.query(Environment)
            .filter(
                Environment.id == environment_id,
                Environment.application_id == app_row.id,
            )
            .first()
        )
        if not env_row:
            raise HTTPException(
                404,
                f"Environment {environment_id} not found or does not belong to application {app_id}",
            )

    job_id = uuid.uuid4().hex
    run = ExploreRun(
        owner_id=user["sub"],
        application_id=app_row.id,
        job_id=job_id,
        status=ExploreRunStatus.PENDING,
        max_steps=max_steps,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    task_id = _dispatch_explore_task(
        job_id=job_id,
        application_id=app_row.id,
        owner_id=user["sub"],
        base_url=app_row.base_url,
        login_hint=app_row.login_hint,
        max_steps=max_steps,
        environment_id=environment_id,
    )
    run.task_id = task_id
    db.commit()

    return {"job_id": job_id, "task_id": task_id, "status": ExploreRunStatus.PENDING.value}


@router.get("/api/explore/status/{job_id}", response_model=ExploreRunStatusResponse)
def explore_status(job_id: str, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    run = db.query(ExploreRun).filter(ExploreRun.job_id == job_id).first()
    if not run:
        raise HTTPException(404, "Explore run not found")
        
    user_id = user.get("sub")
    if run.owner_id and run.owner_id != user_id:
        from ..models import Application, WorkspaceMember
        app = db.query(Application).filter(Application.id == run.application_id).first()
        if app and app.workspace_id:
            mem = db.query(WorkspaceMember).filter(
                WorkspaceMember.workspace_id == app.workspace_id,
                WorkspaceMember.user_id == user_id
            ).first()
            if not mem:
                raise HTTPException(404, "Explore run not found")
        else:
            raise HTTPException(404, "Explore run not found")

    # Stale explore run reaper (15 min guardrail)
    now = datetime.utcnow()
    ref_time = run.started_at or run.created_at
    if run.status in (ExploreRunStatus.RUNNING, ExploreRunStatus.PENDING) and ref_time:
        if (now - ref_time).total_seconds() > 900:
            run.status = ExploreRunStatus.FAILED
            run.error_message = "Exploration timed out (exceeded 15 minutes). Check target site reachability or add pages manually."
            run.completed_at = now
            db.commit()

    return ExploreRunStatusResponse(
        job_id=run.job_id,
        task_id=run.task_id,
        application_id=run.application_id,
        status=run.status,
        max_steps=run.max_steps,
        nodes_found=run.nodes_found,
        result_summary=run.result_summary,
        error_message=run.error_message,
        live_steps=run.live_steps,
        visited_urls=run.visited_urls,
        created_at=run.created_at,
        started_at=run.started_at,
        completed_at=run.completed_at,
    )


def _map_heuristic_is_covered(node: AppMapNode, cases: list) -> bool:
    """
    Legacy substring heuristic — retained ONLY as the fallback when the coverage
    engine has not yet produced verdicts for an application (R11.4). Deliberately
    simple and explainable.
    """
    node_url = (node.url or "").strip().lower()
    node_label = (node.label or "").strip().lower()
    for c in cases:
        c_url = (c.target_url or "").strip().lower()
        c_name = (c.name or "").strip().lower()
        c_prompt = (c.prompt or "").strip().lower()
        if node_url and c_url and (node_url in c_url or c_url in node_url):
            return True
        if node_label and (node_label in c_name or node_label in c_prompt):
            return True
    return False


@router.get("/api/applications/{app_id}/map", response_model=ApplicationMapResponse)
def get_application_map(app_id: int, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    """
    Return the application's discovered map with coverage cross-reference.

    Coverage source (R11.4): stored CoverageVerdicts from the coverage engine,
    correlated to AppMapNodes by canonical_key via the graph. If no verdicts
    exist yet (pre-reconcile / pre-recompute app), we fall back to the legacy
    substring heuristic and enqueue a background recompute so the next read is
    upgraded. The response SHAPE is unchanged for existing consumers.
    """
    app_row = _get_owned_application(db, app_id, user)

    nodes = (
        db.query(AppMapNode)
        .filter(AppMapNode.application_id == app_row.id)
        .order_by(AppMapNode.created_at.asc())
        .all()
    )

    # Try stored verdicts first. Map each AppMapNode → its GraphNode by
    # canonical_key, then look up that graph node's verdict.
    from ..intelligence.fingerprint import Discovery, compute_canonical_key

    verdict_by_graph_node = {
        v.node_id: v
        for v in db.query(CoverageVerdict)
        .filter(CoverageVerdict.application_id == app_row.id)
        .all()
    }
    graph_id_by_key = {
        key: nid
        for nid, key in db.query(GraphNode.id, GraphNode.canonical_key)
        .filter(GraphNode.application_id == app_row.id)
        .all()
    }
    have_verdicts = len(verdict_by_graph_node) > 0

    cases = None
    if not have_verdicts:
        from sqlalchemy import or_
        if app_row.workspace_id:
            cases = db.query(TestCase).filter(
                or_(TestCase.owner_id == user["sub"], TestCase.workspace_id == app_row.workspace_id)
            ).all()
        else:
            cases = db.query(TestCase).filter(TestCase.owner_id == user["sub"]).all()
        try:
            from ..graph_worker import _dispatch_recompute_coverage
            _dispatch_recompute_coverage(app_row.id, reason="map_read_no_verdicts")
        except Exception:  # noqa: BLE001 — never block the read
            pass

    def _covered_for(node: AppMapNode) -> bool:
        if have_verdicts:
            key = compute_canonical_key(Discovery.from_app_map_node(node))
            gid = graph_id_by_key.get(key)
            v = verdict_by_graph_node.get(gid) if gid is not None else None
            if v is not None:
                return v.state in ("covered", "partially_covered")
            return False
        return _map_heuristic_is_covered(node, cases or [])

    node_outs: list[AppMapNodeOut] = []
    covered_count = 0
    for n in nodes:
        covered = _covered_for(n)
        if covered:
            covered_count += 1
        node_outs.append(AppMapNodeOut(
            id=n.id,
            node_type=n.node_type,
            label=n.label,
            url=n.url,
            description=n.description,
            suggested_prompt=n.suggested_prompt,
            is_covered=covered,
            created_at=n.created_at,
        ))

    # Latest explore run for status display
    latest = (
        db.query(ExploreRun)
        .filter(ExploreRun.application_id == app_row.id)
        .order_by(ExploreRun.created_at.desc())
        .first()
    )
    latest_out = None
    if latest:
        latest_out = ExploreRunStatusResponse(
            job_id=latest.job_id,
            task_id=latest.task_id,
            application_id=latest.application_id,
            status=latest.status,
            max_steps=latest.max_steps,
            nodes_found=latest.nodes_found,
            result_summary=latest.result_summary,
            error_message=latest.error_message,
            live_steps=latest.live_steps,
            visited_urls=latest.visited_urls,
            created_at=latest.created_at,
            started_at=latest.started_at,
            completed_at=latest.completed_at,
        )

    return ApplicationMapResponse(
        application=ApplicationOut.model_validate(app_row),
        latest_explore=latest_out,
        nodes=node_outs,
        total_nodes=len(node_outs),
        covered_nodes=covered_count,
    )
