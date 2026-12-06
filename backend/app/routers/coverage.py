"""Coverage intelligence."""
import logging

from fastapi import (
    APIRouter,
    Depends,
)
from sqlalchemy.orm import Session

from ..deps import _get_owned_application, _parse_json_field
from ..database import get_db
from ..auth import (
    get_current_user,
)
from ..models import (
    AppMapNode,
    GraphNode,
    CoverageVerdict,
)
from ..schemas import (
    CoverageRollupOut,
    CoverageGapOut,
    CoverageResponse,
)

logger = logging.getLogger("revguard")

router = APIRouter()


# ===========================================================================
# COVERAGE INTELLIGENCE (Layer 2) — rollups + prioritized gaps, owner-scoped.
# Reads stored CoverageVerdicts (produced by graph_worker.recompute_coverage)
# and composes them through the pure coverage engine's rollup/gaps helpers.
# ===========================================================================


@router.get("/api/applications/{app_id}/coverage", response_model=CoverageResponse)
def get_application_coverage(
    app_id: int,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """
    Risk-weighted coverage rollups (application + per business_category) and a
    prioritized list of coverage gaps. If no graph exists yet, returns an
    explicit empty state (never an error).
    """
    from ..intelligence import coverage as COV
    from ..intelligence.fingerprint import Discovery, compute_canonical_key

    app_row = _get_owned_application(db, app_id, user)
    limit = max(1, min(limit, 500))

    nodes = (
        db.query(GraphNode)
        .filter(GraphNode.application_id == app_row.id, GraphNode.status == "active")
        .all()
    )
    if not nodes:
        return CoverageResponse(application_id=app_row.id, is_empty=True, skip=skip, limit=limit)

    # If verdicts have never been computed, enqueue a recompute so the next read
    # is populated; meanwhile return everything as uncovered (honest).
    verdict_rows = (
        db.query(CoverageVerdict)
        .filter(CoverageVerdict.application_id == app_row.id)
        .all()
    )
    if not verdict_rows:
        try:
            from ..graph_worker import _dispatch_recompute_coverage
            _dispatch_recompute_coverage(app_row.id, reason="coverage_read_no_verdicts")
        except Exception:  # noqa: BLE001
            pass

    verdict_by_node = {v.node_id: v for v in verdict_rows}

    # Build pure CoverageNode inputs (with risk from stored GraphNode.risk).
    cov_nodes: list = []
    node_meta: dict = {}
    for n in nodes:
        risk = _parse_json_field(n.risk, default={}) or {}
        cov_nodes.append(COV.CoverageNode(
            node_id=n.id,
            canonical_key=n.canonical_key,
            url_pattern=n.url_pattern,
            business_category=n.business_category,
            status="active",
            risk_score=int(risk.get("score", 0) or 0),
            risk_level=str(risk.get("level", "Trivial")),
        ))
        node_meta[n.id] = n

    # Convert stored verdicts → engine verdicts for rollup/gaps.
    verdicts: dict = {}
    for n in nodes:
        vr = verdict_by_node.get(n.id)
        if vr is None:
            verdicts[n.id] = COV.CoverageVerdict(node_id=n.id, state=COV.UNCOVERED,
                                                 confidence=0.0, evidence=())
        else:
            verdicts[n.id] = COV.CoverageVerdict(
                node_id=n.id, state=vr.state,
                confidence=(vr.confidence_milli or 0) / 1000.0, evidence=(),
            )

    rollups = COV.rollup(verdicts, cov_nodes)
    app_rollup = rollups.pop("application", None)

    def _rollup_out(r) -> CoverageRollupOut:
        return CoverageRollupOut(
            scope=r.scope, percent=r.percent, node_count=r.node_count,
            covered_count=r.covered_count, partial_count=r.partial_count,
            uncovered_count=r.uncovered_count,
        )

    gap_list = COV.gaps(verdicts, cov_nodes)
    total_gaps = len(gap_list)
    page = gap_list[skip: skip + limit]

    # Join AppMapNode suggested_prompt/url onto each gap via canonical_key.
    appmap = db.query(AppMapNode).filter(AppMapNode.application_id == app_row.id).all()
    prompt_by_key: dict = {}
    url_by_key: dict = {}
    for amn in appmap:
        key = compute_canonical_key(Discovery.from_app_map_node(amn))
        prompt_by_key.setdefault(key, amn.suggested_prompt)
        url_by_key.setdefault(key, amn.url)

    gaps_out: list[CoverageGapOut] = []
    for g in page:
        n = node_meta.get(g.node_id)
        gaps_out.append(CoverageGapOut(
            node_id=g.node_id,
            canonical_key=g.canonical_key,
            label=(n.label if n else ""),
            state=g.state,
            confidence=g.confidence,
            risk_score=g.risk_score,
            risk_level=g.risk_level,
            business_category=g.business_category,
            suggested_prompt=prompt_by_key.get(g.canonical_key),
            url=url_by_key.get(g.canonical_key) or (n.url_pattern if n else None),
        ))

    return CoverageResponse(
        application_id=app_row.id,
        is_empty=False,
        application_rollup=_rollup_out(app_rollup) if app_rollup else None,
        category_rollups=[_rollup_out(r) for r in sorted(rollups.values(), key=lambda x: x.scope)],
        gaps=gaps_out,
        total_gaps=total_gaps,
        skip=skip,
        limit=limit,
    )
