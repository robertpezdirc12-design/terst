"""Workflow tests: auth, routes, uploads, i18n, billing honesty, admin."""
import io
import json

from app.i18n import LANGS, available_keys


# ---------------------------------------------------------------- auth

def test_register_and_dashboard(auth, client):
    r = auth.register()
    assert r.status_code == 200
    assert b"Revenue" in r.data or b"Prihodki" in r.data


def test_register_duplicate_rejected(client):
    client.post("/auth/register", data={
        "name": "A", "company": "X", "email": "dup@t.si", "password": "secret123"})
    r = client.post("/auth/register", data={
        "name": "B", "company": "Y", "email": "dup@t.si", "password": "secret123"},
        follow_redirects=True)
    assert "already exists" in r.get_data(as_text=True)


def test_login_wrong_password(client):
    client.post("/auth/register", data={
        "name": "A", "company": "X", "email": "w@t.si", "password": "secret123"})
    r = client.post("/auth/login", data={"email": "w@t.si", "password": "wrong"},
                    follow_redirects=True)
    assert "Invalid" in r.get_data(as_text=True)


def test_protected_routes_redirect(client):
    for path in ["/dashboard/", "/analysis/", "/reports/", "/settings/"]:
        r = client.get(path)
        assert r.status_code == 302
        assert "/auth/login" in r.headers["Location"]


def test_logout(auth, client):
    auth()
    r = client.get("/auth/logout", follow_redirects=True)
    assert r.status_code == 200
    r = client.get("/dashboard/")
    assert r.status_code == 302  # back to login


# ---------------------------------------------------------------- project CRUD

def test_project_lifecycle(auth, client):
    auth()
    r = client.post("/dashboard/projects/new", data={
        "name": "New Job", "client": "Client", "type": "service",
        "status": "active", "quoted_amount": "5000",
        "estimated_hours": "40", "estimated_material_cost": "500",
        "start_date": "2026-06-01",
    }, follow_redirects=True)
    assert r.status_code == 200
    assert "New Job" in r.get_data(as_text=True)

    # add work entry
    pid = client.get("/dashboard/projects").get_data(as_text=True)
    import re
    m = re.search(r"/dashboard/projects/(\d+)", pid)
    assert m, "project link missing"
    pid = m.group(1)
    r = client.post(f"/dashboard/projects/{pid}/add", data={
        "kind": "work", "description": "Test work", "date": "2026-06-02",
        "hours": "8", "worker": "W", "rate": "30", "billable": "on",
    }, follow_redirects=True)
    assert "added" in r.get_data(as_text=True)


# ---------------------------------------------------------------- analysis

def test_analysis_page_and_export(seeded_client):
    r = seeded_client.get("/analysis/")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "finding" in html
    # calculation shown
    assert "calc-box" in html
    r = seeded_client.get("/analysis/export")
    assert r.status_code == 200
    assert "text/csv" in r.headers["Content-Type"]
    body = r.get_data(as_text=True)
    assert "Severity" in body or "Resnost" in body
    assert "unbilled" in body or "overrun" in body


def test_severity_filter(seeded_client):
    r = seeded_client.get("/analysis/?severity=critical")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "badge critical" in html


# ---------------------------------------------------------------- uploads

def test_upload_csv(seeded_client):
    csv_data = b"item,amount\nLabor,1200\nMaterial,450\n"
    r = seeded_client.post("/documents/", data={
        "file": (io.BytesIO(csv_data), "invoice_june.csv"),
    }, content_type="multipart/form-data", follow_redirects=True)
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "invoice_june.csv" in html
    assert "parsed" in html or "rows" in html


def test_upload_json(seeded_client):
    payload = json.dumps([
        {"invoice": "INV-1", "amount": 1500},
        {"invoice": "INV-2", "amount": 900},
    ]).encode()
    r = seeded_client.post("/documents/", data={
        "file": (io.BytesIO(payload), "invoices.json"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "invoices.json" in r.get_data(as_text=True)


def test_upload_rejected_type(seeded_client):
    r = seeded_client.post("/documents/", data={
        "file": (io.BytesIO(b"MZCF"), "evil.exe"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "Unsupported" in r.get_data(as_text=True)


def test_upload_txt_invoice_amounts(seeded_client):
    txt = b"Invoice INV-9\nDate: 2026-06-01\nTotal: 1,250.00 EUR\nVAT: 250.00 EUR\n"
    r = seeded_client.post("/documents/", data={
        "file": (io.BytesIO(txt), "invoice.txt"),
    }, content_type="multipart/form-data", follow_redirects=True)
    html = r.get_data(as_text=True)
    assert "invoice.txt" in html
    assert "1500" in html or "sum" in html  # 1250+250


# ---------------------------------------------------------------- i18n

def test_lang_toggle(client):
    r = client.get("/?lang=sl")
    html = r.get_data(as_text=True)
    assert "Slovenščina" in html
    r2 = client.get("/?lang=en")
    assert "English" in r2.get_data(as_text=True)


def test_both_languages_complete():
    keys = available_keys()
    from app.i18n import EN, SL
    missing_sl = set(EN) - set(SL)
    missing_en = set(SL) - set(EN)
    assert not missing_sl, f"missing SL: {missing_sl}"
    assert not missing_en, f"missing EN: {missing_en}"
    assert len(LANGS) == 2


def test_slovenian_dashboard(seeded_client):
    r = seeded_client.get("/?lang=sl")
    html = r.get_data(as_text=True)
    r2 = seeded_client.get("/dashboard/?lang=sl")
    assert "Nadzorna plošča" in r2.get_data(as_text=True) or "Prihodki" in r2.get_data(as_text=True)


def test_slovenian_landing_sample_localizes_risk_and_calculation(seeded_client, monkeypatch):
    import re
    import app.sample as sample

    monkeypatch.setattr(sample, "DEMO_EMAIL", "t@t.si")
    html = seeded_client.get("/?lang=sl").get_data(as_text=True)
    assert "{count}" not in html
    assert "Samo tveganje:" in html
    assert "finding" not in html.lower()
    calc_match = re.search(r'class="calc-box"[^>]*>(.*?)</div>', html, re.S)
    assert calc_match
    calc_text = re.sub(r"<[^>]+>", "", calc_match.group(1))
    assert "84,0 h" in calc_text and "60,0 h" in calc_text
    assert "24,0 h" in calc_text and "1.000,00 €" in calc_text
    assert not re.search(r"\b\d+\.\d{1,2}(?=\s*(?:h|€|%))", calc_text)


# ---------------------------------------------------------------- billing

def test_billing_no_simulated_payment(seeded_client):
    r = seeded_client.get("/billing/")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "Stripe" in html
    # without credentials: checkout must be honest
    assert "not configured" in html or "no payment is simulated" in html.lower()
    # no fake success flash
    assert "Payment successful" not in html


def test_checkout_without_stripe_fails_honestly(seeded_client):
    r = seeded_client.post("/billing/checkout/professional", follow_redirects=True)
    html = r.get_data(as_text=True)
    assert "not configured" in html or "Missing" in html \
        or "no payment is simulated" in html.lower()
    # subscription unchanged (starter default)
    r2 = seeded_client.get("/billing/")
    assert "Current plan" in r2.get_data(as_text=True) or "Trenutni paket" in r2.get_data(as_text=True)


def test_users_cannot_self_assign_paid_plan(seeded_client):
    r = seeded_client.post("/billing/switch/business", follow_redirects=True)
    assert r.status_code == 404  # no payment-bypass endpoint exists
    page = seeded_client.get("/billing/").get_data(as_text=True)
    assert "Checkout unavailable" in page
    assert "Plan updated to Business" not in page
    from app.db import get_db
    from app.billing import current_tier
    with seeded_client.application.app_context():
        db = get_db()
        company_id = db.execute("SELECT id FROM companies").fetchone()["id"]
        assert current_tier(db, company_id) == "professional"


# ---------------------------------------------------------------- reports

def test_report_exports(seeded_client):
    for what in ("projects", "summary"):
        r = seeded_client.get(f"/reports/export/{what}")
        assert r.status_code == 200
        assert "text/csv" in r.headers["Content-Type"]
        assert len(r.get_data()) > 20
    ranged = seeded_client.get("/reports/export/summary?start=2026-03&end=2026-04")
    assert ranged.status_code == 200
    assert "2026-03..2026-04" in ranged.get_data(as_text=True)


def test_reports_page(seeded_client):
    r = seeded_client.get("/reports/")
    assert r.status_code == 200
    assert "Margin" in r.get_data(as_text=True) or "margin" in r.get_data(as_text=True)


# ---------------------------------------------------------------- admin

def test_admin_requires_role(client, auth):
    auth()
    r = client.get("/admin/")
    assert r.status_code == 403


def test_admin_dashboard(app, client):
    from werkzeug.security import generate_password_hash
    with app.app_context():
        from app.db import get_db
        db = get_db()
        db.execute(
            "INSERT INTO users (email, password_hash, name, role) VALUES (?,?,?, 'admin')",
            ("adm@t.si", generate_password_hash("x"), "Admin"),
        )
        db.commit()
    client.post("/auth/login", data={"email": "adm@t.si", "password": "x"})
    r = client.get("/admin/")
    assert r.status_code == 200
    assert "Admin" in r.get_data(as_text=True)


# ---------------------------------------------------------------- settings

def test_settings_sample_load_reset(seeded_client):
    r = seeded_client.post("/settings/", data={"form": "sample", "reset": "1"},
                           follow_redirects=True)
    assert r.status_code == 200
    assert "reset" in r.get_data(as_text=True).lower()


def test_landing_and_register_pages(client):
    assert client.get("/").status_code == 200
    assert client.get("/auth/register").status_code == 200
    assert client.get("/auth/login").status_code == 200


def test_unknown_project_404(seeded_client):
    r = seeded_client.get("/dashboard/projects/99999")
    assert r.status_code == 404


def test_project_rejects_nonfinite_financial_values(auth, client):
    from app.db import get_db
    auth()
    r = client.post("/dashboard/projects/new", data={
        "name": "Bad numbers", "type": "service", "status": "active",
        "quoted_amount": "NaN", "estimated_hours": "1", "estimated_material_cost": "0",
    }, follow_redirects=True)
    assert r.status_code == 200
    assert "Out-of-range number" in r.get_data(as_text=True)
    with client.application.app_context():
        n = get_db().execute("SELECT count(*) AS n FROM projects").fetchone()["n"]
    assert n == 0


def test_project_entry_rejects_negative_amounts(seeded_client):
    from app.db import get_db
    with seeded_client.application.app_context():
        db = get_db()
        pid = db.execute("SELECT id FROM projects ORDER BY id LIMIT 1").fetchone()["id"]
        before = db.execute(
            "SELECT count(*) AS n FROM work_entries WHERE project_id=?", (pid,)
        ).fetchone()["n"]
    r = seeded_client.post(f"/dashboard/projects/{pid}/add", data={
        "kind": "work", "description": "Invalid negative hours", "date": "2026-12-20",
        "hours": "-2", "rate": "25",
    }, follow_redirects=True)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "This entry is invalid" in html
    assert 'name="hours"' in html and 'value="-2"' in html
    assert "Invalid negative hours" in html
    with seeded_client.application.app_context():
        after = get_db().execute(
            "SELECT count(*) AS n FROM work_entries WHERE project_id=?", (pid,)
        ).fetchone()["n"]
    assert after == before


def test_entry_edit_and_named_confirmed_delete(seeded_client):
    from app.db import get_db
    with seeded_client.application.app_context():
        row = get_db().execute(
            "SELECT id, project_id, description FROM work_entries ORDER BY id LIMIT 1"
        ).fetchone()
        eid, pid, old_description = row["id"], row["project_id"], row["description"]
    edit = seeded_client.get(f"/dashboard/entries/work_entries/{eid}/edit")
    assert edit.status_code == 200
    assert old_description in edit.get_data(as_text=True)
    updated = "Updated test record"
    response = seeded_client.post(f"/dashboard/entries/work_entries/{eid}/edit", data={
        "description": updated, "date": "2026-01-06", "hours": "2",
        "worker": "Test worker", "rate": "25", "billable": "on",
    }, follow_redirects=True)
    assert response.status_code == 200
    with seeded_client.application.app_context():
        row = get_db().execute("SELECT description, hours FROM work_entries WHERE id=?", (eid,)).fetchone()
        assert row["description"] == updated and row["hours"] == 2
    detail = seeded_client.get(f"/dashboard/projects/{pid}")
    assert updated in detail.get_data(as_text=True)
    confirm = seeded_client.post(f"/dashboard/entries/work_entries/{eid}/delete", data={})
    assert confirm.status_code == 200
    assert "Delete “Updated test record”?" in confirm.get_data(as_text=True)
    assert "Updated test record" in confirm.get_data(as_text=True)
    with seeded_client.application.app_context():
        assert get_db().execute("SELECT id FROM work_entries WHERE id=?", (eid,)).fetchone() is not None
    deleted = seeded_client.post(f"/dashboard/entries/work_entries/{eid}/delete",
                                 data={"confirmed": "yes"}, follow_redirects=True)
    assert deleted.status_code == 200
    with seeded_client.application.app_context():
        assert get_db().execute("SELECT id FROM work_entries WHERE id=?", (eid,)).fetchone() is None


def test_password_reset_flow_when_mail_configured(auth, client, monkeypatch):
    import app.auth as auth_module

    auth()
    monkeypatch.setenv("MAIL_SERVER", "smtp.example.test")
    monkeypatch.setenv("MAIL_FROM", "support@example.test")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://margin.example.test")
    captured = {}

    def capture_reset(email, link):
        captured["email"] = email
        captured["link"] = link
        return True

    monkeypatch.setattr(auth_module, "_mail_reset_link", capture_reset)
    response = client.post("/auth/forgot-password", data={"email": "t@t.si"})
    assert response.status_code == 200
    assert captured["email"] == "t@t.si"
    link_path = captured["link"].split("/auth", 1)[1]
    response = client.post("/auth" + link_path, data={"password": "new-secret-123"})
    assert response.status_code == 302
    client.get("/auth/logout")
    response = client.post("/auth/login", data={"email": "t@t.si", "password": "new-secret-123"})
    assert response.status_code == 302


def test_project_filters_and_search_empty_message(seeded_client):
    response = seeded_client.get("/dashboard/projects?status=active&sort=date_asc")
    text = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Boiler maintenance contract" in text
    assert "Kitchen renovation" not in text
    assert "Not final" in text
    typed = seeded_client.get("/dashboard/projects?type=maintenance")
    assert "Boiler maintenance contract" in typed.get_data(as_text=True)
    assert "Kitchen renovation" not in typed.get_data(as_text=True)
    response = seeded_client.get("/dashboard/projects?q=definitely-no-project-match")
    assert "No results for this search." in response.get_data(as_text=True)


def test_report_month_range_limits_financial_table(seeded_client):
    response = seeded_client.get("/reports/?start=2026-03&end=2026-04")
    text = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "March 2026" in text
    assert "April 2026" in text
    assert "February 2026" not in text
    assert "May 2026" not in text
    assert "Loss, unbilled and risk indicators use the full history" in text


def test_slovenian_404_has_back_link(client):
    response = client.get("/path-that-does-not-exist?lang=sl")
    text = response.get_data(as_text=True)
    assert response.status_code == 404
    assert "Strani ni mogoče najti." in text
    assert "Nazaj" in text


def test_landing_signup_and_billing_do_not_promise_free_plan(client, auth):
    landing = client.get("/?lang=en").get_data(as_text=True)
    assert "not a free subscription" in landing
    auth()
    billing = client.get("/billing/").get_data(as_text=True)
    assert "not an active paid subscription" in billing
    assert "Plan features are not advertised" in billing


def test_slovenian_number_and_date_formats(seeded_client):
    response = seeded_client.get("/dashboard/projects?lang=sl")
    text = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "8.500 €" in text
    import re
    match = re.search(r'href="/dashboard/projects/(\d+)"', text)
    assert match
    detail = seeded_client.get(f"/dashboard/projects/{match.group(1)}?lang=sl")
    assert re.search(r"\d{1,2}\. \d{1,2}\. 2026", detail.get_data(as_text=True))
    analysis = seeded_client.get("/analysis/?lang=sl").get_data(as_text=True)
    assert "480,00 €" in analysis
    assert "480.00 €" not in analysis
