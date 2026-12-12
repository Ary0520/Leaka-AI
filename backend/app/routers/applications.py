"""Applications CRUD."""
import logging
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    status,
)
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..deps import _get_owned_application
from ..database import Base, get_db
from ..auth import (
    get_current_user,
)
from ..access import (
    assert_workspace_member,
)
from ..models import (
    Application,
)
from ..schemas import (
    ApplicationCreate,
    ApplicationOut,
    ApplicationUpdate,
)

logger = logging.getLogger("revguard")

router = APIRouter()


# ---------------------------------------------------------------------------
# Application Intelligence (Explore Mode)
# ---------------------------------------------------------------------------
@router.post("/api/applications", response_model=ApplicationOut)
def create_application(
    body: ApplicationCreate,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    assert_workspace_member(db, body.workspace_id, user)
    app_row = Application(
        owner_id=user["sub"],
        workspace_id=body.workspace_id,
        name=body.name,
        base_url=body.base_url,
        description=body.description,
        login_hint=body.login_hint,
        openapi_spec=body.openapi_spec,
    )
    db.add(app_row)
    db.commit()
    db.refresh(app_row)
    return app_row



@router.get("/api/applications", response_model=list[ApplicationOut])
def list_applications(
    skip: int = 0,
    limit: int = 100,
    workspace_id: Optional[int] = None,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    if workspace_id:
        from ..models import WorkspaceMember
        # Verify user is in workspace
        member = db.query(WorkspaceMember).filter(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user["sub"]
        ).first()
        if not member:
            return []
            
        return (
            db.query(Application)
            .filter(Application.workspace_id == workspace_id)
            .order_by(Application.created_at.desc())
            .offset(skip).limit(limit).all()
        )
    else:
        # Legacy fallback: only show unassigned (personal) apps where user is owner
        return (
            db.query(Application)
            .filter(Application.owner_id == user["sub"], Application.workspace_id == None)
            .order_by(Application.created_at.desc())
            .offset(skip).limit(limit).all()
        )


@router.get("/api/applications/{app_id}", response_model=ApplicationOut)
def get_application(app_id: int, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    return _get_owned_application(db, app_id, user)


@router.put("/api/applications/{app_id}", response_model=ApplicationOut)
def update_application(
    app_id: int,
    body: ApplicationUpdate,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
):
    app_row = _get_owned_application(db, app_id, user)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(app_row, field, value)
    db.commit()
    db.refresh(app_row)
    return app_row


@router.delete("/api/applications/{app_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_application(app_id: int, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    _get_owned_application(db, app_id, user)
    _purge_application(db, app_id)
    db.commit()
    return None


def _purge_application(db: Session, app_id: int) -> None:
    """Delete an application with everything Leaka learned about it (map, snapshots,
    coverage, memory, repo link), children first so no foreign key blocks it.
    Tests and runs are the user's own work: they stay, without the deleted environment.
    """
    owned = {t for t in Base.metadata.tables.values() if "application_id" in t.c}
    for table in reversed(Base.metadata.sorted_tables):
        if table in owned:
            db.execute(delete(table).where(table.c.application_id == app_id))
            continue
        for column in table.c:
            for fk in column.foreign_keys:
                parent = fk.column.table
                if parent not in owned:
                    continue
                gone = column.in_(select(fk.column).where(parent.c.application_id == app_id))
                if column.nullable:
                    db.execute(update(table).where(gone).values({column.name: None}))
                else:
                    db.execute(delete(table).where(gone))
    db.execute(delete(Application).where(Application.id == app_id))
