import re

from app.db import get_db
from app.sample import DEMO_EMAIL, seed_demo_if_missing


def _seed_shared_demo(app):
    with app.app_context():
        db = get_db()
        seed_demo_if_missing(db)
        return db.execute(
            "SELECT c.id FROM companies c JOIN users u ON u.id=c.owner_id WHERE u.email=?",
            (DEMO_EMAIL,),
        ).fetchone()["id"]


def test_capabilities_page_and_home_links_are_bilingual(client, app):
    _seed_shared_demo(app)
    home = client.get("/?lang=sl").get_data(as_text=True)
    assert 'href="/sample-demo"' in home
    assert "Odpri vzorčni demo" in home
    assert home.count('href="/kaj-deluje"') >= 2  # home CTA and site footer
    assert "Kaj deluje danes" in home

    sl = client.get("/kaj-deluje?lang=sl").get_data(as_text=True)
    assert "Deluje danes" in sl
    assert "Danes še ni na voljo" in sl
    assert "samodejni opomniki" in sl.lower()
    assert "CRM" in sl

    en = client.get("/kaj-deluje?lang=en").get_data(as_text=True)
    assert "Works today" in en
    assert "Not available today" in en
    assert "Open the sample demo" in en
    assert "There is no CRM/contact pipeline." in en


def test_capabilities_layout_has_narrow_viewport_rules(client, app):
    from pathlib import Path

    _seed_shared_demo(app)
    response = client.get("/kaj-deluje?lang=sl")
    html = response.get_data(as_text=True)
    css = (Path(__file__).parents[1] / "app/static/css/app.css").read_text()
    assert 'name="viewport" content="width=device-width, initial-scale=1"' in html
    assert ".status-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr));" in css
    assert "@media (max-width: 700px)" in css
    assert ".status-grid { grid-template-columns: minmax(0, 1fr); }" in css
    assert ".hero-cta { display: flex; gap: 12px; justify-content: center; flex-wrap: wrap; }" in css
    assert "body { overflow-x: hidden; }" in css


def test_anonymous_demo_is_read_only_and_action_states_are_per_session(client, app):
    company_id = _seed_shared_demo(app)
    opened = client.get("/sample-demo?lang=sl", follow_redirects=True)
    assert opened.status_code == 200
    assert "Montaža d.o.o." in opened.get_data(as_text=True)
    assert "Vzorčno okolje je samo za branje" in opened.get_data(as_text=True)

    dashboard = opened.get_data(as_text=True)
    assert "2.965 €" in dashboard
    assert "11 odprtih ukrepov" in dashboard

    scan = client.get("/analysis/?lang=sl")
    body = scan.get_data(as_text=True)
    assert scan.status_code == 200
    assert "Dejanska izguba" in body and "550 €" in body
    assert "2.965 €" in body
    assert 'id="queue-risk"' in body
    assert "Kazalniki tveganja" in body and ">16</div>" in body
    assert "Za obračun danes" in body and "11 odprtih ukrepov" in body
    assert re.search(r'id="queue-overdue"[\s\S]*?<span class="action-count">4</span>', body)
    assert re.search(r'id="queue-cold"[\s\S]*?<span class="action-count">2</span>', body)
    assert "Zapadlo za izterjavo: 10.600 €" in body
    assert "Vrednost čakajočih ponudb: 3.650 €" in body

    # Click one action for this browser; it disappears here but does not write to DB.
    action = re.search(r'action="/analysis/actions/([^\"]+)"[^>]*class="action-buttons"', body)
    assert action
    action_id = action.group(1)
    changed = client.post(
        f"/analysis/actions/{action_id}", data={"status": "completed"}, follow_redirects=True
    )
    assert changed.status_code == 200

    with app.app_context():
        db = get_db()
        project = db.execute(
            "SELECT id, name FROM projects WHERE company_id=? ORDER BY id LIMIT 1", (company_id,),
        ).fetchone()
        before_projects = db.execute(
            "SELECT COUNT(*) AS n FROM projects WHERE company_id=?", (company_id,),
        ).fetchone()["n"]
        before_invoices = db.execute(
            """SELECT COUNT(*) AS n, SUM(i.amount) AS amount FROM invoices i
               JOIN projects p ON p.id=i.project_id WHERE p.company_id=?""", (company_id,),
        ).fetchone()
        action_rows = db.execute(
            "SELECT COUNT(*) AS n FROM scanner_actions WHERE company_id=?", (company_id,),
        ).fetchone()["n"]

    # Direct edit/delete POSTs are rejected; the persisted demo remains unchanged.
    edit = client.post(
        f"/dashboard/projects/{project['id']}/edit",
        data={"name": "BROKEN BY VISITOR", "quoted_amount": "1"},
    )
    delete = client.post(
        f"/dashboard/projects/{project['id']}/delete", data={"confirmed": "yes"},
    )
    assert edit.status_code == 403 and delete.status_code == 403

    # A fresh visitor starts with clean action state and the exact shared totals.
    other_visitor = app.test_client()
    next_dashboard = other_visitor.get("/sample-demo?lang=sl", follow_redirects=True).get_data(as_text=True)
    assert "2.965 €" in next_dashboard and "11 odprtih ukrepov" in next_dashboard
    next_scan = other_visitor.get("/analysis/?lang=sl").get_data(as_text=True)
    assert "550 €" in next_scan and "2.965 €" in next_scan
    assert "11 odprtih ukrepov" in next_scan
    assert "Zapadlo za izterjavo: 10.600 €" in next_scan
    assert "Vrednost čakajočih ponudb: 3.650 €" in next_scan

    with app.app_context():
        db = get_db()
        assert db.execute(
            "SELECT COUNT(*) AS n FROM projects WHERE company_id=?", (company_id,),
        ).fetchone()["n"] == before_projects
        after_invoices = db.execute(
            """SELECT COUNT(*) AS n, SUM(i.amount) AS amount FROM invoices i
               JOIN projects p ON p.id=i.project_id WHERE p.company_id=?""", (company_id,),
        ).fetchone()
        assert after_invoices["n"] == before_invoices["n"]
        assert after_invoices["amount"] == before_invoices["amount"]
        assert db.execute(
            "SELECT COUNT(*) AS n FROM scanner_actions WHERE company_id=?", (company_id,),
        ).fetchone()["n"] == action_rows == 0
        assert db.execute("SELECT name FROM projects WHERE id=?", (project["id"],)).fetchone()["name"] == project["name"]
