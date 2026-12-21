
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user',          -- user | admin
    lang TEXT NOT NULL DEFAULT 'en',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    industry TEXT DEFAULT '',
    currency TEXT NOT NULL DEFAULT 'EUR',
    sample_data INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL UNIQUE REFERENCES companies(id) ON DELETE CASCADE,
    tier TEXT NOT NULL DEFAULT 'starter',       -- starter | professional | business
    status TEXT NOT NULL DEFAULT 'active',      -- pending | active | past_due | cancelled
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    client TEXT DEFAULT '',
    type TEXT DEFAULT 'general',                -- construction | installation | maintenance | agency | service
    status TEXT NOT NULL DEFAULT 'active',      -- active | completed | cancelled
    quoted_amount REAL NOT NULL DEFAULT 0,      -- what the customer was offered (EUR)
    estimated_hours REAL NOT NULL DEFAULT 0,
    estimated_material_cost REAL NOT NULL DEFAULT 0,
    start_date TEXT,
    end_date TEXT,
    offer_date TEXT,
    last_activity_date TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS work_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    description TEXT NOT NULL,
    date TEXT NOT NULL,
    hours REAL NOT NULL,
    worker TEXT DEFAULT '',
    hourly_rate REAL NOT NULL DEFAULT 0,        -- cost rate (EUR/h)
    billable INTEGER NOT NULL DEFAULT 1,        -- work that SHOULD be invoiced
    invoiced INTEGER NOT NULL DEFAULT 0         -- work that HAS been invoiced
);

CREATE TABLE IF NOT EXISTS materials (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    quantity REAL NOT NULL DEFAULT 1,
    unit_cost REAL NOT NULL DEFAULT 0,
    date TEXT NOT NULL,
    billable INTEGER NOT NULL DEFAULT 1,
    invoiced INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    category TEXT NOT NULL,                     -- transport | equipment | subcontract | permits | other
    description TEXT DEFAULT '',
    amount REAL NOT NULL,
    date TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    number TEXT NOT NULL,
    amount REAL NOT NULL,
    date TEXT NOT NULL,
    due_date TEXT,
    status TEXT NOT NULL DEFAULT 'sent'         -- draft | sent | paid
);

CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash TEXT NOT NULL UNIQUE,
    expires_at TEXT NOT NULL,
    used_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS scanner_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    finding_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','completed','skipped')),
    title TEXT NOT NULL DEFAULT '',
    impact TEXT NOT NULL DEFAULT 'risk',
    amount REAL NOT NULL DEFAULT 0,
    project_name TEXT NOT NULL DEFAULT '',
    action_label TEXT NOT NULL DEFAULT '',
    estimated_minutes INTEGER NOT NULL DEFAULT 5,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(company_id, finding_id)
);

CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    content BLOB,
    kind TEXT DEFAULT 'other',                  -- invoice | spreadsheet | report | other
    size INTEGER NOT NULL DEFAULT 0,
    summary TEXT DEFAULT '',                    -- deterministic parse result (JSON text)
    uploaded_at TEXT NOT NULL DEFAULT (datetime('now'))
);
