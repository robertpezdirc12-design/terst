"""Create demo user + company with sample data (idempotent)."""
from app import create_app
from app.db import get_db
from app.sample import DEMO_EMAIL, DEMO_PASSWORD, ADMIN_EMAIL, seed_all


def seed(app=None):
    app = app or create_app()
    with app.app_context():
        seeded = seed_all(get_db())
        print(
            ("Seeded." if seeded else "Already seeded.")
            + f" Demo: {DEMO_EMAIL} / {DEMO_PASSWORD}"
            + f"  Admin: {ADMIN_EMAIL} / {DEMO_PASSWORD}"
        )


if __name__ == "__main__":
    seed()
