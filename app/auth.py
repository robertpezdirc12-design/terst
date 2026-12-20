"""Authentication: register, login, session management."""
import functools
import re

from flask import (Blueprint, flash, g, redirect, render_template, request,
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
                cur = db.execute(
                    "INSERT INTO users (email, password_hash, name, lang) VALUES (?, ?, ?, ?)",
                    (email, generate_password_hash(password), name, g.lang),
                )
                uid = cur.lastrowid
                db.execute(
                    "INSERT INTO companies (owner_id, name) VALUES (?, ?)", (uid, company)
                )
                cid = db.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
                db.execute("INSERT INTO subscriptions (company_id) VALUES (?)", (cid,))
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


@bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("main.index"))
