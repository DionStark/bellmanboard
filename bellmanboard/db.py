"""Database layer: SQLite schema and versioned migrations (stdlib only).

A fresh install starts EMPTY: no hotels, no demo accounts, no seed
data.  The first Owner account is created by the `init-owner` command.

`connect()` applies the schema (idempotent CREATE ... IF NOT EXISTS)
and then every pending numbered migration in MIGRATIONS, recording the
version in `schema_meta`.  New columns on existing tables go into a
migration so that an installed database upgrades in place.

Every connection runs with foreign keys ON, WAL journaling and a busy
timeout, so concurrent writers wait instead of failing.
"""
import os
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hotels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'America/Edmonton',
    spot_checks_per_day INTEGER NOT NULL DEFAULT 2,
    spot_window_start TEXT NOT NULL DEFAULT '09:00',
    spot_window_end TEXT NOT NULL DEFAULT '17:00',
    manual_day_upload INTEGER NOT NULL DEFAULT 1,
    planned_rooms INTEGER NOT NULL DEFAULT 0,
    hours_minus_breaks INTEGER NOT NULL DEFAULT 1,
    inspect_percent INTEGER,                   -- NULL: 100 with Room
                                               -- Checker, else 25
    checkin_time TEXT NOT NULL DEFAULT '15:00',
    dnd_cutoff TEXT NOT NULL DEFAULT '14:00',
    ot_daily_hours REAL NOT NULL DEFAULT 8,
    ot_weekly_hours REAL NOT NULL DEFAULT 40,
    break_after_hours REAL NOT NULL DEFAULT 5,
    idle_alert_minutes INTEGER NOT NULL DEFAULT 45,
    idle_close_hours REAL NOT NULL DEFAULT 3,
    lat REAL,                                  -- hotel location for the
    lng REAL,                                  -- Start Shift check
    geo_radius_m INTEGER NOT NULL DEFAULT 300,
    linen_every_nights INTEGER NOT NULL DEFAULT 3,  -- 0: off
    shift_hours REAL NOT NULL DEFAULT 8,
    productive_hours REAL NOT NULL DEFAULT 7,
    api_enabled INTEGER NOT NULL DEFAULT 0,
    webhooks_enabled INTEGER NOT NULL DEFAULT 0,
    sso_enabled INTEGER NOT NULL DEFAULT 0,
    chain_id INTEGER REFERENCES chains(id),    -- NULL: independent hotel
    day_report_time TEXT NOT NULL DEFAULT '23:30', -- GM summary, local
    request_minutes INTEGER NOT NULL DEFAULT 20,   -- guest request deadline
    avg_room_rate REAL NOT NULL DEFAULT 0,         -- for lost revenue (OOO)
    gap_alert_minutes INTEGER NOT NULL DEFAULT 20  -- pause between rooms
);

-- Out-of-order history: one row per period a room was out of service
-- (by an OOO ticket or by hand).  Statistics count unique rooms by these
-- periods, so two OOO tickets on one room are one room out.
CREATE TABLE IF NOT EXISTS room_ooo_periods (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    room_id INTEGER NOT NULL REFERENCES rooms(id),
    started_at TEXT NOT NULL,
    ended_at TEXT,                              -- NULL: still out of order
    source TEXT NOT NULL DEFAULT 'live'         -- live | backfill
);
CREATE INDEX IF NOT EXISTS idx_ooo_periods ON room_ooo_periods(hotel_id,
                                                               room_id);

-- Phone photo queue: one row per photo the phone sent (account +
-- client_id).  A repeat of the same photo gets the first answer back
-- instead of a second copy; two tabs sending at once cannot both store.
CREATE TABLE IF NOT EXISTS upload_receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    client_id TEXT NOT NULL,
    path TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',     -- pending | saved
    message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(account_id, client_id)
);

-- The GM's end-of-day summary: one per hotel and day, made by the
-- scheduler at the hotel's day_report_time or sent earlier by a manager
-- (FOM, EHK...).  A repeat updates the same row: one report per day.
CREATE TABLE IF NOT EXISTS day_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    date TEXT NOT NULL,
    data TEXT NOT NULL,                         -- JSON snapshot
    created_at TEXT NOT NULL,
    sent_by INTEGER REFERENCES accounts(id),    -- NULL: automatic
    sent_at TEXT NOT NULL,
    times_sent INTEGER NOT NULL DEFAULT 1,
    UNIQUE(hotel_id, date)
);

-- The last view each person chose on a statistics/photos page (period
-- as a relative choice like "this_week" when it was one, plus filters).
CREATE TABLE IF NOT EXISTS saved_views (
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    path TEXT NOT NULL,
    preset TEXT NOT NULL DEFAULT '',
    query TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (account_id, path)
);

-- Hotel chains: only a grouping in the owner's list (one owner, several
-- hotels).  Gives nobody access to anything.
-- The hotel's business card for the owner (Our hotels -> a hotel):
-- address, legal entity, tariff, payment, contract, status.
-- Photo remarks (owner, 09.12): a manager walking the hotel takes a
-- photo, writes a comment and sends it to a person or a team.  It is a
-- task with control: to Maintenance it becomes a repair ticket
-- (ticket_id); to a housekeeper with a room it sends the room back to
-- her list (day_room_id).  Closed with a photo of the fix.
CREATE TABLE IF NOT EXISTS remarks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    created_by INTEGER NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL,
    text TEXT NOT NULL,
    room_id INTEGER REFERENCES rooms(id),
    place TEXT NOT NULL DEFAULT '',            -- not a room: public area,
                                               -- laundry, stock room ...
    team TEXT NOT NULL DEFAULT '',             -- '' or remarks.TEAMS key
    assignee_id INTEGER REFERENCES accounts(id),
    ticket_id INTEGER REFERENCES tickets(id),
    day_room_id INTEGER REFERENCES day_rooms(id),
    status TEXT NOT NULL DEFAULT 'open',       -- open | fixed
    fixed_at TEXT,
    fixed_by INTEGER REFERENCES accounts(id),
    fix_note TEXT NOT NULL DEFAULT '',
    client_id TEXT                             -- phone queue: no repeats
);
CREATE INDEX IF NOT EXISTS ix_remarks_hotel ON remarks(hotel_id, status);
CREATE UNIQUE INDEX IF NOT EXISTS ux_remarks_client ON
    remarks(created_by, client_id) WHERE client_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS remark_photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    remark_id INTEGER NOT NULL REFERENCES remarks(id),
    phase TEXT NOT NULL DEFAULT 'remark',      -- remark | fixed
    stored_name TEXT NOT NULL,
    content_type TEXT NOT NULL DEFAULT 'image/jpeg',
    uploaded_by INTEGER NOT NULL REFERENCES accounts(id),
    uploaded_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_remark_photos ON remark_photos(remark_id);

-- Night audit (owner, 09.12).  The hotel's checklist, then one audit per
-- business date (the day being closed: a night audit at 02:00 closes
-- yesterday), one mark per point.  Kept in the database, so a restart
-- or midnight changes nothing.
CREATE TABLE IF NOT EXISTS night_audit_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    name TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS night_audits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    business_date TEXT NOT NULL,
    started_by INTEGER NOT NULL REFERENCES accounts(id),
    started_at TEXT NOT NULL,
    closed_by INTEGER REFERENCES accounts(id),
    closed_at TEXT,
    note TEXT NOT NULL DEFAULT '',
    UNIQUE (hotel_id, business_date)
);

CREATE TABLE IF NOT EXISTS night_audit_marks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    audit_id INTEGER NOT NULL REFERENCES night_audits(id),
    item_id INTEGER NOT NULL REFERENCES night_audit_items(id),
    state TEXT NOT NULL,                       -- done | issue | skipped
    note TEXT NOT NULL DEFAULT '',
    marked_by INTEGER NOT NULL REFERENCES accounts(id),
    marked_at TEXT NOT NULL,
    UNIQUE (audit_id, item_id)
);

CREATE TABLE IF NOT EXISTS hotel_profiles (
    hotel_id INTEGER PRIMARY KEY REFERENCES hotels(id) ON DELETE CASCADE,
    city TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    legal_name TEXT NOT NULL DEFAULT '',
    tax_id TEXT NOT NULL DEFAULT '',
    billing_address TEXT NOT NULL DEFAULT '',
    tariff_amount REAL,
    tariff_unit TEXT NOT NULL DEFAULT 'room_month',  -- | hotel_month
    currency TEXT NOT NULL DEFAULT 'CAD',
    payment_status TEXT NOT NULL DEFAULT '',          -- paid | due | overdue
    payment_note TEXT NOT NULL DEFAULT '',
    contract_no TEXT NOT NULL DEFAULT '',
    contract_start TEXT NOT NULL DEFAULT '',
    contract_end TEXT NOT NULL DEFAULT '',
    auto_renew INTEGER NOT NULL DEFAULT 0,
    contract_terms TEXT NOT NULL DEFAULT '',
    contract_file TEXT NOT NULL DEFAULT '',           -- stored PDF name
    contract_reminded_for TEXT NOT NULL DEFAULT '',   -- end date reminded
    status TEXT NOT NULL DEFAULT 'onboarding',
    training_done INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS hotel_contacts (
    hotel_id INTEGER NOT NULL REFERENCES hotels(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,                  -- owner | accounting | tech
    name TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    preferred TEXT NOT NULL DEFAULT '',  -- phone | email | text | whatsapp
    PRIMARY KEY (hotel_id, kind)
);
CREATE TABLE IF NOT EXISTS hotel_status_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    at TEXT NOT NULL,
    by_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS hotel_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id) ON DELETE CASCADE,
    at TEXT NOT NULL,
    by_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    text TEXT NOT NULL
);

-- Per-hotel health checks (System -> Hotel checks): read-only checks,
-- the result kept for history.
CREATE TABLE IF NOT EXISTS hotel_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id) ON DELETE CASCADE,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    by_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    trigger TEXT NOT NULL DEFAULT 'manual',   -- manual | nightly
    level TEXT NOT NULL,                      -- ok | warn | bad
    problems INTEGER NOT NULL DEFAULT 0,
    warnings INTEGER NOT NULL DEFAULT 0,
    results TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS ix_hotel_checks_hotel ON hotel_checks(hotel_id, id);

CREATE TABLE IF NOT EXISTS chains (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    owner_name TEXT NOT NULL DEFAULT '',
    owner_contact TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hotel_roles (
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    role TEXT NOT NULL,
    PRIMARY KEY (hotel_id, role)
);

-- Who reports to whom in THIS hotel (owner remark, 09.12 late): rows
-- override roles.SUPERIOR for one hotel only; superior_role '' means
-- "nobody above in this hotel".  No row = the built-in default.
CREATE TABLE IF NOT EXISTS hotel_superiors (
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    role TEXT NOT NULL,
    superior_role TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (hotel_id, role)
);

-- One account = one person.  Housekeepers usually have no
-- e-mail and sign in with `username` instead; `phone` is a contact
-- number only.
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER REFERENCES hotels(id),
    email TEXT UNIQUE,
    username TEXT UNIQUE,
    phone TEXT NOT NULL DEFAULT '',
    full_name TEXT NOT NULL,
    role TEXT NOT NULL,
    password_hash TEXT NOT NULL DEFAULT '',
    must_change_password INTEGER NOT NULL DEFAULT 0,
    totp_secret TEXT NOT NULL DEFAULT '',
    totp_enabled INTEGER NOT NULL DEFAULT 0,
    totp_last_step INTEGER NOT NULL DEFAULT 0,
    hourly_rate REAL NOT NULL DEFAULT 0,
    color TEXT NOT NULL DEFAULT '#2f5aa8',
    lang TEXT NOT NULL DEFAULT 'en',
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    created_by INTEGER REFERENCES accounts(id)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_accounts_hotel_phone
    ON accounts(hotel_id, phone) WHERE phone <> '';

-- Sessions store only the SHA-256 of the cookie token.
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    security_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL DEFAULT '',
    expires_at TEXT NOT NULL,
    ip TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_sessions_account ON sessions(account_id);

CREATE TABLE IF NOT EXISTS account_security (
    account_id INTEGER PRIMARY KEY REFERENCES accounts(id),
    session_version INTEGER NOT NULL DEFAULT 1
);

-- Failed sign-in counters (lockout).  Keyed by normalised e-mail and,
-- separately, by client address.
CREATE TABLE IF NOT EXISTS login_attempts (
    key TEXT PRIMARY KEY,
    failures INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT NOT NULL DEFAULT '',
    last_at TEXT NOT NULL DEFAULT ''
);

-- Second-factor challenge between password and session.
CREATE TABLE IF NOT EXISTS login_challenges (
    token TEXT PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    purpose TEXT NOT NULL,                     -- verify | setup
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS password_resets (
    token TEXT PRIMARY KEY,                    -- SHA-256 of the link token
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    expires_at TEXT NOT NULL,
    used_at TEXT NOT NULL DEFAULT ''
);

-- Outgoing mail queue.  Without SMTP configured the messages stay here
-- (visible to the Operator) -- the offline build sends nothing.
CREATE TABLE IF NOT EXISTS mail_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    to_addr TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL,
    sent_at TEXT NOT NULL DEFAULT '',          -- accepted by SMTP server
    error TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'queued',     -- queued|sending|sent|failed
    attempts INTEGER NOT NULL DEFAULT 0,
    next_at TEXT NOT NULL DEFAULT '',
    claimed_until TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'mail',
    hotel_id INTEGER
);

-- Audit log of every sensitive action (who, what, where, when).
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    actor_id INTEGER,
    actor_role TEXT NOT NULL DEFAULT '',
    hotel_id INTEGER,
    action TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    ip TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_audit_at ON audit_log(at);
CREATE INDEX IF NOT EXISTS ix_audit_hotel ON audit_log(hotel_id, at);

-- Application errors, grouped by fingerprint for the Operator console.
CREATE TABLE IF NOT EXISTS error_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    request_id TEXT NOT NULL DEFAULT '',
    fingerprint TEXT NOT NULL,
    kind TEXT NOT NULL,
    message TEXT NOT NULL,
    method TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL DEFAULT '',
    account_id INTEGER,
    hotel_id INTEGER,
    traceback TEXT NOT NULL DEFAULT '',
    resolved_at TEXT NOT NULL DEFAULT '',
    resolved_by INTEGER
);
CREATE INDEX IF NOT EXISTS ix_error_fp ON error_log(fingerprint, at);

-- Background jobs (scheduler): last run and outcome.
CREATE TABLE IF NOT EXISTS job_runs (
    job TEXT PRIMARY KEY,
    last_started_at TEXT NOT NULL DEFAULT '',
    last_finished_at TEXT NOT NULL DEFAULT '',
    last_status TEXT NOT NULL DEFAULT '',
    last_detail TEXT NOT NULL DEFAULT ''
);

-- Room stock.  `grid_x/grid_y` place the room on the floor plan.
CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    number TEXT NOT NULL,
    building TEXT NOT NULL DEFAULT '',
    floor TEXT NOT NULL DEFAULT '',
    room_type TEXT NOT NULL DEFAULT '',
    grid_x INTEGER,
    grid_y INTEGER,
    out_of_order INTEGER NOT NULL DEFAULT 0,
    ooo_manual INTEGER NOT NULL DEFAULT 0,     -- set by hand, not a ticket
    UNIQUE (hotel_id, number)
);

-- One row per room per hotel-day on the board.
--   kind: checkout | stayover | stayover_full | vacant | arrival
--   status: pending | in_progress | awaiting_check | done
--   dnd / occupied / urgent are independent flags set from the board.
CREATE TABLE IF NOT EXISTS day_rooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    room_id INTEGER NOT NULL REFERENCES rooms(id),
    date TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'checkout',
    status TEXT NOT NULL DEFAULT 'pending',
    source TEXT NOT NULL DEFAULT 'manual',     -- manual | pms | file
    dnd INTEGER NOT NULL DEFAULT 0,
    occupied INTEGER NOT NULL DEFAULT 0,
    urgent INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    assignee_id INTEGER REFERENCES accounts(id),
    started_at TEXT,
    finished_at TEXT,
    checked_by INTEGER REFERENCES accounts(id),
    checked_at TEXT,
    returned_count INTEGER NOT NULL DEFAULT 0,
    priority INTEGER NOT NULL DEFAULT 0,       -- 1 = clean first
    parked INTEGER NOT NULL DEFAULT 0,         -- guests still in: hold
    pinned INTEGER NOT NULL DEFAULT 0,         -- assigned by a manager
    offered INTEGER NOT NULL DEFAULT 0,        -- shown to the housekeeper
    paused_at TEXT,                            -- set aside for URGENT
    hold_until TEXT,                           -- guests still in: retry
    inspect_required INTEGER NOT NULL DEFAULT 0,  -- picked for a check
    not_before TEXT,                           -- late check-out / clean
                                               -- after (UTC)
    priority_manual INTEGER NOT NULL DEFAULT 0,  -- a manager decided
    queue_pos INTEGER,                         -- manager's order
    UNIQUE (hotel_id, room_id, date)
);
CREATE INDEX IF NOT EXISTS ix_day_rooms_day ON day_rooms(hotel_id, date);

-- Every cleaning session (re-cleans and help are kept, not overwritten).
CREATE TABLE IF NOT EXISTS cleaning_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    day_room_id INTEGER NOT NULL REFERENCES day_rooms(id),
    cleaner_id INTEGER REFERENCES accounts(id),
    recorded_by INTEGER NOT NULL REFERENCES accounts(id),
    helping INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_sessions_day_room
    ON cleaning_sessions(day_room_id);

CREATE TABLE IF NOT EXISTS clean_photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    day_room_id INTEGER NOT NULL REFERENCES day_rooms(id),
    phase TEXT NOT NULL,                       -- before | after | inspection
    stored_name TEXT NOT NULL,
    content_type TEXT NOT NULL DEFAULT 'image/jpeg',
    uploaded_by INTEGER NOT NULL REFERENCES accounts(id),
    uploaded_at TEXT NOT NULL,
    attempt INTEGER NOT NULL DEFAULT 0,   -- 0, then 1 after a failed check
    client_id TEXT                        -- phone's id: no duplicates

);

CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    room_id INTEGER REFERENCES rooms(id),
    title TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    urgency TEXT NOT NULL DEFAULT 'normal',    -- low | normal | urgent
    triage TEXT NOT NULL DEFAULT '',           -- '' | ooo | urgent | deferred
    status TEXT NOT NULL DEFAULT 'open',       -- open | in_progress | closed
    source TEXT NOT NULL DEFAULT 'manual',     -- manual | pm
    created_by INTEGER NOT NULL REFERENCES accounts(id),
    assignee_id INTEGER REFERENCES accounts(id),
    created_at TEXT NOT NULL,
    taken_at TEXT,
    started_at TEXT,
    closed_at TEXT,
    closed_by INTEGER REFERENCES accounts(id),
    deleted_at TEXT NOT NULL DEFAULT '',
    deleted_by INTEGER
);

CREATE TABLE IF NOT EXISTS guest_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    room_id INTEGER REFERENCES rooms(id),
    text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',        -- new | in_progress | done
    created_by INTEGER NOT NULL REFERENCES accounts(id),
    assignee_id INTEGER REFERENCES accounts(id),
    created_at TEXT NOT NULL,
    done_at TEXT,
    done_by INTEGER REFERENCES accounts(id),
    deleted_at TEXT NOT NULL DEFAULT '',
    deleted_by INTEGER,
    team TEXT NOT NULL DEFAULT '',             -- guestreq.TEAM_KEYS
    ticket_id INTEGER REFERENCES tickets(id),  -- sent to Maintenance
    due_at TEXT,                               -- answer by (UTC)
    alerted_at TEXT,                           -- late alert sent
    done_note TEXT NOT NULL DEFAULT ''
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
    stock INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    supplier_id INTEGER REFERENCES suppliers(id),
    low_alerted INTEGER NOT NULL DEFAULT 0     -- below-par alert sent
);

-- Stock for the managers who keep it full (owner, 09.12).
CREATE TABLE IF NOT EXISTS suppliers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    name TEXT NOT NULL,
    contact TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS supply_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    supplier_id INTEGER REFERENCES suppliers(id),
    status TEXT NOT NULL DEFAULT 'draft',      -- draft | sent | received
                                               -- | cancelled
    created_by INTEGER NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL,
    sent_at TEXT,
    received_at TEXT,
    received_by INTEGER REFERENCES accounts(id),
    note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS supply_order_lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    order_id INTEGER NOT NULL REFERENCES supply_orders(id),
    item_id INTEGER NOT NULL REFERENCES supply_items(id),
    qty INTEGER NOT NULL DEFAULT 0,
    received_qty INTEGER
);

CREATE TABLE IF NOT EXISTS stock_counts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    started_by INTEGER NOT NULL REFERENCES accounts(id),
    started_at TEXT NOT NULL,
    closed_at TEXT,
    closed_by INTEGER REFERENCES accounts(id),
    note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS stock_count_lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    count_id INTEGER NOT NULL REFERENCES stock_counts(id),
    item_id INTEGER NOT NULL REFERENCES supply_items(id),
    counted INTEGER NOT NULL,
    counted_by INTEGER NOT NULL REFERENCES accounts(id),
    counted_at TEXT NOT NULL,
    UNIQUE (count_id, item_id)
);

CREATE TABLE IF NOT EXISTS supply_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    item_id INTEGER REFERENCES supply_items(id),
    text TEXT NOT NULL DEFAULT '',
    qty INTEGER NOT NULL DEFAULT 0,
    place TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',       -- open | done
    created_by INTEGER NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL,
    done_by INTEGER REFERENCES accounts(id),
    done_at TEXT
);

CREATE TABLE IF NOT EXISTS supply_movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    item_id INTEGER NOT NULL REFERENCES supply_items(id),
    delta INTEGER NOT NULL,
    reason TEXT NOT NULL DEFAULT '',           -- restock | use | adjust
    actor_id INTEGER NOT NULL REFERENCES accounts(id),
    at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS laundry_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    date TEXT NOT NULL,
    performer_id INTEGER NOT NULL REFERENCES accounts(id),
    item TEXT NOT NULL DEFAULT '',
    loads INTEGER NOT NULL DEFAULT 0,
    minutes INTEGER NOT NULL DEFAULT 0,
    recorded_by INTEGER REFERENCES accounts(id)
);

CREATE TABLE IF NOT EXISTS public_area_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    date TEXT NOT NULL,
    zone TEXT NOT NULL,
    performer_id INTEGER NOT NULL REFERENCES accounts(id),
    minutes INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'done',
    recorded_by INTEGER REFERENCES accounts(id)
);

CREATE TABLE IF NOT EXISTS day_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    date TEXT NOT NULL,
    at TEXT NOT NULL DEFAULT '',
    actor_id INTEGER NOT NULL REFERENCES accounts(id),
    action TEXT NOT NULL,
    room_number TEXT NOT NULL DEFAULT '',
    started_at TEXT,
    finished_at TEXT,
    details TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_day_log_day ON day_log(hotel_id, date);

CREATE TABLE IF NOT EXISTS handover_comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    date TEXT NOT NULL,
    author_id INTEGER NOT NULL REFERENCES accounts(id),
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS spot_check_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    date TEXT NOT NULL,
    trigger_at TEXT NOT NULL,
    room_id INTEGER REFERENCES rooms(id),
    assignee_id INTEGER REFERENCES accounts(id),
    status TEXT NOT NULL DEFAULT 'pending',    -- pending | done | missed
    photo_id INTEGER REFERENCES clean_photos(id),
    completed_at TEXT,
    completed_by INTEGER REFERENCES accounts(id),
    reminded_at TEXT
);

CREATE TABLE IF NOT EXISTS report_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    name TEXT NOT NULL,
    source_name TEXT NOT NULL DEFAULT '',
    layout TEXT NOT NULL DEFAULT '[]',         -- JSON rows: label + metric
    active INTEGER NOT NULL DEFAULT 1,
    created_by INTEGER NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL,
    deleted_at TEXT NOT NULL DEFAULT '',       -- soft delete: runs stay
    schedule TEXT NOT NULL DEFAULT '',         -- '' | daily | weekly | monthly
    schedule_slot TEXT NOT NULL DEFAULT ''     -- last slot the schedule ran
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
    data TEXT NOT NULL DEFAULT '[]',           -- JSON rows: label, value
    stored_name TEXT NOT NULL DEFAULT '',      -- generated .xlsx
    created_at TEXT NOT NULL
);

-- A report sent up the pyramid lands in the superior's inbox.
CREATE TABLE IF NOT EXISTS report_deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    run_id INTEGER NOT NULL REFERENCES report_runs(id),
    to_role TEXT NOT NULL,
    sent_by INTEGER NOT NULL REFERENCES accounts(id),
    sent_at TEXT NOT NULL,
    read_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS announcements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    author_id INTEGER NOT NULL REFERENCES accounts(id),
    audience TEXT NOT NULL DEFAULT 'all',      -- all | role key
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS announcement_acks (
    announcement_id INTEGER NOT NULL REFERENCES announcements(id),
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    acked_at TEXT NOT NULL,
    PRIMARY KEY (announcement_id, account_id)
);

CREATE TABLE IF NOT EXISTS lost_found (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    room_id INTEGER REFERENCES rooms(id),
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'stored',     -- stored | returned | disposed
    note TEXT NOT NULL DEFAULT '',
    created_by INTEGER NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL,
    updated_by INTEGER REFERENCES accounts(id),
    updated_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS hotel_standards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    name TEXT NOT NULL,
    minutes INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL DEFAULT 'checkout',
    building TEXT NOT NULL DEFAULT '',         -- '' = every building
    active INTEGER NOT NULL DEFAULT 1
);

-- Work shifts for the timesheet / payroll (GM only).
CREATE TABLE IF NOT EXISTS shifts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    date TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    break_minutes INTEGER NOT NULL DEFAULT 0,
    recorded_by INTEGER REFERENCES accounts(id),
    activity TEXT NOT NULL DEFAULT '',          -- rooms | laundry | areas
    source TEXT NOT NULL DEFAULT 'manual',      -- manual | app
    last_activity TEXT,                         -- last action in the app
    auto_closed INTEGER NOT NULL DEFAULT 0,     -- closed by the system
    start_lat REAL,                             -- read once, at Start
    start_lng REAL,
    start_accuracy REAL,
    start_distance_m INTEGER,
    start_geo TEXT NOT NULL DEFAULT '',         -- ok far denied none unset
    gap_notified_for TEXT                       -- pause already reported
);

-- A manager sends a housekeeper to help on another's room (rush).
CREATE TABLE IF NOT EXISTS hk_help (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    day_room_id INTEGER NOT NULL REFERENCES day_rooms(id),
    helper_id INTEGER NOT NULL REFERENCES accounts(id),
    requested_by INTEGER NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    cancelled INTEGER NOT NULL DEFAULT 0
);

-- Training days: a trainer (manager or housekeeper) teaches a new person.
CREATE TABLE IF NOT EXISTS training_days (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    date TEXT NOT NULL,
    trainer_id INTEGER NOT NULL REFERENCES accounts(id),
    trainee_id INTEGER REFERENCES accounts(id),
    note TEXT NOT NULL DEFAULT '',
    created_by INTEGER NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL
);

-- Messages to one person inside BellmanBoard (app banner, panel bell),
-- e.g. "you are on shift tomorrow from 08:00".
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    text TEXT NOT NULL,
    link TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    read_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_notifications_person ON
    notifications(account_id, read_at);

-- Shifts the GM approved for a coming day (staffing plan).
CREATE TABLE IF NOT EXISTS scheduled_shifts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    date TEXT NOT NULL,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    start_time TEXT NOT NULL DEFAULT '08:00',
    created_by INTEGER NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL,
    UNIQUE (hotel_id, date, account_id)
);

-- Every manager correction of a shift (forgotten End Shift and the like).
CREATE TABLE IF NOT EXISTS shift_edits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    shift_id INTEGER NOT NULL REFERENCES shifts(id),
    edited_by INTEGER NOT NULL REFERENCES accounts(id),
    edited_at TEXT NOT NULL,
    before TEXT NOT NULL,
    after TEXT NOT NULL,
    reason TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS shift_breaks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    shift_id INTEGER NOT NULL REFERENCES shifts(id),
    started_at TEXT NOT NULL,
    ended_at TEXT
);

-- Laundry checklist items and public-area zones, set once per hotel.
CREATE TABLE IF NOT EXISTS hk_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    kind TEXT NOT NULL,                         -- laundry | area
    name TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS hk_task_marks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    date TEXT NOT NULL,
    task_id INTEGER NOT NULL REFERENCES hk_tasks(id),
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    started_at TEXT NOT NULL,
    done_at TEXT
);

-- What each housekeeper does today (rooms | laundry | areas): set by a
-- manager or by the system, never by the housekeeper.
CREATE TABLE IF NOT EXISTS hk_day_plan (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    date TEXT NOT NULL,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    activity TEXT NOT NULL DEFAULT 'rooms',
    set_by INTEGER REFERENCES accounts(id),    -- NULL = the system
    set_at TEXT NOT NULL,
    UNIQUE (hotel_id, date, account_id)
);

CREATE TABLE IF NOT EXISTS lostfound_photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    item_id INTEGER NOT NULL REFERENCES lost_found(id),
    stored_name TEXT NOT NULL,
    content_type TEXT NOT NULL DEFAULT 'image/jpeg',
    uploaded_by INTEGER NOT NULL REFERENCES accounts(id),
    uploaded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ticket_photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    ticket_id INTEGER NOT NULL REFERENCES tickets(id),
    phase TEXT NOT NULL DEFAULT 'problem',      -- problem | done
    stored_name TEXT NOT NULL,
    content_type TEXT NOT NULL DEFAULT 'image/jpeg',
    uploaded_by INTEGER NOT NULL REFERENCES accounts(id),
    uploaded_at TEXT NOT NULL
);

-- GM vacation windows (delegation to the nearest enabled step below).
CREATE TABLE IF NOT EXISTS vacation_windows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    created_by INTEGER NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL,
    cancelled_at TEXT NOT NULL DEFAULT '',
    cancelled_by INTEGER
);

-- PMS connections: one per hotel; a profile maps the PMS export onto
-- BellmanBoard fields, so a new PMS is configuration, not code.
CREATE TABLE IF NOT EXISTS pms_connections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL UNIQUE REFERENCES hotels(id),
    system TEXT NOT NULL DEFAULT 'HotelKey',
    source TEXT NOT NULL DEFAULT 'upload',     -- upload | url | folder
    location TEXT NOT NULL DEFAULT '',         -- URL or folder path
    secret TEXT NOT NULL DEFAULT '',           -- auth header value
    format TEXT NOT NULL DEFAULT 'csv',        -- csv | json
    mapping TEXT NOT NULL DEFAULT '{}',        -- JSON profile
    interval_minutes INTEGER NOT NULL DEFAULT 60,
    active INTEGER NOT NULL DEFAULT 1,
    last_sync_at TEXT NOT NULL DEFAULT '',
    last_status TEXT NOT NULL DEFAULT '',
    last_detail TEXT NOT NULL DEFAULT '',
    writeback_enabled INTEGER NOT NULL DEFAULT 0,
    writeback_url TEXT NOT NULL DEFAULT '',     -- may hold {room} {status}
    writeback_method TEXT NOT NULL DEFAULT 'POST',
    writeback_body TEXT NOT NULL DEFAULT ''     -- JSON template
);

-- Room statuses waiting to be sent back to the hotel's PMS.
CREATE TABLE IF NOT EXISTS pms_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    room_number TEXT NOT NULL,
    status TEXT NOT NULL,                       -- clean | inspected | dirty
    created_at TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_at TEXT NOT NULL,
    sent_at TEXT,
    error TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS pms_sync_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    at TEXT NOT NULL,
    trigger TEXT NOT NULL,                     -- schedule | manual | upload
    status TEXT NOT NULL,                      -- ok | error
    rows_read INTEGER NOT NULL DEFAULT 0,
    rooms_updated INTEGER NOT NULL DEFAULT 0,
    detail TEXT NOT NULL DEFAULT ''
);

-- Preventive maintenance.
CREATE TABLE IF NOT EXISTS pm_assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    name TEXT NOT NULL,
    location TEXT NOT NULL DEFAULT '',
    room_id INTEGER REFERENCES rooms(id),
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS pm_schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    asset_id INTEGER NOT NULL REFERENCES pm_assets(id),
    task TEXT NOT NULL,
    interval_days INTEGER NOT NULL,
    next_due TEXT NOT NULL,
    last_done TEXT NOT NULL DEFAULT '',
    open_ticket_id INTEGER REFERENCES tickets(id),
    active INTEGER NOT NULL DEFAULT 1
);

-- Incidents (glitch log).
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    occurred_at TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'other',
    severity TEXT NOT NULL DEFAULT 'low',      -- low | medium | high
    room_id INTEGER REFERENCES rooms(id),
    location TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL,
    action_taken TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',       -- open | resolved
    reported_by INTEGER NOT NULL REFERENCES accounts(id),
    resolved_by INTEGER REFERENCES accounts(id),
    resolved_at TEXT NOT NULL DEFAULT ''
);

-- Rounds: routes with checkpoints, and completed runs.
CREATE TABLE IF NOT EXISTS round_routes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    name TEXT NOT NULL,
    checkpoints TEXT NOT NULL DEFAULT '[]',    -- JSON list of names
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS round_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    route_id INTEGER NOT NULL REFERENCES round_routes(id),
    performed_by INTEGER NOT NULL REFERENCES accounts(id),
    performed_at TEXT NOT NULL,
    results TEXT NOT NULL DEFAULT '{}',        -- JSON checkpoint -> ok/issue
    note TEXT NOT NULL DEFAULT ''
);

-- Minibar.
CREATE TABLE IF NOT EXISTS minibar_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    name TEXT NOT NULL,
    price REAL NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS minibar_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    room_id INTEGER NOT NULL REFERENCES rooms(id),
    date TEXT NOT NULL,
    item_id INTEGER NOT NULL REFERENCES minibar_items(id),
    quantity INTEGER NOT NULL,
    recorded_by INTEGER NOT NULL REFERENCES accounts(id),
    recorded_at TEXT NOT NULL
);

-- Read-only API keys (one hotel each).  Only the SHA-256 is stored.
CREATE TABLE IF NOT EXISTS api_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    name TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    prefix TEXT NOT NULL,
    created_by INTEGER NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL,
    last_used_at TEXT NOT NULL DEFAULT '',
    revoked_at TEXT NOT NULL DEFAULT ''
);

-- Outgoing webhooks (signed with HMAC-SHA256).
CREATE TABLE IF NOT EXISTS webhooks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    url TEXT NOT NULL,
    secret TEXT NOT NULL,
    events TEXT NOT NULL DEFAULT '[]',
    active INTEGER NOT NULL DEFAULT 1,
    created_by INTEGER NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS webhook_deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hotel_id INTEGER NOT NULL REFERENCES hotels(id),
    webhook_id INTEGER NOT NULL REFERENCES webhooks(id),
    event TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',    -- pending | sent | failed
    last_error TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_webhook_deliveries_status
    ON webhook_deliveries(status, next_attempt_at);

-- Single sign-on (OpenID Connect) per hotel.
CREATE TABLE IF NOT EXISTS sso_configs (
    hotel_id INTEGER PRIMARY KEY REFERENCES hotels(id),
    issuer TEXT NOT NULL,
    client_id TEXT NOT NULL,
    client_secret TEXT NOT NULL,
    authorize_url TEXT NOT NULL,
    token_url TEXT NOT NULL,
    jwks_url TEXT NOT NULL,
    email_domain TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sso_states (
    state TEXT PRIMARY KEY,
    hotel_id INTEGER NOT NULL,
    nonce TEXT NOT NULL,
    verifier TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
"""

# Numbered migrations for databases installed by an older build.  Each
# entry is (version, [sql, ...]).  Column additions are guarded by the
# helper below (SQLite has no ADD COLUMN IF NOT EXISTS).
def _m3_planned_rooms(conn):
    if "planned_rooms" not in _columns(conn, "hotels"):
        conn.execute("ALTER TABLE hotels ADD COLUMN planned_rooms INTEGER "
                     "NOT NULL DEFAULT 0")


def _m4_housekeeping_app(conn):
    adds = [
        ("accounts", "username", "TEXT"),
        ("hotels", "hours_minus_breaks", "INTEGER NOT NULL DEFAULT 1"),
        ("day_rooms", "priority", "INTEGER NOT NULL DEFAULT 0"),
        ("day_rooms", "parked", "INTEGER NOT NULL DEFAULT 0"),
        ("day_rooms", "pinned", "INTEGER NOT NULL DEFAULT 0"),
        ("day_rooms", "offered", "INTEGER NOT NULL DEFAULT 0"),
        ("day_rooms", "paused_at", "TEXT"),
        ("shifts", "activity", "TEXT NOT NULL DEFAULT ''"),
        ("shifts", "source", "TEXT NOT NULL DEFAULT 'manual'"),
    ]
    for table, col, decl in adds:
        if col not in _columns(conn, table):
            conn.execute("ALTER TABLE %s ADD COLUMN %s %s"
                         % (table, col, decl))
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS accounts_username "
                 "ON accounts(username)")


def _m5_hold_until(conn):
    if "hold_until" not in _columns(conn, "day_rooms"):
        conn.execute("ALTER TABLE day_rooms ADD COLUMN hold_until TEXT")



def _m6_photo_attempt(conn):
    if "attempt" not in _columns(conn, "clean_photos"):
        conn.execute("ALTER TABLE clean_photos ADD COLUMN attempt INTEGER "
                     "NOT NULL DEFAULT 0")


def _m7_ops_rules(conn):
    adds = [
        ("hotels", "inspect_percent", "INTEGER"),
        ("hotels", "checkin_time", "TEXT NOT NULL DEFAULT '15:00'"),
        ("hotels", "dnd_cutoff", "TEXT NOT NULL DEFAULT '14:00'"),
        ("hotels", "ot_daily_hours", "REAL NOT NULL DEFAULT 8"),
        ("hotels", "ot_weekly_hours", "REAL NOT NULL DEFAULT 40"),
        ("hotels", "break_after_hours", "REAL NOT NULL DEFAULT 5"),
        ("hotels", "idle_alert_minutes", "INTEGER NOT NULL DEFAULT 45"),
        ("hotels", "idle_close_hours", "REAL NOT NULL DEFAULT 3"),
        ("day_rooms", "inspect_required", "INTEGER NOT NULL DEFAULT 0"),
        ("shifts", "last_activity", "TEXT"),
        ("shifts", "auto_closed", "INTEGER NOT NULL DEFAULT 0"),
        ("clean_photos", "client_id", "TEXT"),
        ("pms_connections", "writeback_enabled", "INTEGER NOT NULL DEFAULT 0"),
        ("pms_connections", "writeback_url", "TEXT NOT NULL DEFAULT ''"),
        ("pms_connections", "writeback_method", "TEXT NOT NULL DEFAULT 'POST'"),
        ("pms_connections", "writeback_body", "TEXT NOT NULL DEFAULT ''"),
    ]
    for table, col, decl in adds:
        if col not in _columns(conn, table):
            conn.execute("ALTER TABLE %s ADD COLUMN %s %s"
                         % (table, col, decl))
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_photo_client ON "
                 "clean_photos(day_room_id, client_id) WHERE client_id IS "
                 "NOT NULL")


def _m8_planning(conn):
    adds = [
        ("hotels", "lat", "REAL"), ("hotels", "lng", "REAL"),
        ("hotels", "geo_radius_m", "INTEGER NOT NULL DEFAULT 300"),
        ("hotels", "linen_every_nights", "INTEGER NOT NULL DEFAULT 3"),
        ("hotels", "shift_hours", "REAL NOT NULL DEFAULT 8"),
        ("hotels", "productive_hours", "REAL NOT NULL DEFAULT 7"),
        ("day_rooms", "not_before", "TEXT"),
        ("day_rooms", "priority_manual", "INTEGER NOT NULL DEFAULT 0"),
        ("day_rooms", "queue_pos", "INTEGER"),
        ("shifts", "start_lat", "REAL"), ("shifts", "start_lng", "REAL"),
        ("shifts", "start_accuracy", "REAL"),
        ("shifts", "start_distance_m", "INTEGER"),
        ("shifts", "start_geo", "TEXT NOT NULL DEFAULT ''"),
        ("ticket_photos", "phase", "TEXT NOT NULL DEFAULT 'problem'"),
    ]
    for table, col, decl in adds:
        if col not in _columns(conn, table):
            conn.execute("ALTER TABLE %s ADD COLUMN %s %s"
                         % (table, col, decl))


def _m9_chains(conn):
    if "chain_id" not in _columns(conn, "hotels"):
        conn.execute("ALTER TABLE hotels ADD COLUMN chain_id INTEGER "
                     "REFERENCES chains(id)")


def _m10_ooo_history(conn):
    """Manual OOO flag apart from tickets, and a first history built from
    what the old data allows: OOO tickets from creation to closing (the
    moment a ticket was switched to OOO was not kept -- approximate)."""
    if "ooo_manual" not in _columns(conn, "rooms"):
        conn.execute("ALTER TABLE rooms ADD COLUMN ooo_manual INTEGER NOT "
                     "NULL DEFAULT 0")
        conn.execute(
            "UPDATE rooms SET ooo_manual=1 WHERE out_of_order=1 AND id NOT IN "
            "(SELECT room_id FROM tickets WHERE triage='ooo' AND "
            "status<>'closed' AND deleted_at='' AND room_id IS NOT NULL)")
    if conn.execute("SELECT COUNT(*) FROM room_ooo_periods").fetchone()[0]:
        return
    per_room = {}
    for t in conn.execute(
            "SELECT hotel_id, room_id, created_at, closed_at FROM tickets "
            "WHERE triage='ooo' AND deleted_at='' AND room_id IS NOT NULL "
            "ORDER BY room_id, created_at"):
        per_room.setdefault((t["hotel_id"], t["room_id"]), []).append(
            [t["created_at"], t["closed_at"]])
    for (hid, rid), spans in per_room.items():
        merged = []
        for start, end in spans:
            if merged and (merged[-1][1] is None or start <= merged[-1][1]):
                if merged[-1][1] is not None and (end is None or
                                                  end > merged[-1][1]):
                    merged[-1][1] = end
            else:
                merged.append([start, end])
        for start, end in merged:
            conn.execute(
                "INSERT INTO room_ooo_periods(hotel_id, room_id, started_at, "
                "ended_at, source) VALUES (?,?,?,?, 'backfill')",
                (hid, rid, start, end))
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    for r in conn.execute(
            "SELECT id, hotel_id FROM rooms WHERE out_of_order=1 AND id NOT IN "
            "(SELECT room_id FROM room_ooo_periods WHERE ended_at IS NULL)"):
        conn.execute(
            "INSERT INTO room_ooo_periods(hotel_id, room_id, started_at, "
            "source) VALUES (?,?,?, 'backfill')", (r["hotel_id"], r["id"],
                                                   now))


def _m11_mail_delivery(conn):
    cols = _columns(conn, "mail_outbox")
    for col, decl in (("status", "TEXT NOT NULL DEFAULT 'queued'"),
                      ("attempts", "INTEGER NOT NULL DEFAULT 0"),
                      ("next_at", "TEXT NOT NULL DEFAULT ''"),
                      ("claimed_until", "TEXT NOT NULL DEFAULT ''"),
                      ("kind", "TEXT NOT NULL DEFAULT 'mail'"),
                      ("hotel_id", "INTEGER")):
        if col not in cols:
            conn.execute("ALTER TABLE mail_outbox ADD COLUMN %s %s"
                         % (col, decl))
    conn.execute("UPDATE mail_outbox SET status='sent' WHERE sent_at<>''")


def _m12_day_reports(conn):
    if "day_report_time" not in _columns(conn, "hotels"):
        conn.execute("ALTER TABLE hotels ADD COLUMN day_report_time TEXT "
                     "NOT NULL DEFAULT '23:30'")


def _m13_remark_place(conn):
    if "place" not in _columns(conn, "remarks"):
        conn.execute("ALTER TABLE remarks ADD COLUMN place TEXT NOT NULL "
                     "DEFAULT ''")


def _m14_no_two_factor(conn):
    """Owner, 09.12: two-factor sign-in is removed; old keys forgotten."""
    conn.execute("UPDATE accounts SET totp_enabled=0, totp_secret='', "
                 "totp_last_step=0")
    conn.execute("DELETE FROM login_challenges")


def _m15_guest_requests(conn):
    for table, col, decl in (
            ("guest_requests", "team", "TEXT NOT NULL DEFAULT ''"),
            ("guest_requests", "ticket_id", "INTEGER"),
            ("guest_requests", "due_at", "TEXT"),
            ("guest_requests", "alerted_at", "TEXT"),
            ("guest_requests", "done_note", "TEXT NOT NULL DEFAULT ''"),
            ("hotels", "request_minutes", "INTEGER NOT NULL DEFAULT 20")):
        if col not in _columns(conn, table):
            conn.execute("ALTER TABLE %s ADD COLUMN %s %s"
                         % (table, col, decl))


def _m16_stock(conn):
    for col, decl in (("supplier_id", "INTEGER"),
                      ("low_alerted", "INTEGER NOT NULL DEFAULT 0")):
        if col not in _columns(conn, "supply_items"):
            conn.execute("ALTER TABLE supply_items ADD COLUMN %s %s"
                         % (col, decl))


def _m17_insights(conn):
    for table, col, decl in (
            ("hotels", "avg_room_rate", "REAL NOT NULL DEFAULT 0"),
            ("hotels", "gap_alert_minutes", "INTEGER NOT NULL DEFAULT 20"),
            ("shifts", "gap_notified_for", "TEXT")):
        if col not in _columns(conn, table):
            conn.execute("ALTER TABLE %s ADD COLUMN %s %s"
                         % (table, col, decl))


def _m18_template_life(conn):
    for col, decl in (("deleted_at", "TEXT NOT NULL DEFAULT ''"),
                      ("schedule", "TEXT NOT NULL DEFAULT ''"),
                      ("schedule_slot", "TEXT NOT NULL DEFAULT ''")):
        if col not in _columns(conn, "report_templates"):
            conn.execute("ALTER TABLE report_templates ADD COLUMN %s %s"
                         % (col, decl))


def _m19_ticket_taken(conn):
    if "taken_at" not in _columns(conn, "tickets"):
        conn.execute("ALTER TABLE tickets ADD COLUMN taken_at TEXT")


SCHEMA_VERSION = 19
MIGRATIONS = [(3, [_m3_planned_rooms]), (4, [_m4_housekeeping_app]),
              (5, [_m5_hold_until]), (6, [_m6_photo_attempt]),
              (7, [_m7_ops_rules]), (8, [_m8_planning]), (9, [_m9_chains]),
              (10, [_m10_ooo_history]),
              (11, [_m11_mail_delivery]),
              (12, [_m12_day_reports]),
              (13, [_m13_remark_place]),
              (14, [_m14_no_two_factor]),
              (15, [_m15_guest_requests]),
              (16, [_m16_stock]),
              (17, [_m17_insights]),
              (18, [_m18_template_life]), (19, [_m19_ticket_taken])]


def _columns(conn, table):
    return {r[1] for r in conn.execute("PRAGMA table_info(%s)" % table)}


_MIGRATED = set()          # database files brought up to date this process


def connect(path):
    """Open the database.  The schema is brought up to date once per file
    and process, not on every connection: a read-only database or a full
    disk then fails only the writes, not every page (QA 09.12 #2)."""
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 15000")
    try:
        conn.execute("PRAGMA journal_mode = WAL")
    except sqlite3.OperationalError:
        pass
    try:      # a restored file is a new file (new inode): migrate it again
        key = (os.path.abspath(path), os.stat(path).st_ino) \
            if path != ":memory:" else None
    except OSError:
        key = None
    if key is None or key not in _MIGRATED:
        _migrate(conn)
        if key is not None:
            _MIGRATED.add(key)
    return conn


def _migrate(conn):
    conn.executescript(SCHEMA)
    row = conn.execute(
        "SELECT value FROM schema_meta WHERE key='version'").fetchone()
    current = int(row["value"]) if row else 0
    for version, statements in MIGRATIONS:
        if version <= current:
            continue
        for sql in statements:
            if callable(sql):
                sql(conn)
            else:
                conn.execute(sql)
        current = version
    conn.execute(
        "INSERT INTO schema_meta(key, value) VALUES ('version', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (str(max(current, SCHEMA_VERSION)),))
    conn.commit()
