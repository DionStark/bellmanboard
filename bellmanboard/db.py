"""Database layer: SQLite schema and migrations (stdlib only).

A fresh install starts EMPTY: no hotels, no demo accounts, no seed
data.  The first Owner account is created by the `init-owner` command.

Migrations are versioned in the `schema_meta` table; `connect()` runs
pending migrations on every open, so a new table appears the first
time the new code touches the database.
"""
import sqlite3

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hotels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    manual_day_upload INTEGER NOT NULL DEFAULT 0,
    spot_checks_per_day INTEGER NOT NULL DEFAULT 2,
    spot_window_start TEXT NOT NULL DEFAULT '09:00',
    spot_window_end TEXT NOT NULL DEFAULT '17:00'
);

-- Roles enabled for a hotel (owner toggles at onboarding).
CREATE TABLE IF NOT EXISTS hotel_roles (
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    role TEXT NOT NULL,
    PRIMARY KEY (hotel_id, role)
);

-- One account = one person.  Role is assigned to the person.
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER REFERENCES hotels(id),       -- NULL for platform roles
    email TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    role TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    color TEXT NOT NULL DEFAULT '#2f5aa8',        -- stable per-person colour
    lang TEXT NOT NULL DEFAULT 'en',
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    created_by INTEGER REFERENCES accounts(id)
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    security_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

-- Bumped whenever the account's role, password or active flag changes;
-- a session whose stored version no longer matches loses its rights
-- at once, even while it is open.
CREATE TABLE IF NOT EXISTS account_security (
    account_id INTEGER PRIMARY KEY REFERENCES accounts(id),
    session_version INTEGER NOT NULL DEFAULT 1
);

-- Room stock: buildings/floors/ranges; room identifier is a free string.
CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    number TEXT NOT NULL,
    building TEXT NOT NULL DEFAULT '',
    floor TEXT NOT NULL DEFAULT '',
    out_of_order INTEGER NOT NULL DEFAULT 0,
    UNIQUE (hotel_id, number)
);

-- One row per room per day on the board.
CREATE TABLE IF NOT EXISTS day_rooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    room_id INTEGER NOT NULL REFERENCES rooms(id),
    date TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'checkout',        -- checkout | stayover
    status TEXT NOT NULL DEFAULT 'pending',       -- pending | in_progress | done | awaiting_check | dnd
    assignee_id INTEGER REFERENCES accounts(id),
    started_at TEXT,
    finished_at TEXT,
    checked_by INTEGER REFERENCES accounts(id),
    checked_at TEXT,
    UNIQUE (hotel_id, room_id, date)
);

CREATE TABLE IF NOT EXISTS clean_photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL,
    day_room_id INTEGER NOT NULL REFERENCES day_rooms(id),
    phase TEXT NOT NULL,                          -- before | after | inspection
    stored_name TEXT NOT NULL,
    uploaded_by INTEGER NOT NULL REFERENCES accounts(id),
    uploaded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    room_id INTEGER REFERENCES rooms(id),
    title TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    urgency TEXT NOT NULL DEFAULT 'normal',       -- low | normal | urgent
    status TEXT NOT NULL DEFAULT 'open',          -- open | in_progress | closed
    created_by INTEGER NOT NULL REFERENCES accounts(id),
    assignee_id INTEGER REFERENCES accounts(id),
    created_at TEXT NOT NULL,
    closed_at TEXT,
    closed_by INTEGER REFERENCES accounts(id)
);

CREATE TABLE IF NOT EXISTS guest_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    room_id INTEGER REFERENCES rooms(id),
    text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',           -- new | in_progress | done
    created_by INTEGER NOT NULL REFERENCES accounts(id),
    assignee_id INTEGER REFERENCES accounts(id),
    created_at TEXT NOT NULL,
    done_at TEXT,
    done_by INTEGER REFERENCES accounts(id)
);

CREATE TABLE IF NOT EXISTS supply_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    name TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS supply_subcategories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    category_id INTEGER NOT NULL REFERENCES supply_categories(id),
    name TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS supply_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    category_id INTEGER REFERENCES supply_categories(id),
    subcategory_id INTEGER REFERENCES supply_subcategories(id),
    name TEXT NOT NULL,
    unit TEXT NOT NULL DEFAULT 'pcs',
    par_level INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS laundry_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    date TEXT NOT NULL,
    performer_id INTEGER NOT NULL REFERENCES accounts(id),
    loads INTEGER NOT NULL DEFAULT 0,
    minutes INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS public_area_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    date TEXT NOT NULL,
    zone TEXT NOT NULL,
    performer_id INTEGER NOT NULL REFERENCES accounts(id),
    minutes INTEGER NOT NULL DEFAULT 0
);

-- Full day journal: who did what, which room, start and end.
CREATE TABLE IF NOT EXISTS day_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    date TEXT NOT NULL,
    actor_id INTEGER NOT NULL REFERENCES accounts(id),
    action TEXT NOT NULL,
    room_number TEXT NOT NULL DEFAULT '',
    started_at TEXT,
    finished_at TEXT,
    details TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS handover_comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    date TEXT NOT NULL,
    author_id INTEGER NOT NULL REFERENCES accounts(id),
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Random spot-check tasks: created at trigger time, room picked then.
CREATE TABLE IF NOT EXISTS spot_check_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    date TEXT NOT NULL,
    trigger_at TEXT NOT NULL,
    room_id INTEGER REFERENCES rooms(id),
    assignee_id INTEGER REFERENCES accounts(id),
    status TEXT NOT NULL DEFAULT 'pending',       -- pending | done | missed
    photo_id INTEGER REFERENCES clean_photos(id),
    completed_at TEXT,
    reminded_at TEXT
);

-- Report templates: GM uploads a sample, the system learns the fields,
-- assigns the template to roles, roles generate with live data.
CREATE TABLE IF NOT EXISTS report_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    name TEXT NOT NULL,
    source_name TEXT NOT NULL DEFAULT '',
    fields TEXT NOT NULL DEFAULT '[]',            -- JSON list of metrics
    active INTEGER NOT NULL DEFAULT 1,
    created_by INTEGER NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS report_template_roles (
    template_id INTEGER NOT NULL REFERENCES report_templates(id),
    role TEXT NOT NULL,
    PRIMARY KEY (template_id, role)
);

CREATE TABLE IF NOT EXISTS report_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    template_id INTEGER NOT NULL REFERENCES report_templates(id),
    generated_by INTEGER NOT NULL REFERENCES accounts(id),
    period_from TEXT NOT NULL,
    period_to TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS announcements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    author_id INTEGER NOT NULL REFERENCES accounts(id),
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lost_found (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    room_id INTEGER REFERENCES rooms(id),
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'stored',        -- stored | returned
    created_by INTEGER NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL
);

-- Hotel cleaning standards: rows the hotel staff manage themselves.
CREATE TABLE IF NOT EXISTS hotel_standards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    name TEXT NOT NULL,
    minutes INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL DEFAULT 'checkout'
);

CREATE TABLE IF NOT EXISTS access_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER,
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""


def connect(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    _migrate(conn)
    return conn


def _migrate(conn):
    conn.executescript(SCHEMA)
    row = conn.execute(
        "SELECT value FROM schema_meta WHERE key='version'").fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO schema_meta(key, value) VALUES ('version', ?)",
            (str(SCHEMA_VERSION),))
    conn.commit()
