# Tests for Miko

Claude adds a line here for every change that needs tests beyond its own
small ones. Miko writes the tests (tests/ or tools/), runs them with the
full suite, load and extreme modes, and reports findings as issues.
Mark a line done with the test name.

## Already built, still needing full / real-device tests
- [ ] TV board (`/rooms/tv`): 8-hour run in a real browser on a TV-size
      screen; connection loss and return; session end after 12 h; night
      mode switch at 22:00 / 06:00 hotel time.
      In progress: tools/qa_tv.py 12/12 passed; the 8-hour soak
      (tools/qa_tv_soak.py) runs until about 08:46Z on 10.12.
- [x] Hotel checks: run on 20 and 50 hotels; time of "Check all"; staff
      keep working during the nightly run (no waits, no errors).
      Done: tools/qa_built_scale.py §1.
- [x] Hotel card: contract PDF upload limits (size, not-a-PDF), reminder
      e-mail exactly once per end date, filters with 50 hotels.
      Done: tools/qa_built_scale.py §2.
- [x] Day rooms table: 300-room hotel — page size and time, saving all
      rooms at once, rooms in work stay unchanged.
      Done: tools/qa_built_scale.py §3.
- [x] Disk care: clean-up never removes daily backups, referenced files or
      uploads younger than 48 h; watchdog on the server (permissions
      broken by hand, disk filled on a test disk, service stopped).
      Done: tools/qa_built_care.py §1 (watchdog verified sandboxed;
      live-fire on production is not permitted by the test rules).
- [x] Photo metadata: real iPhone / Android photos with GPS — the stored
      file has no GPS, still opens everywhere.
      Done: tools/qa_built_care.py §2 (synthetic GPS files) plus a real
      iPhone 15 Pro Max photo through bellmanboard.imagemeta.strip
      (2026-12-09): all EXIF removed, pixels byte-identical. The shared
      copy of that photo arrived without GPS (iOS share sheet), so GPS
      removal itself rests on the synthetic GPS files.
- [x] Month simulator: 30 days, then statistics, daily reports and
      timesheets agree with each other.
      Done: tools/qa_built_care.py §3.

## Next block (built 10.12) — Claude's small tests: tests/test_next_block.py
- [x] Every phone screen (`/m`, `/m/rooms`, `/m/rooms/<id>`, `/m/remark`,
      `/m/remarks`, `/m/remarks/<id>`, `/m/tickets`, `/m/tickets/new`,
      `/m/requests`, `/m/notes`, `/m/audit`, `/m/hotels`,
      `/m/hotels/<id>`, `/m/system`) on iPhone Safari and Android Chrome,
      for each role, also added to the Home Screen; the sign-in from a
      phone lands on `/m`, from a computer on the panel.
      Done: tools/qa_nb_mobile.py §1–2 (484/484; the Home Screen
      gesture itself cannot be automated).
- [x] Night auditor: page access for every route (the role matrix test
      with NIGHT_AUDITOR added to the fixture); never staff, statistics,
      settings, payroll, timers; audit across midnight with a server
      restart in the middle; two people marking the same audit at once;
      handover notes appear in the morning under the right date in
      hotels of different time zones; FOM notified once.
      Done: tools/qa_nb_mobile.py §3–6.
- [x] Night-audit checklist setup: adding / switching off points while an
      audit is open; 50 points; French screens.
      Done: tools/qa_nb_mobile.py §7.
- [x] 25 % inspection with photos: room not ready for sale until
      confirmed; photos on a bad connection (phone queue); share kept
      over a month (simulator).
      Done: tools/qa_nb_remarks.py §1.
- [x] Photo remark: to maintenance -> ticket (with photo, assigned to the
      person), closing without a photo refused, closing fixes the remark;
      to a housekeeper -> redo first in her list, "Redo room" shown,
      finishing fixes it; a room another housekeeper is cleaning is
      refused; plain remark fixed with photo from the panel phone screen
      and from the housekeeper app; notifications to assignee, manager
      and back to the sender, e-mails queued; another hotel's people
      never offered nor accepted (forged form value); remark photo URLs
      of another hotel answer 404.
      Done: tools/qa_nb_remarks.py §2.
- [x] Remarks to any place / department: every department with and
      without people (hidden when empty); Public areas / Laundry follow
      who is on that activity now (switching activity mid-shift moves the
      remark to the new team); zone of another hotel refused (forged
      value); "where exactly" text 120+ chars; French labels.
      Done: tools/qa_nb_remarks.py §3. Issue #1 fixed by Claude (limit
      raised to 300, commit 5bca46d); Miko retest 2026-12-09: §3.4
      passes, 130 chars stored in full.
- [x] Remark photos through the phone queue: offline, duplicate sends
      (one remark only), session ended while queued.
      Done: tools/qa_nb_remarks.py §4.
- [x] Photo clean-up: remark photos stay while open, go 7 days after
      fixed; backup / one-hotel restore carries remark photos; hotel
      deletion removes them.
      Done: tools/qa_nb_remarks.py §5.
- [x] Load: 30 managers polling `/m/state` every 30 s plus housekeepers.
      Done: tools/qa_nb_remarks.py §6.

## Owner's remarks 09.12 evening (built) — Claude's small tests in tests/test_next_block.py
- [x] No sideways scrolling: every page, every role (16 + Storekeeper),
      Done: tools/qa_no_sideways.py (88 routes x 16 users at 390 px) and
      tools/qa_sideways_matrix.py (all routes at 320 px for 17 roles on
      the fat fixture; heavy pages at 412 px and in landscape): 0 wide.
      iPhone SE (320 px), iPhone 15 (390 px), Android 412 px, with real
      data volumes (300 rooms, 50 tickets, 100 stock items); landscape.
      How Claude checked: Playwright at 390 px, page overflow allowed,
      any element ending past the right edge counts as a failure.
- [x] Bottom bar and "More": every role sees only its sections; active
      Done: tools/qa_sideways_matrix.py + tools/qa_bar_probe.py. The bar
      is the panel's .mobile-nav at phone width (4 sections + More ->
      /menu): GM/FOM/EHK and Maintenance 5 links, Checker/FOS 4,
      Storekeeper 3 (Announcements, Supplies, Profile); the active class
      follows the page; every bar link answers 200. "More": every role sees only its sections; active
      section highlighted; logo goes to the role's home everywhere.
- [x] Photos: room page (panel /rooms/<id>, phone /m/rooms/<id>) shows
      Done: tools/qa_package.py PH (two attempts with a return between
      them; the room page shows both; a role without photos.view sees no
      links and the file answers 403), tools/photo_queue_check.py, and
      tools/qa_photos_day.py (240 photos in a day; filters narrow).
      Note: /m/photos renders the first 120 and prints the true total;
      no paging to the rest -- Issue #2.
      every attempt's photos; roles without photos.view see none (and the
      files answer 403); /m/photos filters; 200 photos in a day.
- [x] Guest requests: each destination (team / person / housekeeper /
      Done: tools/qa_package.py GR, 13 checks (destinations, ticket
      conversion both ways, Done by the housekeeper, late alert exactly
      once, other-hotel person refused before any row is written).
      maintenance -> ticket); notifications; housekeeper Done in the app;
      late alert exactly once (scheduler every minute); FOS closes; forged
      other-hotel person refused before anything is written.
- [x] Long-pause alert: on break / helping / laundry shift no alert;
      Done: tools/qa_package.py LP, 7 checks (open room = no alert,
      exactly one per pause, break and laundry quiet, pause begun
      yesterday still alerts, threshold 0 = off).
      exactly one per pause; threshold 0 = off; across midnight.
- [x] Operations statistics against the month simulator: readiness %,
      Done: hand cross-check on the live hotel's simulated month
      (2026-11-09..12-08). First-pass 87% = the app. Readiness 0% by
      check = the app (cleaning finishes ~10:22 local, the simulated
      checker inspects at 15:45, after the 15:00 check-in; by finish
      it is 86%). Alberta is UTC-6 all year since 2026-11-01 (tzdata
      2026c), so the app's conversion is right. OOO and cost verified
      after setting the room rate (145) and staff hourly rates: OOO
      1 night x 145 on 2026-12-09; cost per occupied room 74.50.
      first-pass %, OOO nights × rate, cost per occupied room by hand.
- [x] Stock: below-par alert once per dip; orders from the list never
      Done: tools/qa_package.py ST, 12 checks.
      duplicate items already on an open order; receive partial
      quantities; two people counting at once; closing a count twice;
      floor request "take from stock" with too little in stock (refused).
- [x] Storekeeper role: access matrix (stock pages only; no rooms, staff,
      Done: tools/qa_package.py SK (stock pages 200; /day and /stats
      refused) + the bar probe above (only his sections).
      settings, statistics).

## Final gate before the 10.12 push (back/notifications, floor plan,
## web push, logo home, night-auditor home, automatic reports, demo sim)
- [x] Everything, locally, 10.12: unittest 274/274 (115.8 s; new
      test_v19_production_path_gets_push_and_reports -- plus a real
      cd77e4b schema-19 database migrated to 21 by hand, data and
      duplicate deliveries intact, server smoke 200s); qa_full 33/33,
      qa_package 37/37, qa_photos_day (240 photos), qa_built_scale
      21/21 (50 hotels, 300 rooms), qa_built_care 18/18 (30-day
      simulator included), qa_extreme 7/7, restore_check 8/8,
      stress_day (60/87 rooms, 0 broken invariants), workday 38/38,
      qa_nb_remarks 29/29 (/m/state 300 req, p95 0.130 s),
      qa_nb_mobile 533/533 (484 matrix), photo_queue_check 10/10,
      qa_tv 12/12, qa_no_sideways 99 routes x 17 users at 390 px = 0
      wide, qa_sideways_matrix 320 px fat fixture (300 rooms) + 412 /
      landscape = 0 wide, bar failures 0, role_screens 11 PNGs,
      desktop smoke 97 routes x 17 users = 1649 requests, 0 x 500.
      qa_load 5/20/50 hotels, 0 errors, p95 2.20 / 3.31 / 3.76 s on
      the 1.5-CPU VM (09.12: 2.39 / 3.90 / 4.06 -- no regression).
      Stale tools fixed, not the product: room stock is Owner-only
      since 09.12 evening (qa_full, qa_load, qa_nb_remarks,
      qa_photos_day, qa_sideways_matrix seeded rooms as GM);
      qa_extreme reset the clock to real time (morning runs failed);
      qa_nb_mobile expected the auditor on /m (owner 10.12: his
      checklist /m/audit) and now exits non-zero on failures, as do
      qa_load and qa_no_sideways; photo_queue_check / role_screens
      fall back to Playwright's Chromium.
- [x] TV panel accepted as working (owner 12.12) -- the 8-hour soak is
      no longer required. Old note: the 10.12 run died at 78 minutes
      (0 JS errors, tiles steady) when its /tmp database vanished --
      an environment loss, not a board failure. qa_tv_soak.py now
      takes [minutes]; a 3-minute run passed. Rerun the 8 h with the
      database outside /tmp.
- [ ] Review 12.12 (docs/REVIEW-MIKO-1212.md): on a real phone open a
      housekeeper's personal tab for Last 30 days -- newest week of bars,
      "Earlier days (N)" opens the rest; "Day by day" newest first with
      "Show more"; period card shows the date fields only under Calendar;
      desktop bell is an icon with a count. Open Photos with photos taken
      (crashed before the fix).

## Roles from 12.12 (owner)

Claude writes the code while there are tokens; Miko reviews each push
(read the diff, run `tools/check.sh` and the server checks listed here)
and reports problems instead of fixing them herself. Exception: the demo
hotel, docs/TASK-MIKO-DEMO.md.
- [ ] 12.12 evening (Claude): on a real phone -- Statistics shows three
      tabs plus "More ▾" (opens the rest); a housekeeper's tab opens on
      Summary with Days / Details one tap away and the period kept when
      switching; chart "average" pill sits at the left of the dashed
      line; dashboard labels one size larger on the desktop. Push and
      watch GitHub Actions: the new Lint step must pass before Tests.
      Locally: `sh tools/check.sh --install` once.
- [ ] 12.12 late (Claude, client remark: desktop not clear): on a
      desktop with a mouse -- the sidebar is grouped Work now / Supplies
      and people / Analysis / Setup; Shift log (handover, day log,
      incidents, night audit) and Statistics vs Reports are separate
      sections; hovering a section, a tab, a figure, a card title (the
      small "i"), the bell, Phone view, Back or Calendar shows a short
      dark bubble after ~0.4 s. Same in French. On a phone no bubbles and
      the bottom bar is unchanged (Today, Rooms, Photos, Repairs, More).
      Missing text for a label = add it to bellmanboard/helptips.py.
- [ ] 12.12 night (Claude): five demo hotels -- see docs/TASK-MIKO-DEMO5.md.
      Design pass: one date style everywhere ("7 Dec 17:20", year only if
      not this year, never broken over two lines); columns empty in every
      row are hidden; phone tables are two-column cards; sections with
      more than four pages show the open page + "More ▾" on a phone;
      Staff edits fold under one Edit button per person; hover bubbles now
      also on action buttons, form fields (small "i") and the card titles
      of every working page. Check on real devices; report, do not fix.
- [ ] 12.12 night (Claude): staff access by QR. On the GM's phone: /m →
      Team access → New person + QR card (name, role, login) → the card
      shows a QR; scan it with a second phone → Welcome page → choose a
      password → lands in the app of her role (housekeeper /hk). Check:
      the same card cannot be used twice; "Show the QR access card" on a
      person makes a new one and the old stops working; SMS / WhatsApp /
      e-mail buttons open with the link; panel /staff → Edit → Access card
      (QR) prints on one page. Needs BB_PUBLIC_URL set on the server so
      the QR carries the real address (https://...).
- [ ] 13.12 (Claude, design): GM home (phone /m and desktop Rooms) starts
      with "Needs attention now" (red first) or "All calm"; empty tiles are
      grey; view buttons (Show, Filter, Search) are light, save buttons keep
      colour; room tiles carry a status icon; stock and lost & found rows
      fold their controls under Change / Update; long tables keep their
      header while scrolling, zebra rows; charts show a green norm band and
      shaded weekends; turn the phone/computer to dark mode -- every screen
      must stay readable (report any white patch with a screenshot).
- [ ] 13.12 (Claude): moving to another server -- deploy/RUNBOOK.md "Moving
      to another server". Do the REHEARSAL on the test server: migrate-export
      --rehearsal, copy, migrate-import into a scratch folder; every line OK;
      write down the times. Also try: `maintenance announce` (yellow notice
      on every page), `maintenance on` (pages open, saving shows "Short
      maintenance", a housekeeper's photo waits on the phone and is sent
      after `maintenance off`). Do NOT switch the real address.
- [ ] 13.12 (Claude): owner panel → System → Server move. On the TEST
      server: plan a window 3 days ahead (yellow line on every page and
      phone, in each hotel's time), run the rehearsal (must end "Done",
      note the size and seconds), create the server key and, if a second
      VM is available, the whole move to it with the buttons (maintenance
      on → final export → copy and check). Never on production yet.


## Mail server — Issue #4 (13.12)

Do not change the real domain records during other tests.

1. Owner and Operator: menu System → Mail server opens. GM, housekeeper and
   every other hotel role: no menu item; typing `/operator/mail` gives
   403/404 — check on desktop and phone.
2. Run `deploy/mail/setup-mail.sh` (RUNBOOK → Mail server). Refresh the page
   with "Check again": services and ports must be green.
3. DNS section: compare every row with what Porkbun shows and with
   `dig MX bellmanboard.com`, `dig TXT bellmanboard.com`,
   `dig TXT mail._domainkey.bellmanboard.com`, `dig TXT _dmarc.bellmanboard.com`,
   `dig -x 137.220.38.112`. The page must say the same.
4. If port 25 or PTR are blocked, the page must name the exact Vultr step.
   Report the text you see.
5. Create a mailbox, connect it in a mail app, send a mail to a Gmail
   address, answer from Gmail, check the answer arrives. In Gmail "Show
   original": SPF, DKIM and DMARC must say PASS.
6. Reset the password: the old one stops working, the new one works.
   Delete a test box: login stops working.
7. The product's own emails (reports, password reset) arrive from
   no-reply@bellmanboard.com.

### Re-check after the fixes of 13.12 evening

1. `git pull` (or wait for the update), then
   `sudo bash /opt/bellmanboard/app/deploy/mail/setup-mail.sh` again.
2. `systemctl show bellmanboard -p ReadWritePaths` lists
   `/opt/bellmanboard/data` and `/etc/bellmanboard-mail`;
   `systemctl is-active bellmanboard-mail-reload.path` says active.
3. Page: create a mailbox → green message, it is in the list; delete it →
   gone. `journalctl -u bellmanboard-mail-reload -n 5` shows a reload
   after each.
4. Page → Service: ports 465 and 993 green (press "Check again").
5. Owner and Operator open the page; GM and housekeeper get 403/404, as
   before.
