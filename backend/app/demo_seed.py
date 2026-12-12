"""
Optional first-run seed: the bundled sample app ("Demo Shop", the `demo-app` compose
service) with its demo credentials and three example tests, one of which fails on a
deliberate bug so you can see Leaka's failure evidence straight away.

Runs automatically at API startup in local auth mode when LEAKA_SEED_DEMO=true
(compose default), or on demand via POST /api/demo/sample-app. Idempotent per owner.
The demo app lives at LEAKA_DEMO_APP_URL (default http://demo-app:8080); compose also
lists that host in LEAKA_SSRF_ALLOW_HOSTS so the private-address guard lets it through.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from sqlalchemy.orm import Session

from .models import Application, Environment, TestCase, TestSuite

logger = logging.getLogger("revguard.demo_seed")

DEMO_APP_NAME = "Demo Shop (sample app)"
DEMO_EMAIL = "demo@leaka.test"
DEMO_PASSWORD = "demo-password-123"  # public, for the throwaway demo container only


def demo_app_url() -> str:
    return os.getenv("LEAKA_DEMO_APP_URL", "http://demo-app:8080").strip().rstrip("/")


def seed_sample_app(db: Session, owner_id: str) -> dict[str, Any]:
    existing = (
        db.query(Application)
        .filter(Application.owner_id == owner_id, Application.name == DEMO_APP_NAME)
        .first()
    )
    if existing:
        return {"message": "Sample app already seeded", "created": 0, "application_id": existing.id}

    url = demo_app_url()
    app_row = Application(
        owner_id=owner_id,
        name=DEMO_APP_NAME,
        base_url=url,
        description="Bundled demo shop with a login, a dashboard, an order form and a checkout with a deliberate promo-code bug.",
        login_hint=f"Sign in at /login with {DEMO_EMAIL} / {DEMO_PASSWORD}",
    )
    db.add(app_row)
    db.flush()
    env = Environment(
        application_id=app_row.id,
        name="Demo",
        base_url=url,
        variables=json.dumps({"email": DEMO_EMAIL, "password": DEMO_PASSWORD}),
    )
    suite = TestSuite(owner_id=owner_id, name="Demo Shop smoke tests")
    db.add_all([env, suite])
    db.flush()

    cases = [
        (
            "Sign in and see the dashboard",
            f"Open {url}/login. Sign in with the email and password from the environment variables. "
            "Verify the dashboard shows 'Welcome back' and that 3 open orders are listed.",
            "Dashboard is visible with the text 'Welcome back' and 'Open orders: 3'.",
        ),
        (
            "Create a new order",
            f"Open {url}/login and sign in with the environment credentials. Go to New order, "
            "create an order for item 'Test widget' with quantity 2, then open the Dashboard "
            "and verify 'Test widget' appears in the orders table.",
            "The order 'Test widget' with quantity 2 is listed on the dashboard.",
        ),
        (
            # Fails on purpose: the demo app has a bug (see demo-app/app.py). The prompt must
            # not say so, or the agent would be repeating the answer instead of finding it.
            "Checkout: promo code SAVE10 takes $10 off",
            f"Open {url}/login and sign in with the environment credentials. Go to Checkout. "
            "The Pro plan costs $100.00. Enter the promo code SAVE10 and click Apply. "
            "Verify the total is $90.00. Do not place the order.",
            "After applying SAVE10 the total shown is $90.00.",
        ),
    ]
    for name, prompt, criteria in cases:
        db.add(
            TestCase(
                owner_id=owner_id,
                suite_id=suite.id,
                environment_id=env.id,
                name=name,
                prompt=prompt,
                success_criteria=criteria,
                target_url=url,
            )
        )
    db.commit()
    logger.info("Seeded the sample app (application id %s)", app_row.id)
    return {"message": "Sample app seeded", "created": len(cases), "application_id": app_row.id}


def maybe_seed_on_startup() -> None:
    """Seed for the local user when LEAKA_SEED_DEMO=true. Never blocks startup."""
    if os.getenv("LEAKA_SEED_DEMO", "").strip().lower() not in ("1", "true", "yes"):
        return
    from .auth import LOCAL_USER_ID, is_local_mode
    from .database import SessionLocal

    if not is_local_mode():
        logger.warning("LEAKA_SEED_DEMO is set but auth is not local: sign in and use POST /api/demo/sample-app.")
        return
    db = SessionLocal()
    try:
        seed_sample_app(db, LOCAL_USER_ID)
    except Exception:
        logger.exception("Demo seed failed (API startup continues)")
        db.rollback()
    finally:
        db.close()
