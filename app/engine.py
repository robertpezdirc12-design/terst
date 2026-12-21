"""Deterministic financial leakage analysis engine.

Every finding carries:
  - id, category, severity, i18n title/description/recommendation keys
  - amount (EUR, positive = recoverable/saveable loss)
  - evidence: list of source rows (table, id, label, value)
  - calculation: human-readable formula with real numbers

The engine NEVER invents numbers: every figure derives from DB rows.
"""
from dataclasses import dataclass, field
from datetime import datetime

MARGIN_HEALTHY = 0.15          # >= 15 % margin is healthy
DECLINE_THRESHOLD = 0.10       # margin drop of >= 10 pp triggers trend finding
OUTLIER_RATIO = 2.5            # expense >= 2.5x project average is an outlier


@dataclass
class Finding:
    id: str
    category: str               # unbilled | materials | estimate | trend | pattern | expense
    severity: str               # critical | warning | info
    amount: float               # estimated amount associated with this finding; buckets may overlap
    title_key: str
    desc_key: str
    rec_key: str
    calc_key: str
    calc_params: dict = field(default_factory=dict)
    evidence: list = field(default_factory=list)
    project_id: int = None
    project_name: str = ""
    impact: str = "risk"          # actual_loss | unbilled | risk

    def as_dict(self):
        return {
            "id": self.id, "category": self.category, "severity": self.severity,
            "amount": round(self.amount, 2), "title_key": self.title_key,
            "desc_key": self.desc_key, "rec_key": self.rec_key,
            "calc_key": self.calc_key, "calc_params": self.calc_params,
            "evidence": self.evidence, "project_id": self.project_id,
            "project_name": self.project_name, "impact": self.impact,
        }


def _money(x):
    return f"{x:,.2f}"


# ---------------------------------------------------------------- helpers

def project_costs(db, project_id):
    """Return dict with cost breakdown for a project."""
    row = db.execute(
        """
        SELECT
          COALESCE((SELECT SUM(hours * hourly_rate) FROM work_entries WHERE project_id = ?), 0) AS labor,
          COALESCE((SELECT SUM(hours) FROM work_entries WHERE project_id = ?), 0) AS hours,
          COALESCE((SELECT SUM(quantity * unit_cost) FROM materials WHERE project_id = ?), 0) AS materials,
          COALESCE((SELECT SUM(amount) FROM expenses WHERE project_id = ?), 0) AS expenses,
          COALESCE((SELECT SUM(amount) FROM invoices WHERE project_id = ? AND status IN ('sent','paid')), 0) AS invoiced,
          COALESCE((SELECT SUM(CASE WHEN billable=1 AND invoiced=0 THEN hours * hourly_rate END)
                    FROM work_entries WHERE project_id = ?), 0) AS unbilled_work,
          COALESCE((SELECT SUM(quantity * unit_cost) FROM materials
                    WHERE project_id = ? AND billable=1 AND invoiced=0), 0) AS unbilled_materials
        """,
        (project_id,) * 7,
    ).fetchone()
    d = dict(row)
    d["total_cost"] = d["labor"] + d["materials"] + d["expenses"]
    d["profit"] = d["invoiced"] - d["total_cost"]
    d["margin"] = (d["profit"] / d["invoiced"]) if d["invoiced"] else None
    return d


def all_projects(db, company_id):
    rows = db.execute(
        "SELECT * FROM projects WHERE company_id = ? ORDER BY id", (company_id,)
    ).fetchall()
    out = []
    for p in rows:
        c = project_costs(db, p["id"])
        if p["status"] == "active":
            c["margin"] = None
        out.append({**dict(p), **{f"calc_{k}": v for k, v in c.items()}})
    return out


# ---------------------------------------------------------------- checks

def check_unbilled_work(db, company_id, findings):
    rows = db.execute(
        """
        SELECT w.*, p.name AS project_name FROM work_entries w
        JOIN projects p ON p.id = w.project_id
        WHERE p.company_id = ? AND w.billable = 1 AND w.invoiced = 0
        ORDER BY w.date
        """, (company_id,),
    ).fetchall()
    if not rows:
        return
    total = sum(r["hours"] * r["hourly_rate"] for r in rows)
    hours = sum(r["hours"] for r in rows)
    # group by project
    by_proj = {}
    for r in rows:
        by_proj.setdefault(r["project_id"], []).append(r)
    for pid, rs in by_proj.items():
        amt = sum(r["hours"] * r["hourly_rate"] for r in rs)
        hrs = sum(r["hours"] for r in rs)
        avg_rate = amt / hrs if hrs else 0
        findings.append(Finding(
            id=f"unbilled-{pid}", category="unbilled", severity="critical",
            amount=amt, title_key="f.unbilled.t", desc_key="f.unbilled.d",
            rec_key="f.unbilled.r", calc_key="f.unbilled.calc",
            calc_params={"hours": round(hrs, 1), "rate": round(avg_rate, 2),
                         "amount": _money(amt)},
            evidence=[{"table": "work_entries", "id": r["id"],
                       "label": f"{r['date']} · {r['description']} ({r['worker']})",
                       "value": f"{r['hours']} h × {r['hourly_rate']} €/h = {r['hours']*r['hourly_rate']:.2f} €"}
                      for r in rs],
            project_id=pid, project_name=rs[0]["project_name"], impact="unbilled",
        ))


def check_unbilled_materials(db, company_id, findings):
    rows = db.execute(
        """
        SELECT m.*, p.name AS project_name FROM materials m
        JOIN projects p ON p.id = m.project_id
        WHERE p.company_id = ? AND m.billable = 1 AND m.invoiced = 0
        """, (company_id,),
    ).fetchall()
    by_proj = {}
    for r in rows:
        by_proj.setdefault(r["project_id"], []).append(r)
    for pid, rs in by_proj.items():
        amt = sum(r["quantity"] * r["unit_cost"] for r in rs)
        findings.append(Finding(
            id=f"material-{pid}", category="materials", severity="critical",
            amount=amt, title_key="f.material.t", desc_key="f.material.d",
            rec_key="f.material.r", calc_key="f.material.calc",
            calc_params={"qty": len(rs), "cost": _money(amt / len(rs) if rs else 0),
                         "amount": _money(amt)},
            evidence=[{"table": "materials", "id": r["id"],
                       "label": f"{r['date']} · {r['name']}",
                       "value": f"{r['quantity']} × {r['unit_cost']} € = {r['quantity']*r['unit_cost']:.2f} €"}
                      for r in rs],
            project_id=pid, project_name=rs[0]["project_name"], impact="unbilled",
        ))


def check_quote_overrun(db, company_id, findings):
    projects = all_projects(db, company_id)
    for p in projects:
        if p["quoted_amount"] <= 0 or p["status"] == "cancelled":
            continue
        cost = p["calc_total_cost"]
        if cost > p["quoted_amount"]:
            loss = cost - p["quoted_amount"]
            findings.append(Finding(
                id=f"overrun-{p['id']}", category="estimate", severity="critical",
                amount=loss, title_key="f.underrun.t", desc_key="f.underrun.d",
                rec_key="f.underrun.r", calc_key="f.underrun.calc",
                calc_params={"quoted": _money(p["quoted_amount"]),
                             "cost": _money(cost), "balance": _money(p["quoted_amount"] - cost),
                             "amount": _money(loss)},
                evidence=[
                    {"table": "projects", "id": p["id"], "label": "Quoted amount",
                     "value": f"{p['quoted_amount']:.2f} €"},
                    {"table": "derived", "id": p["id"], "label": "Labor cost",
                     "value": f"{p['calc_labor']:.2f} €"},
                    {"table": "derived", "id": p["id"], "label": "Materials",
                     "value": f"{p['calc_materials']:.2f} €"},
                    {"table": "derived", "id": p["id"], "label": "Expenses",
                     "value": f"{p['calc_expenses']:.2f} €"},
                ],
                project_id=p["id"], project_name=p["name"],
            ))


def check_hour_overrun(db, company_id, findings):
    rows = db.execute(
        """
        SELECT p.id, p.name, p.estimated_hours,
               COALESCE(SUM(w.hours), 0) AS actual_hours,
               COALESCE(SUM(w.hours * w.hourly_rate), 0) AS labor_cost
        FROM projects p LEFT JOIN work_entries w ON w.project_id = p.id
        WHERE p.company_id = ? AND p.estimated_hours > 0
        GROUP BY p.id
        """, (company_id,),
    ).fetchall()
    for r in rows:
        over = r["actual_hours"] - r["estimated_hours"]
        if over > 0 and r["actual_hours"] > 0:
            avg_rate = r["labor_cost"] / r["actual_hours"]
            amount = over * avg_rate
            findings.append(Finding(
                id=f"hours-{r['id']}", category="estimate", severity="warning",
                amount=amount, title_key="f.overtimes.t", desc_key="f.overtimes.d",
                rec_key="f.overtimes.r", calc_key="f.overtimes.calc",
                calc_params={"actual": round(r["actual_hours"], 1),
                             "est": round(r["estimated_hours"], 1),
                             "hours": round(over, 1), "amount": _money(amount)},
                evidence=[{"table": "projects", "id": r["id"], "label": "Estimated hours",
                           "value": f"{r['estimated_hours']} h"},
                          {"table": "derived", "id": r["id"], "label": "Actual hours",
                           "value": f"{r['actual_hours']:.1f} h"}],
                project_id=r["id"], project_name=r["name"],
            ))


def check_negative_margin(db, company_id, findings):
    projects = all_projects(db, company_id)
    for p in projects:
        if p["status"] != "completed":
            continue
        if p["calc_invoiced"] <= 0:
            if p["calc_total_cost"] > 0:
                findings.append(Finding(
                    id=f"norev-{p['id']}", category="estimate", severity="critical",
                    amount=p["calc_total_cost"], title_key="f.norevenue.t",
                    desc_key="f.norevenue.d", rec_key="f.norevenue.r",
                    calc_key="f.negative.calc",
                    calc_params={"rev": _money(0), "cost": _money(p["calc_total_cost"]),
                                 "profit": _money(-p["calc_total_cost"]),
                                 "amount": _money(p["calc_total_cost"])},
                    evidence=[{"table": "derived", "id": p["id"], "label": "Total cost",
                               "value": f"{p['calc_total_cost']:.2f} €"},
                              {"table": "invoices", "id": p["id"], "label": "Invoices",
                               "value": "0"}],
                    project_id=p["id"], project_name=p["name"], impact="actual_loss",
                ))
            continue
        if p["calc_profit"] < 0:
            findings.append(Finding(
                id=f"negative-{p['id']}", category="estimate", severity="critical",
                amount=-p["calc_profit"], title_key="f.negative.t",
                desc_key="f.negative.d", rec_key="f.negative.r",
                calc_key="f.negative.calc",
                calc_params={"rev": _money(p["calc_invoiced"]),
                             "cost": _money(p["calc_total_cost"]),
                             "profit": _money(p["calc_profit"]),
                             "amount": _money(-p["calc_profit"])},
                evidence=[
                    {"table": "invoices", "id": p["id"], "label": "Revenue (invoiced)",
                     "value": f"{p['calc_invoiced']:.2f} €"},
                    {"table": "derived", "id": p["id"], "label": "Labor",
                     "value": f"{p['calc_labor']:.2f} €"},
                    {"table": "derived", "id": p["id"], "label": "Materials",
                     "value": f"{p['calc_materials']:.2f} €"},
                    {"table": "derived", "id": p["id"], "label": "Expenses",
                     "value": f"{p['calc_expenses']:.2f} €"},
                ],
                project_id=p["id"], project_name=p["name"], impact="actual_loss",
            ))


def check_material_overrun(db, company_id, findings):
    rows = db.execute(
        """
        SELECT p.id, p.name, p.estimated_material_cost,
               COALESCE(SUM(m.quantity * m.unit_cost), 0) AS actual_material
        FROM projects p LEFT JOIN materials m ON m.project_id = p.id
        WHERE p.company_id = ? AND p.estimated_material_cost > 0
        GROUP BY p.id
        """, (company_id,),
    ).fetchall()
    for r in rows:
        over = r["actual_material"] - r["estimated_material_cost"]
        if over > 0:
            findings.append(Finding(
                id=f"matover-{r['id']}", category="materials", severity="warning",
                amount=over, title_key="f.overrun_material.t",
                desc_key="f.overrun_material.d", rec_key="f.overrun_material.r",
                calc_key="f.overrun_material.calc",
                calc_params={"est": _money(r["estimated_material_cost"]),
                             "act": _money(r["actual_material"]),
                             "amount": _money(over)},
                evidence=[{"table": "projects", "id": r["id"], "label": "Estimated materials",
                           "value": f"{r['estimated_material_cost']:.2f} €"},
                          {"table": "materials", "id": r["id"], "label": "Actual materials",
                           "value": f"{r['actual_material']:.2f} €"}],
                project_id=r["id"], project_name=r["name"],
            ))


def check_expense_outliers(db, company_id, findings):
    projects = all_projects(db, company_id)
    for p in projects:
        rows = db.execute(
            "SELECT * FROM expenses WHERE project_id = ?", (p["id"],)
        ).fetchall()
        if len(rows) < 3:
            continue
        avg = sum(r["amount"] for r in rows) / len(rows)
        if avg <= 0:
            continue
        for r in rows:
            ratio = r["amount"] / avg
            if ratio >= OUTLIER_RATIO:
                findings.append(Finding(
                    id=f"outlier-{r['id']}", category="expense", severity="warning",
                    amount=r["amount"] - avg,
                    title_key="f.outlier.t", desc_key="f.outlier.d",
                    rec_key="f.outlier.r", calc_key="f.outlier.calc",
                    calc_params={"amount": _money(r["amount"]), "avg": _money(avg),
                                 "ratio": round(ratio, 1)},
                    evidence=[{"table": "expenses", "id": r["id"],
                               "label": f"{r['date']} · {r['category']} · {r['description']}",
                               "value": f"{r['amount']:.2f} € (avg {avg:.2f} €)"}],
                    project_id=p["id"], project_name=p["name"],
                ))


def check_trend_and_patterns(db, company_id, findings):
    projects = [p for p in all_projects(db, company_id) if p["calc_invoiced"] > 0]
    closed_projects = [p for p in projects if p["status"] == "completed"]
    if len(closed_projects) >= 4:
        # chronological by id (creation order approximates time)
        half = len(closed_projects) // 2
        old, new = closed_projects[:half], closed_projects[half:]
        old_m = sum(p["calc_margin"] or 0 for p in old) / len(old)
        new_m = sum(p["calc_margin"] or 0 for p in new) / len(new)
        if old_m - new_m >= DECLINE_THRESHOLD and new_m < old_m:
            avg_gap = (old_m - new_m)
            loss = sum(max(0, (old_m - (p["calc_margin"] or 0)) * p["calc_invoiced"])
                       for p in new)
            findings.append(Finding(
                id="trend-decline", category="trend", severity="warning",
                amount=0, title_key="f.declining.t", desc_key="f.declining.d",
                rec_key="f.declining.r", calc_key="f.declining.calc",
                calc_params={"old": round(old_m * 100, 1), "new": round(new_m * 100, 1)},
                evidence=[{"table": "derived", "id": 0,
                           "label": f"Earlier {len(old)} projects",
                           "value": f"avg margin {old_m*100:.1f}%"},
                          {"table": "derived", "id": 0,
                           "label": f"Recent {len(new)} projects",
                           "value": f"avg margin {new_m*100:.1f}%"}],
            ))
    # recurring loss patterns by project type
    by_type = {}
    for p in projects:
        by_type.setdefault(p["type"], []).append(p)
    for ptype, ps in by_type.items():
        if len(ps) < 2:
            continue
        margins = [p["calc_profit"] / p["calc_invoiced"] for p in ps]
        avg_margin = sum(margins) / len(margins)
        if avg_margin < 0:
            closed_losses = [max(0, -p["calc_profit"]) for p in ps
                             if p["status"] == "completed"]
            avg_loss = sum(closed_losses) / len(closed_losses) if closed_losses else 0
            findings.append(Finding(
                id=f"pattern-{ptype}", category="pattern", severity="critical",
                amount=0,
                title_key="f.recurring.t", desc_key="f.recurring.d",
                rec_key="f.recurring.r", calc_key="f.recurring.calc",
                calc_params={"count": len(ps), "margin": round(avg_margin * 100, 1),
                             "amount": _money(avg_loss)},
                evidence=[{"table": "projects", "id": p["id"],
                           "label": p["name"],
                           "value": f"margin {p['calc_profit']/p['calc_invoiced']*100:.1f}% "
                                    f"({p['calc_profit']:.2f} €; "
                                    f"{p['status']})"}
                          for p in ps],
            ))


# ---------------------------------------------------------------- entry point

def run_scan(db, company_id):
    """Run all checks, return sorted findings list (dicts)."""
    findings = []
    check_unbilled_work(db, company_id, findings)
    check_unbilled_materials(db, company_id, findings)
    check_quote_overrun(db, company_id, findings)
    check_hour_overrun(db, company_id, findings)
    check_negative_margin(db, company_id, findings)
    check_material_overrun(db, company_id, findings)
    check_expense_outliers(db, company_id, findings)
    check_trend_and_patterns(db, company_id, findings)

    order = {"critical": 0, "warning": 1, "info": 2}
    findings.sort(key=lambda f: (order.get(f.severity, 3), -f.amount))
    # Keep distinct checks even if their estimates happen to match. Their
    # impact classes, not amount-based deduplication, control financial totals.
    return findings


def summary(db, company_id):
    """Aggregate KPIs for dashboard/reports."""
    projects = all_projects(db, company_id)
    revenue = sum(p["calc_invoiced"] for p in projects)
    costs = sum(p["calc_total_cost"] for p in projects)
    profit = revenue - costs
    margin = (profit / revenue) if revenue else 0
    findings = run_scan(db, company_id)
    actual_loss = sum(f.amount for f in findings if f.impact == "actual_loss")
    unbilled_potential = sum(f.amount for f in findings if f.impact == "unbilled")
    risk_count = sum(1 for f in findings if f.impact == "risk")
    active = sum(1 for p in projects if p["status"] == "active")
    return {
        "revenue": revenue, "costs": costs, "profit": profit, "margin": margin,
        "project_count": len(projects), "active": active,
        "findings": findings, "actual_loss": actual_loss,
        "unbilled_potential": unbilled_potential, "risk_count": risk_count,
        # There is no single additive recovery total: an unbilled item can also
        # contribute to a completed project's realized loss.
        "recoverable": None,
        "projects": projects,
    }
