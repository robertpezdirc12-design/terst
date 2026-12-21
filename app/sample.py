"""Sample data covering every leak scenario from the product brief:

1. Quote 2,000 € vs actual cost 2,350 €  -> quote overrun
2. Extra work never invoiced              -> unbilled work
3. Materials used, not in billing        -> unbilled materials
4. More hours than estimated             -> labour overrun
5. Recurring project type that loses     -> recurring pattern
"""
from datetime import date, timedelta

DEMO_EMAIL = "demo@marginradar.si"
DEMO_PASSWORD = "demo1234"
ADMIN_EMAIL = "admin@marginradar.si"


def _d(y, m, day):
    return date(y, m, day).isoformat()


SAMPLE_PROJECTS = [
    # name, client, type, status, quoted, est_hours, est_materials, start, end
    ("Kitchen renovation — Center", "Kovač d.o.o.", "construction", "completed",
     2000, 16, 400, _d(2026, 1, 5), _d(2026, 1, 30)),
    ("HVAC install — Office B2", "Gorenje Pro", "installation", "completed",
     8500, 80, 2600, _d(2026, 2, 2), _d(2026, 3, 15)),
    ("Boiler maintenance contract", "Hotel Bled", "maintenance", "active",
     3200, 24, 500, _d(2026, 3, 1), None),
    ("Web redesign — Q1", "Mura Studio", "agency", "completed",
     4800, 60, 0, _d(2026, 1, 12), _d(2026, 3, 20)),
    ("Emergency plumbing callouts", "Various", "service", "active",
     1500, 20, 300, _d(2026, 2, 10), None),
    ("Bathroom remodel — Podboršt", "Novak s.p.", "construction", "completed",
     3600, 40, 900, _d(2026, 4, 1), _d(2026, 4, 28)),
    ("Solar panel mount", "Krajnik d.o.o.", "installation", "completed",
     6200, 55, 2100, _d(2026, 4, 10), _d(2026, 5, 20)),
    ("Social media retainer", "Cvetličarna R", "agency", "active",
     1800, 18, 0, _d(2026, 5, 1), None),
    ("AC maintenance — School", "OOŠ Vic", "maintenance", "completed",
     2400, 20, 350, _d(2026, 5, 5), _d(2026, 5, 30)),
    ("Drain clearing round 2", "Various", "service", "completed",
     1200, 15, 150, _d(2026, 6, 1), _d(2026, 6, 20)),
    ("Offer follow-up — warehouse lighting", "Logis d.o.o.", "installation", "active",
     1450, 0, 0, _d(2026, 10, 1), None),
    ("Offer follow-up — office refresh", "Studio Sever", "service", "active",
     2200, 0, 0, _d(2026, 9, 15), None),
]
SAMPLE_COLD_OFFERS = SAMPLE_PROJECTS[10:12]

# work entries: (project idx, description, date, hours, worker, rate, billable, invoiced)
SAMPLE_WORK = [
    # --- Scenario 1: kitchen renovation, quoted 2000, costs run to 2350+ ---
    (0, "Demolition and prep", _d(2026, 1, 6), 6, "M. Zupan", 25, 1, 1),
    (0, "Tiling work", _d(2026, 1, 12), 8, "M. Zupan", 25, 1, 1),
    (0, "Cabinetry install", _d(2026, 1, 20), 7, "A. Horvat", 28, 1, 1),
    (0, "Extra: re-plumbing behind sink (not in quote)", _d(2026, 1, 22), 5, "A. Horvat", 28, 1, 0),
    (0, "Extra: weekend callout", _d(2026, 1, 25), 4, "M. Zupan", 35, 1, 0),
    (0, "Finishing and cleanup", _d(2026, 1, 29), 5, "M. Zupan", 25, 1, 1),
    (0, "Wall repair after plumbing (extra, not quoted)", _d(2026, 1, 27), 6, "M. Zupan", 25, 1, 0),

    # --- Scenario 2: HVAC install with unbilled change-request work ---
    (1, "Duct design", _d(2026, 2, 3), 16, "T. Kos", 32, 1, 1),
    (1, "Duct installation", _d(2026, 2, 17), 32, "T. Kos", 32, 1, 1),
    (1, "Unit mounting", _d(2026, 3, 2), 18, "T. Kos", 32, 1, 1),
    (1, "Change request: extra vents, agreed verbally — never invoiced",
     _d(2026, 3, 9), 12, "T. Kos", 32, 1, 0),
    (1, "Commissioning", _d(2026, 3, 13), 8, "L. Vidmar", 35, 1, 1),

    # --- Scenario 4: maintenance contract — hours blow past estimate ---
    (2, "Monthly service visit", _d(2026, 3, 5), 6, "B. Pavlin", 26, 1, 1),
    (2, "Monthly service visit", _d(2026, 3, 19), 7, "B. Pavlin", 26, 1, 1),
    (2, "Emergency repair — parts sourcing", _d(2026, 3, 22), 9, "B. Pavlin", 26, 1, 1),
    (2, "Monthly service visit", _d(2026, 4, 2), 8, "B. Pavlin", 26, 1, 1),
    (2, "Follow-up adjustments", _d(2026, 4, 16), 6, "L. Vidmar", 35, 1, 0),

    # --- Scenario 5a: agency retainer, declining margins ---
    (3, "UX audit", _d(2026, 1, 13), 20, "N. Golob", 40, 1, 1),
    (3, "Design system", _d(2026, 2, 2), 24, "N. Golob", 40, 1, 1),
    (3, "Frontend build", _d(2026, 3, 4), 28, "P. Mlakar", 45, 1, 1),
    (3, "Extra rounds of revisions (unbilled)", _d(2026, 3, 18), 12, "N. Golob", 40, 1, 0),

    # --- Emergency plumbing: more hours than estimated ---
    (4, "Callout — burst pipe", _d(2026, 2, 11), 5, "A. Horvat", 30, 1, 1),
    (4, "Callout — sink blockage", _d(2026, 2, 25), 4, "A. Horvat", 30, 1, 1),
    (4, "Callout — boiler fault", _d(2026, 3, 14), 6, "A. Horvat", 30, 1, 1),
    (4, "After-hours callout", _d(2026, 4, 2), 4, "A. Horvat", 45, 1, 0),
    (4, "Callout — toilet leak", _d(2026, 4, 21), 5, "M. Zupan", 30, 1, 1),
    (4, "Callout — pipe replacement", _d(2026, 5, 9), 6, "A. Horvat", 30, 1, 1),

    # --- Bathroom remodel ---
    (5, "Strip-out", _d(2026, 4, 2), 8, "M. Zupan", 25, 1, 1),
    (5, "Tiling", _d(2026, 4, 10), 14, "M. Zupan", 25, 1, 1),
    (5, "Sanitary install", _d(2026, 4, 20), 10, "A. Horvat", 28, 1, 1),
    (5, "Electrical extras — agreed, never invoiced", _d(2026, 4, 24), 6, "P. Mlakar", 34, 1, 0),

    # --- Solar mount (healthy) ---
    (6, "Site survey", _d(2026, 4, 11), 6, "T. Kos", 32, 1, 1),
    (6, "Mounting rails", _d(2026, 4, 24), 20, "T. Kos", 32, 1, 1),
    (6, "Panel install", _d(2026, 5, 8), 22, "T. Kos", 32, 1, 1),
    (6, "Wiring & commissioning", _d(2026, 5, 18), 10, "L. Vidmar", 35, 1, 1),

    # --- Social retainer ---
    (7, "Content plan", _d(2026, 5, 4), 6, "N. Golob", 40, 1, 1),
    (7, "Monthly posts", _d(2026, 5, 18), 8, "N. Golob", 40, 1, 1),
    (7, "Monthly posts", _d(2026, 6, 3), 7, "N. Golob", 40, 1, 0),

    # --- School AC maintenance (healthy-ish) ---
    (8, "Inspection round", _d(2026, 5, 6), 8, "B. Pavlin", 26, 1, 1),
    (8, "Filter replacement", _d(2026, 5, 15), 6, "B. Pavlin", 26, 1, 1),
    (8, "Repairs", _d(2026, 5, 27), 6, "L. Vidmar", 35, 1, 1),

    # --- Drain clearing (recurring losing type: service round 2) ---
    (9, "High-pressure jetting", _d(2026, 6, 3), 6, "A. Horvat", 30, 1, 1),
    (9, "Camera inspection", _d(2026, 6, 10), 4, "A. Horvat", 30, 1, 1),
    (9, "Second visit — same blockage", _d(2026, 6, 17), 6, "A. Horvat", 30, 1, 1),
]

# materials: (project idx, name, qty, unit_cost, date, billable, invoiced)
SAMPLE_MATERIALS = [
    (0, "Ceramic tiles (12 m²)", 12, 22, _d(2026, 1, 8), 1, 1),
    (0, "Adhesive & grout", 1, 65, _d(2026, 1, 8), 1, 1),
    (0, "Cabinet fittings", 1, 180, _d(2026, 1, 18), 1, 1),
    (0, "Copper pipe & fittings (extra plumbing)", 1, 95, _d(2026, 1, 22), 1, 0),
    (0, "Silicone, anchors, consumables", 1, 45, _d(2026, 1, 26), 1, 1),
    (0, "Plaster & paint for wall repair", 1, 130, _d(2026, 1, 27), 1, 0),

    (1, "Ventilation ducts", 30, 18, _d(2026, 2, 10), 1, 1),
    (1, "AHU unit", 1, 1850, _d(2026, 2, 14), 1, 1),
    (1, "Vents & diffusers", 14, 32, _d(2026, 3, 5), 1, 1),
    (1, "Extra vents (change request)", 6, 32, _d(2026, 3, 9), 1, 0),
    (1, "Insulation", 12, 14, _d(2026, 2, 20), 1, 1),

    (2, "Service consumables", 4, 45, _d(2026, 3, 5), 1, 1),
    (2, "Replacement valve", 2, 85, _d(2026, 3, 22), 1, 1),
    (2, "Filters", 6, 28, _d(2026, 4, 2), 1, 1),
    (2, "Thermostat (upsell)", 1, 160, _d(2026, 4, 16), 1, 0),

    (3, "Stock photography licence", 1, 120, _d(2026, 2, 1), 1, 1),
    (3, "Font licence", 1, 90, _d(2026, 2, 5), 1, 1),

    (5, "Sanitary ware", 1, 640, _d(2026, 4, 8), 1, 1),
    (5, "Tiles (18 m²)", 18, 19, _d(2026, 4, 9), 1, 1),
    (5, "Waterproofing kit", 1, 140, _d(2026, 4, 9), 1, 1),
    (5, "LED mirror (customer requested, not in quote)", 1, 220, _d(2026, 4, 23), 1, 0),

    (6, "Mounting rails", 1, 480, _d(2026, 4, 15), 1, 1),
    (6, "Roof anchors", 8, 35, _d(2026, 4, 15), 1, 1),
    (6, "Cabling", 1, 260, _d(2026, 5, 6), 1, 1),

    (8, "Filters", 8, 24, _d(2026, 5, 12), 1, 1),
    (8, "Refrigerant top-up", 2, 65, _d(2026, 5, 26), 1, 1),

    (9, "Jetting nozzles", 1, 180, _d(2026, 6, 3), 1, 1),
    (9, "Pipe repair coupling", 2, 75, _d(2026, 6, 17), 1, 1),
]

# expenses: (project idx, category, description, amount, date)
SAMPLE_EXPENSES = [
    (0, "transport", "Van fuel", 45, _d(2026, 1, 10)),
    (0, "transport", "Van fuel", 52, _d(2026, 1, 24)),
    (0, "equipment", "Blade replacement", 38, _d(2026, 1, 15)),
    (0, "transport", "Skip hire for demolition waste", 185, _d(2026, 1, 7)),
    (0, "other", "Waste disposal fee (extra, not quoted)", 150, _d(2026, 1, 28)),

    (1, "transport", "Hiab truck rental", 320, _d(2026, 2, 14)),
    (1, "subcontract", "Electrical connection", 480, _d(2026, 3, 11)),
    (1, "permits", "Building permit fee", 120, _d(2026, 2, 5)),

    (2, "transport", "Fuel", 68, _d(2026, 3, 6)),
    (2, "transport", "Fuel", 74, _d(2026, 4, 3)),
    (2, "equipment", "Diagnostic tool rental", 410, _d(2026, 3, 22)),

    (4, "transport", "Fuel", 88, _d(2026, 2, 12)),
    (4, "transport", "Fuel", 96, _d(2026, 4, 3)),
    (4, "equipment", "Emergency parts courier", 240, _d(2026, 3, 15)),

    (5, "transport", "Skip hire", 240, _d(2026, 4, 3)),
    (5, "transport", "Van fuel", 58, _d(2026, 4, 17)),

    (6, "permits", "Grid connection fee", 350, _d(2026, 4, 12)),
    (6, "transport", "Crane hire", 620, _d(2026, 5, 8)),

    (9, "equipment", "High-pressure pump hire", 480, _d(2026, 6, 3)),
    (9, "transport", "Van fuel", 110, _d(2026, 6, 10)),
]

# invoices: (project idx, number, amount, date, status)
SAMPLE_INVOICES = [
    (0, "INV-2026-001", 2000, _d(2026, 1, 31), "paid"),
    (1, "INV-2026-002", 8500, _d(2026, 3, 16), "paid"),
    (2, "INV-2026-003", 1400, _d(2026, 3, 31), "sent"),
    (3, "INV-2026-004", 4800, _d(2026, 3, 21), "paid"),
    (4, "INV-2026-005", 950, _d(2026, 3, 15), "paid"),
    (5, "INV-2026-006", 3600, _d(2026, 4, 30), "paid"),
    (6, "INV-2026-007", 6200, _d(2026, 5, 21), "sent"),
    (7, "INV-2026-008", 1800, _d(2026, 5, 31), "sent"),
    (8, "INV-2026-009", 2400, _d(2026, 5, 31), "paid"),
    (9, "INV-2026-010", 1200, _d(2026, 6, 21), "sent"),
]


def load_sample(db, company_id, reset=False):
    """Populate (or reset) sample data for a company."""
    if reset:
        ids = [r["id"] for r in db.execute(
            "SELECT id FROM projects WHERE company_id = ?", (company_id,)
        ).fetchall()]
        for pid in ids:
            db.execute("DELETE FROM projects WHERE id = ?", (pid,))
        db.execute("DELETE FROM documents WHERE company_id = ?", (company_id,))
        db.commit()

    existing = db.execute(
        "SELECT COUNT(*) AS n FROM projects WHERE company_id = ?", (company_id,)
    ).fetchone()["n"]
    if existing:
        return False  # already populated

    pids = []
    for (name, client, ptype, status, quoted, ehrs, emat, start, end) in SAMPLE_PROJECTS:
        cur = db.execute(
            """INSERT INTO projects
               (company_id, name, client, type, status, quoted_amount,
                estimated_hours, estimated_material_cost, start_date, end_date)
               VALUES (?,?,?,?,?,?,?,?,?,?) RETURNING id""",
            (company_id, name, client, ptype, status, quoted, ehrs, emat, start, end),
        )
        pids.append(cur.fetchone()["id"])
    for pi in (10, 11):
        db.execute("UPDATE projects SET offer_date=start_date, last_activity_date=start_date WHERE id=?", (pids[pi],))

    for (pi, desc, dt, hrs, worker, rate, billable, invoiced) in SAMPLE_WORK:
        db.execute(
            """INSERT INTO work_entries
               (project_id, description, date, hours, worker, hourly_rate, billable, invoiced)
               VALUES (?,?,?,?,?,?,?,?)""",
            (pids[pi], desc, dt, hrs, worker, rate, billable, invoiced),
        )

    for (pi, mname, qty, cost, dt, billable, invoiced) in SAMPLE_MATERIALS:
        db.execute(
            """INSERT INTO materials (project_id, name, quantity, unit_cost, date, billable, invoiced)
               VALUES (?,?,?,?,?,?,?)""",
            (pids[pi], mname, qty, cost, dt, billable, invoiced),
        )

    for (pi, cat, desc, amt, dt) in SAMPLE_EXPENSES:
        db.execute(
            """INSERT INTO expenses (project_id, category, description, amount, date)
               VALUES (?,?,?,?,?)""",
            (pids[pi], cat, desc, amt, dt),
        )

    for (pi, num, amt, dt, st) in SAMPLE_INVOICES:
        due = (date.fromisoformat(dt) + timedelta(days=30)).isoformat()
        db.execute(
            """INSERT INTO invoices (project_id, number, amount, date, due_date, status)
               VALUES (?,?,?,?,?,?)""",
            (pids[pi], num, amt, dt, due, st),
        )

    db.execute("UPDATE companies SET sample_data=1 WHERE id=?", (company_id,))
    db.commit()
    return True


def backfill_demo_scanner_data(db):
    """Idempotently add phase-4 scanner data to an already seeded demo tenant."""
    company = db.execute(
        """SELECT c.id FROM companies c JOIN users u ON u.id=c.owner_id
           WHERE u.email=? AND c.sample_data=1""", (DEMO_EMAIL,),
    ).fetchone()
    if not company:
        return False
    company_id = company["id"]
    changed = False

    # Older demo workspaces predate invoice due dates. Preserve invoice amounts,
    # dates and statuses; only fill the missing due date for issued, unpaid invoices.
    for invoice in db.execute(
        """SELECT i.id, i.date FROM invoices i JOIN projects p ON p.id=i.project_id
           WHERE p.company_id=? AND i.status='sent' AND i.due_date IS NULL""",
        (company_id,),
    ).fetchall():
        try:
            due = (date.fromisoformat(invoice["date"][:10]) + timedelta(days=30)).isoformat()
        except (TypeError, ValueError):
            continue
        db.execute("UPDATE invoices SET due_date=? WHERE id=? AND due_date IS NULL",
                   (due, invoice["id"]))
        changed = True

    # Old seed versions stop at ten projects. Add only the two isolated quote
    # examples needed by the scanner, never re-run the full sample loader.
    for project in SAMPLE_COLD_OFFERS:
        name, client, ptype, status, quoted, ehrs, emat, start, end = project
        existing = db.execute(
            """SELECT id, start_date, offer_date, last_activity_date FROM projects
               WHERE company_id=? AND name=? ORDER BY id LIMIT 1""",
            (company_id, name),
        ).fetchone()
        if existing:
            offer_date = existing["offer_date"] or existing["start_date"]
            activity_date = existing["last_activity_date"] or existing["start_date"]
            if (offer_date != existing["offer_date"] or
                    activity_date != existing["last_activity_date"]):
                db.execute(
                    "UPDATE projects SET offer_date=?, last_activity_date=? WHERE id=?",
                    (offer_date, activity_date, existing["id"]),
                )
                changed = True
            continue
        db.execute(
            """INSERT INTO projects
               (company_id,name,client,type,status,quoted_amount,estimated_hours,
                estimated_material_cost,start_date,end_date,offer_date,last_activity_date)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (company_id, name, client, ptype, status, quoted, ehrs, emat,
             start, end, start, start),
        )
        changed = True

    db.commit()
    return changed


def seed_demo_if_missing(db):
    """Ensure the publicly advertised demo login exists in a fresh workspace."""
    existing = db.execute("SELECT id FROM users WHERE email=?", (DEMO_EMAIL,)).fetchone()
    if existing:
        return False
    from werkzeug.security import generate_password_hash

    uid = db.execute(
        "INSERT INTO users (email, password_hash, name, role, lang) VALUES (?,?,?,?,?) RETURNING id",
        (DEMO_EMAIL, generate_password_hash(DEMO_PASSWORD), "Demo Uporabnik", "user", "sl"),
    ).fetchone()["id"]
    cid = db.execute(
        "INSERT INTO companies (owner_id, name, industry) VALUES (?,?,?) RETURNING id",
        (uid, "Montaža d.o.o.", "construction"),
    ).fetchone()["id"]
    db.execute("UPDATE companies SET sample_data=1 WHERE id=?", (cid,))
    db.execute(
        "INSERT INTO subscriptions (company_id, tier, status) VALUES (?, 'professional', 'active')",
        (cid,),
    )
    db.commit()
    load_sample(db, cid)
    return True


def seed_all(db):
    """Create demo + admin accounts and sample data (idempotent).
    Returns True if seeding happened."""
    from werkzeug.security import generate_password_hash

    n = db.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
    if n:
        return False

    uid = db.execute(
        "INSERT INTO users (email, password_hash, name, role, lang)"
        " VALUES (?,?,?,?,?) RETURNING id",
        (DEMO_EMAIL, generate_password_hash(DEMO_PASSWORD), "Demo Uporabnik",
         "user", "sl"),
    ).fetchone()["id"]
    cid = db.execute(
        "INSERT INTO companies (owner_id, name, industry) VALUES (?,?,?)"
        " RETURNING id",
        (uid, "Montaža d.o.o.", "construction"),
    ).fetchone()["id"]
    db.execute("UPDATE companies SET sample_data=1 WHERE id=?", (cid,))
    db.execute(
        "INSERT INTO subscriptions (company_id, tier) VALUES (?, 'professional')",
        (cid,),
    )
    db.execute(
        "INSERT INTO users (email, password_hash, name, role, lang) VALUES (?,?,?,?,?)",
        (ADMIN_EMAIL, generate_password_hash(DEMO_PASSWORD),
         "Platform Admin", "admin", "en"),
    )
    db.commit()
    load_sample(db, cid)
    return True
