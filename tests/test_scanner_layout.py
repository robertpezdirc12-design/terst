import re

from app.db import get_db
from app.engine import run_scan


def _first_unbilled_finding(client):
    with client.application.app_context():
        db = get_db()
        company_id = db.execute(
            "SELECT c.id FROM companies c JOIN users u ON u.id=c.owner_id WHERE u.email=?",
            ("t@t.si",),
        ).fetchone()["id"]
        return next(f for f in run_scan(db, company_id) if f.impact == "unbilled")


def test_action_status_redirects_back_to_its_queue(seeded_client):
    finding = _first_unbilled_finding(seeded_client)
    response = seeded_client.post(
        f"/analysis/actions/{finding.id}", data={"status": "completed"}
    )
    assert response.status_code == 302
    assert response.location.endswith("#queue-unbilled")


def test_scanner_labels_full_scan_total_and_stacks_queues_at_tablet_width(seeded_client):
    body = seeded_client.get("/analysis/?lang=sl").get_data(as_text=True)
    assert "Neobračunano skupaj (celotno skeniranje)" in body
    assert 'id="queue-actual_loss"' in body
    assert 'id="queue-unbilled"' in body
    assert 'id="queue-risk"' in body

    with open("app/static/css/app.css", encoding="utf-8") as css_file:
        css = css_file.read()
    assert re.search(
        r"@media \(max-width: 1200px\)\s*\{\s*\.action-queues\s*\{\s*grid-template-columns:\s*1fr;\s*\}",
        css,
    )
