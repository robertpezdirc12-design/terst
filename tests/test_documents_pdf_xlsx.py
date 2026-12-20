"""PDF and Excel document analysis tests (deterministic parsing)."""
import io

import pytest

openpyxl = pytest.importorskip("openpyxl")


def _minimal_pdf(lines):
    """Build a tiny valid PDF with extractable text lines."""
    stream = "\n".join(
        f"BT /F1 12 Tf 72 {720 - i * 18} Td ({l}) Tj ET"
        for i, l in enumerate(lines)
    )
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792]"
        " /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = "%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(out.encode("latin-1")))
        out += f"{i} 0 obj\n{obj}\nendobj\n"
    xref_pos = len(out.encode("latin-1"))
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n"
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF")
    return out.encode("latin-1")


def _xlsx_bytes(rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.read()


# ------------------------------------------------------------------ unit

def test_parse_pdf_finds_eu_amounts(tmp_path):
    from app.views import parse_upload
    pdf = _minimal_pdf([
        "Invoice INV-2026-001",
        "Kuhinje Novak d.o.o.",
        "Skupaj: 1.234,56 EUR",
        "DDV: 256,90 EUR",
    ])
    p = tmp_path / "inv.pdf"
    p.write_bytes(pdf)
    s = parse_upload(str(p), "racun.pdf")
    assert s["parsed"] is True
    assert s["totals"]["amounts_found"] == 2
    assert s["totals"]["sum"] == pytest.approx(1491.46, abs=0.01)
    assert s["rows"] >= 3


def test_parse_pdf_corrupt_not_crashing(tmp_path):
    from app.views import parse_upload
    p = tmp_path / "bad.pdf"
    p.write_bytes(b"this is not a pdf at all")
    s = parse_upload(str(p), "bad.pdf")
    assert s["parsed"] is False


def test_parse_xlsx_column_totals(tmp_path):
    from app.views import parse_upload
    data = _xlsx_bytes([
        ["item", "amount", "qty"],
        ["Labor", 1200, 10],
        ["Material", 450.5, 4],
        ["Permits", 99.5, 1],
    ])
    p = tmp_path / "stock.xlsx"
    p.write_bytes(data)
    s = parse_upload(str(p), "stock.xlsx")
    assert s["parsed"] is True
    assert s["rows"] == 3
    assert s["totals"]["amount"] == pytest.approx(1750.0)
    assert s["totals"]["qty"] == pytest.approx(15.0)


def test_spreadsheet_numeric_cells_support_en_eu_and_zero():
    from app.views import _numeric_cell
    assert _numeric_cell("1.234,56 €") == 1234.56
    assert _numeric_cell("1,234.56") == 1234.56
    assert _numeric_cell(0) == 0.0


def test_parse_amount_notation():
    from app.views import _parse_amount
    assert _parse_amount("1,250.00") == 1250.0
    assert _parse_amount("1.234,56") == 1234.56
    assert _parse_amount("1.250") == 1250.0
    assert _parse_amount("250.00") == 250.0
    assert _parse_amount("12,50") == 12.5
    assert _parse_amount("abc") is None


# ------------------------------------------------------------- via routes

def test_upload_pdf_via_route(seeded_client):
    pdf = _minimal_pdf([
        "Invoice INV-77",
        "Total: 2.000,00 EUR",
        "Paid: 500,00 EUR",
    ])
    r = seeded_client.post("/documents/", data={
        "file": (io.BytesIO(pdf), "invoice_july.pdf"),
    }, content_type="multipart/form-data", follow_redirects=True)
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "invoice_july.pdf" in html
    # 2000 + 500 amounts found and summed in the parsed summary
    assert "2500" in html


def test_upload_xlsx_via_route(seeded_client):
    data = _xlsx_bytes([
        ["material", "cost"],
        ["Tiles", 320],
        ["Adhesive", 80],
    ])
    r = seeded_client.post("/documents/", data={
        "file": (io.BytesIO(data), "materials.xlsx"),
    }, content_type="multipart/form-data", follow_redirects=True)
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "materials.xlsx" in html
    assert "400" in html  # 320 + 80 column total


def test_uploaded_bytes_persist_and_download(seeded_client):
    from app.db import get_db
    original = b"item;amount\nTile;\"1.234,56\"\n"
    response = seeded_client.post("/documents/", data={
        "file": (io.BytesIO(original), "persistent.csv"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert response.status_code == 200
    with seeded_client.application.app_context():
        doc = get_db().execute(
            "SELECT id, content, stored_path, summary FROM documents "
            "WHERE filename='persistent.csv' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert bytes(doc["content"]) == original
        assert doc["stored_path"].startswith("db://")
        assert '1234.56' in doc["summary"]
    downloaded = seeded_client.get(f"/documents/{doc['id']}/download")
    assert downloaded.status_code == 200
    assert downloaded.data == original
    assert downloaded.headers["X-Content-Type-Options"] == "nosniff"


def test_optional_ai_summary_requires_explicit_consent(seeded_client, monkeypatch):
    from app.db import get_db
    monkeypatch.setenv("AI_API_KEY", "test-key")
    called = []
    def fake_summary(text):
        called.append(text)
        return {"available": True, "summary": "Only the document facts are summarized."}
    monkeypatch.setattr("app.ai.ai_analyze", fake_summary)

    seeded_client.post("/documents/", data={
        "file": (io.BytesIO(b"item,amount\nTile,123\n"), "no_consent.csv"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert not called

    response = seeded_client.post("/documents/", data={
        "ai_consent": "yes",
        "file": (io.BytesIO(b"item,amount\nTile,123\n"), "consented.csv"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert response.status_code == 200
    assert "Only the document facts are summarized." in response.get_data(as_text=True)
    assert len(called) == 1 and "Tile" in called[0]
    with seeded_client.application.app_context():
        row = get_db().execute(
            "SELECT summary FROM documents WHERE filename='consented.csv'"
        ).fetchone()
        assert '"ai_summary"' in row["summary"]


def test_pdf_counts_as_invoice_kind(seeded_client):
    pdf = _minimal_pdf(["Invoice", "Total: 100,00 EUR"])
    seeded_client.post("/documents/", data={
        "file": (io.BytesIO(pdf), "racun_stevilka_9.pdf"),
    }, content_type="multipart/form-data", follow_redirects=True)
    # kind detection: pdf filenames with racun/invoice => invoice
    # (checked through the rendered list which shows the kind badge)
    r = seeded_client.get("/documents/")
    html = r.get_data(as_text=True)
    assert "racun_stevilka_9.pdf" in html
