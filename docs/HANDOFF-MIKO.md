# Handoff to Miko — finish the owner's tasks of 09.12 evening

The owner wants you to finish the list in docs/DECISIONS.md, section
"Next tasks from the owner (09.12 evening) — TO DO", **exactly the way the
code has been written so far**. This file is the road map and the rules.
Read it whole before the first change.

## 0. Before you start

1. `git pull` on main. Run the suite: `python3 -m unittest discover -s
   tests` — must be OK (about 200 tests, ~50 s).
2. Read, in this order: README.md (layout), docs/DECISIONS.md (the last
   four sections), docs/ROLES.md, the module docstrings of `web.py`,
   `services.py`, `mobilepages.py`, `insights.py`, `stock.py`.
3. Work on main in small commits, one task per commit (or two), pushed
   after each. The server updates itself from main.

## 1. Road map (order matters)

| # | Task (DECISIONS item) | Where | Size |
|---|---|---|---|
| 1 | Desktop: remove the phone-screen buttons (item 3) | `web.py` PHONE_LINKS / `section_tabs` | small |
| 2 | Autofill bug on PMS fields (item 1, last line) | PMS form in `adminpages.py` / `pms.py`: `autocomplete="off"`, `autocomplete="new-password"` on the header field, `name` not like "email" | small |
| 3 | Room stock + PMS owner-only (item 1) | `roles.py`: drop `roomstock.manage`, `pms.manage` from `_GM`-derived roles (GM/AGM/OM); Owner already has `hotels.manage`, give owner routes; move the forms into the hotel card | medium |
| 4 | Connect-a-hotel wizard, own tab (item 1) | new `connectpages.py`; reuse `services.create_hotel`, `services.plan_room_numbers`, `add_planned_rooms`/`add_room_range`, `pms.py` save/preview, `set_hotel_role_enabled`, `auth.create_account` + reset link mail | large |
| 5 | Report templates list (item 7) | `pages.page_reports`, `reports.py` (templates already stored in `report_templates`, runs in `report_runs`) — add Generate+period, delete, replace sample, history | medium |
| 6 | Audit log readable (item 2) | `adminpages` operator audit page, `opsconsole.audit_search`; a dict action→(icon, colour, sentence) | medium |
| 7 | Statistics data bugs (item 6, "Data bugs") | `stats.housekeeper_stats`, `insights.efficiency`: find why avg=0.0 on the test site (cleaning_sessions rows without finished_at? simulator?), show "no data" instead of 0; hours from shifts never closed (cap at the hotel's idle close or `shift_hours`); same-room gaps → "clean interrupted" | medium |
| 8 | Statistics redesign + colour system (item 6) | `pages.page_stats*`, `insightpages.py`, CSS in `web._EXTRA_CSS` | large |
| 9 | Personal tab per housekeeper (item 4) | `/stats/person/<id>` (`pages._housekeeper_page`) + tabs on `/stats/housekeepers`; day bar = SVG/CSS from `insights.efficiency` sessions, breaks, gaps | large |
| 10 | Maintenance statistics (item 5) | new functions in `insights.py`, pages in `insightpages.py`; Start/End Shift on `/fix` reusing `hk.start_shift`-style rows in `shifts` (source='app', activity='repairs') | large |

Item 8 of the list (cleaning standards) = do not touch.

## 2. Rules of the code (non-negotiable)

**Stack.** Python 3.11+ standard library only, SQLite. No packages, no
frameworks, no JavaScript on panel pages (CSP forbids script there; only
the phone app pages under /hk, /m, /inspect, /fix load `assets/app.js`).
Interactions without JS: plain forms, `<details class="more">` drawers.

**Every route declares a capability** in `register(app)`:
`app.add(G|P, pattern, "HOTEL:<cap>" | "<cap>" | ("capA","capB") | "AUTH", fn)`.
`HOTEL:` = the account must belong to a hotel. The access-matrix test GETs
every parameterless page for every role and expects 200 exactly when the
role holds the cap — a page must render with zero data.

**The service layer re-checks everything** (never trust the route):
`services.require_cap(account, cap)`, `services.require_hotel_account`,
`services._row(conn, table, id, account["hotel_id"])` (raises LookupError
for another hotel's row → 404), `services._person(conn, account, id)` for
people. Another hotel's ids must never work, even forged in a form.

**Database.** New tables: add to `db.SCHEMA` with `CREATE TABLE IF NOT
EXISTS` and a `hotel_id` column (then hotel delete, one-hotel restore and
backups handle them by themselves). New columns on existing tables: a
numbered migration `_mNN_name(conn)` that checks `_columns()` first, bump
`SCHEMA_VERSION`, append to `MIGRATIONS`. Files: add `(table,
"stored_name")` to `backup.FILE_TABLES`. Photos: through
`req.save_uploads()` / `save_upload()` (sniff + metadata strip).

**Roles.** `roles.py` only: ROLES, CAPS, ROLE_CAPS, SUPERIOR. After a
change regenerate the table in docs/ROLES.md (same layout, abbreviations).

**Time.** Store UTC ISO (`clock.iso()`); show hotel time
(`clock.local_hm`, `clock.to_local`, `services._local_hm_to_utc` for a
local day/hour). Tests run at a fixed moment (Tue 8 Dec 2026 11:00
Edmonton); use `clock.set_now()` in tests and reset it in tearDown.

**Notifications.** `services.notify(conn, hotel_id, account_id, text,
link, mail_subject=...)` — shows in the app/bell and e-mails when the
person has an address. Managers of someone: `roles.superior_chain(role,
enabled)` skipping disabled roles (see `remarks._managers`). Scheduler
jobs: add to `scheduler.run_once` jobs list; a job must be idempotent
(mark what was sent, e.g. `alerted_at`).

**Interface language.** Code strings in English, wrapped in `_()`; add
French to `i18n_fr.py` (new `FR_EXTRA.update({...})` block). Never change
an existing French key (they are shared). Russian is never in the product.
Screens show full job titles, never role keys.

**UI rules from the owner.** No monospace font anywhere. No typed command
lists ("101 checkout") — buttons, selects, tables. On a phone **nothing
scrolls sideways**: `table()` already turns into cards on phones (cells
get `data-label`); flex rows must wrap. Colour system (item 6): green good,
yellow attention, red action, blue in progress, violet checks/remarks,
grey inactive. Housekeepers never see times; never choose rooms.

**Phone screens** use `mobilepages._screen(req, body, title)` (frame of
the housekeeper app: big buttons, photo queue). Photo forms that must
survive a bad connection: `data-photos="1"` + `data-step`/`data-label`
on the form; the server side must be idempotent on `client_id`.

## 3. Testing split (owner decision)

- You write small targeted tests for what you change, in a new file
  `tests/test_owner_0912b.py` (copy the setUp style of
  `tests/test_next_block.py`: `make_fixture`, `load_board`, `acct`,
  `start_server`, `Client`).
- After every UI change run `python3 tools/qa_no_sideways.py
  gm@test.example owner@test.example ehk@test.example fos@test.example
  ivanov@test.example` → must print `wide pages: 0`.
- Full suite before every push.
- Add the bigger checks you could not do to docs/TESTS-FOR-MIKO.md as
  before (one section per batch).

## 4. Documents and commits

- Each finished item: tick it in DECISIONS ("TO DO" → "built" with one
  paragraph of what exactly it does), README layout table if a module was
  added.
- Commit message: one line saying what the owner gets, then details;
  end with your attribution. Push to main.

## 5. Done means

Suite OK, `qa_no_sideways` 0, the owner can see it on the test site after
the update, and DECISIONS says what was built. When a requirement is
unclear, ask the owner — do not guess, and never bring back anything from
the old draft archive.
