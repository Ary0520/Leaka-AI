"""Memory transparency."""
import logging
from typing import Optional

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
    MemoryItem,
)
from ..schemas import (
    MemoryItemOut,
    MemoryListResponse,
)

logger = logging.getLogger("revguard")

router = APIRouter()


# ===========================================================================
# MEMORY TRANSPARENCY (Layer 3) — "what Leaka knows about this app" (R5.10).
# Owner-scoped, paginated. Memory holds learned knowledge (locators, timings,
# outcomes, fingerprints) — never secrets — but we expose only the safe fields.
# ===========================================================================


@router.get("/api/applications/{app_id}/memory", response_model=MemoryListResponse)
def get_application_memory(
    app_id: int,
    kind: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    """
    Paginated, owner-scoped view of an application's learned Memory. Filterable
    by kind (locator|timing|auth_pattern|outcome|fingerprint).
    """
    app_row = _get_owned_application(db, app_id, user)
    limit = max(1, min(limit, 500))

    q = db.query(MemoryItem).filter(MemoryItem.application_id == app_row.id)
    if kind:
        q = q.filter(MemoryItem.kind == kind)
    total = q.count()
    rows = q.order_by(MemoryItem.id.desc()).offset(skip).limit(limit).all()

    items: list[MemoryItemOut] = []
    for r in rows:
        items.append(MemoryItemOut(
            id=r.id,
            kind=r.kind,
            node_id=r.node_id,
            payload=_parse_json_field(r.payload, default={}) or {},
            version=r.version or 1,
            provenance=_parse_json_field(r.provenance),
            created_at=r.created_at,
        ))

    return MemoryListResponse(
        application_id=app_row.id,
        items=items,
        total=total,
        skip=skip,
        limit=limit,
    )
