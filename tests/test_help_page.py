from pathlib import Path

from app.db import get_db
from app.sample import DEMO_EMAIL, seed_demo_if_missing


def _seed_demo(app):
    with app.app_context():
        db = get_db()
        seed_demo_if_missing(db)
        return db.execute(
            "SELECT c.id FROM companies c JOIN users u ON u.id=c.owner_id WHERE u.email=?",
            (DEMO_EMAIL,),
        ).fetchone()["id"]


def test_demo_navigation_help_sections_and_scanner_deep_link(client, app):
    _seed_demo(app)
    dashboard = client.get("/sample-demo?lang=sl", follow_redirects=True)
    assert dashboard.status_code == 200
    dashboard_html = dashboard.get_data(as_text=True)
    assert 'href="/dashboard/pomoc"' in dashboard_html
    assert "Pomoč" in dashboard_html

    # Follow the same in-app href as a navigation click.
    help_response = client.get("/dashboard/pomoc")
    assert help_response.status_code == 200
    help_html = help_response.get_data(as_text=True)
    for phrase in (
        "Kaj pomenijo številke", "550 €", "2.965 €", "16 vzorčnih opozoril",
        "11 ukrepih", "10.600 €", "3.650 €", "Kako začeti v 4 korakih",
        "Ukrepi skenerja", "Pogosta vprašanja", "več kot 14 dni", "SMTP",
        "ne dejanski poslovni zapisi",
    ):
        assert phrase in help_html

    scanner = client.get("/analysis/")
    scanner_html = scanner.get_data(as_text=True)
    assert scanner.status_code == 200
    assert 'href="/dashboard/pomoc#numbers"' in scanner_html
    assert "Kaj pomenijo te številke?" in scanner_html
    assert "550 €" in scanner_html and "2.965 €" in scanner_html
    assert ">16</div>" in scanner_html
    assert "11 odprtih ukrepov" in scanner_html
    assert "10.600 €" in scanner_html and "3.650 €" in scanner_html


def test_help_page_has_equivalent_english_copy(client, app):
    _seed_demo(app)
    client.get("/sample-demo?lang=en", follow_redirects=True)
    response = client.get("/dashboard/pomoc?lang=en")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    for phrase in (
        "What the numbers mean", "Actual loss", "Unbilled", "Risk only",
        "To bill today", "10,600 €", "3,650 €", "How to start in 4 steps",
        "Scanner actions", "Frequently asked questions", "more than 14 days",
        "Does the app send emails?", "illustrative demo data",
    ):
        assert phrase in body
    for slovenian_phrase in (
        "Kaj pomenijo številke", "Kako začeti v 4 korakih", "Ukrepi skenerja",
        "Pogosta vprašanja", "Vrni med odprte", "vzorčni demo podatki",
    ):
        assert slovenian_phrase not in body


def test_help_layout_wraps_on_narrow_screens():
    css = (Path(__file__).parents[1] / "app/static/css/app.css").read_text()
    assert ".help-section { min-width: 0; overflow-wrap: anywhere; }" in css
    assert ".help-faq dd" in css and "overflow-wrap: anywhere;" in css
    assert ".content { padding: 18px 14px 40px; }" in css
    assert "@media (max-width: 700px)" in css
