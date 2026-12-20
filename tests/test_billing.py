"""Billing safety: plans only change from signed Stripe subscription events."""

from app.billing import current_tier
from app.db import get_db


class FakeStripe:
    class Webhook:
        event = None

        @classmethod
        def construct_event(cls, payload, signature, secret):
            assert payload == b"stripe-event"
            assert signature == "valid-signature"
            assert secret == "whsec-test"
            return cls.event


def _event(event_type, status, company_id, tier):
    return {
        "type": event_type,
        "data": {"object": {
            "status": status,
            "metadata": {"company_id": str(company_id), "tier": tier},
        }},
    }


def test_signed_subscription_events_control_entitlements(auth, client, app, monkeypatch):
    auth()
    with app.app_context():
        db = get_db()
        company_id = db.execute("SELECT id FROM companies").fetchone()["id"]
        assert current_tier(db, company_id) == "starter"

    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec-test")
    monkeypatch.setattr("app.billing._client", lambda: FakeStripe)
    FakeStripe.Webhook.event = _event(
        "customer.subscription.created", "active", company_id, "professional"
    )
    response = client.post("/billing/webhook", data=b"stripe-event", headers={
        "Stripe-Signature": "valid-signature",
    })
    assert response.status_code == 200
    with app.app_context():
        db = get_db()
        assert current_tier(db, company_id) == "professional"

    FakeStripe.Webhook.event = _event(
        "customer.subscription.deleted", "canceled", company_id, "professional"
    )
    response = client.post("/billing/webhook", data=b"stripe-event", headers={
        "Stripe-Signature": "valid-signature",
    })
    assert response.status_code == 200
    with app.app_context():
        db = get_db()
        assert current_tier(db, company_id) == "starter"


def test_subscription_webhook_rejects_untrusted_metadata(auth, client, app, monkeypatch):
    auth()
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec-test")
    monkeypatch.setattr("app.billing._client", lambda: FakeStripe)
    FakeStripe.Webhook.event = _event(
        "customer.subscription.created", "active", 999999, "business"
    )
    response = client.post("/billing/webhook", data=b"stripe-event", headers={
        "Stripe-Signature": "valid-signature",
    })
    assert response.status_code >= 400
