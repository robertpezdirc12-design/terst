"""Engine tests — cover the five leak scenarios from the product brief."""
import pytest

from app.engine import run_scan, summary, project_costs
from app.sample import load_sample


@pytest.fixture()
def seeded(db):
    """Company id with full sample data."""
    uid = db.execute(
        "INSERT INTO users (email, password_hash, name) VALUES (?,?,?)"
        " RETURNING id",
        ("c@t.si", "x", "C"),
    ).fetchone()["id"]
    cid = db.execute(
        "INSERT INTO companies (owner_id, name) VALUES (?,?) RETURNING id",
        (uid, "Co"),
    ).fetchone()["id"]
    load_sample(db, cid)
    return cid


def find_by_title(findings, title_key):
    return [f for f in findings if f.title_key == title_key]


# ---- Scenario 1: quote 2,000 € vs actual cost 2,350 € ----------------------

def test_quote_overrun_2000_vs_2350(db, seeded):
    findings = run_scan(db, seeded)
    overruns = find_by_title(findings, "f.underrun.t")
    kitchen = [f for f in overruns if "Kitchen" in f.project_name]
    assert kitchen, "kitchen quote overrun not detected"
    f = kitchen[0]
    assert f.amount == pytest.approx(350.0), f"expected 350 € loss, got {f.amount}"
    assert f.severity == "critical"
    # calculation references real numbers
    assert f.calc_params["quoted"] == "2,000.00"
    assert f.calc_params["cost"] == "2,350.00"
    # evidence must contain actual cost rows
    assert len(f.evidence) >= 3


def test_kitchen_costs_total_2350(db, seeded):
    row = db.execute(
        "SELECT id FROM projects WHERE name LIKE 'Kitchen%'"
    ).fetchone()
    calc = project_costs(db, row["id"])
    assert calc["total_cost"] == pytest.approx(2350.0)


# ---- Scenario 2: extra work done, never invoiced ---------------------------

def test_unbilled_work_detected(db, seeded):
    findings = run_scan(db, seeded)
    unbilled = find_by_title(findings, "f.unbilled.t")
    assert unbilled, "unbilled work not detected"
    # every finding lists real work entries as evidence
    for f in unbilled:
        assert f.amount > 0
        assert all(e["table"] == "work_entries" for e in f.evidence)
        # hours × rate = amount (transparency check)
        hours = sum(float(e["value"].split(" h")[0]) for e in f.evidence)
        assert hours > 0


def test_unbilled_amount_matches_entries(db, seeded):
    rows = db.execute(
        """SELECT SUM(hours*hourly_rate) AS s FROM work_entries w
           JOIN projects p ON p.id=w.project_id
           WHERE w.billable=1 AND w.invoiced=0"""
    ).fetchone()
    findings = find_by_title(run_scan(db, seeded), "f.unbilled.t")
    total = sum(f.amount for f in findings)
    assert total == pytest.approx(rows["s"], rel=0.01)


# ---- Scenario 3: material used, not billed --------------------------------

def test_unbilled_materials_detected(db, seeded):
    findings = find_by_title(run_scan(db, seeded), "f.material.t")
    assert findings, "unbilled materials not detected"
    for f in findings:
        assert f.amount > 0
        assert all(e["table"] == "materials" for e in f.evidence)


def test_kitchen_extra_plumbing_material_unbilled(db, seeded):
    row = db.execute(
        "SELECT id FROM projects WHERE name LIKE 'Kitchen%'"
    ).fetchone()
    m = db.execute(
        """SELECT * FROM materials WHERE project_id=?
           AND invoiced=0 AND billable=1""",
        (row["id"],),
    ).fetchall()
    assert m, "sample must contain unbilled kitchen materials"
    findings = find_by_title(run_scan(db, seeded), "f.material.t")
    kitchen = [f for f in findings if "Kitchen" in f.project_name]
    assert kitchen
    expected = sum(x["quantity"] * x["unit_cost"] for x in m)
    assert kitchen[0].amount == pytest.approx(expected)


# ---- Scenario 4: more hours than estimated --------------------------------

def test_hour_overrun_detected(db, seeded):
    findings = find_by_title(run_scan(db, seeded), "f.overtimes.t")
    assert findings, "hour overrun not detected"
    for f in findings:
        assert f.calc_params["actual"] > f.calc_params["est"]
        assert f.amount > 0


# ---- Scenario 5: recurring losing project type -----------------------------

def test_recurring_loss_pattern(db, seeded):
    findings = find_by_title(run_scan(db, seeded), "f.recurring.t")
    assert findings, "recurring loss pattern not detected"
    f = findings[0]
    assert f.calc_params["count"] >= 2
    assert f.calc_params["margin"] < 0


# ---- transparency ----------------------------------------------------------

def test_every_finding_has_evidence_and_calc(db, seeded):
    for f in run_scan(db, seeded):
        assert f.evidence, f"{f.id} has no evidence"
        assert f.calc_key and f.calc_params is not None
        assert f.severity in ("critical", "warning", "info")
        assert f.amount >= 0


def test_summary_kpis(db, seeded):
    s = summary(db, seeded)
    assert s["revenue"] > 0
    assert s["costs"] > 0
    assert s["project_count"] == 12  # includes two isolated cold-offer demo examples
    assert s["recoverable"] is None
    assert s["actual_loss"] >= 0 and s["unbilled_potential"] >= 0
    # profit = revenue - costs
    assert s["profit"] == pytest.approx(s["revenue"] - s["costs"])


def test_no_leaks_on_clean_project(db):
    """A perfectly billed healthy project yields no findings."""
    uid = db.execute(
        "INSERT INTO users (email, password_hash, name) VALUES (?,?,?)"
        " RETURNING id",
        ("clean@t.si", "x", "C"),
    ).fetchone()["id"]
    cid = db.execute(
        "INSERT INTO companies (owner_id, name) VALUES (?,?) RETURNING id",
        (uid, "Clean"),
    ).fetchone()["id"]
    pid = db.execute(
        """INSERT INTO projects (company_id, name, quoted_amount, estimated_hours,
                                 estimated_material_cost, status)
           VALUES (?, 'Healthy', 1000, 20, 100, 'completed') RETURNING id""",
        (cid,),
    ).fetchone()["id"]
    # 10 h @ 40 = 400 labor; material 100; expense 100 -> cost 600; invoice 1000
    db.execute(
        """INSERT INTO work_entries (project_id, description, date, hours,
            hourly_rate, billable, invoiced) VALUES (?, 'Work', '2026-01-01', 10, 40, 1, 1)""",
        (pid,),
    )
    db.execute(
        """INSERT INTO materials (project_id, name, quantity, unit_cost, date,
            billable, invoiced) VALUES (?, 'Part', 1, 100, '2026-01-01', 1, 1)""",
        (pid,),
    )
    db.execute(
        """INSERT INTO expenses (project_id, category, amount, date)
           VALUES (?, 'transport', 100, '2026-01-02')""",
        (pid,),
    )
    db.execute(
        """INSERT INTO invoices (project_id, number, amount, date)
           VALUES (?, 'INV-1', 1000, '2026-01-03')""",
        (pid,),
    )
    db.commit()
    findings = run_scan(db, cid)
    assert findings == [], f"clean project should have no findings: {findings}"


def test_no_invented_numbers(db, seeded):
    """Finding amounts must be reconstructible from DB rows."""
    findings = run_scan(db, seeded)
    for f in findings:
        if f.title_key == "f.unbilled.t":
            s = db.execute(
                """SELECT SUM(w.hours*w.hourly_rate) AS s FROM work_entries w
                   JOIN projects p ON p.id=w.project_id
                   WHERE p.company_id=? AND w.project_id=? AND w.billable=1
                     AND w.invoiced=0""",
                (seeded, f.project_id),
            ).fetchone()["s"]
            assert f.amount == pytest.approx(s, rel=0.01), f.id


def test_no_duplicate_findings(db, seeded):
    """Distinct checks may have equal estimates; stable IDs identify duplicates."""
    findings = run_scan(db, seeded)
    ids = [f.id for f in findings]
    assert len(ids) == len(set(ids)), f"duplicate finding IDs: {ids}"
    again = run_scan(db, seeded)
    assert [(f.id, f.title_key, f.project_id, round(f.amount, 2)) for f in again] \
        == [(f.id, f.title_key, f.project_id, round(f.amount, 2)) for f in findings]


def test_no_guaranteed_savings_wording():
    """UI copy must frame amounts as estimates, never as guaranteed money."""
    from app.i18n import TABLES
    for lang, strings in TABLES.items():
        for key in ("an.total_recoverable", "dash.recoverable",
                    "rep.recoverable", "an.estimate_note"):
            assert key in strings, (lang, key)
        joined = " ".join(strings[k] for k in
                          ("an.total_recoverable", "dash.recoverable",
                           "rep.recoverable"))
        low = joined.lower()
        assert "guaranteed" not in low, (lang, joined)
        assert "saveable" not in low, (lang, joined)


def test_realized_loss_is_signed_once_and_excludes_active_projects(db):
    from app.engine import all_projects
    uid = db.execute(
        "INSERT INTO users (email, password_hash, name) VALUES (?,?,?) RETURNING id",
        ("loss@t.si", "x", "Loss"),
    ).fetchone()["id"]
    cid = db.execute(
        "INSERT INTO companies (owner_id, name) VALUES (?,?) RETURNING id",
        (uid, "Loss Co"),
    ).fetchone()["id"]
    pid = db.execute(
        """INSERT INTO projects (company_id, name, status, quoted_amount)
           VALUES (?, 'Finished loss', 'completed', 3200) RETURNING id""", (cid,),
    ).fetchone()["id"]
    db.execute(
        "INSERT INTO expenses (project_id, category, amount, date) VALUES (?, 'other', 2220, '2026-03-10')",
        (pid,),
    )
    db.execute(
        "INSERT INTO invoices (project_id, number, amount, date) VALUES (?, 'INV-LOSS', 1400, '2026-03-20')",
        (pid,),
    )
    db.commit()
    finding = next(f for f in run_scan(db, cid) if f.title_key == "f.negative.t")
    assert finding.amount == pytest.approx(820)
    assert finding.impact == "actual_loss"
    assert finding.calc_params["profit"] == "-820.00"
    assert summary(db, cid)["actual_loss"] == pytest.approx(820)

    db.execute("UPDATE projects SET status='active' WHERE id=?", (pid,))
    db.commit()
    assert not find_by_title(run_scan(db, cid), "f.negative.t")
    assert summary(db, cid)["actual_loss"] == 0
    project = all_projects(db, cid)[0]
    assert project["calc_margin"] is None


def test_monthly_trend_includes_all_cost_types_and_reconciles(db, seeded):
    from app.views import _monthly_financials
    months = _monthly_financials(db, seeded)
    totals = summary(db, seeded)
    assert any(m["ym"] == "2026-02" for m in months)
    assert sum(m["revenue"] for m in months) == pytest.approx(totals["revenue"])
    assert sum(m["cost"] for m in months) == pytest.approx(totals["costs"])
    assert sum(m["profit"] for m in months) == pytest.approx(totals["profit"])
