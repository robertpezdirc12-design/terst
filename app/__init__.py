"""Margin Radar — Flask application factory."""
import hmac
import os
import secrets

from flask import Flask, g, request, session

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

    if ON_VERCEL:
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
        return {"t": g.t, "lang": g.lang, "LANGS": LANGS, "charts": charts,
                "csrf_token": session.get("csrf_token", ""),
                "current_user": getattr(g, "user", None)}

    from .auth import load_user
    app.before_request(load_user)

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
        except Exception:
            app.logger.exception("auto-seed failed")
