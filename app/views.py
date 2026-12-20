"""All application routes."""
import csv
import io
import json
import math
import os
import re
import tempfile
from datetime import date
import uuid

from flask import (Blueprint, current_app, flash, g, redirect, render_template,
                   request, send_file, url_for)

from .auth import admin_required, login_required
from .db import get_db
from .engine import all_projects, project_costs, run_scan, summary

main_bp = Blueprint("main", __name__)
dashboard_bp = Blueprint("dashboard", __name__)
analysis_bp = Blueprint("analysis", __name__)
documents_bp = Blueprint("documents", __name__)
reports_bp = Blueprint("reports", __name__)
settings_bp = Blueprint("settings", __name__)
admin_bp = Blueprint("admin", __name__)


def current_company():
    db = get_db()
    return db.execute(
        "SELECT * FROM companies WHERE owner_id = ?", (g.user["id"],)
    ).fetchone()


def t(key, **kwargs):
    """Shorthand for g.t — must be called inside request context."""
    return g.t(key, **kwargs)


def _number(form, key, *, default=0, maximum=1_000_000_000, allow_zero=True):
    """Parse bounded, finite non-negative numeric input for financial data."""
    raw = form.get(key)
    try:
        value = float(raw) if raw not in (None, "") else float(default)
    except (TypeError, ValueError):
        raise ValueError(f"Invalid number: {key}") from None
    if not math.isfinite(value) or value < 0 or value > maximum:
        raise ValueError(f"Out-of-range number: {key}")
    if not allow_zero and value == 0:
        raise ValueError(f"Value must be greater than zero: {key}")
    return value


def _iso_date(raw, field):
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw).isoformat()
    except ValueError:
        raise ValueError(f"Invalid date: {field}") from None


def _project_form_values(form, existing=None):
    name = (form.get("name") or "").strip() or (existing["name"] if existing else "")
    client = (form.get("client") or "").strip()
    project_type = form.get("type", "service")
    status = form.get("status", "active")
    if not name or len(name) > 180 or len(client) > 180:
        raise ValueError("Project and client names must be valid and under 180 characters.")
    if project_type not in {"construction", "installation", "maintenance", "agency", "service"}:
        raise ValueError("Invalid project type.")
    if status not in {"active", "completed", "cancelled"}:
        raise ValueError("Invalid project status.")
    start = _iso_date(form.get("start_date"), "start date")
    end = _iso_date(form.get("end_date"), "end date")
    if start and end and end < start:
        raise ValueError("End date cannot be before start date.")
    return (name, client, project_type, status,
            _number(form, "quoted_amount"),
            _number(form, "estimated_hours", maximum=1_000_000),
            _number(form, "estimated_material_cost"), start, end)


# ---------------------------------------------------------------- landing

@main_bp.route("/healthz")
def healthz():
    """Plain-text health probe: schema init + live DB round-trip."""
    parts = []
    init_err = current_app.config.get("DB_INIT_ERROR")
    db_err = None
    try:
        db = get_db()
        db.execute("SELECT 1 AS ok").fetchone()
    except Exception as e:  # noqa: BLE001 — probe must never raise
        db_err = f"{type(e).__name__}: {e}"
    ok = not init_err and not db_err
    parts.append(f"status={'ok' if ok else 'error'}")
    if not ok:
        current_app.logger.error("Database health check failed: init=%s probe=%s",
                                 init_err, db_err)
        # Avoid exposing connection hosts, usernames, or driver details publicly.
        parts.append("error=database_unavailable")
    else:
        parts.append("db=postgres" if _database_url_used() else "db=sqlite")
    return "\n".join(parts) + "\n", (200 if ok else 503)


def _database_url_used():
    from .db import _database_url
    try:
        return bool(_database_url())
    except Exception:
        return False


@main_bp.route("/")
def index():
    """Landing page.

    The scanner-preview card renders REAL numbers from the demo sample
    company (never hardcoded figures) and is explicitly labelled as sample
    data.  If the demo has not been seeded yet, the card is hidden.
    """
    demo = None
    try:
        db = get_db()
        from .engine import run_scan
        from .sample import DEMO_EMAIL
        row = db.execute(
            "SELECT id FROM companies WHERE owner_id="
            "(SELECT id FROM users WHERE email=?)", (DEMO_EMAIL,),
        ).fetchone()
        if row:
            findings = run_scan(db, row["id"])
            top = max(findings, key=lambda f: f.amount) if findings else None
            demo = {
                "total": sum(f.amount for f in findings),
                "n": len(findings),
                "crit": sum(1 for f in findings if f.severity == "critical"),
                "top": top,
            }
    except Exception:
        demo = None  # engine/db not ready — hide the card, never fabricate
    return render_template("landing.html", demo=demo)


# ---------------------------------------------------------------- dashboard

@dashboard_bp.route("/")
@login_required
def index():
    db = get_db()
    company = current_company()
    s = summary(db, company["id"])
    projects = s["projects"]

    months = db.execute(
        """
        SELECT substr(i.date, 1, 7) AS ym, SUM(i.amount) AS amt
        FROM invoices i JOIN projects p ON p.id = i.project_id
        WHERE p.company_id = ?
        GROUP BY ym ORDER BY ym DESC LIMIT 12
        """, (company["id"],),
    ).fetchall()
    trend = list(reversed([dict(m) for m in months]))

    margin_rows = sorted(
        [p for p in projects if p["calc_invoiced"] > 0],
        key=lambda p: -p["calc_invoiced"],
    )[:6]

    n = len(projects) or 1
    on_budget = sum(1 for p in projects
                    if p["quoted_amount"] > 0 and p["calc_total_cost"] <= p["quoted_amount"])
    billed = sum(1 for p in projects
                 if p["calc_invoiced"] > 0 and p["calc_unbilled_work"] == 0
                 and p["calc_unbilled_materials"] == 0)
    healthy = sum(1 for p in projects
                  if p["calc_margin"] is not None and p["calc_margin"] >= 0.15)
    on_track = sum(1 for p in projects if p["status"] != "cancelled")
    kpis = [
        {"label": t("dash.kpi.onbudget"), "value": round(100 * on_budget / n)},
        {"label": t("dash.kpi.ontrack"), "value": round(100 * on_track / n)},
        {"label": t("dash.kpi.marginhealthy"), "value": round(100 * healthy / n)},
        {"label": t("dash.kpi.billed"), "value": round(100 * billed / n)},
    ]
    return render_template(
        "dashboard.html", s=s, trend=trend, margin_rows=margin_rows, kpis=kpis,
        company=company,
    )


# ---------------------------------------------------------------- projects

@dashboard_bp.route("/projects")
@login_required
def projects_list():
    db = get_db()
    company = current_company()
    projects = all_projects(db, company["id"])
    q = (request.args.get("q") or "").strip().lower()
    if q:
        projects = [p for p in projects
                    if q in p["name"].lower()
                    or q in (p["client"] or "").lower()
                    or q in p["type"].lower()
                    or q in p["status"].lower()]
    return render_template("projects/list.html", projects=projects,
                           company=company, q=q)


@dashboard_bp.route("/projects/new", methods=("GET", "POST"))
@login_required
def project_new():
    db = get_db()
    company = current_company()
    if request.method == "POST":
        from .billing import can_create_project
        allowed, n, lim = can_create_project(db, company["id"])
        if not allowed:
            flash(t("bill.limit.projects", limit=lim), "error")
            return redirect(url_for("billing.index"))
        try:
            values = _project_form_values(request.form)
            pid = db.execute(
                """INSERT INTO projects
                   (company_id, name, client, type, status, quoted_amount,
                    estimated_hours, estimated_material_cost, start_date, end_date)
                   VALUES (?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                (company["id"], *values),
            ).fetchone()["id"]
            db.commit()
            flash(t("proj.created"), "success")
            return redirect(url_for("dashboard.project_detail", pid=pid))
        except ValueError as exc:
            flash(str(exc), "error")
    return render_template("projects/form.html", project=None, company=company)


@dashboard_bp.route("/projects/<int:pid>")
@login_required
def project_detail(pid):
    db = get_db()
    company = current_company()
    project = db.execute(
        "SELECT * FROM projects WHERE id = ? AND company_id = ?",
        (pid, company["id"]),
    ).fetchone()
    if project is None:
        return render_template("error.html", code=404, message="Project not found."), 404
    calc = project_costs(db, pid)
    work = db.execute(
        "SELECT * FROM work_entries WHERE project_id = ? ORDER BY date", (pid,)
    ).fetchall()
    materials = db.execute(
        "SELECT * FROM materials WHERE project_id = ? ORDER BY date", (pid,)
    ).fetchall()
    expenses = db.execute(
        "SELECT * FROM expenses WHERE project_id = ? ORDER BY date", (pid,)
    ).fetchall()
    invoices = db.execute(
        "SELECT * FROM invoices WHERE project_id = ? ORDER BY date", (pid,)
    ).fetchall()
    findings = [f for f in run_scan(db, company["id"]) if f.project_id == pid]
    return render_template(
        "projects/detail.html", project=project, calc=calc, work=work,
        materials=materials, expenses=expenses, invoices=invoices,
        findings=findings, company=company, today=date.today().isoformat(),
    )


@dashboard_bp.route("/projects/<int:pid>/edit", methods=("GET", "POST"))
@login_required
def project_edit(pid):
    db = get_db()
    company = current_company()
    project = db.execute(
        "SELECT * FROM projects WHERE id = ? AND company_id = ?",
        (pid, company["id"]),
    ).fetchone()
    if project is None:
        return render_template("error.html", code=404, message="Project not found."), 404
    if request.method == "POST":
        try:
            values = _project_form_values(request.form, project)
            db.execute(
                """UPDATE projects SET name=?, client=?, type=?, status=?,
                   quoted_amount=?, estimated_hours=?, estimated_material_cost=?,
                   start_date=?, end_date=? WHERE id=?""",
                (*values, pid),
            )
            db.commit()
            flash(t("proj.updated"), "success")
            return redirect(url_for("dashboard.project_detail", pid=pid))
        except ValueError as exc:
            flash(str(exc), "error")
    return render_template("projects/form.html", project=project, company=company)


def _entry(kind, table, pid, fields):
    """Insert a work/material/expense/invoice entry."""
    db = get_db()
    company = current_company()
    ok = db.execute(
        f"SELECT id FROM projects WHERE id = ? AND company_id = ?", (pid, company["id"])
    ).fetchone()
    if not ok:
        return False
    try:
        if kind == "work":
            db.execute(
                """INSERT INTO work_entries
                   (project_id, description, date, hours, worker, hourly_rate, billable, invoiced)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (pid, fields["description"], fields["date"], fields["hours"],
                 fields["worker"], fields["rate"],
                 1 if fields.get("billable") else 0,
                 1 if fields.get("invoiced") else 0),
            )
        elif kind == "material":
            db.execute(
                """INSERT INTO materials
                   (project_id, name, quantity, unit_cost, date, billable, invoiced)
                   VALUES (?,?,?,?,?,?,?)""",
                (pid, fields["name"], fields["quantity"], fields["unit_cost"],
                 fields["date"], 1 if fields.get("billable") else 0,
                 1 if fields.get("invoiced") else 0),
            )
        elif kind == "expense":
            db.execute(
                """INSERT INTO expenses (project_id, category, description, amount, date)
                   VALUES (?,?,?,?,?)""",
                (pid, fields["category"], fields["description"],
                 fields["amount"], fields["date"]),
            )
        elif kind == "invoice":
            db.execute(
                """INSERT INTO invoices (project_id, number, amount, date, status)
                   VALUES (?,?,?,?,?)""",
                (pid, fields["number"], fields["amount"], fields["date"],
                 fields.get("status", "sent")),
            )
        db.commit()
        return True
    except Exception:  # database errors must not leave a partial write
        db.rollback()
        current_app.logger.exception("Could not insert project entry")
        return False


@dashboard_bp.route("/projects/<int:pid>/add", methods=("POST",))
@login_required
def project_add_entry(pid):
    kind = request.form.get("kind")
    msg_key = {"work": "proj.work_added", "material": "proj.material_added",
               "expense": "proj.expense_added", "invoice": "proj.invoice_added"}.get(kind)
    try:
        if not msg_key:
            raise ValueError("Unknown entry type.")
        entry_date = _iso_date(request.form.get("date"), "entry date")
        if not entry_date:
            raise ValueError("Date is required.")
        fields = {"date": entry_date}
        if kind == "work":
            fields.update(
                description=(request.form.get("description") or "").strip(),
                worker=(request.form.get("worker") or "").strip(),
                hours=_number(request.form, "hours", maximum=1_000_000, allow_zero=False),
                rate=_number(request.form, "rate"),
                billable=request.form.get("billable"),
                invoiced=request.form.get("invoiced"),
            )
            if not fields["description"] or len(fields["description"]) > 240 \
                    or len(fields["worker"]) > 120:
                raise ValueError("Description is required and text must be under 240 characters.")
        elif kind == "material":
            fields.update(
                name=(request.form.get("material_name") or "").strip(),
                quantity=_number(request.form, "quantity", default=1,
                                 maximum=1_000_000_000, allow_zero=False),
                unit_cost=_number(request.form, "unit_cost"),
                billable=request.form.get("billable"),
                invoiced=request.form.get("invoiced"),
            )
            if not fields["name"] or len(fields["name"]) > 180:
                raise ValueError("Material name is required and must be under 180 characters.")
        elif kind == "expense":
            fields.update(
                category=request.form.get("category", "other"),
                description=(request.form.get("description") or "").strip(),
                amount=_number(request.form, "amount", allow_zero=False),
            )
            if fields["category"] not in {"transport", "equipment", "subcontract", "permits", "other"}:
                raise ValueError("Invalid expense category.")
            if len(fields["description"]) > 240:
                raise ValueError("Description must be under 240 characters.")
        else:  # invoice
            fields.update(
                number=(request.form.get("number") or "").strip(),
                amount=_number(request.form, "amount", allow_zero=False),
                status=request.form.get("invoice_status", "sent"),
            )
            if not fields["number"] or len(fields["number"]) > 100:
                raise ValueError("Invoice number is required and must be under 100 characters.")
            if fields["status"] not in {"draft", "sent", "paid"}:
                raise ValueError("Invalid invoice status.")
        if not _entry(kind, None, pid, fields):
            raise ValueError("Entry could not be saved.")
        flash(t(msg_key), "success")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("dashboard.project_detail", pid=pid))


@dashboard_bp.route("/projects/<int:pid>/delete", methods=("POST",))
@login_required
def project_delete(pid):
    db = get_db()
    company = current_company()
    db.execute("DELETE FROM projects WHERE id = ? AND company_id = ?",
               (pid, company["id"]))
    db.commit()
    flash("Project deleted.", "success")
    return redirect(url_for("dashboard.projects_list"))


@dashboard_bp.route("/entries/<table>/<int:eid>/delete", methods=("POST",))
@login_required
def entry_delete(table, eid):
    allowed = {"work_entries", "materials", "expenses", "invoices"}
    if table not in allowed:
        return "Forbidden", 403
    db = get_db()
    company = current_company()
    db.execute(
        f"""DELETE FROM {table} WHERE id = ? AND project_id IN
            (SELECT id FROM projects WHERE company_id = ?)""",
        (eid, company["id"]),
    )
    db.commit()
    return redirect(request.referrer or url_for("dashboard.projects_list"))


# ---------------------------------------------------------------- analysis

@analysis_bp.route("/")
@login_required
def index():
    db = get_db()
    company = current_company()
    all_f = run_scan(db, company["id"])
    crit = sum(1 for f in all_f if f.severity == "critical")
    warn = sum(1 for f in all_f if f.severity == "warning")
    findings = all_f
    sev = request.args.get("severity")
    if sev in ("critical", "warning", "info"):
        findings = [f for f in all_f if f.severity == sev]
    total = sum(f.amount for f in findings)
    return render_template(
        "analysis/index.html", findings=findings, total=total, crit=crit, warn=warn,
        severity=sev or "", company=company,
    )


@analysis_bp.route("/export")
@login_required
def export():
    db = get_db()
    company = current_company()
    findings = run_scan(db, company["id"])
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["id", "severity", "category", "project", "title", "amount_eur",
                "calculation"])
    for f in findings:
        calc = g.t(f.calc_key, **f.calc_params)
        w.writerow([f.id, f.severity, f.category, f.project_name,
                    g.t(f.title_key), f"{f.amount:.2f}", calc])
    out.seek(0)
    return send_file(
        io.BytesIO(out.read().encode("utf-8-sig")),
        mimetype="text/csv", as_attachment=True,
        download_name="margin_radar_findings.csv",
    )


# ---------------------------------------------------------------- documents

ALLOWED_EXT = {".csv", ".txt", ".json", ".pdf", ".xlsx", ".xlsm"}

_AMOUNT_RE = re.compile(
    r"(\d[\d.,\s]*)\s*(?:€|EUR)|€\s*(\d[\d.,\s]*)|(\d[\d.,\s]*)\s*EUR"
)


def _parse_amount(raw):
    """Parse a numeric string in either English or European notation.

    '1,250.00' -> 1250.00 (EN)   '1.234,56' -> 1234.56 (EU)
    '1.250'    -> 1250   (EU thousands)   '250.00' -> 250.00
    """
    raw = raw.replace(" ", "").replace("\u00a0", "").strip()
    if not raw:
        return None
    has_c, has_d = "," in raw, "." in raw
    if has_c and has_d:
        # the right-most separator is the decimal mark
        if raw.rfind(",") > raw.rfind("."):
            raw = raw.replace(".", "").replace(",", ".")
        else:
            raw = raw.replace(",", "")
    elif has_c:
        parts = raw.split(",")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3):
            raw = raw.replace(",", "")   # 1,250 / 1,250,000
        else:
            raw = raw.replace(",", ".")  # 12,50
    elif has_d:
        parts = raw.split(".")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3
                              and len(parts[0]) <= 3):
            raw = raw.replace(".", "")   # 1.250 / 1.234.567 (EU grouping)
    try:
        return float(raw)
    except ValueError:
        return None


def _numeric_cell(value):
    """Read a spreadsheet/CSV numeric cell with EN or EU separators."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = float(value)
        return value if math.isfinite(value) else None
    text = str(value if value is not None else "").strip()
    text = re.sub(r"\s*(?:€|EUR)\s*", "", text, flags=re.IGNORECASE)
    return _parse_amount(text)


def _amounts_from_text(content):
    """Extract €/EUR amounts from free text (invoices, PDFs, txt)."""
    nums = []
    for groups in _AMOUNT_RE.findall(content):
        raw = next((g for g in groups if g), "")
        val = _parse_amount(raw)
        if val is not None:
            nums.append(val)
    return nums


def parse_upload(path, filename):
    """Deterministic parser for CSV / TXT / JSON / PDF / Excel.

    Returns a summary dict.  PDF text is extracted with pypdf and amounts
    are found with the same regex as txt; xlsx totals are computed per
    column like CSV.  No network, no AI claims — everything is derived
    from the uploaded file itself.
    """
    ext = os.path.splitext(filename)[1].lower()
    summary = {"filename": filename, "ext": ext, "rows": 0, "parsed": False,
               "totals": {}, "items": []}

    if ext == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            return summary
        try:
            reader = PdfReader(path)
            text = "\n".join((page.extract_text() or "")
                             for page in reader.pages)
        except Exception:  # corrupt / encrypted pdf
            return summary
        nums = _amounts_from_text(text)
        if nums:
            summary["totals"]["amounts_found"] = len(nums)
            summary["totals"]["sum"] = round(sum(nums), 2)
            summary["parsed"] = True
        lines = [l for l in text.splitlines() if l.strip()]
        summary["rows"] = len(lines)
        summary["items"] = [{"line": l} for l in lines[:50]]
        return summary

    if ext in (".xlsx", ".xlsm"):
        try:
            import openpyxl
        except ImportError:
            return summary
        try:
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        except Exception:  # corrupt workbook
            return summary
        try:
            ws = wb.active
            rows = []
            for row in ws.iter_rows(values_only=True):
                if any(c is not None for c in row):
                    rows.append(row)
            summary["rows"] = max(0, len(rows) - 1)  # minus header
            summary["parsed"] = bool(rows)
            if rows:
                header = [str(h) if h is not None else f"col{i+1}"
                          for i, h in enumerate(rows[0])]
                for ci, col in enumerate(header):
                    vals = []
                    for r in rows[1:]:
                        v = r[ci] if ci < len(r) else None
                        value = _numeric_cell(v)
                        if value is not None:
                            vals.append(value)
                    if vals and len(vals) >= max(1, (len(rows) - 1) // 2):
                        summary["totals"][col] = round(sum(vals), 2)
                summary["items"] = [
                    {header[i]: (str(v) if v is not None else "")
                     for i, v in enumerate(r)}
                    for r in rows[1:51]
                ]
        finally:
            wb.close()
        return summary

    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
            content = fh.read()
    except OSError:
        return summary

    if ext == ".json":
        try:
            data = json.loads(content)
            if isinstance(data, list):
                summary["rows"] = len(data)
                summary["items"] = data[:50]
                summary["parsed"] = True
            elif isinstance(data, dict):
                summary["rows"] = 1
                summary["items"] = [data]
                summary["parsed"] = True
        except json.JSONDecodeError:
            pass
    elif ext == ".csv":
        try:
            try:
                dialect = csv.Sniffer().sniff(content[:4096], delimiters=",;\t")
            except csv.Error:
                dialect = csv.excel
            reader = csv.DictReader(io.StringIO(content), dialect=dialect)
            rows = list(reader)
            summary["rows"] = len(rows)
            summary["parsed"] = bool(rows)
            # numeric totals per column
            if rows:
                for col in rows[0].keys():
                    vals = []
                    for r in rows:
                        value = _numeric_cell(r.get(col))
                        if value is not None:
                            vals.append(value)
                    if vals and len(vals) >= max(1, len(rows) // 2):
                        summary["totals"][col] = round(sum(vals), 2)
                summary["items"] = rows[:50]
        except csv.Error:
            pass
    else:  # txt — invoice-like extraction
        nums = _amounts_from_text(content)
        if nums:
            summary["totals"]["amounts_found"] = len(nums)
            summary["totals"]["sum"] = round(sum(nums), 2)
            summary["parsed"] = True
        # date-like and line count
        summary["rows"] = len([l for l in content.splitlines() if l.strip()])
        summary["items"] = [{"line": l} for l in content.splitlines()[:50] if l.strip()]
    return summary


@documents_bp.route("/", methods=("GET", "POST"))
@login_required
def index():
    db = get_db()
    company = current_company()
    if request.method == "POST":
        from .billing import limits_for
        if not limits_for(db, company["id"])["can_upload_documents"]:
            flash(t("bill.limit.documents"), "error")
            return redirect(url_for("billing.index"))
        f = request.files.get("file")
        if not f or not f.filename:
            flash("No file selected.", "error")
            return redirect(url_for("documents.index"))
        ext = os.path.splitext(f.filename)[1].lower()
        if ext not in ALLOWED_EXT:
            flash(t("an.unsupported"), "error")
            return redirect(url_for("documents.index"))
        if f.content_length and f.content_length > current_app.config["MAX_CONTENT_LENGTH"]:
            flash(t("an.too_big"), "error")
            return redirect(url_for("documents.index"))
        blob = f.read(current_app.config["MAX_CONTENT_LENGTH"] + 1)
        if not blob or len(blob) > current_app.config["MAX_CONTENT_LENGTH"]:
            flash(t("an.too_big") if blob else "The selected file is empty.", "error")
            return redirect(url_for("documents.index"))
        # Parse from a short-lived temp file, then persist the original bytes
        # in PostgreSQL/SQLite so a Vercel instance restart cannot lose it.
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=current_app.config["UPLOAD_FOLDER"], prefix="parse-",
                suffix=ext, delete=False
            ) as tmp:
                tmp.write(blob)
                tmp_path = tmp.name
            summary_data = parse_upload(tmp_path, f.filename)
        except OSError:
            current_app.logger.exception("Could not stage uploaded document")
            flash("The document could not be processed. Please retry.", "error")
            return redirect(url_for("documents.index"))
        finally:
            if tmp_path:
                try:
                    os.remove(tmp_path)
                except OSError:
                    current_app.logger.warning("Temporary upload cleanup failed")
        if request.form.get("ai_consent") == "yes":
            from .ai import ai_analyze, ai_configured
            if ai_configured():
                excerpts = summary_data.get("items") or []
                excerpt_text = "\n".join(
                    item if isinstance(item, str)
                    else json.dumps(item, ensure_ascii=False, default=str)
                    for item in excerpts
                )
                ai_result = ai_analyze(excerpt_text)
                if ai_result.get("available") and ai_result.get("summary"):
                    summary_data["ai_summary"] = ai_result["summary"]
        kind = ("invoice" if "invoice" in f.filename.lower() or "racun" in f.filename.lower()
                or "račun" in f.filename.lower() or ext == ".pdf"
                else "spreadsheet" if ext in (".csv", ".xlsx", ".xlsm")
                else "report" if "report" in f.filename.lower() else "other")
        path = "db://" + uuid.uuid4().hex
        db.execute(
            """INSERT INTO documents
               (company_id, filename, stored_path, content, kind, size, summary)
               VALUES (?,?,?,?,?,?,?)""",
            (company["id"], f.filename, path, blob, kind, len(blob),
             json.dumps(summary_data, ensure_ascii=False)),
        )
        db.commit()
        flash(t("an.uploaded"), "success")
        return redirect(url_for("documents.index"))
    docs = db.execute(
        """SELECT id, company_id, filename, stored_path, kind, size, summary, uploaded_at
           FROM documents WHERE company_id = ? ORDER BY uploaded_at DESC""",
        (company["id"],),
    ).fetchall()
    parsed = []
    for d in docs:
        try:
            s = json.loads(d["summary"] or "{}")
        except json.JSONDecodeError:
            s = {}
        parsed.append((d, s))
    from .ai import ai_configured
    return render_template("documents/index.html", docs=parsed, company=company,
                           ai_ready=ai_configured())


@documents_bp.route("/<int:did>/download")
@login_required
def download(did):
    db = get_db()
    company = current_company()
    doc = db.execute(
        "SELECT * FROM documents WHERE id = ? AND company_id = ?",
        (did, company["id"]),
    ).fetchone()
    if not doc:
        return "Document not found", 404
    content = doc["content"]
    if content is not None:
        response = send_file(
            io.BytesIO(bytes(content)), mimetype="application/octet-stream",
            as_attachment=True, download_name=doc["filename"], max_age=0,
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
    # Backward compatibility for older local uploads; never serve paths
    # outside the configured upload directory.
    if doc["stored_path"].startswith("db://"):
        return "Document content is unavailable", 404
    path = os.path.realpath(doc["stored_path"])
    root = os.path.realpath(current_app.config["UPLOAD_FOLDER"])
    if os.path.commonpath([path, root]) != root or not os.path.isfile(path):
        return "Document content is unavailable", 404
    response = send_file(path, mimetype="application/octet-stream",
                         as_attachment=True, download_name=doc["filename"], max_age=0)
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@documents_bp.route("/<int:did>/delete", methods=("POST",))
@login_required
def delete(did):
    db = get_db()
    company = current_company()
    doc = db.execute(
        "SELECT id, stored_path FROM documents WHERE id = ? AND company_id = ?",
        (did, company["id"]),
    ).fetchone()
    if doc:
        if not doc["stored_path"].startswith("db://"):
            try:
                os.remove(doc["stored_path"])
            except OSError:
                pass
        db.execute("DELETE FROM documents WHERE id = ?", (did,))
        db.commit()
    return redirect(url_for("documents.index"))


# ---------------------------------------------------------------- reports

def _csv_response(rows, name):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerows(rows)
    out.seek(0)
    return send_file(
        io.BytesIO(out.read().encode("utf-8-sig")),
        mimetype="text/csv", as_attachment=True, download_name=name,
    )


@reports_bp.route("/")
@login_required
def index():
    db = get_db()
    company = current_company()
    s = summary(db, company["id"])
    projects = s["projects"]

    # by type
    by_type = {}
    for p in projects:
        d = by_type.setdefault(p["type"], {"revenue": 0, "cost": 0, "count": 0})
        d["revenue"] += p["calc_invoiced"]
        d["cost"] += p["calc_total_cost"]
        d["count"] += 1
    type_rows = [{"type": k, **v,
                  "margin": (v["revenue"] - v["cost"]) / v["revenue"] if v["revenue"] else 0}
                 for k, v in by_type.items()]

    # cost breakdown
    breakdown = {
        "labor": sum(p["calc_labor"] for p in projects),
        "materials": sum(p["calc_materials"] for p in projects),
        "expenses": sum(p["calc_expenses"] for p in projects),
    }

    # monthly profit trend
    months = db.execute(
        """
        SELECT substr(i.date, 1, 7) AS ym, SUM(i.amount) AS revenue
        FROM invoices i JOIN projects p ON p.id = i.project_id
        WHERE p.company_id = ? GROUP BY ym ORDER BY ym
        """, (company["id"],),
    ).fetchall()
    monthly = []
    for m in months:
        cost = db.execute(
            """
            SELECT COALESCE(
              (SELECT SUM(hours*hourly_rate) FROM work_entries w
                 JOIN projects p2 ON p2.id=w.project_id
                WHERE p2.company_id=? AND substr(w.date, 1, 7)=?), 0)
            + COALESCE(
              (SELECT SUM(amount) FROM expenses e JOIN projects p3 ON p3.id=e.project_id
                WHERE p3.company_id=? AND substr(e.date, 1, 7)=?), 0)
            AS cost
            """, (company["id"], m["ym"], company["id"], m["ym"]),
        ).fetchone()["cost"]
        monthly.append({"ym": m["ym"], "revenue": m["revenue"], "cost": cost,
                        "profit": m["revenue"] - cost})
    return render_template("reports/index.html", s=s, type_rows=type_rows,
                           breakdown=breakdown, monthly=monthly, company=company)


@reports_bp.route("/export/<what>")
@login_required
def export(what):
    db = get_db()
    company = current_company()
    s = summary(db, company["id"])
    if what == "projects":
        rows = [["name", "client", "type", "status", "quoted", "cost", "invoiced",
                 "profit", "margin_pct"]]
        for p in s["projects"]:
            rows.append([p["name"], p["client"], p["type"], p["status"],
                         f"{p['quoted_amount']:.2f}", f"{p['calc_total_cost']:.2f}",
                         f"{p['calc_invoiced']:.2f}", f"{p['calc_profit']:.2f}",
                         f"{(p['calc_margin'] or 0)*100:.1f}"])
        return _csv_response(rows, "projects.csv")
    if what == "summary":
        rows = [["metric", "value_eur"],
                ["revenue", f"{s['revenue']:.2f}"],
                ["costs", f"{s['costs']:.2f}"],
                ["gross_profit", f"{s['profit']:.2f}"],
                ["gross_margin_pct", f"{s['margin']*100:.1f}"],
                ["detected_leakage", f"{s['recoverable']:.2f}"],
                ["projects", str(s['project_count'])]]
        return _csv_response(rows, "summary.csv")
    return "Unknown report", 404


# ---------------------------------------------------------------- settings

@settings_bp.route("/", methods=("GET", "POST"))
@login_required
def index():
    db = get_db()
    company = current_company()
    if request.method == "POST":
        if request.form.get("form") == "company":
            db.execute(
                "UPDATE companies SET name=?, industry=? WHERE id=?",
                (request.form.get("company_name", company["name"]).strip(),
                 request.form.get("industry", "").strip(), company["id"]),
            )
            db.commit()
            flash(t("set.saved"), "success")
        elif request.form.get("form") == "profile":
            db.execute(
                "UPDATE users SET name=?, lang=? WHERE id=?",
                (request.form.get("name", g.user["name"]).strip(),
                 request.form.get("lang", "en"), g.user["id"]),
            )
            db.commit()
            flash(t("set.saved"), "success")
        elif request.form.get("form") == "sample":
            from .sample import load_sample
            load_sample(db, company["id"], reset=bool(request.form.get("reset")))
            flash(t("set.reset_done" if request.form.get("reset") else "set.sample_loaded"),
                  "success")
        return redirect(url_for("settings.index"))
    return render_template("settings/index.html", company=company)


# ---------------------------------------------------------------- admin

@admin_bp.route("/")
@admin_required
def index():
    db = get_db()
    users = db.execute("SELECT * FROM users ORDER BY created_at DESC").fetchall()
    companies = db.execute(
        """SELECT c.*, u.name AS owner_name,
                  (SELECT tier FROM subscriptions WHERE company_id=c.id) AS tier
           FROM companies c JOIN users u ON u.id=c.owner_id"""
    ).fetchall()
    n_projects = db.execute("SELECT COUNT(*) AS n FROM projects").fetchone()["n"]
    n_docs = db.execute("SELECT COUNT(*) AS n FROM documents").fetchone()["n"]
    # platform-wide statistics across all companies (real scans, no estimates)
    from .engine import run_scan
    leakage = 0.0
    n_findings = 0
    n_critical = 0
    per_company = {}
    for c in companies:
        fs = run_scan(db, c["id"])
        cl = sum(f.amount for f in fs)
        per_company[c["id"]] = cl
        leakage += cl
        n_findings += len(fs)
        n_critical += sum(1 for f in fs if f.severity == "critical")
    tiers = db.execute(
        "SELECT tier, COUNT(*) AS n FROM subscriptions GROUP BY tier"
    ).fetchall()
    return render_template(
        "admin/index.html", users=users, companies=companies,
        n_projects=n_projects, n_docs=n_docs, leakage=leakage, tiers=tiers,
        n_findings=n_findings, n_critical=n_critical,
        per_company=per_company,
    )


@admin_bp.route("/users/<int:uid>/role", methods=("POST",))
@admin_required
def toggle_role(uid):
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if user:
        new_role = "user" if user["role"] == "admin" else "admin"
        db.execute("UPDATE users SET role=? WHERE id=?", (new_role, uid))
        db.commit()
        flash(t("adm.updated"), "success")
    return redirect(url_for("admin.index"))
