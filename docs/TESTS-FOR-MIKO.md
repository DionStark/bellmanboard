# Tests for Miko

Claude adds a line here for every change that needs tests beyond its own
small ones. Miko writes the tests (tests/ or tools/), runs them with the
full suite, load and extreme modes, and reports findings as issues.
Mark a line done with the test name.

## Already built, still needing full / real-device tests
- [ ] TV board (`/rooms/tv`): 8-hour run in a real browser on a TV-size
      screen; connection loss and return; session end after 12 h; night
      mode switch at 22:00 / 06:00 hotel time.
- [ ] Hotel checks: run on 20 and 50 hotels; time of "Check all"; staff
      keep working during the nightly run (no waits, no errors).
- [ ] Hotel card: contract PDF upload limits (size, not-a-PDF), reminder
      e-mail exactly once per end date, filters with 50 hotels.
- [ ] Day rooms table: 300-room hotel — page size and time, saving all
      rooms at once, rooms in work stay unchanged.
- [ ] Disk care: clean-up never removes daily backups, referenced files or
      uploads younger than 48 h; watchdog on the server (permissions
      broken by hand, disk filled on a test disk, service stopped).
- [ ] Photo metadata: real iPhone / Android photos with GPS — the stored
      file has no GPS, still opens everywhere.
- [ ] Month simulator: 30 days, then statistics, daily reports and
      timesheets agree with each other.

## Next block (built 10.12) — Claude's small tests: tests/test_next_block.py
- [ ] Every phone screen (`/m`, `/m/rooms`, `/m/rooms/<id>`, `/m/remark`,
      `/m/remarks`, `/m/remarks/<id>`, `/m/tickets`, `/m/tickets/new`,
      `/m/requests`, `/m/notes`, `/m/audit`, `/m/hotels`,
      `/m/hotels/<id>`, `/m/system`) on iPhone Safari and Android Chrome,
      for each role, also added to the Home Screen; the sign-in from a
      phone lands on `/m`, from a computer on the panel.
- [ ] Night auditor: page access for every route (the role matrix test
      with NIGHT_AUDITOR added to the fixture); never staff, statistics,
      settings, payroll, timers; audit across midnight with a server
      restart in the middle; two people marking the same audit at once;
      handover notes appear in the morning under the right date in
      hotels of different time zones; FOM notified once.
- [ ] Night-audit checklist setup: adding / switching off points while an
      audit is open; 50 points; French screens.
- [ ] 25 % inspection with photos: room not ready for sale until
      confirmed; photos on a bad connection (phone queue); share kept
      over a month (simulator).
- [ ] Photo remark: to maintenance -> ticket (with photo, assigned to the
      person), closing without a photo refused, closing fixes the remark;
      to a housekeeper -> redo first in her list, "Redo room" shown,
      finishing fixes it; a room another housekeeper is cleaning is
      refused; plain remark fixed with photo from the panel phone screen
      and from the housekeeper app; notifications to assignee, manager
      and back to the sender, e-mails queued; another hotel's people
      never offered nor accepted (forged form value); remark photo URLs
      of another hotel answer 404.
- [ ] Remarks to any place / department: every department with and
      without people (hidden when empty); Public areas / Laundry follow
      who is on that activity now (switching activity mid-shift moves the
      remark to the new team); zone of another hotel refused (forged
      value); "where exactly" text 120+ chars; French labels.
- [ ] Remark photos through the phone queue: offline, duplicate sends
      (one remark only), session ended while queued.
- [ ] Photo clean-up: remark photos stay while open, go 7 days after
      fixed; backup / one-hotel restore carries remark photos; hotel
      deletion removes them.
- [ ] Load: 30 managers polling `/m/state` every 30 s plus housekeepers.
