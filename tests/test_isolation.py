"""Multi-tenant isolation tests.

Two real companies exist in one app instance; company B must never be able
to read, modify or delete company A's data, and a fresh registration must
never see the demo sample data.
"""
import io

import pytest

from app.sample import DEMO_EMAIL


def _register(client, email, company):
    return client.post("/auth/register", data={
        "name": "Owner " + email, "company": company,
        "email": email, "password": "secret123",
    }, follow_redirects=True)


def _login(client, email, password="secret123"):
    return client.post("/auth/login", data={
        "email": email, "password": password,
    }, follow_redirects=True)


@pytest.fixture()
def two_companies(app):
    """Company A with full sample data + a document; company B empty."""
    a = app.test_client()
    _register(a, "a@t.si", "Alpha d.o.o.")
    a.post("/settings/", data={"form": "sample"}, follow_redirects=True)

    # a real project id + work entry id belonging to A
    with app.app_context():
        from app.db import get_db
        db = get_db()
        pa = db.execute(
            "SELECT id FROM projects WHERE company_id="
            "(SELECT id FROM companies WHERE owner_id="
            "(SELECT id FROM users WHERE email='a@t.si')) LIMIT 1"
        ).fetchone()
        wa = db.execute(
            "SELECT w.id FROM work_entries w JOIN projects p ON p.id=w.project_id"
            " WHERE p.company_id=(SELECT id FROM companies WHERE owner_id="
            "(SELECT id FROM users WHERE email='a@t.si')) LIMIT 1"
        ).fetchone()
    # Test fixture grants an entitlement directly; users cannot self-upgrade.
    from tests.helpers import assign_plan
    assign_plan(app, "a@t.si", "professional")
    a.post("/documents/", data={
        "file": (io.BytesIO(b"sku,qty,price\nA,2,10\nB,3,10\n"),
                 "alpha_stock.csv"),
    }, content_type="multipart/form-data", follow_redirects=True)
    with app.app_context():
        from app.db import get_db
        db = get_db()
        da = db.execute(
            "SELECT id FROM documents WHERE company_id="
            "(SELECT id FROM companies WHERE owner_id="
            "(SELECT id FROM users WHERE email='a@t.si'))"
        ).fetchone()

    b = app.test_client()
    _register(b, "b@t.si", "Beta d.o.o.")

    return {
        "a": a, "b": b,
        "project_a": pa["id"],
        "work_a": wa["id"],
        "doc_a": da["id"] if da else None,
    }


def test_b_cannot_view_a_project(two_companies):
    r = two_companies["b"].get(f"/dashboard/projects/{two_companies['project_a']}")
    assert r.status_code == 404


def test_b_cannot_edit_a_project(two_companies):
    r = two_companies["b"].get(f"/dashboard/projects/{two_companies['project_a']}/edit")
    assert r.status_code == 404


def test_b_cannot_delete_a_project(two_companies):
    r = two_companies["b"].post(
        f"/dashboard/projects/{two_companies['project_a']}/delete", follow_redirects=True)
    assert r.status_code == 200
    # A can still open the project afterwards — it was not deleted
    r2 = two_companies["a"].get(
        f"/dashboard/projects/{two_companies['project_a']}")
    assert r2.status_code == 200


def test_b_cannot_add_entry_to_a_project(two_companies):
    two_companies["b"].post(
        f"/dashboard/projects/{two_companies['project_a']}/add",
        data={"kind": "work", "description": "intruder", "hours": "5"},
        follow_redirects=True,
    )
    with two_companies["a"].application.app_context():
        from app.db import get_db
        db = get_db()
        n = db.execute(
            "SELECT COUNT(*) AS n FROM work_entries WHERE project_id=?"
            " AND description='intruder'", (two_companies["project_a"],),
        ).fetchone()["n"]
    assert n == 0


def test_b_cannot_delete_a_entry(two_companies):
    two_companies["b"].post(
        f"/dashboard/entries/work_entries/{two_companies['work_a']}/delete",
        follow_redirects=True,
    )
    with two_companies["a"].application.app_context():
        from app.db import get_db
        db = get_db()
        row = db.execute(
            "SELECT id FROM work_entries WHERE id=?",
            (two_companies["work_a"],),
        ).fetchone()
    assert row is not None


def test_b_cannot_delete_a_document(two_companies):
    if not two_companies["doc_a"]:
        pytest.skip("no document for A")
    download = two_companies["b"].get(
        f"/documents/{two_companies['doc_a']}/download")
    assert download.status_code == 404
    two_companies["b"].post(
        f"/documents/{two_companies['doc_a']}/delete", follow_redirects=True)
    with two_companies["a"].application.app_context():
        from app.db import get_db
        db = get_db()
        row = db.execute(
            "SELECT id FROM documents WHERE id=?",
            (two_companies["doc_a"],),
        ).fetchone()
    assert row is not None


def test_b_dashboard_shows_no_a_data(two_companies):
    r = two_companies["b"].get("/dashboard/")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    # A's sample projects must not appear in B's dashboard
    assert "Kitchen renovation" not in html
    assert "Montaža d.o.o." not in html
    # B is a brand-new empty company: no recoverable leakage from A
    assert "9.942" not in html and "9942" not in html


def test_b_analysis_has_no_findings(two_companies):
    r = two_companies["b"].get("/analysis/")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    # A loaded the sample with 29 findings; B must see none of them
    assert "9.942,57" not in html
    # and no finding titles rendered for an empty company
    assert "kitchen" not in html.lower()


def test_b_reports_export_excludes_a(two_companies):
    r = two_companies["b"].get("/reports/export/summary")
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "detected_leakage" in body
    # A's leakage must not leak into B's export
    assert "9942.57" not in body


def test_anonymous_redirected_from_project(two_companies):
    c = two_companies["b"]
    c.get("/auth/logout", follow_redirects=True)
    r = c.get(f"/dashboard/projects/{two_companies['project_a']}")
    assert r.status_code in (302, 401)
    assert "/auth/login" in (r.headers.get("Location") or "")


def test_fresh_registration_sees_no_sample_data(app):
    c = app.test_client()
    _register(c, "new@t.si", "Fresh d.o.o.")
    r = c.get("/analysis/")
    html = r.get_data(as_text=True)
    assert "9.942,57" not in html
    assert "Montaža d.o.o." not in html
    r2 = c.get("/dashboard/")
    assert "9.942,57" not in r2.get_data(as_text=True)


def test_demo_login_isolated_to_sample(app):
    """The public demo account only ever sees its own sample company."""
    c = app.test_client()
    _login(c, DEMO_EMAIL, "demo1234")
    r = c.get("/analysis/")
    html = r.get_data(as_text=True)
    # demo must NOT see another tenant's fresh company name
    assert "Fresh d.o.o." not in html
    assert "Alpha d.o.o." not in html
