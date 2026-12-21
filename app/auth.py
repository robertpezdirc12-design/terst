"""Authentication: register, login, session management."""
import functools
import hashlib
import os
import re
import secrets
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from flask import (Blueprint, current_app, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db

bp = Blueprint("auth", __name__)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def load_user():
    """Load current user into g.user (registered as before_request in factory)."""
    g.user = None
    uid = session.get("user_id")
    if uid:
        row = get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        g.user = row


def login_required(view):
    @functools.wraps(view)
    def wrapped(**kwargs):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.path))
        return view(**kwargs)
    return wrapped


def admin_required(view):
    @functools.wraps(view)
    def wrapped(**kwargs):
        if g.user is None:
            return redirect(url_for("auth.login"))
        if g.user["role"] != "admin":
            return render_template("error.html", code=403, message="Admin access required."), 403
        return view(**kwargs)
    return wrapped


@bp.route("/register", methods=("GET", "POST"))
def register():
    t = g.t
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        company = (request.form.get("company") or "").strip()
        if not name or not company or not EMAIL_RE.match(email) or len(password) < 6:
            flash(t("auth.err.fields"), "error")
            if password and len(password) < 6:
                flash("Password must be at least 6 characters.", "error")
        else:
            db = get_db()
            try:
                uid = db.execute(
                    "INSERT INTO users (email, password_hash, name, lang)"
                    " VALUES (?, ?, ?, ?) RETURNING id",
                    (email, generate_password_hash(password), name, g.lang),
                ).fetchone()["id"]
                cid = db.execute(
                    "INSERT INTO companies (owner_id, name) VALUES (?, ?)"
                    " RETURNING id", (uid, company)
                ).fetchone()["id"]
                db.execute("INSERT INTO subscriptions (company_id, status) VALUES (?, 'pending')", (cid,))
                db.commit()
            except db.IntegrityError:
                flash(t("auth.err.exists"), "error")
            else:
                session.clear()
                session["user_id"] = uid
                flash(f"Welcome, {name}!", "success")
                return redirect(url_for("dashboard.index"))
    return render_template("auth/register.html")


@bp.route("/login", methods=("GET", "POST"))
def login():
    t = g.t
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        user = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if user is None or not check_password_hash(user["password_hash"], password):
            flash(t("auth.err.invalid"), "error")
        else:
            session.clear()
            session["user_id"] = user["id"]
            nxt = request.args.get("next")
            if nxt and nxt.startswith("/"):
                return redirect(nxt)
            return redirect(url_for("dashboard.index"))
    return render_template("auth/login.html")


def _mail_reset_link(to_email, link):
    host = os.environ.get("MAIL_SERVER")
    sender = os.environ.get("MAIL_FROM")
    if not host or not sender:
        return False
    message = EmailMessage()
    message["Subject"] = g.t("auth.reset_email_subject")
    message["From"] = sender
    message["To"] = to_email
    message.set_content(g.t("auth.reset_email_body", link=link))
    port = int(os.environ.get("MAIL_PORT", "587"))
    with smtplib.SMTP(host, port, timeout=15) as smtp:
        if os.environ.get("MAIL_USE_TLS", "true").lower() == "true":
            smtp.starttls()
        username, password = os.environ.get("MAIL_USERNAME"), os.environ.get("MAIL_PASSWORD")
        if username and password:
            smtp.login(username, password)
        smtp.send_message(message)
    return True


@bp.route("/forgot-password", methods=("GET", "POST"))
def forgot_password():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        user = get_db().execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
        if not (os.environ.get("MAIL_SERVER") and os.environ.get("MAIL_FROM")
                and os.environ.get("PUBLIC_BASE_URL")):
            flash(g.t("auth.reset_unavailable"), "error")
        elif user:
            raw_token = secrets.token_urlsafe(32)
            token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
            expires = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()
            db = get_db()
            db.execute("DELETE FROM password_reset_tokens WHERE user_id=?", (user["id"],))
            db.execute("INSERT INTO password_reset_tokens (user_id, token_hash, expires_at) VALUES (?,?,?)",
                       (user["id"], token_hash, expires))
            db.commit()
            reset_path = url_for("auth.reset_password", token=raw_token)
            link = os.environ["PUBLIC_BASE_URL"].rstrip("/") + reset_path
            try:
                _mail_reset_link(email, link)
            except Exception:
                current_app.logger.exception("Password reset email delivery failed")
                db.execute("DELETE FROM password_reset_tokens WHERE token_hash=?", (token_hash,))
                db.commit()
            flash(g.t("auth.reset_sent"), "success")
        else:
            # Keep the response generic to avoid disclosing account existence.
            flash(g.t("auth.reset_sent"), "success")
    return render_template("auth/forgot_password.html", email=(request.form.get("email", "") if request.method == "POST" else ""))


@bp.route("/reset-password/<token>", methods=("GET", "POST"))
def reset_password(token):
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    db = get_db()
    reset = db.execute(
        "SELECT * FROM password_reset_tokens WHERE token_hash=? AND used_at IS NULL",
        (token_hash,),
    ).fetchone()
    now = datetime.now(timezone.utc)
    try:
        valid = reset and datetime.fromisoformat(reset["expires_at"]) > now
    except (TypeError, ValueError):
        valid = False
    if not valid:
        return render_template("auth/reset_password.html", invalid=True), 400
    if request.method == "POST":
        password = request.form.get("password") or ""
        if len(password) < 8:
            flash(g.t("auth.reset_password_short"), "error")
        else:
            db.execute("UPDATE users SET password_hash=? WHERE id=?",
                       (generate_password_hash(password), reset["user_id"]))
            db.execute("DELETE FROM password_reset_tokens WHERE user_id=?", (reset["user_id"],))
            db.commit()
            flash(g.t("auth.reset_complete"), "success")
            return redirect(url_for("auth.login"))
    return render_template("auth/reset_password.html", invalid=False)


@bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("main.index"))
