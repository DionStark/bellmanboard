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
