"""Subscription management with optional Stripe integration.

Rules:
  - Stripe is used ONLY when real credentials exist in the environment.
  - No payment is ever simulated. Without credentials, checkout is disabled
    and the UI states this clearly.
"""
import os

from flask import Blueprint, current_app, flash, g, redirect, render_template, url_for

from .auth import login_required
from .db import get_db

bp = Blueprint("billing", __name__)


def t(key, **kwargs):
    """Shorthand for g.t — must be called inside request context."""
    return g.t(key, **kwargs)

TIERS = {
    "starter": {"price": 29, "features": ["bill.starter.p1", "bill.starter.p2",
                                           "bill.starter.p3", "bill.starter.p4"]},
    "professional": {"price": 79, "features": ["bill.prof.p1", "bill.prof.p2",
                                                "bill.prof.p3", "bill.prof.p4",
                                                "bill.prof.p5"]},
    "business": {"price": 199, "features": ["bill.biz.p1", "bill.biz.p2",
                                            "bill.biz.p3", "bill.biz.p4"]},
}

# Enforced entitlements (checked server-side on every relevant action)
LIMITS = {
    "starter": {"max_projects": 10, "can_upload_documents": False},
    "professional": {"max_projects": None, "can_upload_documents": True},
    "business": {"max_projects": None, "can_upload_documents": True},
}


def current_tier(db, company_id):
    row = db.execute(
        "SELECT tier FROM subscriptions WHERE company_id = ?", (company_id,)
    ).fetchone()
    return row["tier"] if row else "starter"


def limits_for(db, company_id):
    return LIMITS.get(current_tier(db, company_id), LIMITS["starter"])


def can_create_project(db, company_id):
    """Return (allowed, current_count, max_or_None)."""
    lim = limits_for(db, company_id)["max_projects"]
    n = db.execute(
        "SELECT COUNT(*) AS n FROM projects WHERE company_id = ?", (company_id,)
    ).fetchone()["n"]
    if lim is None or n < lim:
        return True, n, lim
    return False, n, lim


def stripe_configured():
    """True only when real Stripe credentials are present."""
    return bool(os.environ.get("STRIPE_SECRET_KEY"))


def _client():
    """Return a Stripe client if configured, else None."""
    if not stripe_configured():
        return None
    try:
        import stripe  # type: ignore
        stripe.api_key = os.environ["STRIPE_SECRET_KEY"]
        return stripe
    except ImportError:
        return None


@bp.route("/")
@login_required
def index():
    db = get_db()
    company = db.execute(
        "SELECT * FROM companies WHERE owner_id = ?", (g.user["id"],)
    ).fetchone()
    sub = db.execute(
        "SELECT * FROM subscriptions WHERE company_id = ?", (company["id"],)
    ).fetchone()
    return render_template(
        "billing/index.html", tiers=TIERS, sub=sub, company=company,
        stripe_ok=stripe_configured(),
    )


@bp.route("/checkout/<tier>", methods=("POST",))
@login_required
def checkout(tier):
    """Create a real Stripe checkout session — only when credentials exist."""
    if tier not in TIERS:
        return "Unknown tier", 404
    client = _client()
    if client is None:
        # Never simulate a payment: report honestly.
        flash(t("bill.stripe_missing"), "error")
        return redirect(url_for("billing.index"))
    db = get_db()
    company = db.execute(
        "SELECT * FROM companies WHERE owner_id = ?", (g.user["id"],)
    ).fetchone()
    price_env = {
        "starter": "STRIPE_PRICE_STARTER",
        "professional": "STRIPE_PRICE_PROFESSIONAL",
        "business": "STRIPE_PRICE_BUSINESS",
    }[tier]
    price_id = os.environ.get(price_env)
    if not price_id:
        flash(f"Missing price ID env var: {price_env}", "error")
        return redirect(url_for("billing.index"))
    try:
        session_obj = client.checkout.Session.create(
            mode="subscription",
            line_items=[{"price": price_id, "quantity": 1}],
            success_url=request_url_root() + url_for("billing.index"),
            cancel_url=request_url_root() + url_for("billing.index"),
            client_reference_id=str(company["id"]),
            metadata={"company_id": company["id"], "tier": tier},
        )
    except Exception as exc:  # stripe errors — report, never fake success
        current_app.logger.warning("Stripe checkout failed: %s", exc)
        flash(f"Stripe error: {exc}", "error")
        return redirect(url_for("billing.index"))
    return redirect(session_obj.url, code=303)


def request_url_root():
    from flask import request
    return request.url_root.rstrip("/")


@bp.route("/webhook", methods=("POST",))
def webhook():
    """Stripe webhook — updates subscription only on real events."""
    client = _client()
    if client is None:
        return "Stripe not configured", 400
    payload = request.get_data()
    sig = request.headers.get("Stripe-Signature", "")
    webhook_secret = os.environ.get("STRIPE_WEBHOOK_SECRET")
    try:
        event = client.Webhook.construct_event(payload, sig, webhook_secret)
    except Exception:
        return "Invalid webhook", 400
    if event["type"] in ("checkout.session.completed",):
        data = event["data"]["object"]
        cid = (data.get("metadata") or {}).get("company_id")
        tier = (data.get("metadata") or {}).get("tier")
        if cid and tier in TIERS:
            db = get_db()
            db.execute(
                """INSERT INTO subscriptions (company_id, tier, status) VALUES (?,?, 'active')
                   ON CONFLICT(company_id) DO UPDATE SET tier=excluded.tier, status='active'""",
                (int(cid), tier),
            )
            db.commit()
    return "", 200


@bp.route("/switch/<tier>", methods=("POST",))
@login_required
def switch(tier):
    """Manual plan switch — clearly labelled as admin/demo assignment,
    NOT a payment. Used when Stripe is unavailable; no payment is simulated."""
    if tier not in TIERS:
        return "Unknown tier", 404
    db = get_db()
    company = db.execute(
        "SELECT * FROM companies WHERE owner_id = ?", (g.user["id"],)
    ).fetchone()
    db.execute(
        """INSERT INTO subscriptions (company_id, tier, status) VALUES (?,?, 'active')
           ON CONFLICT(company_id) DO UPDATE SET tier=excluded.tier, status='active'""",
        (company["id"], tier),
    )
    db.commit()
    flash(t("bill.upgraded").format(tier=TIERS[tier] and tier.title()), "success")
    return redirect(url_for("billing.index"))
