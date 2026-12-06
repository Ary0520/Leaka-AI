"""Environments and fixtures."""
import logging

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
)
from sqlalchemy.orm import Session

from ..deps import _get_owned_application
from ..database import get_db
from ..auth import (
    get_current_user,
)
from ..models import (
    Environment,
    TestFixture,
)
from ..schemas import (
    EnvironmentOut,
    EnvironmentCreate,
    EnvironmentUpdate,
    TestFixtureOut,
    TestFixtureCreate,
)

logger = logging.getLogger("revguard")

router = APIRouter()


# ── Environments ──
@router.get("/api/applications/{app_id}/environments", response_model=list[EnvironmentOut])
def list_environments(app_id: int, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    _get_owned_application(db, app_id, user)
    return db.query(Environment).filter(Environment.application_id == app_id).all()

@router.post("/api/applications/{app_id}/environments", response_model=EnvironmentOut)
def create_environment(app_id: int, body: EnvironmentCreate, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    _get_owned_application(db, app_id, user)
    env = Environment(application_id=app_id, **body.model_dump())
    db.add(env)
    db.commit()
    db.refresh(env)
    return env

@router.put("/api/applications/{app_id}/environments/{env_id}", response_model=EnvironmentOut)
def update_environment(app_id: int, env_id: int, body: EnvironmentUpdate, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    _get_owned_application(db, app_id, user)
    env = db.query(Environment).filter(Environment.id == env_id, Environment.application_id == app_id).first()
    if not env:
        raise HTTPException(status_code=404, detail="Environment not found")
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(env, field, value)
    db.commit()
    db.refresh(env)
    return env


@router.delete("/api/applications/{app_id}/environments/{env_id}")
def delete_environment(app_id: int, env_id: int, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    _get_owned_application(db, app_id, user)
    env = db.query(Environment).filter(Environment.id == env_id, Environment.application_id == app_id).first()
    if not env:
        raise HTTPException(status_code=404, detail="Environment not found")
    db.delete(env)
    db.commit()
    return {"success": True}


# ── Fixtures ──
@router.get("/api/applications/{app_id}/fixtures", response_model=list[TestFixtureOut])
def list_fixtures(app_id: int, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    _get_owned_application(db, app_id, user)
    return db.query(TestFixture).filter(TestFixture.application_id == app_id).all()

@router.post("/api/applications/{app_id}/fixtures", response_model=TestFixtureOut)
def create_fixture(app_id: int, body: TestFixtureCreate, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    _get_owned_application(db, app_id, user)
    fix = TestFixture(application_id=app_id, **body.model_dump())
    db.add(fix)
    db.commit()
    db.refresh(fix)
    return fix
