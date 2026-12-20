"""Create demo user + company with sample data (idempotent)."""
from werkzeug.security import generate_password_hash

from app import create_app
from app.db import get_db
from app.sample import load_sample

DEMO_EMAIL = "demo@marginradar.si"
DEMO_PASS = "demo1234"


def seed(app=None):
    app = app or create_app()
    with app.app_context():
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE email = ?", (DEMO_EMAIL,)).fetchone()
        if user is None:
            cur = db.execute(
                "INSERT INTO users (email, password_hash, name, role, lang) VALUES (?,?,?,?,?)",
                (DEMO_EMAIL, generate_password_hash(DEMO_PASS), "Demo Uporabnik",
                 "user", "sl"),
            )
            uid = cur.lastrowid
            db.execute(
                "INSERT INTO companies (owner_id, name, industry) VALUES (?,?,?)",
                (uid, "Montaža d.o.o.", "construction"),
            )
            cid = db.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
            db.execute("INSERT INTO subscriptions (company_id, tier) VALUES (?, 'professional')",
                       (cid,))
            db.commit()
        else:
            cid = db.execute(
                "SELECT id FROM companies WHERE owner_id = ?", (user["id"],)
            ).fetchone()["id"]

        # admin account for admin dashboard demo
        admin = db.execute("SELECT * FROM users WHERE email = 'admin@marginradar.si'").fetchone()
        if admin is None:
            db.execute(
                "INSERT INTO users (email, password_hash, name, role, lang) VALUES (?,?,?,?,?)",
                ("admin@marginradar.si", generate_password_hash(DEMO_PASS),
                 "Platform Admin", "admin", "en"),
            )
            db.commit()

        load_sample(db, cid)
        print(f"Seeded. Demo: {DEMO_EMAIL} / {DEMO_PASS}  Admin: admin@marginradar.si / {DEMO_PASS}")


if __name__ == "__main__":
    seed()
