"""Demo seed."""
import logging

from fastapi import (
    APIRouter,
    Depends,
)
from sqlalchemy.orm import Session

from ..database import get_db
from ..auth import (
    get_current_user,
)
from ..models import (
    TestCase,
)

logger = logging.getLogger("revguard")

router = APIRouter()


# ---------------------------------------------------------------------------
# Demo seed — pre-populate example test cases for investor demos
# ---------------------------------------------------------------------------
@router.post("/api/demo/sample-app", status_code=201)
def seed_sample_app_endpoint(db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    """
    Idempotent per-user: creates the bundled sample app (application, environment with
    the demo credentials, three example tests) for the caller. See app/demo_seed.py.
    """
    from ..demo_seed import seed_sample_app
    return seed_sample_app(db, user["sub"])


@router.post("/api/demo/seed", status_code=201)
def seed_demo_data(db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    """
    Idempotent per-user: creates example test cases for the calling user if they
    have none yet. Auth-required and owner-scoped so demo data belongs to the
    user who seeded it (not shared globally). Safe to call multiple times.
    """
    owner = user["sub"]
    existing = db.query(TestCase).filter(TestCase.owner_id == owner).count()
    if existing > 0:
        return {"message": f"Already seeded ({existing} cases exist)", "created": 0}

    demos = [
        TestCase(
            owner_id=owner,
            name="Checkout flow — add to cart",
            prompt=(
                "Go to the target URL (saucedemo.com). Log in with username "
                "'standard_user' and password 'secret_sauce'. Add the first product "
                "to the cart. Open the cart and verify the product appears with the "
                "correct name and price."
            ),
            target_url="https://www.saucedemo.com",
            success_criteria="Product is in the cart with a visible name and price.",
        ),
        TestCase(
            owner_id=owner,
            name="Checkout flow — complete order",
            prompt=(
                "Go to the target URL (saucedemo.com). Log in with username "
                "'standard_user' and password 'secret_sauce'. Add any product to the "
                "cart, proceed through checkout with first name 'Test', last name "
                "'User', zip '12345', and complete the order. Verify the order "
                "confirmation message appears."
            ),
            target_url="https://www.saucedemo.com",
            success_criteria="Order confirmation ('Thank you for your order') is shown.",
        ),
        TestCase(
            owner_id=owner,
            name="Login — invalid credentials rejected",
            prompt=(
                "Go to the target URL (saucedemo.com). Attempt to log in with "
                "username 'locked_out_user' and password 'secret_sauce'. "
                "Verify that an error message is shown and login is blocked."
            ),
            target_url="https://www.saucedemo.com",
            success_criteria="An error message is displayed and the user is not logged in.",
        ),
    ]

    for tc in demos:
        db.add(tc)
    db.commit()

    return {"message": "Demo data seeded successfully", "created": len(demos)}
