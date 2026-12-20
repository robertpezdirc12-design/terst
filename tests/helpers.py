"""Test-only helpers for setting subscription entitlements without a public bypass."""
from app.db import get_db


def assign_plan(app, email, tier):
    assert tier in {"starter", "professional", "business"}
    with app.app_context():
        db = get_db()
        company = db.execute(
            "SELECT c.id FROM companies c JOIN users u ON u.id=c.owner_id "
            "WHERE u.email=?", (email,),
        ).fetchone()
        assert company is not None
        db.execute(
            "INSERT INTO subscriptions (company_id,tier,status) VALUES (?,?, 'active') "
            "ON CONFLICT(company_id) DO UPDATE SET tier=excluded.tier,status='active'",
            (company["id"], tier),
        )
        db.commit()
