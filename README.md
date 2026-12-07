# BellmanBoard — clean build v2

A from-scratch rebuild of the BellmanBoard hotel operations panel.
The previous production site remains the working draft; this codebase
re-implements its approved design, screens and workflows with a clean
architecture and personal accounts (no role switcher, no demo data).

**Stack:** Python 3 standard library only, SQLite. No dependencies to
install.

## Run from a clean checkout

```bash
# 1. Create the first Owner (password via environment, never in code)
BB_OWNER_PASSWORD='choose-a-password' \
  python3 -m bellmanboard init-owner --db data/bellmanboard.db \
  --email owner@example.com --name "Olga Owner"

# 2. (Audit/demo fixture) one hotel, a GM, two Maintenance workers
#    with different task assignments, one account per other role
python3 -m bellmanboard seed-test --db data/bellmanboard.db \
  --password 'audit-test-2026'

# 3. Serve
BB_SECRET='a-long-random-string' \
  python3 -m bellmanboard serve --db data/bellmanboard.db \
  --host 127.0.0.1 --port 8080
```

Open http://127.0.0.1:8080 and sign in. The Owner creates hotels and
enables the roles each hotel needs; the hotel's General Manager then
creates a personal account for every staff member. Each person signs
in with their own login and sees only their role's workspace.

## Tests

```bash
python3 -m unittest discover -s tests
```

## Layout

- `bellmanboard/db.py` — schema and migrations (empty install).
- `bellmanboard/auth.py` — personal accounts, PBKDF2 passwords,
  sessions; role/password/active changes invalidate open sessions.
- `bellmanboard/roles.py` — role catalogue and permission matrix.
- `bellmanboard/services.py` — all business logic; every call
  re-checks capability, hotel isolation and record ownership.
- `bellmanboard/stats.py` — per-employee statistics, team
  productivity, report metrics (free date range, history kept
  forever).
- `bellmanboard/webpanel.py` — the HTTP panel. Its stylesheet is the
  owner-approved prototype CSS, shipped verbatim in
  `bellmanboard/assets/panel.css`.
- `bellmanboard/backup.py` — sqlite backup API + integrity check.
- `bellmanboard/cli.py` — init-owner / seed-test / serve / backup.

See `docs/` for architecture, data model, the permissions table and
the transfer table from the draft.
