"""The preview's advertised demo credentials must work on a fresh SQLite DB."""


def test_fresh_preview_database_seeds_and_accepts_demo_login(tmp_path):
    from app import create_app

    app = create_app({
        "DATABASE": str(tmp_path / "preview.db"),
        "UPLOAD_FOLDER": str(tmp_path / "uploads"),
        "SECRET_KEY": "preview-test",
        "TESTING": False,
    })
    client = app.test_client()
    login_page = client.get("/auth/login")
    assert b"demo@marginradar.si" in login_page.data
    assert b"Forgot password?" in login_page.data or b"Pozabljeno geslo?" in login_page.data
    import re
    csrf = re.search(rb'name="csrf_token" value="([^"]+)"', login_page.data)
    assert csrf

    response = client.post("/auth/login", data={
        "csrf_token": csrf.group(1).decode(),
        "email": "demo@marginradar.si", "password": "demo1234",
    }, follow_redirects=True)
    assert response.status_code == 200
    assert "Montaža d.o.o." in response.get_data(as_text=True)
    assert "sample/demo data workspace" in response.get_data(as_text=True).lower() or \
           "vzorčnimi/demo podatki" in response.get_data(as_text=True).lower()


def test_forgot_password_link_and_clear_no_mail_message(client, auth, monkeypatch):
    auth()
    monkeypatch.delenv("MAIL_SERVER", raising=False)
    monkeypatch.delenv("MAIL_FROM", raising=False)
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    login = client.get("/auth/login")
    assert b"Forgot password?" in login.data or b"Pozabljeno geslo?" in login.data
    response = client.post("/auth/forgot-password", data={"email": "t@t.si"})
    assert response.status_code == 200
    assert "Password reset delivery is not configured" in response.get_data(as_text=True)
