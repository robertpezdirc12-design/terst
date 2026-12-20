# Margin Radar

Margin Radar is a bilingual (English/Slovenian) app for service businesses to
review project profitability and identify possible leakage from recorded hours,
materials, expenses, and invoices. The scanner is **deterministic**, not an
AI model. Each finding is an estimate derived from stored records and shows
its evidence and calculation; it is not a promise of recoverable savings.

Numbers on the public demo are sample data for **Montaža d.o.o.**, not customer
results.

## Run locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python seed.py
.venv/bin/python run.py
```

Open <http://localhost:5000>.

- Demo: `demo@marginradar.si` / `demo1234`
- Admin: `admin@marginradar.si` / `demo1234`

These credentials are for the sample workspace only. Do not reuse them for a
real company.

## Database and deployment

SQLite is the local default (`instance/margin_radar.db`). Set `DATABASE_URL`
to a PostgreSQL connection string to use persistent PostgreSQL instead. For
Supabase, copy the connection string from that project's **Connect** dialog;
do not guess the pooler hostname or cluster number. The production Vercel
instance currently uses Supabase PostgreSQL. Uploaded document bytes, parsed
summaries, and business records are stored in the configured database.

Required production environment variables:

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Stable Flask session signing key |
| `DATABASE_URL` | PostgreSQL connection string for durable records |
| `AI_API_KEY` | Optional AI document summaries; each upload still requires explicit user consent |
| `AI_PROVIDER` | `openai` (default) or `gemini`; choose the service matching the API key |
| `AI_BASE_URL`, `AI_MODEL` | Optional provider endpoint and model override; Gemini defaults to `gemini-2.5-flash` |
| `STRIPE_SECRET_KEY` | Stripe API access (not currently configured) |
| `STRIPE_WEBHOOK_SECRET` | Verify Stripe subscription webhooks |
| `STRIPE_PRICE_STARTER` | Stripe recurring price ID |
| `STRIPE_PRICE_PROFESSIONAL` | Stripe recurring price ID |
| `STRIPE_PRICE_BUSINESS` | Stripe recurring price ID |

Checkout stays disabled unless the complete Stripe configuration is present.
No payment or successful subscription is simulated. Configure Stripe webhook
events for subscription creation, updates, and cancellation before accepting
paid customers.

## Functionality

- Company workspace, dashboard, project estimates and actuals, work entries,
  materials, expenses, and invoices.
- Evidence-backed leakage scanner, historical revenue/profit trends, and CSV
  exports.
- Deterministic document parsing for CSV, TXT, JSON, PDF, XLSX, and XLSM.
  Original uploaded bytes and parse summaries are stored in the database and
  can be downloaded by the owning company. File uploads are capped at 4 MB.
- Tenant-scoped reads, edits, exports, and document downloads.
- Starter project cap and server-side document-upload entitlements.
- Admin overview of users, companies, subscriptions, projects, documents, and
  sample/recorded leakage statistics.
- English and Slovenian interface; CSRF protection on state-changing forms.

Optional AI document summaries require `AI_API_KEY` plus per-upload consent;
only a limited extracted excerpt is sent to the configured provider. The
summary is stored separately, marked unverified, and never used for financial
findings. Team seats, multi-company memberships, a public API, and a customer
billing portal are **not implemented**. The Business tier is shown as planned;
do not advertise those unavailable features.

## Tests

```bash
.venv/bin/python -m pytest -q
```

The test suite covers project workflows, numeric validation, financial finding
evidence and de-duplication, tenant isolation, document parsing/downloads,
exports, bilingual templates, CSRF, plan limits, admin access, and honest
payment messaging. Set `TEST_DATABASE_URL` to run against a disposable
PostgreSQL test database; the test setup drops and recreates its `public`
schema, so **never point it at production**.
