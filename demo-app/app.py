"""
Leaka demo app: a tiny fake shop to run your first Leaka test against.

Pages: /login, /dashboard (orders), /orders/new (form), /checkout (promo code).
Sign in with demo@leaka.test / demo-password-123.

DELIBERATE BUG: applying the promo code SAVE10 on /checkout ADDS $10 instead of
taking $10 off, so the total shows $110.00 instead of $90.00. That is the failure
Leaka's example test "Checkout: promo code SAVE10 takes $10 off" should catch.

State lives in memory and resets when the container restarts. Not for real use.
"""

from html import escape

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

USERNAME = "demo@leaka.test"
PASSWORD = "demo-password-123"
PRICE = 100.00

app = FastAPI(title="Leaka demo app", docs_url=None, redoc_url=None)

ORDERS: list[dict] = [
    {"id": 1001, "item": "Starter plan", "qty": 1},
    {"id": 1002, "item": "Extra seat", "qty": 3},
    {"id": 1003, "item": "Support add-on", "qty": 1},
]
CHECKOUT = {"promo": None, "total": PRICE, "placed": False}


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


def signed_in(request: Request) -> bool:
    return request.cookies.get("demo_session") == "ok"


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
        resp.set_cookie("demo_session", "ok", httponly=True, samesite="lax")
        return resp
    return RedirectResponse("/login?error=1", status_code=303)


@app.get("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie("demo_session")
    return resp


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request):
    if not signed_in(request):
        return RedirectResponse("/login", status_code=303)
    rows = "".join(
        f"<tr><td>#{o['id']}</td><td>{escape(o['item'])}</td><td>{o['qty']}</td></tr>" for o in ORDERS
    )
    return page(
        "Dashboard",
        f"<p>Welcome back, {escape(USERNAME)}.</p><p>Open orders: <strong>{len(ORDERS)}</strong></p>"
        f"<table><tr><th>Order</th><th>Item</th><th>Qty</th></tr>{rows}</table>",
    )


@app.get("/orders/new", response_class=HTMLResponse)
def new_order_page(request: Request, created: str = ""):
    if not signed_in(request):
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
    if not signed_in(request):
        return RedirectResponse("/login", status_code=303)
    order = {"id": max(o["id"] for o in ORDERS) + 1, "item": item.strip()[:80], "qty": max(qty, 1)}
    ORDERS.append(order)
    return RedirectResponse(f"/orders/new?created=%23{order['id']}", status_code=303)


@app.get("/checkout", response_class=HTMLResponse)
def checkout_page(request: Request):
    if not signed_in(request):
        return RedirectResponse("/login", status_code=303)
    if CHECKOUT["placed"]:
        return page("Checkout", f'<p class="ok" role="status">Order placed. Charged ${CHECKOUT["total"]:.2f}.</p>')
    promo = f'<p class="ok" role="status">Promo {escape(CHECKOUT["promo"])} applied.</p>' if CHECKOUT["promo"] else ""
    return page(
        "Checkout",
        f"""<p>Pro plan: ${PRICE:.2f}</p>{promo}
<form method="post" action="/checkout/promo">
<label>Promo code<br><input name="code" placeholder="SAVE10"></label>
<button type="submit">Apply</button></form>
<p>Total: <strong id="total">${CHECKOUT["total"]:.2f}</strong></p>
<form method="post" action="/checkout/place"><button type="submit">Place order</button></form>""",
    )


@app.post("/checkout/promo")
def apply_promo(request: Request, code: str = Form("")):
    if not signed_in(request):
        return RedirectResponse("/login", status_code=303)
    if code.strip().upper() == "SAVE10":
        CHECKOUT["promo"] = "SAVE10"
        CHECKOUT["total"] = PRICE + 10.00  # BUG (deliberate): should be PRICE - 10.00
    return RedirectResponse("/checkout", status_code=303)


@app.post("/checkout/place")
def place_order(request: Request):
    if not signed_in(request):
        return RedirectResponse("/login", status_code=303)
    CHECKOUT["placed"] = True
    return RedirectResponse("/checkout", status_code=303)


@app.post("/reset")
def reset():
    """Reset checkout state (handy between runs)."""
    CHECKOUT.update(promo=None, total=PRICE, placed=False)
    ORDERS[:] = ORDERS[:3]
    return {"status": "reset"}
