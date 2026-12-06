"""Application graph and snapshots."""
import json
import logging
from datetime import datetime
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
)
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..deps import _audit, _get_owned_application, _parse_json_field
from ..database import get_db
from ..auth import (
    get_current_user,
)
from ..models import (
    Application,
    AppMapNode,
    GraphNode,
    GraphEdge,
    GraphSnapshot,
    SnapshotMember,
    CoverageVerdict,
    MemoryItem,
)
from ..schemas import (
    GraphNodeOut,
    GraphEdgeOut,
    GraphResponse,
    GraphNodeDetail,
    GraphNodeOverride,
    SnapshotOut,
    SnapshotListResponse,
    SnapshotDiffResponse,
)

logger = logging.getLogger("revguard")

router = APIRouter()


# ===========================================================================
# APPLICATION GRAPH (Layer 1) — owner-scoped read/override API.
# Every query is scoped by application_id AFTER _get_owned_application has
# verified tenant ownership, so cross-tenant access always 404s (never 403,
# never reveals existence). All list endpoints paginate (R10.6).
# ===========================================================================


def _graph_node_out(
    n: GraphNode, verdict: "Optional[CoverageVerdict]" = None
) -> GraphNodeOut:
    """
    Serialize a GraphNode for the API. When the node's latest CoverageVerdict is
    passed, its state/confidence are attached so the graph view can color nodes
    by coverage; absent a verdict they stay None (honest "undetermined").
    """
    coverage_state = verdict.state if verdict is not None else None
    coverage_confidence = (
        (verdict.confidence_milli or 0) / 1000.0 if verdict is not None else None
    )
    return GraphNodeOut(
        id=n.id,
        canonical_key=n.canonical_key,
        node_type=n.node_type,
        business_category=n.business_category,
        label=n.label,
        url_pattern=n.url_pattern,
        role_association=n.role_association,
        dependencies_incomplete=bool(n.dependencies_incomplete),
        status=n.status or "active",
        semantics=_parse_json_field(n.semantics),
        risk=_parse_json_field(n.risk),
        manual_overrides=_parse_json_field(n.manual_overrides),
        coverage_state=coverage_state,
        coverage_confidence=coverage_confidence,
        first_seen_run=n.first_seen_run,
        last_seen_run=n.last_seen_run,
        created_at=n.created_at,
        updated_at=n.updated_at,
    )


@router.get("/api/applications/{app_id}/graph", response_model=GraphResponse)
def get_application_graph(
    app_id: int,
    skip: int = 0,
    limit: int = 100,
    include_stale: bool = False,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """
    Return the application's persistent graph (active nodes + edges), paginated.

    An application that has never been reconciled returns an explicit empty
    graph (is_empty=true), not an error (R1.9).
    """
    app_row = _get_owned_application(db, app_id, user)
    limit = max(1, min(limit, 500))  # bound response size (R10.6)

    node_q = db.query(GraphNode).filter(GraphNode.application_id == app_row.id)
    if not include_stale:
        node_q = node_q.filter(GraphNode.status == "active")

    total_nodes = node_q.count()
    nodes = (
        node_q.order_by(GraphNode.id.asc()).offset(skip).limit(limit).all()
    )

    # Edges are returned for the active graph (bounded by the node cap above via
    # the same status filter); they are lightweight rows.
    edge_q = db.query(GraphEdge).filter(GraphEdge.application_id == app_row.id)
    if not include_stale:
        edge_q = edge_q.filter(GraphEdge.status == "active")
    total_edges = edge_q.count()
    edges = edge_q.order_by(GraphEdge.id.asc()).limit(limit).all()

    # is_empty reflects whether ANY graph exists (not whether this page is empty).
    any_node = db.query(GraphNode.id).filter(GraphNode.application_id == app_row.id).first()

    # Join the latest CoverageVerdict for the nodes on THIS page only (bounded),
    # so the graph view can color each node by its computed coverage. Nodes
    # without a verdict simply keep coverage_state=None (honest "undetermined").
    page_node_ids = [n.id for n in nodes]
    verdict_by_node: dict[int, CoverageVerdict] = {}
    if page_node_ids:
        for v in (
            db.query(CoverageVerdict)
            .filter(
                CoverageVerdict.application_id == app_row.id,
                CoverageVerdict.node_id.in_(page_node_ids),
            )
            .all()
        ):
            verdict_by_node[v.node_id] = v

    return GraphResponse(
        application_id=app_row.id,
        nodes=[_graph_node_out(n, verdict_by_node.get(n.id)) for n in nodes],
        edges=[
            GraphEdgeOut(
                id=e.id,
                source_node_id=e.source_node_id,
                target_node_id=e.target_node_id,
                edge_type=e.edge_type,
                confidence=int(e.confidence or 100),
                status=e.status or "active",
            )
            for e in edges
        ],
        total_nodes=total_nodes,
        total_edges=total_edges,
        is_empty=(any_node is None),
        skip=skip,
        limit=limit,
    )


def _node_coverage_detail(verdict: "Optional[CoverageVerdict]") -> Optional[dict]:
    """
    Build the explainable coverage object for a node's detail view from its
    stored CoverageVerdict (R4.8). Returns None when no verdict has been
    computed yet — the UI shows an honest "not yet computed" state rather than
    a fabricated verdict.
    """
    if verdict is None:
        return None
    evidence = _parse_json_field(verdict.evidence, default=[]) or []
    return {
        "state": verdict.state,
        "confidence": (verdict.confidence_milli or 0) / 1000.0,
        "evidence": evidence if isinstance(evidence, list) else [],
        "updated_at": verdict.updated_at.isoformat() if verdict.updated_at else None,
    }


def _node_memory_summary(db: Session, application_id: int, node_id: int) -> Optional[dict]:
    """
    Summarize what Leaka has learned about a specific node (R5.10) for the node
    detail view: counts per memory kind + a few most-recent human-readable
    items. Owner scope is already enforced by the caller (app is owner-verified
    and MemoryItem is application-scoped). Returns None when nothing is learned
    yet so the UI can show an honest empty state.
    """
    rows = (
        db.query(MemoryItem)
        .filter(
            MemoryItem.application_id == application_id,
            MemoryItem.node_id == node_id,
        )
        .order_by(MemoryItem.id.desc())
        .limit(50)
        .all()
    )
    if not rows:
        return None

    counts: dict[str, int] = {}
    recent: list[dict] = []
    for r in rows:
        counts[r.kind] = counts.get(r.kind, 0) + 1
        if len(recent) < 8:
            payload = _parse_json_field(r.payload, default={}) or {}
            recent.append({
                "kind": r.kind,
                "version": r.version or 1,
                "payload": payload,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            })
    return {"counts": counts, "total": len(rows), "recent": recent}


def _get_owned_graph_node(db: Session, app_row: "Application", node_id: int) -> GraphNode:
    """Fetch a graph node scoped to an already-owner-verified application (404)."""
    node = (
        db.query(GraphNode)
        .filter(GraphNode.id == node_id, GraphNode.application_id == app_row.id)
        .first()
    )
    if not node:
        raise HTTPException(404, "Graph node not found")
    return node


class GenerateMatrixRequest(BaseModel):
    app_map_node_id: Optional[int] = None
    graph_node_id: Optional[int] = None


@router.post("/api/applications/{app_id}/generate-matrix")
def generate_matrix(
    app_id: int,
    body: GenerateMatrixRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Generate a test matrix (happy/negative/edge cases) for a flow."""
    app_row = _get_owned_application(db, app_id, user)
    
    graph_node = None
    app_map_node = None
    
    if body.graph_node_id:
        graph_node = _get_owned_graph_node(db, app_row, body.graph_node_id)
    if body.app_map_node_id:
        app_map_node = db.query(AppMapNode).filter(AppMapNode.id == body.app_map_node_id, AppMapNode.application_id == app_row.id).first()
        
    if not graph_node and not app_map_node:
        raise HTTPException(400, "Must provide either graph_node_id or app_map_node_id")
        
    from app.intelligence.generator import generate_test_matrix_for_node
    matrix = generate_test_matrix_for_node(graph_node, app_map_node)
    
    return matrix.model_dump()


@router.get(
    "/api/applications/{app_id}/graph/nodes/{node_id}",
    response_model=GraphNodeDetail,
)
def get_graph_node(
    app_id: int,
    node_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """
    Node detail: semantics, provenance, manual overrides, and the node's real
    computed coverage verdict + learned memory summary. Each is derived only
    from persisted engine output (CoverageVerdict / MemoryItem); when nothing
    has been computed yet the field is null (honest — never fabricated).
    """
    app_row = _get_owned_application(db, app_id, user)
    node = _get_owned_graph_node(db, app_row, node_id)

    # Latest coverage verdict for this node (attached to base + detail).
    verdict = (
        db.query(CoverageVerdict)
        .filter(
            CoverageVerdict.application_id == app_row.id,
            CoverageVerdict.node_id == node.id,
        )
        .first()
    )

    base = _graph_node_out(node, verdict)
    provenance = {
        "first_seen_run": node.first_seen_run,
        "last_seen_run": node.last_seen_run,
        "created_at": node.created_at.isoformat() if node.created_at else None,
        "updated_at": node.updated_at.isoformat() if node.updated_at else None,
    }
    return GraphNodeDetail(
        **base.model_dump(),
        provenance=provenance,
        coverage=_node_coverage_detail(verdict),
        memory=_node_memory_summary(db, app_row.id, node.id),
    )


@router.patch(
    "/api/applications/{app_id}/graph/nodes/{node_id}",
    response_model=GraphNodeDetail,
)
def override_graph_node(
    app_id: int,
    node_id: int,
    body: GraphNodeOverride,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """
    Apply an authoritative manual override to a node (Req 2.7, 3.5).

    Overrides are persisted into `manual_overrides` (so future reconciliations
    re-apply them and never revert a human correction — Property 5) AND applied
    to the live columns immediately so reads reflect them at once. Each override
    records provenance (who/when) for audit (R9.6).
    """
    app_row = _get_owned_application(db, app_id, user)
    node = _get_owned_graph_node(db, app_row, node_id)

    incoming = body.model_dump(exclude_unset=True)
    if not incoming:
        raise HTTPException(400, "No override fields provided")

    overrides = _parse_json_field(node.manual_overrides, default={}) or {}

    # Apply each provided field to overrides + live column.
    if "node_type" in incoming and incoming["node_type"]:
        nt = str(incoming["node_type"]).strip().lower()
        overrides["node_type"] = nt
        node.node_type = nt
    if "business_category" in incoming:
        overrides["business_category"] = incoming["business_category"]
        node.business_category = incoming["business_category"]
    if "role_association" in incoming and incoming["role_association"]:
        role = str(incoming["role_association"]).strip()
        overrides["role_association"] = role
        node.role_association = role
    if "risk" in incoming and incoming["risk"] is not None:
        overrides["risk"] = incoming["risk"]
        # Live risk column mirrors the override until the risk engine recomputes.
        node.risk = json.dumps(incoming["risk"], default=str)

    # Provenance for audit (who/when), appended non-destructively.
    prov = overrides.get("_provenance", [])
    if not isinstance(prov, list):
        prov = []
    prov.append({
        "by": user.get("sub"),
        "at": datetime.utcnow().isoformat(),
        "fields": [k for k in incoming.keys()],
    })
    overrides["_provenance"] = prov[-20:]  # bound audit trail growth

    node.manual_overrides = json.dumps(overrides, default=str)
    node.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(node)

    _audit("graph_node_override", owner_id=user.get("sub"), app=app_row.id,
           node=node.id, fields=",".join(incoming.keys()))

    # Recompute coverage/risk on manual override (R3.6): the engines honor
    # manual_overrides, so this makes the persisted state converge on the
    # override even if a recompute was mid-flight. Best-effort, never blocks.
    try:
        from ..graph_worker import _dispatch_recompute_coverage
        _dispatch_recompute_coverage(app_row.id, reason="manual_override")
    except Exception:  # noqa: BLE001
        pass

    base = _graph_node_out(node)
    return GraphNodeDetail(
        **base.model_dump(),
        provenance={
            "first_seen_run": node.first_seen_run,
            "last_seen_run": node.last_seen_run,
            "overrides": overrides.get("_provenance"),
        },
        coverage=None,
        memory=None,
    )


def _snapshot_out(s: GraphSnapshot) -> SnapshotOut:
    return SnapshotOut(
        id=s.id,
        application_id=s.application_id,
        explore_run_id=s.explore_run_id,
        node_count=s.node_count or 0,
        edge_count=s.edge_count or 0,
        diff_summary=_parse_json_field(s.diff_summary),
        created_at=s.created_at,
    )


@router.get("/api/applications/{app_id}/snapshots", response_model=SnapshotListResponse)
def list_snapshots(
    app_id: int,
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Append-only snapshot history for an application, newest first (paginated)."""
    app_row = _get_owned_application(db, app_id, user)
    limit = max(1, min(limit, 200))

    q = db.query(GraphSnapshot).filter(GraphSnapshot.application_id == app_row.id)
    total = q.count()
    rows = q.order_by(GraphSnapshot.id.desc()).offset(skip).limit(limit).all()
    return SnapshotListResponse(
        application_id=app_row.id,
        snapshots=[_snapshot_out(s) for s in rows],
        total=total,
        skip=skip,
        limit=limit,
    )


def _snapshot_members(db: Session, snapshot_id: int):
    from ..intelligence.reconciliation import SnapshotMemberState
    members = (
        db.query(SnapshotMember)
        .filter(SnapshotMember.snapshot_id == snapshot_id)
        .all()
    )
    out = []
    for m in members:
        st = _parse_json_field(m.node_state, default={}) or {}
        out.append(SnapshotMemberState(
            canonical_key=st.get("canonical_key", m.canonical_key or ""),
            node_type=st.get("node_type", "page"),
            label=st.get("label", ""),
            url_pattern=st.get("url_pattern"),
            business_category=st.get("business_category"),
            role_association=st.get("role_association", "unknown"),
            status=st.get("status", "active"),
            text_signature=st.get("text_signature", ""),
            url_signature=st.get("url_signature", ""),
        ))
    return out


@router.get(
    "/api/applications/{app_id}/snapshots/{from_id}/diff/{to_id}",
    response_model=SnapshotDiffResponse,
)
def diff_snapshots_endpoint(
    app_id: int,
    from_id: int,
    to_id: int,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """Diff two of this application's snapshots (added/removed/changed nodes)."""
    app_row = _get_owned_application(db, app_id, user)

    # Both snapshots must belong to THIS application (else 404 — no leakage).
    def _owned_snapshot(sid: int) -> GraphSnapshot:
        s = (
            db.query(GraphSnapshot)
            .filter(GraphSnapshot.id == sid, GraphSnapshot.application_id == app_row.id)
            .first()
        )
        if not s:
            raise HTTPException(404, "Snapshot not found")
        return s

    _owned_snapshot(from_id)
    _owned_snapshot(to_id)

    from ..intelligence.reconciliation import diff_snapshots as _diff

    a_members = _snapshot_members(db, from_id)
    b_members = _snapshot_members(db, to_id)
    diff = _diff(a_members, b_members)

    return SnapshotDiffResponse(
        application_id=app_row.id,
        from_snapshot_id=from_id,
        to_snapshot_id=to_id,
        diff=diff,
    )
