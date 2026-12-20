"""Security tests: CSRF protection with CSRF actually enabled."""
import os
import re

import pytest

from app import create_app


@pytest.fixture()
def secure_app(tmp_path):
    app = create_app({
        "TESTING": True,
        "DATABASE": os.path.join(tmp_path, "sec.db"),
        "UPLOAD_FOLDER": os.path.join(tmp_path, "uploads"),
        "SECRET_KEY": "test",
        "CSRF_ENABLED": True,
    })
    yield app


@pytest.fixture()
def client(secure_app):
    return secure_app.test_client()


def _token_from(client, path):
    """GET a page and extract the issued CSRF token from the form."""
    r = client.get(path)
    assert r.status_code == 200
    m = re.search(r'name="csrf_token" value="([0-9a-f]+)"',
                  r.get_data(as_text=True))
    assert m, "no CSRF token rendered in form"
    return m.group(1)


def test_login_page_issues_csrf_token(client):
    token = _token_from(client, "/auth/login")
    assert len(token) >= 32


def test_post_without_token_rejected(client):
    r = client.post("/auth/login", data={
        "email": "x@x.si", "password": "nope"})
    assert r.status_code == 400
    assert "CSRF" in r.get_data(as_text=True)


def test_post_with_wrong_token_rejected(client):
    token = _token_from(client, "/auth/login")
    r = client.post("/auth/login", data={
        "email": "x@x.si", "password": "nope", "csrf_token": "deadbeef" * 8})
    assert r.status_code == 400
    assert token != "deadbeef" * 8  # sanity: we didn't guess the real one


def test_post_with_valid_token_accepted(client):
    token = _token_from(client, "/auth/register")
    r = client.post("/auth/register", data={
        "name": "Sec User", "company": "Sec d.o.o.",
        "email": "sec@sec.si", "password": "secret123",
        "csrf_token": token,
    }, follow_redirects=True)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "CSRF" not in html or "validation failed" not in html
    # actually logged in: dashboard reachable
    assert client.get("/dashboard/").status_code == 200


def test_token_is_session_bound(client):
    """A token from another session must not validate."""
    token1 = _token_from(client, "/auth/login")
    # new session (cleared cookies)
    client.delete_cookie("session")
    token2 = _token_from(client, "/auth/login")
    assert token1 != token2  # fresh session gets a fresh token
    r = client.post("/auth/login", data={
        "email": "x@x.si", "password": "nope", "csrf_token": token1})
    # token1 no longer matches the (new) session token
    assert r.status_code == 400


def test_webhook_exempt_from_csrf(client):
    """Stripe webhook authenticates by signature, not CSRF token."""
    r = client.post("/billing/webhook", data=b"{}",
                    content_type="application/json")
    # not a CSRF rejection — Stripe is simply not configured
    assert r.status_code == 400
    assert "CSRF" not in r.get_data(as_text=True)


def test_get_requests_never_blocked(client):
    for path in ["/", "/auth/login", "/auth/register"]:
        assert client.get(path).status_code == 200


def test_all_post_forms_contain_csrf_field(secure_app):
    """Every rendered POST form must include the hidden CSRF input."""
    c = secure_app.test_client()
    pages = ["/auth/login", "/auth/register", "/"]
    htmls = [c.get(p).get_data(as_text=True) for p in pages]
    post_forms = 0
    for html in htmls:
        for m in re.finditer(r'<form method="post.*?</form>', html, re.DOTALL):
            post_forms += 1
            assert 'name="csrf_token"' in m.group(0), \
                f"POST form missing CSRF field in page: {m.group(0)[:120]}"
    assert post_forms >= 2  # login + register at minimum
