# Exclusions, known defects, unverified — clean v2

## Intentionally excluded (with grounds)

1. **View-as role switcher** — owner's rule: no role switcher in the
   product; personal accounts replace it (role catalogue, 2026-11-18;
   prompt §4).
2. **Stand / standseed / demo data** (Hotel #1, @hotel1.example
   accounts, demo floor plan) — acceptance scaffolding of the draft,
   not product. The clean install starts empty.
3. **Legacy preset report generator routes** — replaced by the GM
   template system (owner package, 2026-11-20: "removed, not
   hidden"). Only the template flow is ported.
4. **Russian locale** — owner decision 2026-11-20: the product is
   EN/FR; the odd labels were his browser's machine translation.
5. **Constructor / custom roles** — 2026-11-18: no constructor;
   roles are a fixed catalogue.
6. **Staff bot** — explicitly out of scope for this task (prompt).
7. **PMS integration** — product strategy: PMS file/API integration
   is a later stage; the draft has no live PMS feed either.
8. **Vacation / RoleGrant delegation** — NOT ported: open question
   to the owner (see below), kept out rather than guessed.
9. **Feature modules of undecided status** (Preventive Maintenance,
   Incidents, Rounds, Minibar, CapEx, Turndown, Deep-clean, custom
   fields/tags, guest messaging, /api/v1, webhooks, SSO/SCIM) — not
   in the approved role/function distribution; listed as owner
   questions in TRANSFER_TABLE.md, not silently dropped.

## Draft contradictions resolved in favour of the owner's decisions

- Draft Housekeeping Supervisor could see live timers; the clean
  build enforces the 2026-11-19 rule: HKS never sees timers/time.
- Draft mobile Statistics still used day/week/month presets; the
  clean build uses free date ranges everywhere.
- Draft GSM/GSS had no Handover / Day log access live, although a
  preset mentioned a day journal; the clean build follows the live
  behaviour and flags it here.

## Known defects / simplifications

- Rooms summary tiles use the prototype's pastel tone classes; the
  live draft renders saturated tiles (its CSS evolved past the
  prototype file). Same palette, lighter rendering.
- Statistics composition: KPI cards, team-productivity line, donut
  (cleans by type) and per-employee bars are present; the draft's
  employee detail sub-page (per-person drill-down) is represented by
  the per-employee table on Statistics, not a separate page.
- The supplies catalogue lives on its own Supplies page in the
  clean build; in the draft it is split between Settings (catalogue)
  and Tickets (stock). Functionality is the same, placement differs.
- Report template learning recognises the known metric set
  (KNOWN_METRICS in services.py); arbitrary free-form layouts from
  the draft's reportgen are approximated by field extraction, not
  pixel-identical document reproduction.
- Photo display on the Photos page shows stored file names with
  metadata; the draft renders image thumbnails from its photo store.

## Unverified

- Paired screenshots were rendered from the inventory's HTML
  captures of the draft (the sandbox egress proxy blocks the
  headless browser from the live site) at identical viewport sizes;
  the draft's live data (Hotel #1 stand) differs from the clean
  fixture data by design.
- The mobile etalon file (separate phone concept) is preserved in
  the inventory references; the clean panel, like the draft,
  serves one responsive frame driven by the desktop prototype CSS
  (which contains the media queries).
- Load/performance characteristics were not benchmarked.

## Open questions to the owner

See TRANSFER_TABLE.md §"Questions" (8 items: Vacation/RoleGrant,
Operator role's future, manual day upload, undecided feature
modules, guest requests for Maintenance/Checker, guest messaging,
external integrations scope, summary numbers on the Rooms page).
