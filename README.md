# BellmanBoard

Hotel operations panel: room board, day plan from the PMS, cleaning and
inspections with photos, repair tickets, guest requests, handover, day
log, statistics, report templates with a reporting pyramid, supplies,
planned maintenance, incidents, rounds, minibar, timesheet and payroll,
an Operator console, and optional API / webhooks / single sign-on.

**Housekeeping app** (`/hk`): housekeepers sign in on their phone with a
login and password and get their rooms one at a time from the system --
they never choose.  Start/End Shift, breaks, Rooms / Laundry / Public
Areas, 3 photos before and after, Do Not Disturb, Maintenance with a
photo, My Plan and weekly hours.  Managers steer the queue on the board
(pin, priority, hold) and correct forgotten shifts on `/timesheets`.

**Stack:** Python 3.11+ standard library only, SQLite. No packages to
install.  Interface in English and French.

## Run locally (offline)

```bash
export BB_OWNER_PASSWORD='choose-a-long-password'
python3 -m bellmanboard init-owner --db data/bb.db --email owner@example.com --name "Owner"
# optional demo fixture (one hotel, people for every role):
BB_TEST_PASSWORD='choose-another-password' python3 -m bellmanboard seed-test --db data/bb.db
BB_COOKIE_SECURE=0 BB_SECRET="$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')" \
  python3 -m bellmanboard serve --db data/bb.db --port 8080
```
Open http://127.0.0.1:8080. (`BB_COOKIE_SECURE=0` only for plain-http
local testing; production runs behind HTTPS — see `deploy/RUNBOOK.md`.)

## Tests

```bash
python3 -m unittest discover -s tests
```

## Layout

| Module | What it does |
|---|---|
| `roles.py` | role catalogue and capability matrix (owner decisions) |
| `auth.py` | accounts, PBKDF2 passwords, hashed sessions, lockout, reset links, audit |
| `services.py` | core business rules; every call re-checks capability, hotel and record rules |
| `stats.py`, `reports.py`, `xlsxio.py` | statistics, report templates (.xlsx), pyramid, archive |
| `dailyreports.py`, `reportpages.py` | automatic daily department reports + filled templates, report screens |
| `pms.py` | PMS connector by configuration (HotelKey, Opera, Generic presets) |
| `modules.py`, `payroll.py` | planned maintenance, incidents, rounds, minibar; timesheet |
| `integrations.py` | read-only API, signed webhooks, OpenID Connect SSO |
| `opsconsole.py`, `scheduler.py`, `backup.py` | Operator console, background jobs, backups |
| `demosim.py`, `tools/demo_hotel.py` | the test hotel only: a seeded month, the GM's role templates and a living working day in the scheduler |
| `web.py`, `pages.py`, `adminpages.py` | HTTP layer, pages, security headers |
| `connectpages.py` | connect-a-hotel wizard for the Owner: hotel data, room stock, PMS, roles, GM invite |
| `mobilepages.py` | phone screens `/m` for managers, night auditor, front desk, owner |
| `remarks.py`, `nightaudit.py` | photo remarks (task with control), night-audit checklist |
| `guestreq.py` | guest requests sent to a department or person, deadline and late alert |
| `stock.py`, `stockpages.py` | below-par alerts, purchase list, suppliers and orders, stock count, floor requests |
| `insights.py`, `insightpages.py` | housekeeper useful time and pauses, Reports → Operations, maintenance statistics |
| `charts.py` | chart components only: bars, lines with a tooltip per day, donut, shift bars, KPI strips -- server-rendered HTML/SVG, CSS hover and focus, no database, no routes |
| `statspages.py` | the statistics pages (team, rooms, housekeepers, one person, history) and the period picker the photos and payroll pages share |
| `clock.py`, `i18n.py` | hotel-local time, English/French |
| `movepages.py` | server move: maintenance mode, export / import / verify, owner page `/operator/move` |
| `mailserver.py`, `mailpages.py`, `dnsquery.py` | own mail for the domain: mailboxes, live DNS check (MX, SPF, DKIM, DMARC, PTR), port 25 / TLS checks, page `/operator/mail` (owner and system administrator only) |
| `attention.py` | the folded "Needs attention now" block on the home pages |
| `deploy/mail/` | `setup-mail.sh` (Postfix + Dovecot + OpenDKIM, run as root, safe to re-run), the certificate sync timer, the drop-in that lets the panel write only the mail folder, and the path unit that reloads Postfix after a mailbox change |

Documents: `docs/DECISIONS.md` (owner decisions), `docs/ROLES.md`
(who can do what), `docs/SECURITY.md`, `docs/PMS.md`,
`docs/AUDIT_FIXES.md` (audit finding → fix → test), `deploy/RUNBOOK.md`.
