from html import unescape

from app.db import get_db
from app.engine import run_scan


def test_english_scanner_localizes_action_queues_findings_and_history(seeded_client):
    with seeded_client.application.app_context():
        company = get_db().execute(
            "SELECT c.id FROM companies c JOIN users u ON u.id=c.owner_id WHERE u.email=?",
            ("t@t.si",),
        ).fetchone()
        finding = run_scan(get_db(), company["id"])[0]

    seeded_client.get("/analysis/?lang=en")
    completed = seeded_client.post(
        f"/analysis/actions/{finding.id}?lang=en",
        data={"status": "completed"},
    )
    assert completed.status_code == 302
    body = unescape(seeded_client.get("/analysis/?lang=en").get_data(as_text=True))

    for english in (
        "Actions today", "Action history", "Actual loss", "Unbilled work",
        "Risk indicators", "Critical", "Warning", "Open related section",
        "Complete", "Skip", "Reopen", "Finding amount", "Suggested action",
        "Materials used but not charged", "Project costs exceed the quote",
    ):
        assert english in body

    for slovenian in (
        "Današnji ukrepi", "Zgodovina ukrepov", "Dejanska izguba",
        "Neobračunano delo", "Kazalniki tveganja", "Kritično", "Opozorilo",
        "Odpri povezani del", "Opravljeno", "Preskoči", "Vrni med odprte",
        "Znesek ugotovitve", "Predlagani ukrep", "Dodaj material na račun",
        "Dodaj ure na račun", "Preveri stroške projekta", "Preglej trend marže",
        "Preveri projektne podatke", "Preglej opozorilo",
        "Porabljen material ni zaračunan", "Stroški projekta presegajo ponudbo",
    ):
        assert slovenian not in body
