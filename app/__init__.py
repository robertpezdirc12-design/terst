"""Margin Radar — Flask application factory."""
import hmac
import os
import secrets

from flask import Flask, g, render_template, request, session

from . import db
from .i18n import LANGS, translate

INSTANCE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "instance")

# Vercel serverless: filesystem outside /tmp is read-only. Use /tmp for the
# SQLite DB and uploads; a fresh instance re-seeds demo data automatically.
ON_VERCEL = os.environ.get("VERCEL") == "1"
STORAGE_DIR = "/tmp/margin-radar" if ON_VERCEL else INSTANCE_DIR


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True, template_folder="templates",
                static_folder="static")
    os.makedirs(STORAGE_DIR, exist_ok=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.environ.get("DATABASE_PATH") or os.path.join(STORAGE_DIR, "margin_radar.db"),
        MAX_CONTENT_LENGTH=4 * 1024 * 1024,  # 4 MB (Vercel request body limit ~4.5 MB)
        UPLOAD_FOLDER=os.environ.get("UPLOAD_FOLDER") or os.path.join(STORAGE_DIR, "uploads"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        CSRF_ENABLED=True,
    )
    if test_config:
        app.config.update(test_config)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    db.init_app(app)

    def local_number(value, decimals=0):
        try:
            rendered = f"{float(value):,.{int(decimals)}f}"
        except (TypeError, ValueError, OverflowError):
            return value
        if getattr(g, "lang", "en") == "sl":
            return rendered.replace(",", "\u0000").replace(".", ",").replace("\u0000", ".")
        return rendered

    def local_date(value):
        if not value:
            return "—"
        try:
            from datetime import date
            parsed = date.fromisoformat(str(value)[:10])
            if getattr(g, "lang", "en") == "sl":
                return f"{parsed.day}. {parsed.month}. {parsed.year}"
            return parsed.strftime("%b %d, %Y")
        except (TypeError, ValueError):
            return value

    def local_month(value):
        raw = str(value or "")
        try:
            year, month = (int(part) for part in raw[:7].split("-"))
            months_en = ("January", "February", "March", "April", "May", "June",
                         "July", "August", "September", "October", "November", "December")
            months_sl = ("januar", "februar", "marec", "april", "maj", "junij",
                         "julij", "avgust", "september", "oktober", "november", "december")
            name = (months_sl if getattr(g, "lang", "en") == "sl" else months_en)[month - 1]
            return f"{name} {year}"
        except (ValueError, IndexError):
            return value

    def localize_text_numbers(value):
        if value is None:
            return value
        import re
        pattern = re.compile(r"(?<![\w])(-?\d[\d,]*(?:\.\d+)?)(?![\w])")

        def convert(match):
            token = match.group(1)
            decimals = len(token.rsplit(".", 1)[1]) if "." in token else 0
            try:
                number = float(token.replace(",", ""))
                return (local_number(number, decimals) if getattr(g, "lang", "en") == "sl"
                        else f"{number:,.{decimals}f}")
            except (TypeError, ValueError, OverflowError):
                return token

        return pattern.sub(convert, str(value))

    def sl_number(value, decimals=0):
        try:
            rendered = f"{float(value):,.{int(decimals)}f}"
        except (TypeError, ValueError, OverflowError):
            return value
        return rendered.replace(",", "\u0000").replace(".", ",").replace("\u0000", ".")

    app.add_template_filter(local_number, "fmt_number")
    app.add_template_filter(sl_number, "fmt_sl_number")
    app.add_template_filter(localize_text_numbers, "fmt_text_numbers")
    app.add_template_filter(local_date, "fmt_date")
    app.add_template_filter(local_month, "fmt_month")

    # Seed the demo workspace for fresh local preview databases as well as
    # Vercel's ephemeral runtime; test databases deliberately stay empty.
    if ON_VERCEL or (not app.config.get("TESTING") and not app.config.get("DATABASE_URL")
                     and not os.environ.get("DATABASE_URL")):
        _seed_if_empty(app)

    from .auth import bp as auth_bp
    from .views import (
        admin_bp, analysis_bp, dashboard_bp, documents_bp, main_bp,
        reports_bp, settings_bp,
    )
    from .billing import bp as billing_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp, url_prefix="/auth")
    app.register_blueprint(dashboard_bp, url_prefix="/dashboard")
    app.register_blueprint(analysis_bp, url_prefix="/analysis")
    app.register_blueprint(documents_bp, url_prefix="/documents")
    app.register_blueprint(reports_bp, url_prefix="/reports")
    app.register_blueprint(settings_bp, url_prefix="/settings")
    app.register_blueprint(billing_bp, url_prefix="/billing")
    app.register_blueprint(admin_bp, url_prefix="/admin")

    # ---- i18n: language from user profile, ?lang= override, then cookie ----
    @app.before_request
    def load_lang():
        lang = request.args.get("lang")
        if lang not in LANGS:
            lang = session.get("lang")
        if lang not in LANGS:
            lang = request.accept_languages.best_match(list(LANGS), default="en")
        session["lang"] = lang
        g.lang = lang
        g.t = translate(lang)

    # ---- CSRF: issue a per-session token, validate every POST ----
    @app.before_request
    def ensure_csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(32)

    @app.context_processor
    def inject_globals():
        from . import charts
        user = getattr(g, "user", None)
        demo_mode = False
        demo_readonly = False
        if user is not None:
            try:
                company = db.get_db().execute(
                    "SELECT sample_data FROM companies WHERE owner_id=?", (user["id"],)
                ).fetchone()
                demo_mode = bool(company and company["sample_data"])
                from .sample import DEMO_EMAIL
                demo_readonly = bool(demo_mode and user["email"] == DEMO_EMAIL)
            except Exception:
                demo_mode = False
                demo_readonly = False
        def project_count_label(count):
            count = int(count)
            if g.lang == "sl":
                n10, n100 = count % 10, count % 100
                word = ("projekt" if n10 == 1 and n100 != 11 else
                        "projekta" if n10 == 2 and n100 != 12 else
                        "projekti" if n10 in (3, 4) and n100 not in (13, 14) else "projektov")
            else:
                word = "project" if count == 1 else "projects"
            return f"{local_number(count, 0)} {word}"

        return {"t": g.t, "lang": g.lang, "LANGS": LANGS, "charts": charts,
                "csrf_token": session.get("csrf_token", ""),
                "current_user": user, "demo_mode": demo_mode,
                "demo_readonly": demo_readonly,
                "project_count_label": project_count_label}

    from .auth import load_user
    app.before_request(load_user)

    @app.before_request
    def protect_shared_sample_workspace():
        """Sample tenants are shared; reject persistent business-data writes."""
        if (g.user is None or request.blueprint not in
                {"dashboard", "analysis", "documents", "reports", "settings", "billing"}):
            return None
        if request.endpoint == "analysis.update_action":
            # This route stores demo action statuses in the visitor's session only.
            return None
        if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
            return None
        from .sample import DEMO_EMAIL
        sample = db.get_db().execute(
            """SELECT c.sample_data FROM companies c JOIN users u ON u.id=c.owner_id
               WHERE c.owner_id=? AND u.email=?""", (g.user["id"], DEMO_EMAIL),
        ).fetchone()
        if sample and sample["sample_data"]:
            return render_template("error.html", code=403,
                                   message=g.t("demo.read_only")), 403
        return None

    @app.errorhandler(404)
    def not_found(_error):
        from flask import render_template
        return render_template("error.html", code=404, message=g.t("common.not_found")), 404

    @app.before_request
    def csrf_protect():
        """Reject POSTs without a valid session-bound CSRF token.
        The Stripe webhook is exempt — it authenticates via signature."""
        if request.method != "POST" or not app.config.get("CSRF_ENABLED", True):
            return None
        if request.endpoint == "billing.webhook":
            return None
        expected = session.get("csrf_token", "")
        provided = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
        if not expected or not provided or not hmac.compare_digest(expected, provided):
            return render_csrf_error()
    return app


def render_csrf_error():
    from flask import render_template
    return render_template("error.html", code=400,
                           message="CSRF validation failed. Please reload and try again."), 400


def _seed_if_empty(app):
    """On Vercel each fresh instance starts with an empty /tmp database —
    seed the demo workspace so the site is immediately usable. The seed is
    deterministic, so demo login survives instance recycling."""
    with app.app_context():
        try:
            conn = db.get_db()
            n = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
            if n == 0:
                from .sample import seed_all
                seed_all(conn)
            else:
                from .sample import seed_demo_if_missing
                seed_demo_if_missing(conn)
        except Exception:
            app.logger.exception("auto-seed failed")
