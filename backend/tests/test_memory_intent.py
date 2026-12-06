"""
Self-healing regression: retrieve(query=intent, k=1) must return the locator
that matches the intent, not merely the newest one for the node.

Runs on the default SQLite (no embedder): ranking falls back to lexical overlap.
"""

from __future__ import annotations

import uuid

from app.database import SessionLocal, engine, Base
from app.models import Application, GraphNode, MemoryItem, MemoryWriteQueue
from app import memory as MEM

Base.metadata.create_all(bind=engine)


def test_retrieve_ranks_by_intent_not_recency():
    owner = f"MEMINT_{uuid.uuid4().hex[:8]}"
    db = SessionLocal()
    try:
        app_row = Application(owner_id=owner, name="MemInt", base_url="https://s.com")
        db.add(app_row); db.flush()
        node = GraphNode(owner_id=owner, application_id=app_row.id,
                         canonical_key=uuid.uuid4().hex[:16], node_type="page",
                         label="Checkout", status="active")
        db.add(node); db.commit()
        app_id, node_id = app_row.id, node.id

        for payload in (
            {"element_text": "Submit order", "selector": "#submit"},
            {"element_text": "Cancel", "selector": "#cancel"},   # newest
        ):
            r = MEM.write(db, MEM.MemoryWrite(
                application_id=app_id, kind="locator", owner_id=owner,
                node_id=node_id, payload=payload))
            assert r["status"] == "written"

        got = MEM.retrieve(db, app_id, owner_id=owner, node_id=node_id,
                           kind="locator", query="submit the order", k=1)
        assert [g.payload["selector"] for g in got] == ["#submit"]

        # Without a query the newest item still wins (unchanged behaviour).
        got = MEM.retrieve(db, app_id, owner_id=owner, node_id=node_id,
                           kind="locator", k=1)
        assert got[0].payload["selector"] == "#cancel"
    finally:
        db.query(MemoryItem).filter(MemoryItem.application_id == app_id).delete()
        db.query(MemoryWriteQueue).filter(MemoryWriteQueue.application_id == app_id).delete()
        db.query(GraphNode).filter(GraphNode.application_id == app_id).delete()
        db.query(Application).filter(Application.id == app_id).delete()
        db.commit()
        db.close()
