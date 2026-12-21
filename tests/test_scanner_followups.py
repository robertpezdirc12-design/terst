from datetime import date, timedelta

from app.db import get_db
from app.sample import backfill_demo_scanner_data


def _company_and_projects(client):
    with client.application.app_context():
        db = get_db()
        company = db.execute(
            "SELECT c.id FROM companies c JOIN users u ON u.id=c.owner_id WHERE u.email=?",
            ("t@t.si",),
        ).fetchone()["id"]
        projects = db.execute(
            "SELECT id FROM projects WHERE company_id=? ORDER BY id", (company,)
        ).fetchall()
        return company, [row["id"] for row in projects]


def test_followup_queues_are_separate_from_existing_totals(seeded_client):
    response = seeded_client.get("/analysis/?lang=sl")
    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Zapadli izdani neplačani računi" in body
    assert "Hladne ponudbe — brez računa" in body
    assert "Zapadlo pred" in body and "Čaka" in body
    assert "Dejanska izguba" in body and "550 €" in body
    assert "2.965 €" in body
    assert "Kazalniki tveganja <span class=\"action-count\">16</span>" in body
    assert "Za obračun danes" in body
    assert "11 odprtih ukrepov" in body
    assert 'id="queue-overdue"' in body and 'id="queue-cold"' in body
    assert 'href="/dashboard/projects/3#invoices"' in body
    assert 'href="/dashboard/projects/11#quote"' in body
    assert "value=\"completed\"" in body and "value=\"skipped\"" in body
    assert "Zapadlo za izterjavo: 10.600 €" in body
    assert "Vrednost čakajočih ponudb: 3.650 €" in body
    assert "Pošlji opomnik stranki" in body
    assert "Pokliči stranko glede ponudbe" in body
    cold_start = body.index('id="queue-cold"')
    assert body.index("Offer follow-up — office refresh", cold_start) < body.index(
        "Offer follow-up — warehouse lighting", cold_start
    )


def test_followup_status_is_persistent_and_reopenable(seeded_client):
    body = seeded_client.get("/analysis/").get_data(as_text=True)
    import re
    found = re.search(r'action="/analysis/actions/(overdue-invoice-\d+)"', body)
    assert found
    action_id = found.group(1)
    completed = seeded_client.post(
        f"/analysis/actions/{action_id}", data={"status": "completed"}, follow_redirects=True
    )
    assert completed.status_code == 200
    assert f'<article class="action-item" id="action-{action_id}"' not in completed.get_data(as_text=True)
    refreshed = seeded_client.get("/analysis/").get_data(as_text=True)
    assert f'<div class="history-row" id="action-{action_id}"' in refreshed
    reopened = seeded_client.post(
        f"/analysis/actions/{action_id}", data={"status": "open"}, follow_redirects=True
    )
    assert f'<article class="action-item" id="action-{action_id}"' in reopened.get_data(as_text=True)
    skipped = seeded_client.post(
        f"/analysis/actions/{action_id}", data={"status": "skipped"}, follow_redirects=True
    )
    skipped_body = skipped.get_data(as_text=True)
    assert f'<article class="action-item" id="action-{action_id}"' not in skipped_body
    assert f'<div class="history-row" id="action-{action_id}"' in skipped_body
    assert "Skipped" in skipped_body


def test_paid_and_not_yet_due_invoices_are_not_overdue(seeded_client):
    company_id, projects = _company_and_projects(seeded_client)
    with seeded_client.application.app_context():
        db = get_db()
        # These dates must not become follow-ups: one is paid despite an old due date,
        # the other is sent but has a due date in the future.
        for pid, number, status, due in (
            (projects[10], "TEST-PAID-OVERDUE", "paid", "2020-01-01"),
            (projects[11], "TEST-SENT-NOT-DUE", "sent", (date.today() + timedelta(days=30)).isoformat()),
        ):
            db.execute(
                "INSERT INTO invoices(project_id,number,amount,date,due_date,status) VALUES(?,?,?,?,?,?)",
                (pid, number, 98765, date.today().isoformat(), due, status),
            )
        db.commit()
    body = seeded_client.get("/analysis/").get_data(as_text=True)
    assert "TEST-PAID-OVERDUE" not in body
    assert "TEST-SENT-NOT-DUE" not in body
    assert "98,765 €" not in body


def test_english_scanner_formats_thousands_with_commas(seeded_client):
    body = seeded_client.get("/analysis/?lang=en").get_data(as_text=True)
    assert "Actual loss" in body
    assert "2,000.00 €" in body
    assert "2,965 €" in body
    assert "Overdue to collect: 10,600 €" in body
    assert "Value of waiting quotes: 3,650 €" in body
    assert "Send a payment reminder" in body
    assert "Call the customer about the quote" in body
    cold_start = body.index('id="queue-cold"')
    assert body.index("Offer follow-up — office refresh", cold_start) < body.index(
        "Offer follow-up — warehouse lighting", cold_start
    )


def test_demo_backfill_is_idempotent_and_preserves_existing_amounts(seeded_client):
    company_id, _ = _company_and_projects(seeded_client)
    with seeded_client.application.app_context():
        db = get_db()
        db.execute("UPDATE users SET email='demo@marginradar.si' WHERE email='t@t.si'")
        db.execute("UPDATE companies SET sample_data=1 WHERE id=?", (company_id,))
        db.execute("DELETE FROM projects WHERE company_id=? AND name LIKE 'Offer follow-up — %'",
                   (company_id,))
        db.execute("UPDATE invoices SET due_date=NULL WHERE status='sent' AND project_id IN "
                   "(SELECT id FROM projects WHERE company_id=?)", (company_id,))
        db.commit()
        before = db.execute(
            """SELECT COUNT(*) AS projects, SUM(quoted_amount) AS quoted FROM projects
               WHERE company_id=?""", (company_id,),
        ).fetchone()
        invoice_before = db.execute(
            """SELECT COUNT(*) AS n, SUM(amount) AS amount FROM invoices i
               JOIN projects p ON p.id=i.project_id WHERE p.company_id=?""", (company_id,),
        ).fetchone()

        assert backfill_demo_scanner_data(db) is True
        after_first = db.execute(
            """SELECT COUNT(*) AS projects, SUM(quoted_amount) AS quoted FROM projects
               WHERE company_id=?""", (company_id,),
        ).fetchone()
        invoice_after_first = db.execute(
            """SELECT COUNT(*) AS n, SUM(amount) AS amount FROM invoices i
               JOIN projects p ON p.id=i.project_id WHERE p.company_id=?""", (company_id,),
        ).fetchone()
        assert after_first["projects"] == before["projects"] + 2
        assert after_first["quoted"] == before["quoted"] + 3650
        assert invoice_after_first["n"] == invoice_before["n"]
        assert invoice_after_first["amount"] == invoice_before["amount"]
        assert backfill_demo_scanner_data(db) is False
        after_second = db.execute(
            "SELECT COUNT(*) AS projects, SUM(quoted_amount) AS quoted FROM projects WHERE company_id=?",
            (company_id,),
        ).fetchone()
        assert after_second["projects"] == after_first["projects"]
        assert after_second["quoted"] == after_first["quoted"]
        assert db.execute(
            """SELECT COUNT(*) AS n FROM invoices i JOIN projects p ON p.id=i.project_id
               WHERE p.company_id=? AND i.status='sent' AND i.due_date IS NULL""",
            (company_id,),
        ).fetchone()["n"] == 0

    body = seeded_client.get("/analysis/?lang=sl").get_data(as_text=True)
    assert "Dejanska izguba" in body and "550 €" in body
    assert "2.965 €" in body
    assert "Kazalniki tveganja <span class=\"action-count\">16</span>" in body
    assert "Zapadlo za izterjavo: 10.600 €" in body
    assert "Vrednost čakajočih ponudb: 3.650 €" in body


def test_missing_dates_are_visible_in_scanner_followups(seeded_client):
    company_id, _ = _company_and_projects(seeded_client)
    created = (date.today() - timedelta(days=20)).isoformat()
    with seeded_client.application.app_context():
        db = get_db()
        project_id = db.execute(
            """INSERT INTO projects(company_id,name,client,type,status,quoted_amount)
               VALUES(?, 'TEST missing activity date', 'Client', 'service', 'active', 4321)
               RETURNING id""", (company_id,),
        ).fetchone()["id"]
        overdue_project_id = db.execute(
            """INSERT INTO projects(company_id,name,client,type,status,quoted_amount)
               VALUES(?, 'TEST missing invoice due', 'Client', 'service', 'active', 0)
               RETURNING id""", (company_id,),
        ).fetchone()["id"]
        db.execute(
            "INSERT INTO invoices(project_id,number,amount,date,status) VALUES(?,?,?,?, 'sent')",
            (overdue_project_id, "TEST-MISSING-DUE", 2345, created),
        )
        db.commit()
    body = seeded_client.get("/analysis/?lang=sl").get_data(as_text=True)
    assert "TEST missing activity date" in body
    assert "Manjka datum zadnje aktivnosti" in body
    assert "TEST-MISSING-DUE" not in body  # scanner labels the project, not invoice number
    assert "Rok plačila manjka; izdano pred 20 dnevi" in body
    assert "2.345 €" in body


def test_offer_with_recent_activity_is_not_cold(seeded_client):
    company_id, _ = _company_and_projects(seeded_client)
    stale_offer = (date.today() - timedelta(days=40)).isoformat()
    recent_activity = (date.today() - timedelta(days=14)).isoformat()
    with seeded_client.application.app_context():
        db = get_db()
        db.execute(
            """INSERT INTO projects(company_id,name,client,type,status,quoted_amount,
               offer_date,last_activity_date) VALUES(?,?,?,'service','active',?,?,?)""",
            (company_id, "TEST recent activity quote", "Client", 99999, stale_offer, recent_activity),
        )
        db.commit()
    body = seeded_client.get("/analysis/").get_data(as_text=True)
    assert "TEST recent activity quote" not in body
    assert "99,999 €" not in body
