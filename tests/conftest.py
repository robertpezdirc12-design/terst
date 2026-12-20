"""Pytest fixtures for Margin Radar."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app          # noqa: E402
from app.db import get_db           # noqa: E402
from app.sample import load_sample  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402


@pytest.fixture()
def app(tmp_path):
    # CSRF is disabled for business-logic tests; tests/test_security.py
    # runs its own app with CSRF enabled.
    app = create_app({
        "TESTING": True,
        "DATABASE": os.path.join(tmp_path, "test.db"),
        "UPLOAD_FOLDER": os.path.join(tmp_path, "uploads"),
        "SECRET_KEY": "test",
        "CSRF_ENABLED": False,
    })
    yield app


@pytest.fixture()
def db(app):
    with app.app_context():
        yield get_db()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def auth(client):
    """Register + login a test user with an empty company."""
    def do_register(email="t@t.si", company="Test d.o.o."):
        return client.post("/auth/register", data={
            "name": "Test User", "company": company,
            "email": email, "password": "secret123",
        }, follow_redirects=True)

    def do_login(email="t@t.si", password="secret123"):
        return client.post("/auth/login", data={
            "email": email, "password": password,
        }, follow_redirects=True)

    class Auth:
        register = staticmethod(do_register)
        login = staticmethod(do_login)

        def __call__(self):
            do_register()
            return client

    return Auth()


@pytest.fixture()
def seeded_client(client, auth):
    """Client logged in with sample data loaded on the Professional plan."""
    auth()
    client.post("/settings/", data={"form": "sample"}, follow_redirects=True)
    client.post("/billing/switch/professional", follow_redirects=True)
    return client
