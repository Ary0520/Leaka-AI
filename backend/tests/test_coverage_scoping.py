"""
Coverage must be scoped to the application: a test that belongs to another
application (same owner) must not count toward this application's coverage.
Also: concurrent verdict upserts must be idempotent (no UNIQUE violation).
"""

from __future__ import annotations

import uuid

from app.database import SessionLocal, engine, Base
from app.models import (
    Application, Environment, GraphNode, CoverageVerdict, CoverageLink, TestCase,
)
from app import graph_worker as G
from app.intelligence import coverage as COV

Base.metadata.create_all(bind=engine)


def _mk_app(db, owner, name, base_url, canonical="k1"):
    a = Application(owner_id=owner, name=name, base_url=base_url)
    db.add(a); db.flush()
    n = GraphNode(owner_id=owner, application_id=a.id, canonical_key=f"{canonical}-{uuid.uuid4().hex[:6]}",
                  node_type="page", label="Checkout", url_pattern="/checkout", status="active")
    db.add(n); db.flush()
    return a, n


def _cleanup(owner):
    db = SessionLocal()
    try:
        ids = [a.id for a in db.query(Application).filter(Application.owner_id == owner)]
        if ids:
            db.query(CoverageLink).filter(CoverageLink.application_id.in_(ids)).delete(synchronize_session=False)
            db.query(CoverageVerdict).filter(CoverageVerdict.application_id.in_(ids)).delete(synchronize_session=False)
            db.query(TestCase).filter(TestCase.owner_id == owner).delete(synchronize_session=False)
            db.query(Environment).filter(Environment.application_id.in_(ids)).delete(synchronize_session=False)
            db.query(GraphNode).filter(GraphNode.application_id.in_(ids)).delete(synchronize_session=False)
            db.query(Application).filter(Application.id.in_(ids)).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def test_candidate_tests_are_scoped_to_the_application():
    owner = f"COVSCOPE_{uuid.uuid4().hex[:8]}"
    db = SessionLocal()
    try:
        a, _ = _mk_app(db, owner, "A", "https://a.example.com")
        b, _ = _mk_app(db, owner, "B", "https://b.example.com")
        env_a = Environment(application_id=a.id, name="stg", base_url="https://stg.a.example.com")
        db.add(env_a); db.flush()

        t_host = TestCase(owner_id=owner, name="by host", prompt="p", target_url="https://a.example.com/checkout")
        t_env = TestCase(owner_id=owner, name="by env", prompt="p", environment_id=env_a.id)
        t_env_host = TestCase(owner_id=owner, name="by env host", prompt="p", target_url="https://stg.a.example.com/x")
        t_link = TestCase(owner_id=owner, name="by link", prompt="p")
        t_other = TestCase(owner_id=owner, name="other app", prompt="p", target_url="https://b.example.com/checkout")
        t_none = TestCase(owner_id=owner, name="unrelated", prompt="p")
        db.add_all([t_host, t_env, t_env_host, t_link, t_other, t_none]); db.flush()
        node_a = db.query(GraphNode).filter(GraphNode.application_id == a.id).first()
        db.add(CoverageLink(owner_id=owner, application_id=a.id, node_id=node_a.id,
                            test_case_id=t_link.id, source="generated"))
        db.commit()

        got = {t.name for t in G._candidate_tests(db, a, owner)}
        assert got == {"by host", "by env", "by env host", "by link"}
        got_b = {t.name for t in G._candidate_tests(db, b, owner)}
        assert got_b == {"other app"}
    finally:
        db.close()
        _cleanup(owner)


def test_other_applications_test_does_not_cover_this_application():
    owner = f"COVSCOPE_{uuid.uuid4().hex[:8]}"
    db = SessionLocal()
    try:
        a, node_a = _mk_app(db, owner, "A", "https://a.example.com")
        db.add(TestCase(owner_id=owner, name="belongs to B", prompt="Complete checkout",
                        target_url="https://b.example.com/checkout"))
        db.commit()
        app_id, node_id = a.id, node_a.id
    finally:
        db.close()
    try:
        out = G.recompute_coverage.run(app_id, "test")
        assert out["status"] == "completed"
        db = SessionLocal()
        try:
            v = db.query(CoverageVerdict).filter(CoverageVerdict.node_id == node_id).one()
            assert v.state == "uncovered"
        finally:
            db.close()
    finally:
        _cleanup(owner)


def test_upsert_verdict_survives_concurrent_insert(monkeypatch):
    """Simulate the race: the row appears between our lookup and our insert."""
    owner = f"COVSCOPE_{uuid.uuid4().hex[:8]}"
    db = SessionLocal()
    try:
        a, n = _mk_app(db, owner, "A", "https://a.example.com")
        db.add(CoverageVerdict(owner_id=owner, application_id=a.id, node_id=n.id,
                               state="uncovered", confidence_milli=0, evidence="[]"))
        db.commit()
        real = G._find_verdict
        calls = {"n": 0}

        def stale_first(db_, app_id, node_id):
            calls["n"] += 1
            return None if calls["n"] == 1 else real(db_, app_id, node_id)

        monkeypatch.setattr(G, "_find_verdict", stale_first)
        verdict = COV.CoverageVerdict(node_id=n.id, state="covered", confidence=0.9, evidence=())
        G._upsert_verdict(db, owner, a.id, verdict)
        db.commit()
        rows = db.query(CoverageVerdict).filter(CoverageVerdict.node_id == n.id).all()
        assert len(rows) == 1 and rows[0].state == "covered"
    finally:
        db.close()
        _cleanup(owner)
