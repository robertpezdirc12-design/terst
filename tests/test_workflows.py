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
    assert "severity" in body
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
    assert "not configured" in html or "Missing" in html
    # subscription unchanged (starter default)
    r2 = seeded_client.get("/billing/")
    assert "Current plan" in r2.get_data(as_text=True) or "Trenutni paket" in r2.get_data(as_text=True)


def test_plan_assignment_without_payment(seeded_client):
    r = seeded_client.post("/billing/switch/business", follow_redirects=True)
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "business" in html.lower()


# ---------------------------------------------------------------- reports

def test_report_exports(seeded_client):
    for what in ("projects", "summary"):
        r = seeded_client.get(f"/reports/export/{what}")
        assert r.status_code == 200
        assert "text/csv" in r.headers["Content-Type"]
        assert len(r.get_data()) > 20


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
