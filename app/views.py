"""All application routes."""
import csv
import io
import json
import math
import os
import re
import tempfile
from datetime import date, datetime
from zoneinfo import ZoneInfo
import uuid

from flask import (Blueprint, current_app, flash, g, redirect, render_template,
                   request, send_file, session, url_for)

from .auth import admin_required, login_required
from .db import get_db
from .engine import all_projects, project_costs, run_scan, summary
from .i18n import SL, translate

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


def _is_shared_demo(db, company_id):
    from .sample import DEMO_EMAIL
    owner = db.execute(
        """SELECT u.email, c.sample_data FROM companies c JOIN users u ON u.id=c.owner_id
           WHERE c.id=?""", (company_id,),
    ).fetchone()
    return bool(owner and owner["sample_data"] and owner["email"] == DEMO_EMAIL)


def t(key, **kwargs):
    """Shorthand for g.t — must be called inside request context."""
    return g.t(key, **kwargs)


def _monthly_financials(db, company_id):
    """Revenue uses invoice dates; costs use their own entry dates."""
    totals = {}
    queries = (
        ("revenue", """SELECT substr(i.date,1,7) AS ym, SUM(i.amount) AS value
                       FROM invoices i JOIN projects p ON p.id=i.project_id
                       WHERE p.company_id=? AND i.status IN ('sent','paid') GROUP BY ym"""),
        ("labor", """SELECT substr(w.date,1,7) AS ym, SUM(w.hours*w.hourly_rate) AS value
                       FROM work_entries w JOIN projects p ON p.id=w.project_id
                       WHERE p.company_id=? GROUP BY ym"""),
        ("materials", """SELECT substr(m.date,1,7) AS ym, SUM(m.quantity*m.unit_cost) AS value
                           FROM materials m JOIN projects p ON p.id=m.project_id
                           WHERE p.company_id=? GROUP BY ym"""),
        ("expenses", """SELECT substr(e.date,1,7) AS ym, SUM(e.amount) AS value
                           FROM expenses e JOIN projects p ON p.id=e.project_id
                           WHERE p.company_id=? GROUP BY ym"""),
    )
    for key, sql in queries:
        for row in db.execute(sql, (company_id,)).fetchall():
            totals.setdefault(row["ym"], {"revenue": 0.0, "labor": 0.0,
                                           "materials": 0.0, "expenses": 0.0})
            totals[row["ym"]][key] = float(row["value"] or 0)
    if not totals:
        return []
    first, last = min(totals), max(totals)
    cursor = date(int(first[:4]), int(first[5:7]), 1)
    end = date(int(last[:4]), int(last[5:7]), 1)
    months = []
    while cursor <= end:
        ym = cursor.strftime("%Y-%m")
        values = totals.get(ym, {"revenue": 0.0, "labor": 0.0,
                                 "materials": 0.0, "expenses": 0.0})
        cost = values["labor"] + values["materials"] + values["expenses"]
        months.append({"ym": ym, "revenue": values["revenue"], "labor": values["labor"],
                       "materials": values["materials"], "expenses": values["expenses"],
                       "cost": cost, "profit": values["revenue"] - cost})
        cursor = date(cursor.year + (cursor.month == 12),
                      1 if cursor.month == 12 else cursor.month + 1, 1)
    return months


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
    quoted = _number(form, "quoted_amount")
    offer_date = _iso_date(form.get("offer_date"), "offer date")
    last_activity = _iso_date(form.get("last_activity_date"), "last activity date")
    if quoted > 0 and not offer_date:
        offer_date = (existing["offer_date"] if existing and "offer_date" in existing.keys()
                      else start or date.today().isoformat())
    return (name, client, project_type, status, quoted,
            _number(form, "estimated_hours", maximum=1_000_000),
            _number(form, "estimated_material_cost"), start, end, offer_date, last_activity)


# ---------------------------------------------------------------- landing

def _legal_context():
    return {
        "provider_name": os.environ.get("LEGAL_PROVIDER_NAME", ""),
        "provider_address": os.environ.get("LEGAL_PROVIDER_ADDRESS", ""),
        "provider_registration": os.environ.get("LEGAL_REGISTRATION_ID", ""),
        "provider_vat": os.environ.get("LEGAL_VAT_ID", ""),
        "contact_email": os.environ.get("SUPPORT_EMAIL", ""),
    }


@main_bp.route("/kaj-deluje")
def capabilities():
    """Public, current-state feature list in the visitor's selected language."""
    return render_template("capabilities.html")


@main_bp.route("/sample-demo")
def sample_demo():
    """Open the shared read-only sample workspace without a registration form."""
    from .sample import DEMO_EMAIL

    demo = get_db().execute(
        "SELECT id FROM users WHERE email=?", (DEMO_EMAIL,),
    ).fetchone()
    if not demo:
        return render_template("error.html", code=503,
                               message=t("demo.unavailable")), 503
    selected_lang = g.lang
    session.clear()
    session["lang"] = selected_lang
    session["user_id"] = demo["id"]
    session["public_sample_demo"] = True
    return redirect(url_for("dashboard.index"))


@main_bp.route("/terms")
def terms():

    return render_template("legal/terms.html", legal=_legal_context())


@main_bp.route("/privacy")
def privacy():
    return render_template("legal/privacy.html", legal=_legal_context())


@main_bp.route("/provider")
def provider():
    return render_template("legal/provider.html", legal=_legal_context())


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
                "actual_loss": sum(f.amount for f in findings if f.impact == "actual_loss"),
                "unbilled": sum(f.amount for f in findings if f.impact == "unbilled"),
                "risk_count": sum(1 for f in findings if f.impact == "risk"),
                "n": len(findings),
                "crit": sum(1 for f in findings if f.severity == "critical"),
                "top": top,
            }
    except Exception:
        demo = None  # engine/db not ready — hide the card, never fabricate
    return render_template("landing.html", demo=demo)


# ---------------------------------------------------------------- dashboard

@dashboard_bp.route("/pomoc")
@login_required
def help_page():
    return render_template("help.html")


@dashboard_bp.route("/")
@login_required
def index():
    db = get_db()
    company = current_company()
    s = summary(db, company["id"])
    projects = s["projects"]
    action_states = _sync_scanner_actions(
        db, company["id"], s["findings"], session_only=_is_shared_demo(db, company["id"])
    )
    open_unbilled = [
        f for f in s["findings"]
        if f.impact == "unbilled"
        and action_states.get(f.id, {}).get("status", "open") == "open"
    ]
    billing_today_total = sum(f.amount for f in open_unbilled)
    billing_today_count = len(open_unbilled)
    billing_today_minutes = sum(action_states[f.id]["minutes"] for f in open_unbilled)

    trend = _monthly_financials(db, company["id"])
    trend_range = f"{trend[0]['ym']} — {trend[-1]['ym']}" if trend else ""
    margin_rows = sorted(
        [p for p in projects if p["calc_invoiced"] > 0],
        key=lambda p: -p["calc_invoiced"],
    )[:6]
    return render_template(
        "dashboard.html", s=s, trend=trend, trend_range=trend_range,
        margin_rows=margin_rows, company=company,
        billing_today_total=billing_today_total,
        billing_today_count=billing_today_count,
        billing_today_minutes=billing_today_minutes,
    )


# ---------------------------------------------------------------- projects

@dashboard_bp.route("/projects")
@login_required
def projects_list():
    db = get_db()
    company = current_company()
    projects = all_projects(db, company["id"])
    q = (request.args.get("q") or "").strip().lower()
    status_filter = request.args.get("status", "")
    type_filter = request.args.get("type", "")
    if type_filter not in {"construction", "installation", "maintenance", "agency", "service"}:
        type_filter = ""
    if status_filter not in {"active", "completed", "cancelled"}:
        status_filter = ""
    sort = request.args.get("sort", "date_desc")
    if sort not in {"date_desc", "date_asc", "margin_low", "margin_high", "status"}:
        sort = "date_desc"
    if q:
        projects = [p for p in projects
                    if q in p["name"].lower()
                    or q in (p["client"] or "").lower()
                    or q in p["type"].lower()
                    or q in p["status"].lower()]
    if status_filter:
        projects = [p for p in projects if p["status"] == status_filter]
    if type_filter:
        projects = [p for p in projects if p["type"] == type_filter]
    if sort == "date_asc":
        projects.sort(key=lambda p: p["start_date"] or p["created_at"] or "")
    elif sort == "margin_low":
        projects.sort(key=lambda p: (p["status"] != "completed", p["calc_margin"] or 0))
    elif sort == "margin_high":
        projects.sort(key=lambda p: (p["status"] != "completed", -(p["calc_margin"] or 0)))
    elif sort == "status":
        projects.sort(key=lambda p: ({"active": 0, "completed": 1, "cancelled": 2}.get(p["status"], 3),
                                     p["name"].lower()))
    else:
        projects.sort(key=lambda p: p["start_date"] or p["created_at"] or "", reverse=True)
    return render_template("projects/list.html", projects=projects,
                           company=company, q=q, sort=sort,
                           status_filter=status_filter, type_filter=type_filter)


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
                    estimated_hours, estimated_material_cost, start_date, end_date, offer_date, last_activity_date)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                (company["id"], *values),
            ).fetchone()["id"]
            db.commit()
            flash(t("proj.created"), "success")
            return redirect(url_for("dashboard.project_detail", pid=pid))
        except ValueError as exc:
            flash(str(exc), "error")
    return render_template("projects/form.html", project=None, company=company, today=date.today().isoformat())


def _project_findings(db, company_id, project_id):
    """Return this project's existing scanner findings without changing any totals."""
    return [f for f in run_scan(db, company_id) if f.project_id == project_id]


def _unbilled_breakdown(findings):
    amounts = {"work": 0.0, "materials": 0.0, "other": 0.0}
    for finding in findings:
        if finding.impact != "unbilled":
            continue
        category = "work" if finding.category == "unbilled" else (
            "materials" if finding.category == "materials" else "other"
        )
        amounts[category] += finding.amount
    return amounts, sum(amounts.values())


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
        return render_template("error.html", code=404, message=t("common.not_found")), 404
    calc = project_costs(db, pid)
    if project["status"] == "active":
        calc["margin"] = None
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
    findings = _project_findings(db, company["id"], pid)
    _, unbilled_total = _unbilled_breakdown(findings)
    entry_draft = session.pop(f"entry_draft_{pid}", {})
    return render_template(
        "projects/detail.html", project=project, calc=calc, work=work,
        materials=materials, expenses=expenses, invoices=invoices,
        findings=findings, unbilled_total=unbilled_total,
        company=company, today=date.today().isoformat(),
        entry_draft=entry_draft,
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
        return render_template("error.html", code=404, message=t("common.not_found")), 404

    form_values = {}
    show_unbilled_warning = False
    unbilled_findings = _project_findings(db, company["id"], pid)
    unbilled_breakdown, unbilled_total = _unbilled_breakdown(unbilled_findings)
    if request.method == "POST":
        form_values = request.form.to_dict()
        try:
            values = _project_form_values(request.form, project)
            is_new_completion = project["status"] != "completed" and values[3] == "completed"
            confirmed = request.form.get("confirm_unbilled_completion") == "1"
            if is_new_completion and unbilled_total > 0 and not confirmed:
                show_unbilled_warning = True
                return render_template(
                    "projects/form.html", project=project, company=company,
                    form_values=form_values, unbilled_breakdown=unbilled_breakdown,
                    unbilled_total=unbilled_total,
                    show_unbilled_warning=show_unbilled_warning,
                )
            db.execute(
                """UPDATE projects SET name=?, client=?, type=?, status=?,
                   quoted_amount=?, estimated_hours=?, estimated_material_cost=?,
                   start_date=?, end_date=?, offer_date=?, last_activity_date=? WHERE id=?""",
                (*values, pid),
            )
            db.commit()
            flash(t("proj.updated"), "success")
            return redirect(url_for("dashboard.project_detail", pid=pid))
        except ValueError as exc:
            flash(str(exc), "error")
    return render_template(
        "projects/form.html", project=project, company=company,
        form_values=form_values, unbilled_breakdown=unbilled_breakdown,
        unbilled_total=unbilled_total,
        show_unbilled_warning=show_unbilled_warning,
    )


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
                """INSERT INTO invoices (project_id, number, amount, date, due_date, status)
                   VALUES (?,?,?,?,?,?)""",
                (pid, fields["number"], fields["amount"], fields["date"],
                 fields.get("due_date"), fields.get("status", "sent")),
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
                due_date=_iso_date(request.form.get("due_date"), "due date"),
                status=request.form.get("invoice_status", "sent"),
            )
            if not fields["number"] or len(fields["number"]) > 100:
                raise ValueError("Invoice number is required and must be under 100 characters.")
            if fields["status"] not in {"draft", "sent", "paid"}:
                raise ValueError("Invalid invoice status.")
            if fields["due_date"] and fields["due_date"] < fields["date"]:
                raise ValueError("Due date cannot be before invoice date.")
        if not _entry(kind, None, pid, fields):
            raise ValueError("Entry could not be saved.")
        session.pop(f"entry_draft_{pid}", None)
        flash(t(msg_key), "success")
    except ValueError:
        session[f"entry_draft_{pid}"] = {
            "kind": kind,
            "values": {k: v for k, v in request.form.items() if k != "csrf_token"},
        }
        flash(t("validation.invalid_entry"), "error")
    return redirect(url_for("dashboard.project_detail", pid=pid))


@dashboard_bp.route("/projects/<int:pid>/delete", methods=("POST",))
@login_required
def project_delete(pid):
    db = get_db()
    company = current_company()
    project = db.execute(
        "SELECT id, name FROM projects WHERE id=? AND company_id=?",
        (pid, company["id"]),
    ).fetchone()
    if project is None:
        flash(t("common.not_found"), "error")
        return redirect(url_for("dashboard.projects_list"))
    if request.form.get("confirmed") != "yes":
        return render_template(
            "projects/project_delete_confirm.html", project=project,
            company=company,
        )
    db.execute("DELETE FROM projects WHERE id = ? AND company_id = ?",
               (pid, company["id"]))
    db.commit()
    flash(t("proj.deleted"), "success")
    return redirect(url_for("dashboard.projects_list"))


@dashboard_bp.route("/entries/<table>/<int:eid>/edit", methods=("GET", "POST"))
@login_required
def entry_edit(table, eid):
    kinds = {"work_entries": "work", "materials": "material",
             "expenses": "expense", "invoices": "invoice"}
    kind = kinds.get(table)
    if not kind:
        return render_template("error.html", code=404, message=t("common.not_found")), 404
    db = get_db()
    company = current_company()
    row = db.execute(
        f"SELECT e.* FROM {table} e JOIN projects p ON p.id=e.project_id "
        "WHERE e.id=? AND p.company_id=?", (eid, company["id"]),
    ).fetchone()
    if not row:
        return render_template("error.html", code=404, message=t("common.not_found")), 404
    entry = dict(row)
    if request.method == "POST":
        try:
            entry_date = _iso_date(request.form.get("date"), "entry date")
            if not entry_date:
                raise ValueError("Date is required.")
            if kind == "work":
                description = (request.form.get("description") or "").strip()
                worker = (request.form.get("worker") or "").strip()
                hours = _number(request.form, "hours", maximum=1_000_000, allow_zero=False)
                rate = _number(request.form, "rate")
                if not description or len(description) > 240 or len(worker) > 120:
                    raise ValueError("Invalid description.")
                db.execute("""UPDATE work_entries SET description=?, date=?, hours=?, worker=?,
                             hourly_rate=?, billable=?, invoiced=? WHERE id=? AND project_id=?""",
                           (description, entry_date, hours, worker, rate,
                            int(bool(request.form.get("billable"))),
                            int(bool(request.form.get("invoiced"))), eid, entry["project_id"]))
            elif kind == "material":
                name = (request.form.get("name") or "").strip()
                quantity = _number(request.form, "quantity", allow_zero=False)
                unit_cost = _number(request.form, "unit_cost")
                if not name or len(name) > 180:
                    raise ValueError("Invalid material name.")
                db.execute("""UPDATE materials SET name=?, date=?, quantity=?, unit_cost=?,
                             billable=?, invoiced=? WHERE id=? AND project_id=?""",
                           (name, entry_date, quantity, unit_cost,
                            int(bool(request.form.get("billable"))),
                            int(bool(request.form.get("invoiced"))), eid, entry["project_id"]))
            elif kind == "expense":
                category = request.form.get("category", "other")
                description = (request.form.get("description") or "").strip()
                amount = _number(request.form, "amount", allow_zero=False)
                if category not in {"transport", "equipment", "subcontract", "permits", "other"}:
                    raise ValueError("Invalid category.")
                db.execute("""UPDATE expenses SET category=?, description=?, amount=?, date=?
                             WHERE id=? AND project_id=?""",
                           (category, description, amount, entry_date, eid, entry["project_id"]))
            else:
                number = (request.form.get("number") or "").strip()
                amount = _number(request.form, "amount", allow_zero=False)
                due_date = _iso_date(request.form.get("due_date"), "due date")
                status = request.form.get("status", "sent")
                if not number or len(number) > 100 or status not in {"draft", "sent", "paid"}:
                    raise ValueError("Invalid invoice.")
                if due_date and due_date < entry_date:
                    raise ValueError("Due date cannot be before invoice date.")
                db.execute("""UPDATE invoices SET number=?, amount=?, date=?, due_date=?, status=?
                             WHERE id=? AND project_id=?""",
                           (number, amount, entry_date, due_date, status, eid, entry["project_id"]))
            db.commit()
            flash(t("proj.entry_updated"), "success")
            return redirect(url_for("dashboard.project_detail", pid=entry["project_id"]))
        except ValueError:
            flash(t("validation.invalid_entry"), "error")
            return render_template("projects/entry_edit.html", table=table, kind=kind,
                                   entry=entry, values=request.form, company=company)
    return render_template("projects/entry_edit.html", table=table, kind=kind,
                           entry=entry, values={}, company=company)


@dashboard_bp.route("/entries/<table>/<int:eid>/delete", methods=("POST",))
@login_required
def entry_delete(table, eid):
    allowed = {"work_entries", "materials", "expenses", "invoices"}
    if table not in allowed:
        return "Forbidden", 403
    db = get_db()
    company = current_company()
    row = db.execute(
        f"""SELECT e.*, e.project_id FROM {table} e JOIN projects p ON p.id=e.project_id
            WHERE e.id=? AND p.company_id=?""", (eid, company["id"]),
    ).fetchone()
    if not row:
        flash(t("validation.entry_missing"), "error")
        return redirect(request.referrer or url_for("dashboard.projects_list"))
    if table == "work_entries":
        label = row["description"]
    elif table == "materials":
        label = row["name"]
    elif table == "expenses":
        label = row["description"] or row["category"]
    else:
        label = row["number"]
    if request.form.get("confirmed") != "yes":
        return render_template(
            "projects/entry_delete_confirm.html", item=label, table=table,
            eid=eid, pid=row["project_id"], company=company,
        )
    db.execute(f"DELETE FROM {table} WHERE id=?", (eid,))
    db.commit()
    flash(t("proj.entry_deleted", item=label), "success")
    return redirect(url_for("dashboard.project_detail", pid=row["project_id"]))


# ---------------------------------------------------------------- analysis

def _scanner_action(finding):
    """Phase-one guidance; this metadata never changes scanner calculations."""
    if finding.impact == "unbilled":
        if finding.category == "materials":
            label_key, minutes, section = "an.action.label.bill_materials", 5, "materials"
        else:
            label_key, minutes, section = "an.action.label.bill_hours", 5, "invoices"
    elif finding.impact == "actual_loss":
        label_key, minutes, section = "an.action.label.check_costs", 15, "expenses"
    elif finding.category == "trend":
        label_key, minutes, section = "an.action.label.review_margin", 15, "project-findings"
    elif finding.project_id:
        label_key, minutes, section = "an.action.label.check_project", 15, "project-findings"
    else:
        label_key, minutes, section = "an.action.label.review_warning", 5, "project-findings"

    if finding.project_id:
        target = url_for("dashboard.project_detail", pid=finding.project_id) + "#" + section
    else:
        target = url_for("analysis.index") + "#f-" + finding.id
    label = translate("sl")(label_key)
    return {"label": label, "label_key": label_key, "minutes": minutes,
            "target": target, "title": translate("sl")(finding.title_key)}


def _localized_scanner_title(title):
    """Translate stored Slovenian finding titles in old action-history rows."""
    if g.lang != "en":
        return title
    title_key = next((key for key, value in SL.items()
                      if key.startswith("f.") and key.endswith(".t") and value == title), None)
    return g.t(title_key) if title_key else g.t("an.actions.previous_finding")


def _localized_stored_action_label(label):
    keys = {
        "Dodaj material na račun": "an.action.label.bill_materials",
        "Dodaj ure na račun": "an.action.label.bill_hours",
        "Preveri stroške projekta": "an.action.label.check_costs",
        "Preglej trend marže": "an.action.label.review_margin",
        "Preveri projektne podatke": "an.action.label.check_project",
        "Preglej opozorilo": "an.action.label.review_warning",
    }
    key = keys.get(label)
    return g.t(key) if key else g.t("an.action.suggested") if g.lang == "en" else label


def _sample_action_session_key(company_id):
    return f"sample_scanner_actions_{company_id}"


def _set_sample_action_status(company_id, finding_id, status):
    states = dict(session.get(_sample_action_session_key(company_id), {}))
    if status == "open":
        states.pop(finding_id, None)
    else:
        states[finding_id] = status
    session[_sample_action_session_key(company_id)] = states


def _sync_scanner_actions(db, company_id, findings, *, session_only=False):
    """Refresh findings; shared sample action states never persist to the database."""
    states = {}
    sample_states = session.get(_sample_action_session_key(company_id), {}) if session_only else {}
    for finding in findings:
        action = _scanner_action(finding)
        if session_only:
            action["status"] = sample_states.get(finding.id, "open")
            states[finding.id] = action
            continue
        db.execute(
            """INSERT INTO scanner_actions
               (company_id, finding_id, status, title, impact, amount, project_name,
                action_label, estimated_minutes)
               VALUES (?, ?, 'open', ?, ?, ?, ?, ?, ?)
               ON CONFLICT(company_id, finding_id) DO UPDATE SET
                 title=excluded.title, impact=excluded.impact, amount=excluded.amount,
                 project_name=excluded.project_name, action_label=excluded.action_label,
                 estimated_minutes=excluded.estimated_minutes""",
            (company_id, finding.id, action["title"], finding.impact,
             finding.amount, finding.project_name, action["label"], action["minutes"]),
        )
        states[finding.id] = action
    if session_only:
        return states
    db.commit()
    for row in db.execute(
        "SELECT finding_id, status FROM scanner_actions WHERE company_id=?",
        (company_id,),
    ).fetchall():
        states.setdefault(row["finding_id"], {})["status"] = row["status"]
    return states


def _special_scanner_actions(db, company_id, *, session_only=False):
    """Operational follow-ups; shared sample statuses stay in the visitor session."""
    today = date.today()
    records = []
    overdue = db.execute(
        """SELECT i.id AS invoice_id, i.amount, i.date, i.due_date,
                  p.id AS project_id, p.name
           FROM invoices i JOIN projects p ON p.id=i.project_id
           WHERE p.company_id=? AND i.status='sent'
             AND (i.due_date IS NULL OR i.due_date < ?)
           ORDER BY COALESCE(i.due_date, i.date)""",
        (company_id, today.isoformat()),
    ).fetchall()
    for row in overdue:
        reference_date = row["due_date"] or row["date"]
        days = max(0, (today - date.fromisoformat(reference_date[:10])).days)
        note = (t("an.special.overdue.missing_due", days=days) if not row["due_date"]
                else t("an.special.overdue.item", days=days))
        records.append({"id": f"overdue-invoice-{row['invoice_id']}",
            "kind": "overdue", "impact": "overdue_invoice", "title": t("an.special.overdue.title"),
            "project_name": row["name"], "amount": float(row["amount"]), "days": days,
            "label": t("an.special.overdue.missing_due_action" if not row["due_date"]
                       else "an.special.overdue.action"), "note": note,
            "target": url_for("dashboard.project_detail", pid=row["project_id"]) + "#invoices",
            "project_id": row["project_id"]})
    cold = db.execute(
        """SELECT p.id, p.name, p.quoted_amount, p.last_activity_date,
                  p.offer_date, p.start_date
           FROM projects p WHERE p.company_id=? AND p.quoted_amount>0
             AND NOT EXISTS (SELECT 1 FROM invoices i WHERE i.project_id=p.id AND i.status IN ('sent','paid'))
           ORDER BY p.id""", (company_id,),
    ).fetchall()
    for row in cold:
        recorded_activity = [row["last_activity_date"]] if row["last_activity_date"] else []
        for table in ("work_entries", "materials", "expenses"):
            latest = db.execute(f"SELECT MAX(date) AS latest FROM {table} WHERE project_id=?",
                                (row["id"],)).fetchone()["latest"]
            if latest:
                recorded_activity.append(latest)
        missing_activity = not recorded_activity
        date_candidates = recorded_activity
        if missing_activity:
            # Offer/start dates can age a quote, but must not be presented as
            # proof of activity. Make the missing activity field explicit.
            date_candidates = [row[key] for key in ("offer_date", "start_date") if row[key]]
        try:
            last_activity = max((date.fromisoformat(value[:10]) for value in date_candidates),
                                default=None)
            days = max(0, (today - last_activity).days) if last_activity else 0
        except (TypeError, ValueError):
            last_activity = None
            days = 0
            missing_activity = True
        if not missing_activity and days <= 14:
            continue
        if missing_activity:
            note = (t("an.special.cold.missing_activity", days=days) if last_activity
                    else t("an.special.cold.no_activity_date"))
        else:
            note = t("an.special.cold.item", days=days)
        records.append({"id": f"cold-quote-{row['id']}", "kind": "cold",
            "impact": "cold_quote", "title": t("an.special.cold.title"),
            "project_name": row["name"], "amount": float(row["quoted_amount"]), "days": days,
            "label": t("an.special.cold.missing_activity_action" if missing_activity
                       else "an.special.cold.action"), "note": note,
            "target": url_for("dashboard.project_detail", pid=row["id"]) + "#quote",
            "project_id": row["id"]})
    records.sort(key=lambda item: item["days"], reverse=True)
    if session_only:
        statuses = session.get(_sample_action_session_key(company_id), {})
        for item in records:
            item["status"] = statuses.get(item["id"], "open")
        return records
    for item in records:
        db.execute(
            """INSERT INTO scanner_actions
               (company_id,finding_id,status,title,impact,amount,project_name,action_label,estimated_minutes)
               VALUES (?,?, 'open', ?,?,?,?,?,?)
               ON CONFLICT(company_id,finding_id) DO UPDATE SET title=excluded.title,
               impact=excluded.impact, amount=excluded.amount, project_name=excluded.project_name,
               action_label=excluded.action_label, estimated_minutes=excluded.estimated_minutes""",
            (company_id, item["id"], item["title"], item["impact"], item["amount"],
             item["project_name"], item["label"], 5),
        )
        status_row = db.execute("SELECT status FROM scanner_actions WHERE company_id=? AND finding_id=?",
                                (company_id, item["id"])).fetchone()
        item["status"] = status_row["status"]
    db.commit()
    return records


@analysis_bp.route("/actions/<path:finding_id>", methods=("POST",))
@login_required
def update_action(finding_id):
    status = request.form.get("status", "")
    if status not in ("open", "completed", "skipped"):
        return "Neveljaven status", 400
    db = get_db()
    company = current_company()
    session_only = _is_shared_demo(db, company["id"])
    special = next((item for item in _special_scanner_actions(
        db, company["id"], session_only=session_only
    ) if item["id"] == finding_id), None)
    if special:
        if session_only:
            _set_sample_action_status(company["id"], finding_id, status)
        else:
            db.execute("UPDATE scanner_actions SET status=?, updated_at=CAST(CURRENT_TIMESTAMP AS TEXT) "
                       "WHERE company_id=? AND finding_id=?",
                       (status, company["id"], finding_id))
            db.commit()
        return redirect(url_for("analysis.index") + "#queue-" + special["kind"])
    finding = next((f for f in run_scan(db, company["id"]) if f.id == finding_id), None)
    if finding is None:
        return "Najdba ni več na voljo", 404
    action = _scanner_action(finding)
    if session_only:
        _set_sample_action_status(company["id"], finding_id, status)
        return redirect(url_for("analysis.index") + "#queue-" + finding.impact)
    db.execute(
        """INSERT INTO scanner_actions
           (company_id, finding_id, status, title, impact, amount, project_name,
            action_label, estimated_minutes)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(company_id, finding_id) DO UPDATE SET
             status=excluded.status, title=excluded.title, impact=excluded.impact,
             amount=excluded.amount, project_name=excluded.project_name,
             action_label=excluded.action_label, estimated_minutes=excluded.estimated_minutes,
             updated_at=CAST(CURRENT_TIMESTAMP AS TEXT)""",
        (company["id"], finding.id, status, action["title"], finding.impact,
         finding.amount, finding.project_name, action["label"], action["minutes"]),
    )
    db.commit()
    return redirect(url_for("analysis.index") + "#queue-" + finding.impact)


@analysis_bp.route("/")
@login_required
def index():
    db = get_db()
    company = current_company()
    all_f = run_scan(db, company["id"])
    crit = sum(1 for f in all_f if f.severity == "critical")
    warn = sum(1 for f in all_f if f.severity == "warning")
    actual_loss = sum(f.amount for f in all_f if f.impact == "actual_loss")
    unbilled_potential = sum(f.amount for f in all_f if f.impact == "unbilled")
    risk_count = sum(1 for f in all_f if f.impact == "risk")
    session_only = _is_shared_demo(db, company["id"])
    states = _sync_scanner_actions(db, company["id"], all_f, session_only=session_only)
    for finding in all_f:
        states[finding.id]["title"] = t(finding.title_key)
        states[finding.id]["label"] = t(states[finding.id]["label_key"])
    open_unbilled = [
        f for f in all_f
        if f.impact == "unbilled"
        and states.get(f.id, {}).get("status", "open") == "open"
    ]
    billing_today_total = sum(f.amount for f in open_unbilled)
    billing_today_count = len(open_unbilled)
    billing_today_minutes = sum(states[f.id]["minutes"] for f in open_unbilled)
    current_by_id = {f.id: f for f in all_f}
    queues = {}
    for impact in ("actual_loss", "unbilled", "risk"):
        entries = []
        for finding in all_f:
            if finding.impact != impact or states.get(finding.id, {}).get("status", "open") != "open":
                continue
            item = {"finding": finding, **states[finding.id]}
            entries.append(item)
        entries.sort(key=lambda item: item["finding"].amount, reverse=True)
        queues[impact] = entries
    special_actions = _special_scanner_actions(
        db, company["id"], session_only=session_only
    )
    special_open = {"overdue": [x for x in special_actions if x["kind"] == "overdue" and x["status"] == "open"],
                    "cold": [x for x in special_actions if x["kind"] == "cold" and x["status"] == "open"]}
    special_by_id = {x["id"]: x for x in special_actions}
    history = []
    if session_only:
        for finding in all_f:
            action = states[finding.id]
            if action["status"] != "open":
                history.append({
                    "finding_id": finding.id, "status": action["status"],
                    "title": t(finding.title_key), "impact": finding.impact,
                    "amount": finding.amount, "project_name": finding.project_name,
                    "action_label": action["label"], "estimated_minutes": action["minutes"],
                    "finding": finding, "special": None,
                })
        for item in special_actions:
            if item["status"] != "open":
                history.append({
                    "finding_id": item["id"], "status": item["status"],
                    "title": item["title"], "impact": item["impact"],
                    "amount": item["amount"], "project_name": item["project_name"],
                    "action_label": item["label"], "estimated_minutes": 5,
                    "finding": None, "special": item,
                })
    else:
        history_rows = db.execute(
            """SELECT finding_id, status, title, impact, amount, project_name,
                      action_label, estimated_minutes, updated_at
               FROM scanner_actions WHERE company_id=? AND status IN ('completed','skipped')
               ORDER BY updated_at DESC, id DESC""",
            (company["id"],),
        ).fetchall()
        for row in history_rows:
            item = dict(row)
            item["finding"] = current_by_id.get(item["finding_id"])
            item["special"] = special_by_id.get(item["finding_id"])
            item["title"] = (t(item["finding"].title_key) if item["finding"]
                             else (item["special"]["title"] if item["special"] else _localized_scanner_title(item["title"])))
            item["action_label"] = (item["special"]["label"] if item["special"]
                                    else _localized_stored_action_label(item["action_label"]))
            history.append(item)

    findings = all_f
    sev = request.args.get("severity")
    if sev in ("critical", "warning", "info"):
        findings = [f for f in all_f if f.severity == sev]
    scanned_at = datetime.now(ZoneInfo("Europe/Ljubljana")).strftime(
        "%d.%m.%Y %H:%M" if g.lang == "sl" else "%Y-%m-%d %H:%M"
    )
    return render_template(
        "analysis/index.html", findings=findings, crit=crit, warn=warn,
        actual_loss=actual_loss, unbilled_potential=unbilled_potential,
        risk_count=risk_count, scanned_at=scanned_at,
        severity=sev or "", company=company, action_queues=queues,
        action_history=history, action_states=states,
        billing_today_total=billing_today_total,
        billing_today_count=billing_today_count,
        billing_today_minutes=billing_today_minutes,
        special_open=special_open,
        special_totals={kind: sum(x["amount"] for x in entries) for kind, entries in special_open.items()},
    )

@analysis_bp.route("/export")
@login_required
def export():
    db = get_db()
    company = current_company()
    findings = run_scan(db, company["id"])
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([g.t("csv.id"), g.t("csv.severity"), g.t("csv.category"),
                g.t("csv.project"), g.t("csv.title"), g.t("csv.amount_eur"),
                g.t("csv.calculation")])
    for f in findings:
        calc = g.t(f.calc_key, **f.calc_params)
        if g.lang == "sl":
            calc = re.sub(r"(?<![\w])(-?\d[\d,]*(?:\.\d+)?)(?![\w])",
                          lambda m: m.group(1).replace(",", "\0").replace(".", ",").replace("\0", "."), calc)
        amount = f"{f.amount:.2f}" if g.lang != "sl" else f"{f.amount:.2f}".replace(".", ",")
        w.writerow([f.id, g.t("an.severity." + f.severity), g.t("an.category." + f.category),
                    f.project_name, g.t(f.title_key), amount, calc])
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
        if p["status"] != "completed":
            continue
        d = by_type.setdefault(p["type"], {"revenue": 0, "cost": 0, "count": 0})
        d["revenue"] += p["calc_invoiced"]
        d["cost"] += p["calc_total_cost"]
        d["count"] += 1
    type_rows = [{"type": k, **v,
                  "margin": (v["revenue"] - v["cost"]) / v["revenue"] if v["revenue"] else 0}
                 for k, v in by_type.items()]

    # Revenue follows invoice dates; every cost follows its recorded date.
    monthly_all = _monthly_financials(db, company["id"])
    available_months = [m["ym"] for m in monthly_all]
    start_month = request.args.get("start", "").strip()
    end_month = request.args.get("end", "").strip()
    if start_month not in available_months:
        start_month = ""
    if end_month not in available_months:
        end_month = ""
    if start_month and end_month and start_month > end_month:
        start_month, end_month = end_month, start_month
    monthly = [m for m in monthly_all
               if (not start_month or m["ym"] >= start_month)
               and (not end_month or m["ym"] <= end_month)]
    monthly_totals = {
        "revenue": sum(m["revenue"] for m in monthly),
        "cost": sum(m["cost"] for m in monthly),
        "profit": sum(m["profit"] for m in monthly),
    }
    breakdown = {key: sum(m[key] for m in monthly)
                 for key in ("labor", "materials", "expenses")}
    # The cash-flow KPIs follow the selected period; scan impact buckets remain all-time.
    s = dict(s)
    s["revenue"] = monthly_totals["revenue"]
    s["costs"] = monthly_totals["cost"]
    s["profit"] = monthly_totals["profit"]
    s["margin"] = s["profit"] / s["revenue"] if s["revenue"] else 0
    return render_template("reports/index.html", s=s, type_rows=type_rows,
                           breakdown=breakdown, monthly=monthly,
                           monthly_totals=monthly_totals, available_months=available_months,
                           start_month=start_month, end_month=end_month, company=company)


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
                         (f"{(p['calc_margin'] or 0)*100:.1f}" if p["status"] == "completed" else "")])
        return _csv_response(rows, "projects.csv")
    if what == "summary":
        monthly_all = _monthly_financials(db, company["id"])
        valid_months = {m["ym"] for m in monthly_all}
        start_month = request.args.get("start", "").strip()
        end_month = request.args.get("end", "").strip()
        start_month = start_month if start_month in valid_months else ""
        end_month = end_month if end_month in valid_months else ""
        if start_month and end_month and start_month > end_month:
            start_month, end_month = end_month, start_month
        period = [m for m in monthly_all
                  if (not start_month or m["ym"] >= start_month)
                  and (not end_month or m["ym"] <= end_month)]
        s = dict(s)
        s["revenue"] = sum(m["revenue"] for m in period)
        s["costs"] = sum(m["cost"] for m in period)
        s["profit"] = sum(m["profit"] for m in period)
        s["margin"] = s["profit"] / s["revenue"] if s["revenue"] else 0
        period_label = f"{start_month or 'all'}..{end_month or 'all'}"
        rows = [["metric", "value_or_note"],
                ["period_months", period_label],
                ["revenue", f"{s['revenue']:.2f}"],
                ["costs", f"{s['costs']:.2f}"],
                ["gross_profit", f"{s['profit']:.2f}"],
                ["gross_margin_pct", f"{s['margin']*100:.1f}"],
                ["detected_leakage", "not additive; see separate impact buckets"],
                ["actual_loss_completed_projects", f"{s['actual_loss']:.2f}"],
                ["unbilled_potential", f"{s['unbilled_potential']:.2f}"],
                [g.t("csv.risk_only"), str(s['risk_count'])],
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
        cl = (sum(f.amount for f in fs if f.impact == "actual_loss")
              + sum(f.amount for f in fs if f.impact == "unbilled"))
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
