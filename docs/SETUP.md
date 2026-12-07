# Setup — BellmanBoard clean v2

## Requirements

Python 3.10+ (standard library only). No packages to install.

## From a clean checkout

```bash
# 1) First Owner (once, on an empty database; password from env)
BB_OWNER_PASSWORD='<owner-password>' \
  python3 -m bellmanboard init-owner --db data/bellmanboard.db \
  --email owner@example.com --name "Olga Owner"

# 2) Audit fixture (optional): one hotel with every role enabled,
#    a General Manager, TWO Maintenance workers with different task
#    assignments (Ivan Ivanov / Petr Petrov), a housekeeper, a room
#    checker and one account per remaining role; one finished clean,
#    laundry and public-area records.
python3 -m bellmanboard seed-test --db data/bellmanboard.db \
  --password '<test-password>'

# 3) Run
BB_SECRET='<long-random-string>' \
  python3 -m bellmanboard serve --db data/bellmanboard.db \
  --host 127.0.0.1 --port 8080

# 4) Backup (integrity-checked, rotated)
python3 -m bellmanboard backup --db data/bellmanboard.db \
  --dir data/backups
```

## Test accounts created by seed-test

All with the password passed to `seed-test`:

| Login | Role |
|---|---|
| gm@test.example | General Manager |
| ivanov@test.example | Maintenance (ticket: leaking tap) |
| petrov@test.example | Maintenance (ticket: broken lamp) |
| housekeeper@test.example | Housekeeper |
| checker@test.example | Room Checker |
| om@test.example | Operations Manager |
| agm@test.example | Assistant General Manager |
| rdm@test.example | Rooms Division Manager |
| fom@test.example | Front Office Manager |
| ehk@test.example | Executive Housekeeper |
| hks@test.example | Housekeeping Supervisor |
| fos@test.example | Front Office Supervisor |
| gsm@test.example | Guest Service Manager |
| gss@test.example | Guest Service Supervisor |

## Tests

```bash
python3 -m unittest discover -s tests
```

## Live test environment (this build)

https://clean.137.220.38.112.nip.io/ — a separate service
(`bellmanboard-clean`) with its own database on the same server; the
production panel at bellmanboard.com is untouched. Credentials for
the test environment are handed over with the audit kit (they are
not stored in the code).
