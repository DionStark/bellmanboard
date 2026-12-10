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

## Coming with the next block (mobile, night auditor, manager photos)
- [ ] Every mobile screen on iPhone Safari and Android Chrome, each role.
- [ ] Night auditor: only the rights decided (no staff, no statistics);
      checklist survives restart and midnight; handover notes appear in
      the morning.
- [ ] 25 % inspection with photos: room not ready for sale until
      confirmed; photos on bad connection (phone queue).
- [ ] Photo remark: to maintenance -> ticket, to a housekeeper -> redo
      in her list; notifications to assignee and manager; fixed-with-photo
      loop; another hotel's people never offered as recipients.
