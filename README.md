# Margin Radar

**AI-powered profit leakage detection platform** for small and medium service
businesses — contractors, installers, maintenance firms and agencies.

Margin Radar finds where money is being lost: unbilled work, quotes that
underestimate reality, materials never charged, labour overruns, negative-margin
projects and systematically losing project types. Every finding shows its
underlying data and calculation. Nothing is invented.

## Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python seed.py          # demo + admin accounts + sample projects
.venv/bin/python run.py           # http://localhost:5000
```

Demo login: `demo@marginradar.si` / `demo1234`
Admin login: `admin@marginradar.si` / `demo1234`

## Tests

```bash
.venv/bin/python -m pytest tests/ -q
```

37 tests cover the five leak scenarios from the product brief (quote overrun
2,000 € → 2,350 €, unbilled work, unbilled materials, hour overruns, recurring
losing patterns), auth workflows, uploads, i18n, exports and payment honesty.

## Features

- **Dashboard** — revenue, costs, gross profit, margin, detected leakage,
  revenue trend, project margins, KPI gauges, cost breakdown
- **Projects** — estimated vs actual costs with work log, materials, expenses
  and invoices; per-project findings
- **Leakage Scanner** — deterministic analysis engine (`app/engine.py`);
  severity filters; every finding carries evidence rows + formula;
  CSV export
- **Documents** — upload CSV / TXT / JSON; deterministic parsing of rows and
  totals; optional AI summary only when `AI_API_KEY` is set
- **Reports** — margin by project type, monthly profit trend, cost breakdown,
  CSV exports (summary / projects / findings)
- **Subscriptions** — Starter / Professional / Business tiers; Stripe checkout
  activates only with real credentials (`STRIPE_SECRET_KEY` + price IDs).
  Without them checkout is disabled and clearly labelled — **no payment is
  ever simulated**.
- **Admin dashboard** — users, companies, tiers, platform-wide leakage
- **i18n** — English and Slovenian, switchable everywhere
- **Responsive** — sidebar collapses on mobile

## Architecture

```
app/
├── __init__.py    # app factory, i18n/session wiring
├── schema.sql     # SQLite schema
├── db.py          # data layer
├── auth.py        # register/login/logout, guards
├── engine.py      # deterministic leakage analysis engine (core)
├── ai.py          # optional AI layer — key required, honest fallback
├── billing.py     # tiers + Stripe (credentials required, no simulation)
├── sample.py      # sample data covering all five leak scenarios
├── charts.py      # server-side SVG charts (no CDN dependency)
├── i18n.py        # EN/SL dictionaries
├── views.py       # all routes
└── templates/     # Jinja2 + static/css/app.css (dark SaaS theme)
```

Data lives in SQLite (`instance/margin_radar.db`). Uploads are stored in
`instance/uploads/` with sanitized filenames, extension allowlist
(CSV/TXT/JSON) and a 16 MB limit.

## Configuration (optional)

| Env var | Purpose |
|---|---|
| `SECRET_KEY` | session signing (auto-generated if unset) |
| `DATABASE_PATH` | SQLite location |
| `PORT` | server port (default 5000) |
| `AI_API_KEY` | enables AI document summaries (off by default) |
| `STRIPE_SECRET_KEY`, `STRIPE_PRICE_*`, `STRIPE_WEBHOOK_SECRET` | enable real Stripe checkout |

## Principles

- Every euro in a finding traces back to a database row.
- Deterministic engine always works; AI is additive and optional.
- No fabricated customers, revenue, market validation or payment success.
