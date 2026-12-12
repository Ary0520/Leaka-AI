"""
Leaka demo app: a tiny fake shop to run your first Leaka test against.

Pages: /login, /dashboard (orders), /orders/new (form), /checkout (promo code).
Sign in with demo@leaka.test / demo-password-123.

DELIBERATE BUG: applying the promo code SAVE10 on /checkout ADDS $10 instead of
taking $10 off, so the total shows $110.00 instead of $90.00. That is the failure
Leaka's example test "Checkout: promo code SAVE10 takes $10 off" should catch.

Each sign-in gets its own orders and cart, kept in memory. Not for real use.
"""

import secrets
from html import escape

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

USERNAME = "demo@leaka.test"
PASSWORD = "demo-password-123"
PRICE = 100.00

app = FastAPI(title="Leaka demo app", docs_url=None, redoc_url=None)

SESSIONS: dict[str, dict] = {}
MAX_SESSIONS = 500


def new_session() -> str:
    while len(SESSIONS) >= MAX_SESSIONS:
        SESSIONS.pop(next(iter(SESSIONS)))  # oldest first
    sid = secrets.token_urlsafe(16)
    SESSIONS[sid] = {
        "orders": [
            {"id": 1001, "item": "Starter plan", "qty": 1},
            {"id": 1002, "item": "Extra seat", "qty": 3},
            {"id": 1003, "item": "Support add-on", "qty": 1},
        ],
        "checkout": {"promo": None, "total": PRICE, "placed": False},
    }
    return sid


def page(title: str, body: str, nav: bool = True) -> HTMLResponse:
    links = (
        '<nav><a href="/dashboard">Dashboard</a> <a href="/orders/new">New order</a> '
        '<a href="/checkout">Checkout</a> <a href="/logout">Sign out</a></nav>'
        if nav
        else ""
    )
    return HTMLResponse(
        f"""<!doctype html><html><head><meta charset="utf-8"><title>{escape(title)} - Demo Shop</title>
<style>body{{font-family:system-ui,sans-serif;max-width:640px;margin:2rem auto;padding:0 1rem}}
nav a{{margin-right:1rem}}input,button{{font-size:1rem;padding:.4rem;margin:.2rem 0}}
.error{{color:#b00020}}.ok{{color:#0a7d33}}table{{border-collapse:collapse;width:100%}}
td,th{{border-bottom:1px solid #ddd;padding:.4rem;text-align:left}}</style></head>
<body><h1>Demo Shop</h1>{links}<h2>{escape(title)}</h2>{body}</body></html>"""
    )


def session(request: Request) -> dict | None:
    return SESSIONS.get(request.cookies.get("demo_session", ""))


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/")
def index():
    return RedirectResponse("/login")


@app.get("/login", response_class=HTMLResponse)
def login_page(error: str = ""):
    err = '<p class="error" role="alert">Invalid email or password.</p>' if error else ""
    return page(
        "Sign in",
        f"""{err}<form method="post" action="/login">
<label>Email<br><input name="email" type="email" required></label><br>
<label>Password<br><input name="password" type="password" required></label><br>
<button type="submit">Sign in</button></form>""",
        nav=False,
    )


@app.post("/login")
def login(email: str = Form(""), password: str = Form("")):
    if email == USERNAME and password == PASSWORD:
        resp = RedirectResponse("/dashboard", status_code=303)
        resp.set_cookie("demo_session", new_session(), httponly=True, samesite="lax")
        return resp
    return RedirectResponse("/login?error=1", status_code=303)


@app.get("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie("demo_session")
    return resp


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request):
    state = session(request)
    if state is None:
        return RedirectResponse("/login", status_code=303)
    rows = "".join(
        f"<tr><td>#{o['id']}</td><td>{escape(o['item'])}</td><td>{o['qty']}</td></tr>" for o in state["orders"]
    )
    return page(
        "Dashboard",
        f"<p>Welcome back, {escape(USERNAME)}.</p><p>Open orders: <strong>{len(state["orders"])}</strong></p>"
        f"<table><tr><th>Order</th><th>Item</th><th>Qty</th></tr>{rows}</table>",
    )


@app.get("/orders/new", response_class=HTMLResponse)
def new_order_page(request: Request, created: str = ""):
    state = session(request)
    if state is None:
        return RedirectResponse("/login", status_code=303)
    msg = f'<p class="ok" role="status">Order {escape(created)} created.</p>' if created else ""
    return page(
        "New order",
        f"""{msg}<form method="post" action="/orders/new">
<label>Item<br><input name="item" required></label><br>
<label>Quantity<br><input name="qty" type="number" min="1" value="1" required></label><br>
<button type="submit">Create order</button></form>""",
    )


@app.post("/orders/new")
def create_order(request: Request, item: str = Form(...), qty: int = Form(1)):
    state = session(request)
    if state is None:
        return RedirectResponse("/login", status_code=303)
    order = {"id": max(o["id"] for o in state["orders"]) + 1, "item": item.strip()[:80], "qty": max(qty, 1)}
    state["orders"].append(order)
    return RedirectResponse(f"/orders/new?created=%23{order['id']}", status_code=303)


@app.get("/checkout", response_class=HTMLResponse)
def checkout_page(request: Request):
    state = session(request)
    if state is None:
        return RedirectResponse("/login", status_code=303)
    cart = state["checkout"]
    if cart["placed"]:
        return page("Checkout", f'<p class="ok" role="status">Order placed. Charged ${cart["total"]:.2f}.</p>')
    promo = f'<p class="ok" role="status">Promo {escape(cart["promo"])} applied.</p>' if cart["promo"] else ""
    return page(
        "Checkout",
        f"""<p>Pro plan: ${PRICE:.2f}</p>{promo}
<form method="post" action="/checkout/promo">
<label>Promo code<br><input name="code" placeholder="SAVE10"></label>
<button type="submit">Apply</button></form>
<p>Total: <strong id="total">${cart["total"]:.2f}</strong></p>
<form method="post" action="/checkout/place"><button type="submit">Place order</button></form>""",
    )


@app.post("/checkout/promo")
def apply_promo(request: Request, code: str = Form("")):
    state = session(request)
    if state is None:
        return RedirectResponse("/login", status_code=303)
    if code.strip().upper() == "SAVE10":
        state["checkout"]["promo"] = "SAVE10"
        state["checkout"]["total"] = PRICE + 10.00  # BUG (deliberate): should be PRICE - 10.00
    return RedirectResponse("/checkout", status_code=303)


@app.post("/checkout/place")
def place_order(request: Request):
    state = session(request)
    if state is None:
        return RedirectResponse("/login", status_code=303)
    state["checkout"]["placed"] = True
    return RedirectResponse("/checkout", status_code=303)

