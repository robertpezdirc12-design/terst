from app.db import get_db
from app.engine import run_scan


def _company_id(client):
    with client.application.app_context():
        db = get_db()
        return db.execute(
            "SELECT c.id FROM companies c JOIN users u ON u.id=c.owner_id WHERE u.email=?",
            ("t@t.si",),
        ).fetchone()["id"]


def test_today_billing_card_tracks_open_unbilled_actions_and_reopen(seeded_client):
    company_id = _company_id(seeded_client)
    with seeded_client.application.app_context():
        findings = run_scan(get_db(), company_id)
    target = next(f for f in findings if f.impact == "unbilled" and f.amount == 480)

    scanner = seeded_client.get("/analysis/?lang=sl")
    body = scanner.get_data(as_text=True)
    assert "Za obračun danes" in body
    assert "2.965 €" in body
    assert "11 odprtih ukrepov" in body
    assert "približno" in body
    assert "Neobračunano" in body
    assert "Nezaračunano" not in body
    assert "Dejanska izguba zaključenih projektov" in body
    assert "550 €" in body
    assert "Kazalniki tveganja <span class=\"action-count\">16</span>" in body

    completed = seeded_client.post(
        f"/analysis/actions/{target.id}", data={"status": "completed"},
        follow_redirects=True,
    )
    assert completed.status_code == 200
    body = completed.get_data(as_text=True)
    assert "2.485 €" in body
    assert "10 odprtih ukrepov" in body
    assert "480 €" in body
    assert f'id="action-{target.id}"' in body

    refreshed = seeded_client.get("/analysis/").get_data(as_text=True)
    assert "2.485 €" in refreshed
    assert "10 odprtih ukrepov" in refreshed
    dashboard_after_done = seeded_client.get("/dashboard/").get_data(as_text=True)
    assert "2.485 €" in dashboard_after_done
    assert "10 odprtih ukrepov" in dashboard_after_done

    reopened = seeded_client.post(
        f"/analysis/actions/{target.id}", data={"status": "open"},
        follow_redirects=True,
    )
    assert reopened.status_code == 200
    assert "2.965 €" in reopened.get_data(as_text=True)
    assert "11 odprtih ukrepov" in reopened.get_data(as_text=True)
    dashboard_after_reopen = seeded_client.get("/dashboard/").get_data(as_text=True)
    assert "2.965 €" in dashboard_after_reopen
    assert "11 odprtih ukrepov" in dashboard_after_reopen


def test_dashboard_shows_open_billing_total_and_links_to_scanner(seeded_client):
    response = seeded_client.get("/dashboard/?lang=sl")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Za obračun danes" in body
    assert "2.965 €" in body
    assert "11 odprtih ukrepov" in body
    assert 'class="card billing-summary mt" href="/analysis/"' in body


def test_action_history_includes_category_amount_and_risk_amount_stays_separate(seeded_client):
    company_id = _company_id(seeded_client)
    with seeded_client.application.app_context():
        findings = run_scan(get_db(), company_id)
    risk = next(f for f in findings if f.impact == "risk" and f.amount > 0)
    seeded_client.get("/analysis/?lang=sl")
    response = seeded_client.post(
        f"/analysis/actions/{risk.id}?lang=sl", data={"status": "skipped"},
        follow_redirects=True,
    )
    body = response.get_data(as_text=True)
    assert "Kazalniki tveganja · Znesek ugotovitve:" in body
    assert f"{risk.amount:,.0f} €" in body or f"{risk.amount:,.0f}".replace(",", ".") in body
    assert "2.965 €" in body
