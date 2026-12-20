"""Margin Radar — Flask application factory."""
import os
import secrets

from flask import Flask, g, request, session

from . import db
from .i18n import LANGS, translate

INSTANCE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "instance")


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True, template_folder="templates",
                static_folder="static")
    os.makedirs(INSTANCE_DIR, exist_ok=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        DATABASE=os.environ.get("DATABASE_PATH") or os.path.join(INSTANCE_DIR, "margin_radar.db"),
        MAX_CONTENT_LENGTH=16 * 1024 * 1024,  # 16 MB uploads
        UPLOAD_FOLDER=os.path.join(INSTANCE_DIR, "uploads"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    if test_config:
        app.config.update(test_config)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    db.init_app(app)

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

    @app.context_processor
    def inject_globals():
        from . import charts
        return {"t": g.t, "lang": g.lang, "LANGS": LANGS, "charts": charts,
                "current_user": getattr(g, "user", None)}

    from .auth import load_user
    app.before_request(load_user)

    return app
