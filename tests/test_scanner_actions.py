from app.db import get_db
from app.engine import run_scan


def _company_id(client):
    with client.application.app_context():
        db = get_db()
        return db.execute(
            "SELECT c.id FROM companies c JOIN users u ON u.id=c.owner_id WHERE u.email=?",
            ("t@t.si",),
        ).fetchone()["id"]


def test_scanner_has_separate_action_queues_and_project_links(seeded_client):
    response = seeded_client.get("/analysis/?lang=sl")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Dejanska izguba" in body
    assert "Neobračunano" in body
    assert "Nezaračunano" not in body
    assert "Kazalniki tveganja" in body
    assert "Ukrepi so razdeljeni po vrsti vpliva" in body
    assert "550 €" in body
    assert "2.965 €" in body
    assert "Kazalniki tveganja <span class=\"action-count\">16</span>" in body

    company_id = _company_id(seeded_client)
    with seeded_client.application.app_context():
        findings = run_scan(get_db(), company_id)
    target = next(f for f in findings if f.impact == "unbilled" and f.project_id)
    section = "materials" if target.category == "materials" else "invoices"
    assert f'href="/dashboard/projects/{target.project_id}#{section}"' in body


def test_action_status_persists_and_completed_item_moves_to_history(seeded_client):
    company_id = _company_id(seeded_client)
    with seeded_client.application.app_context():
        findings = run_scan(get_db(), company_id)
    finding = next(f for f in findings if f.impact == "unbilled" and f.project_id)

    before = seeded_client.get("/analysis/?lang=sl").get_data(as_text=True)
    assert f'id="action-{finding.id}"' in before
    response = seeded_client.post(
        f"/analysis/actions/{finding.id}", data={"status": "completed"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert f'<article class="action-item" id="action-{finding.id}"' not in body
    assert "Zgodovina ukrepov" in body
    assert f'<div class="history-row" id="action-{finding.id}"' in body
    assert "Opravljeno" in body

    refreshed = seeded_client.get("/analysis/").get_data(as_text=True)
    assert f'<article class="action-item" id="action-{finding.id}"' not in refreshed
    assert f'<div class="history-row" id="action-{finding.id}"' in refreshed
    assert "Zgodovina ukrepov" in refreshed

    with seeded_client.application.app_context():
        db = get_db()
        status = db.execute(
            "SELECT status FROM scanner_actions WHERE company_id=? AND finding_id=?",
            (company_id, finding.id),
        ).fetchone()["status"]
        after = run_scan(db, company_id)
    assert status == "completed"
    assert sum(f.amount for f in after if f.impact == "actual_loss") == sum(
        f.amount for f in findings if f.impact == "actual_loss"
    )
    assert sum(f.amount for f in after if f.impact == "unbilled") == sum(
        f.amount for f in findings if f.impact == "unbilled"
    )
    assert sum(1 for f in after if f.impact == "risk") == sum(
        1 for f in findings if f.impact == "risk"
    )


def test_action_endpoint_rejects_unknown_or_invalid_actions(seeded_client):
    assert seeded_client.post(
        "/analysis/actions/not-a-real-finding", data={"status": "completed"}
    ).status_code == 404
    assert seeded_client.post(
        "/analysis/actions/unbilled-1", data={"status": "invented"}
    ).status_code == 400
