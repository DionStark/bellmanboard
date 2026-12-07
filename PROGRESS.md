# BellmanBoard clean v2 — progress journal

Draft (source of truth, untouched): ~/workspace/projects/hotel-ops-bot
@ commit 526d649. Production site bellmanboard.com is NOT modified by
this project in any way.

## 2026-12-06 — build

- [x] Draft commit fixed: 526d649 (git log verified, tree clean).
- [x] Design baseline extracted: the approved desktop prototype's CSS
      shipped verbatim as bellmanboard/assets/panel.css (19,963 bytes,
      byte-identical to the <style> block of
      hotelops/assets/desktop_prototype.html); logo copied.
- [x] Inventory of the live draft by role (docs/INVENTORY.md) and the
      transfer table (docs/TRANSFER_TABLE.md) — by a separate agent,
      live GETs under every stand account.
- [x] New codebase from scratch: db/auth/roles/services/stats/
      reports-in-services/i18n/webpanel/backup/cli. Python stdlib
      only, SQLite. Personal accounts only; no view-as, no stand,
      no demo data (empty install; init-owner creates the Owner).
- [x] Screens: Rooms (board), Day, Photos, History, Statistics,
      Tickets, Guest requests, Supplies, Day log, Handover,
      Room Inspections, Reports (GM template system), Staff,
      Settings + standards, Room stock, Announcements, Lost & found,
      Profile, Owner hotels admin, Sysadmin tech.
- [x] Tests: 31 tests, full run OK (see TEST_RESULTS in audit kit).
      Includes the owner's acceptance scenario at service level and
      over HTTP, role-change session kill, CSRF refusal, ticket
      isolation between two Maintenance workers.
- [x] Screenshot pairs draft/clean: 24 PNG in the audit kit
      (draft rendered from inventory HTML captures — the sandbox
      egress proxy blocks the headless browser from the live site;
      clean rendered live from a local seeded server).
- [x] Test environment: separate systemd service
      bellmanboard-clean on the same server, own DB, new Caddy
      block only: https://clean.137.220.38.112.nip.io/ —
      production service and its Caddy block untouched (diff
      verified append-only).
- [x] Audit kit assembled in ~/workspace/your_files/
      bellmanboard-clean-v2-audit/.

## Known gaps / honest notes

- The staff bot is out of scope for this task (owner's prompt).
- Extra draft feature modules whose product status is undecided
  (Preventive Maintenance, Incidents, Rounds, Minibar, CapEx,
  Turndown, Deep-clean, custom fields) are NOT ported; they are
  listed as questions to the owner in the transfer table.
- Vacation/RoleGrant delegation is NOT ported (open question #1).
- PMS file/API integration is NOT ported (strategy decision: PMS
  integration is a later stage; the draft has no live PMS feed).
