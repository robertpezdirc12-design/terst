from app.db import get_db
from app.engine import run_scan


def _company_and_project(client, name="Boiler maintenance contract"):
    with client.application.app_context():
        db = get_db()
        row = db.execute(
            "SELECT c.id AS company_id, p.* FROM companies c "
            "JOIN users u ON u.id=c.owner_id JOIN projects p ON p.company_id=c.id "
            "WHERE u.email=? AND p.name=?",
            ("t@t.si", name),
        ).fetchone()
        return row["company_id"], row


def _form_data(project, status="completed", confirm="0"):
    return {
        "name": project["name"],
        "client": project["client"],
        "type": project["type"],
        "status": status,
        "quoted_amount": str(project["quoted_amount"]),
        "estimated_hours": str(project["estimated_hours"]),
        "estimated_material_cost": str(project["estimated_material_cost"]),
        "start_date": project["start_date"] or "",
        "end_date": project["end_date"] or "",
        "confirm_unbilled_completion": confirm,
    }


def _stored_status(client, project_id):
    with client.application.app_context():
        return get_db().execute(
            "SELECT status FROM projects WHERE id=?", (project_id,)
        ).fetchone()["status"]


def test_unbilled_active_project_shows_project_specific_amount_linked_to_invoices(seeded_client):
    company_id, project = _company_and_project(seeded_client)
    with seeded_client.application.app_context():
        findings = [
            f for f in run_scan(get_db(), company_id)
            if f.project_id == project["id"] and f.impact == "unbilled"
        ]
    expected_total = sum(f.amount for f in findings)
    assert expected_total > 0

    sl_detail = seeded_client.get(f"/dashboard/projects/{project['id']}?lang=sl").get_data(as_text=True)
    en_detail = seeded_client.get(f"/dashboard/projects/{project['id']}?lang=en").get_data(as_text=True)
    assert f'href="#invoices"' in sl_detail
    assert f"Neobračunano: {expected_total:,.0f} €".replace(",", ".") in sl_detail
    assert f"Unbilled: {expected_total:,.0f} €" in en_detail


def test_completion_warns_with_scanner_findings_and_bill_first_keeps_project_active(seeded_client):
    company_id, project = _company_and_project(seeded_client)
    with seeded_client.application.app_context():
        findings = [
            f for f in run_scan(get_db(), company_id)
            if f.project_id == project["id"] and f.impact == "unbilled"
        ]
    work_total = sum(f.amount for f in findings if f.category == "unbilled")
    material_total = sum(f.amount for f in findings if f.category == "materials")
    expected_total = work_total + material_total
    assert work_total > 0 and material_total > 0

    response = seeded_client.post(
        f"/dashboard/projects/{project['id']}/edit?lang=sl",
        data=_form_data(project),
    )
    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Projekt ima še neobračunane postavke:" in body
    assert f"Delo</span>" in body and f"{work_total:,.0f} €" in body
    assert f"Material</span>" in body and f"{material_total:,.0f} €" in body
    assert f"Skupaj neobračunano: {expected_total:,.0f} €".replace(",", ".") in body
    assert "Najprej obračunaj" in body
    assert "Vseeno zaključi" in body
    assert "Prekliči" in body
    assert f'href="/dashboard/projects/{project["id"]}#invoices"' in body
    assert 'id="unbilled-completion-dialog"' in body and "open" in body
    assert _stored_status(seeded_client, project["id"]) == "active"

    english_warning = seeded_client.post(
        f"/dashboard/projects/{project['id']}/edit?lang=en",
        data=_form_data(project),
    ).get_data(as_text=True)
    assert "This project still has unbilled items:" in english_warning
    assert "Work</span>" in english_warning and f"{work_total:,.0f} €" in english_warning
    assert "Materials</span>" in english_warning and f"{material_total:,.0f} €" in english_warning
    assert f"Total unbilled: {expected_total:,.0f} €" in english_warning
    assert "Bill first" in english_warning
    assert "Complete anyway" in english_warning
    assert "Cancel" in english_warning
    assert _stored_status(seeded_client, project["id"]) == "active"

    # Following the modal's Bill first link targets this project's invoices;
    # no status write occurs before leaving the edit page.
    invoices = seeded_client.get(f"/dashboard/projects/{project['id']}#invoices")
    assert invoices.status_code == 200
    assert _stored_status(seeded_client, project["id"]) == "active"


def test_complete_anyway_persists_and_no_unbilled_project_completes_without_warning(seeded_client):
    company_id, project = _company_and_project(seeded_client)
    confirmed = seeded_client.post(
        f"/dashboard/projects/{project['id']}/edit",
        data=_form_data(project, confirm="1"),
    )
    assert confirmed.status_code == 302
    assert _stored_status(seeded_client, project["id"]) == "completed"

    created = seeded_client.post("/dashboard/projects/new", data={
        "name": "No unbilled items test",
        "client": "Test client",
        "type": "service",
        "status": "active",
        "quoted_amount": "500",
        "estimated_hours": "0",
        "estimated_material_cost": "0",
        "start_date": "2026-12-20",
        "end_date": "",
    })
    project_id = int(created.headers["Location"].rsplit("/", 1)[1])
    with seeded_client.application.app_context():
        db = get_db()
        clean_project = db.execute(
            "SELECT * FROM projects WHERE id=?", (project_id,)
        ).fetchone()
        assert not [
            f for f in run_scan(db, company_id)
            if f.project_id == project_id and f.impact == "unbilled"
        ]
    active_detail = seeded_client.get(f"/dashboard/projects/{project_id}").get_data(as_text=True)
    assert "Neobračunano:" not in active_detail
    completed = seeded_client.post(
        f"/dashboard/projects/{project_id}/edit",
        data=_form_data(clean_project),
    )
    assert completed.status_code == 302
    assert _stored_status(seeded_client, project_id) == "completed"
    detail = seeded_client.get(f"/dashboard/projects/{project_id}").get_data(as_text=True)
    assert "Neobračunano:" not in detail


def test_english_scanner_uses_english_summary_fragments(seeded_client):
    body = seeded_client.get("/analysis/?lang=en").get_data(as_text=True)
    assert "about 55 min in total" in body
    assert "Unbilled total (full scan)" in body
    assert "skupaj približno" not in body
    assert "Neobračunano skupaj (celotno skeniranje)" not in body


def test_project_delete_requires_named_confirmation_screen(seeded_client):
    _, project = _company_and_project(seeded_client)
    first_response = seeded_client.post(
        f"/dashboard/projects/{project['id']}/delete", data={},
    )
    assert first_response.status_code == 200
    body = first_response.get_data(as_text=True)
    assert f"Delete “{project['name']}”?" in body
    assert f"<strong>{project['name']}</strong>" in body
    assert "window.confirm" not in body and "onsubmit=\"return confirm" not in body
    assert _stored_status(seeded_client, project["id"]) == "active"

    deleted = seeded_client.post(
        f"/dashboard/projects/{project['id']}/delete",
        data={"confirmed": "yes"},
    )
    assert deleted.status_code == 302
    with seeded_client.application.app_context():
        assert get_db().execute(
            "SELECT id FROM projects WHERE id=?", (project["id"],)
        ).fetchone() is None
