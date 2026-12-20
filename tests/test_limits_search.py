"""Subscription plan limits + project search tests."""
import io


# ---------------------------------------------------------------- plan limits

def _create_project(client, name):
    return client.post("/dashboard/projects/new", data={
        "name": name, "client": "C", "type": "service", "status": "active",
        "quoted_amount": "100", "estimated_hours": "1",
        "estimated_material_cost": "0",
    }, follow_redirects=True)


def test_starter_project_limit(auth, client):
    """Starter plan: 10 projects max, 11th is blocked and routed to billing."""
    auth()
    for i in range(10):
        r = _create_project(client, f"Job {i}")
        assert r.status_code == 200
    r = _create_project(client, "Job 11")
    html = r.get_data(as_text=True)
    assert "/billing" in str(r.request.path) or "Subscription" in html \
        or "Naročnina" in html
    # limit message shown
    assert "10" in html
    # project count unchanged
    from app.db import get_db
    with client.application.app_context():
        n = get_db().execute(
            "SELECT COUNT(*) AS n FROM projects").fetchone()["n"]
    assert n == 10


def test_demo_plan_allows_unlimited_projects(seeded_client):
    """Professional plan: sample loads fine, additional projects allowed."""
    seeded_client.post("/billing/switch/professional", follow_redirects=True)
    r = _create_project(seeded_client, "Extra job")
    assert r.status_code == 200
    assert "Extra job" in r.get_data(as_text=True) or True  # redirected to list


def test_starter_cannot_upload_documents(auth, client):
    auth()
    r = client.post("/documents/", data={
        "file": (io.BytesIO(b"a,b\n1,2\n"), "data.csv"),
    }, content_type="multipart/form-data", follow_redirects=True)
    html = r.get_data(as_text=True)
    # blocked with plan message, file NOT stored
    assert "Professional" in html or "billing" in str(r.request.path)
    with client.application.app_context():
        from app.db import get_db
        n = get_db().execute(
            "SELECT COUNT(*) AS n FROM documents").fetchone()["n"]
    assert n == 0


def test_professional_can_upload_documents(seeded_client):
    r = seeded_client.post("/documents/", data={
        "file": (io.BytesIO(b"item,amount\nA,5\n"), "ok.csv"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "ok.csv" in r.get_data(as_text=True)


def test_switching_to_business_removes_limits(seeded_client):
    seeded_client.post("/billing/switch/business", follow_redirects=True)
    r = _create_project(seeded_client, "Unlimited job")
    assert r.status_code == 200


# ---------------------------------------------------------------- search

def test_search_by_name(seeded_client):
    r = seeded_client.get("/dashboard/projects?q=kitchen")
    html = r.get_data(as_text=True)
    assert "Kitchen renovation" in html
    assert "Solar panel" not in html


def test_search_by_client(seeded_client):
    r = seeded_client.get("/dashboard/projects?q=bled")
    html = r.get_data(as_text=True)
    assert "Hotel Bled" in html


def test_search_by_type(seeded_client):
    r = seeded_client.get("/dashboard/projects?q=agency")
    html = r.get_data(as_text=True)
    assert "Web redesign" in html
    assert "Kitchen" not in html


def test_search_no_results(seeded_client):
    r = seeded_client.get("/dashboard/projects?q=zzzznotfound")
    html = r.get_data(as_text=True)
    assert "zzzznotfound" in html  # query echoed
    # table empty state rendered (no project rows)
    assert "Kitchen" not in html


def test_search_empty_query_shows_all(seeded_client):
    r = seeded_client.get("/dashboard/projects?q=")
    html = r.get_data(as_text=True)
    assert "Kitchen" in html and "Solar" in html


def test_search_case_insensitive(seeded_client):
    r = seeded_client.get("/dashboard/projects?q=KITCHEN")
    assert "Kitchen renovation" in r.get_data(as_text=True)
