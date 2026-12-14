"""Owner tasks 09.12 evening, second batch (docs/HANDOFF-MIKO.md) --
small targeted tests only (testing split: the full, load, extreme and
security tests are Miko's, see docs/TESTS-FOR-MIKO.md).

Item 3 of the list: the desktop panel no longer carries the "Room
checks on the phone" / "Repairs on the phone" buttons; the phone
screens themselves keep working.

Item 1 (last line): the PMS connection form tells the browser not to
autofill it -- the login no longer lands in "Address or folder" and a
saved password no longer lands in "Authorization header".

Item 1 (owner-only part): the room stock and the PMS connection belong
to the platform Owner alone -- GM/AGM/OM lose `roomstock.manage` and
`pms.manage`, the forms live on the hotel card, and managers still
upload the day file on the Day page.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import Client, acct, load_board, make_fixture, start_server

from bellmanboard import clock


class Owner0912bTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.board = load_board(self.conn, self.ids)
        self.server, self.port = start_server(self.ids["_db"])

    def tearDown(self):
        clock.set_now(None)
        self.server.shutdown()
        self.conn.close()

    def a(self, key):
        return acct(self.conn, self.ids[key])

    # ------------------------------------------- item 3: desktop buttons
    def test_desktop_has_no_phone_buttons(self):
        c = Client(self.port)
        st, _loc = c.login("gm@test.example")
        self.assertEqual(st, 303)
        for path in ("/rooms", "/tickets"):
            st, body, _h, _d = c.request("GET", path)
            self.assertEqual(st, 200, path)
            self.assertNotIn("on the phone", body)
            self.assertNotIn('href="/inspect"', body.split(
                'class="subtabs"')[-1].split("</nav>")[0]
                if 'class="subtabs"' in body else "")
        # the phone screens themselves are unchanged
        st = c.request("GET", "/inspect")[0]
        self.assertEqual(st, 200)
        st = c.request("GET", "/fix")[0]
        self.assertEqual(st, 200)

    # -------------------------------------- item 1: PMS form autofill
    def test_pms_form_disables_autofill(self):
        from bellmanboard import pms
        owner = self.a("owner")
        pms.save_connection(self.conn, owner, self.ids["hotel"],
                            system="HotelKey", source="upload", location="",
                            secret="", fmt="csv", interval_minutes=60,
                            active=True, profile={})
        c = Client(self.port)
        st, _loc = c.login("owner@test.example")
        self.assertEqual(st, 303)
        st, body, _h, _d = c.request(
            "GET", "/admin/hotels/%d" % self.ids["hotel"])
        self.assertEqual(st, 200)
        self.assertIn('action="/pms/save" autocomplete="off"', body)
        self.assertIn('name="location" autocomplete="off"', body)
        self.assertIn('name="secret" autocomplete="new-password"', body)
        self.assertIn('action="/pms/writeback" autocomplete="off"', body)

    # --------------------------------- item 1: stock + PMS owner-only
    def test_gm_contour_lost_stock_and_pms_caps(self):
        from bellmanboard import roles
        for role in ("GM", "AGM", "OM"):
            self.assertNotIn("roomstock.manage", roles.caps_for(role), role)
            self.assertNotIn("pms.manage", roles.caps_for(role), role)

    def test_gm_cannot_save_pms_connection(self):
        from bellmanboard import pms
        with self.assertRaises(PermissionError):
            pms.save_connection(self.conn, self.a("gm"), self.ids["hotel"],
                                system="HotelKey", source="upload",
                                location="", secret="", fmt="csv",
                                interval_minutes=60, active=True, profile={})
        with self.assertRaises(PermissionError):
            pms.save_writeback(self.conn, self.a("agm"), self.ids["hotel"],
                               True, "https://x.example/hook", "POST", "")

    def test_gm_cannot_touch_room_stock(self):
        from bellmanboard import services
        with self.assertRaises(PermissionError):
            services.add_room(self.conn, self.a("gm"), "999")
        with self.assertRaises(PermissionError):
            services.add_planned_rooms(
                self.conn, self.a("om"), self.ids["hotel"],
                [("998", "", "1")])
        rid = services.add_room(self.conn, self.a("owner"), "997",
                                hotel_id=self.ids["hotel"])
        self.assertTrue(rid)

    def test_gm_pages_have_no_pms_or_stock_forms(self):
        c = Client(self.port)
        self.assertEqual(c.login("gm@test.example")[0], 303)
        st, body, _h, _d = c.request("GET", "/settings")
        self.assertEqual(st, 200)
        self.assertNotIn('action="/pms/save"', body)
        st = c.request("GET", "/room-stock")[0]
        self.assertEqual(st, 403)
        st = c.post("/pms/save", {"hotel": self.ids["hotel"]})[0]
        self.assertEqual(st, 403)

    # --------------------------------- item 4: connect-a-hotel wizard
    def test_connect_wizard_end_to_end(self):
        c = Client(self.port)
        self.assertEqual(c.login("owner@test.example")[0], 303)
        st, body, _h, _d = c.request("GET", "/admin/connect")
        self.assertEqual(st, 200)
        self.assertIn('action="/admin/connect/create"', body)
        st, _b, hdrs, _d = c.post("/admin/connect/create", {
            "name": "Wizard Hotel", "city": "Banff", "planned": "4",
            "tz": "America/Edmonton", "status": "onboarding"})
        self.assertEqual(st, 303)
        hid = self.conn.execute("SELECT id FROM hotels WHERE name="
                                "'Wizard Hotel'").fetchone()[0]
        self.assertIn("step=2&hotel=%d" % hid, hdrs.get("Location", ""))
        # step 2: the room stock builder, inside the wizard
        st, body, _h, _d = c.request(
            "GET", "/admin/connect?step=2&hotel=%d" % hid)
        self.assertEqual(st, 200)
        self.assertIn('action="/admin/connect/rooms"', body)
        st, _b, hdrs, _d = c.post("/admin/connect/rooms/build", {
            "hotel": hid, "building": "", "floor_from": "1",
            "floor_to": "1", "per_floor": "2", "numbering": "floor2",
            "prefix": "", "start": "1", "type": ""})
        self.assertEqual(st, 303)
        self.assertIn("step=2&hotel=%d" % hid, hdrs.get("Location", ""))
        numbers = [r[0] for r in self.conn.execute(
            "SELECT number FROM rooms WHERE hotel_id=? ORDER BY number",
            (hid,))]
        self.assertEqual(numbers, ["101", "102"])
        # step 3: the PMS form, saving returns to the wizard
        st, body, _h, _d = c.request(
            "GET", "/admin/connect?step=3&hotel=%d" % hid)
        self.assertEqual(st, 200)
        self.assertIn('action="/pms/save"', body)
        st, _b, hdrs, _d = c.post("/pms/save", {
            "hotel": hid, "system": "HotelKey", "source": "upload",
            "location": "", "secret": "", "format": "csv",
            "interval": "60", "active": "1",
            "back": "/admin/connect?step=3&hotel=%d" % hid})
        self.assertEqual(st, 303)
        self.assertIn("step=3", hdrs.get("Location", ""))
        # step 4: switch a role on through the wizard's own route
        st, body, _h, _d = c.request(
            "GET", "/admin/connect?step=4&hotel=%d" % hid)
        self.assertEqual(st, 200)
        st = c.post("/admin/connect/role",
                    {"hotel": hid, "role": "FOM", "on": "1"})[0]
        self.assertEqual(st, 303)
        from bellmanboard import services
        self.assertIn("FOM", services.hotel_enabled_roles(self.conn, hid))
        # step 5: invite the GM -- account plus a reset link by e-mail
        st, _b, hdrs, _d = c.post("/admin/connect/gm", {
            "hotel": hid, "name": "New Manager",
            "email": "newgm@example.com"})
        self.assertEqual(st, 303)
        self.assertIn("step=done", hdrs.get("Location", ""))
        gm = self.conn.execute(
            "SELECT * FROM accounts WHERE email='newgm@example.com'"
        ).fetchone()
        self.assertIsNotNone(gm)
        self.assertEqual(gm["role"], "GM")
        self.assertEqual(gm["hotel_id"], hid)
        self.assertIsNotNone(self.conn.execute(
            "SELECT 1 FROM password_resets WHERE account_id=?",
            (gm["id"],)).fetchone())
        mail = self.conn.execute(
            "SELECT body FROM mail_outbox WHERE to_addr="
            "'newgm@example.com'").fetchone()
        self.assertIsNotNone(mail)
        self.assertIn("/reset?token=", mail[0])
        st, body, _h, _d = c.request(
            "GET", "/admin/connect?step=done&hotel=%d" % hid)
        self.assertEqual(st, 200)
        self.assertIn("Wizard Hotel", body)

    def test_connect_wizard_is_owner_only(self):
        c = Client(self.port)
        self.assertEqual(c.login("gm@test.example")[0], 303)
        self.assertEqual(c.request("GET", "/admin/connect")[0], 403)
        self.assertEqual(c.post("/admin/connect/create",
                                {"name": "Nope"})[0], 403)

    # --------------------------------- item 5: report templates list
    SAMPLE = b"Rooms cleaned,42\nAverage clean,31\n"

    def _template(self):
        from bellmanboard import reports
        return reports.create_template(self.conn, self.a("gm"), "Weekly",
                                       "sample.csv", self.SAMPLE)

    def test_template_rename_replace_delete(self):
        from bellmanboard import reports
        gm = self.a("gm")
        tid = self._template()
        reports.rename_template(self.conn, gm, tid, "Weekly board")
        row = self.conn.execute("SELECT * FROM report_templates WHERE "
                                "id=?", (tid,)).fetchone()
        self.assertEqual(row["name"], "Weekly board")
        reports.replace_sample(self.conn, gm, tid,
                               "new.csv", b"Tickets closed,7\n")
        row = self.conn.execute("SELECT * FROM report_templates WHERE "
                                "id=?", (tid,)).fetchone()
        self.assertEqual(row["source_name"], "new.csv")
        self.assertIn("Tickets closed", row["layout"])
        # a run made before the deletion stays and stays downloadable
        import tempfile
        run_id = reports.generate(self.conn, gm, tid, "2026-12-01",
                                  "2026-12-07", tempfile.mkdtemp())
        reports.delete_template(self.conn, gm, tid)
        names = [t["name"] for t in reports.visible_templates(
            self.conn, gm)]
        self.assertNotIn("Weekly board", names)
        runs = reports.runs_for(self.conn, gm)
        self.assertIn(run_id, [r["id"] for r in runs])
        got = reports.get_run_for_download(self.conn, gm, run_id)
        self.assertEqual(got["id"], run_id)
        # a manager of another hotel cannot touch it
        with self.assertRaises(Exception):
            reports.rename_template(self.conn, self.a("gm_b"), tid, "X")

    def test_template_schedule_runs_once_per_slot(self):
        from bellmanboard import reports
        from datetime import datetime, timezone
        gm = self.a("gm")
        tid = self._template()
        reports.set_template_schedule(self.conn, gm, tid, "daily")
        # 10.12: one mechanism -- the day cycle (night audit or the
        # next-morning fallback) fills the template; the hotel must
        # have existed on the day being built
        self.conn.execute("UPDATE hotels SET created_at=? WHERE id=?",
                          ("2026-12-07T18:00:00+00:00", self.ids["hotel"]))
        self.conn.commit()
        clock.set_now(datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc))
        import tempfile
        storage = tempfile.mkdtemp()
        self.assertEqual(reports.run_scheduled(self.conn, storage), 1)
        self.assertEqual(reports.run_scheduled(self.conn, storage), 0)
        run = self.conn.execute("SELECT * FROM report_runs WHERE "
                                "template_id=?", (tid,)).fetchone()
        self.assertEqual(run["period_from"], "2026-12-07")
        self.assertEqual(run["period_to"], "2026-12-07")
        self.assertIsNone(run["generated_by"])   # the system, not the GM
        self.assertEqual(run["slot_key"],
                         "tpl:daily:%d:2026-12-07" % tid)

    def test_reports_page_and_delete_flow(self):
        tid = self._template()
        c = Client(self.port)
        self.assertEqual(c.login("gm@test.example")[0], 303)
        st, body, _h, _d = c.request("GET", "/reports")
        self.assertEqual(st, 200)
        self.assertIn("My templates", body)
        self.assertIn("/reports/upload", body)
        self.assertIn('name="period"', body)
        # generate with a named period
        st = c.post("/reports/generate",
                    {"id": tid, "period": "today"})[0]
        self.assertEqual(st, 303)
        # delete needs the confirmation tick, and writes the audit log
        st = c.post("/reports/delete", {"id": tid})[0]
        self.assertEqual(st, 303)
        self.assertEqual(self.conn.execute(
            "SELECT deleted_at FROM report_templates WHERE id=?",
            (tid,)).fetchone()[0], "")
        st = c.post("/reports/delete",
                    {"id": tid, "confirm": "1"})[0]
        self.assertEqual(st, 303)
        self.assertNotEqual(self.conn.execute(
            "SELECT deleted_at FROM report_templates WHERE id=?",
            (tid,)).fetchone()[0], "")
        self.assertIsNotNone(self.conn.execute(
            "SELECT 1 FROM audit_log WHERE action="
            "'report_template_deleted' AND target=?",
            (str(tid),)).fetchone())

    # --------------------------------- item 6: readable audit log
    def test_audit_kind_classification(self):
        from bellmanboard import opsconsole
        self.assertEqual(opsconsole.audit_kind("login"), "signin")
        self.assertEqual(opsconsole.audit_kind("login_failed"), "failed")
        self.assertEqual(opsconsole.audit_kind("hotel_deleted"), "delete")
        self.assertEqual(opsconsole.audit_kind("room_deleted"), "delete")
        self.assertEqual(opsconsole.audit_kind("staff_created"), "staff")
        self.assertEqual(opsconsole.audit_kind("hotel_check"), "checks")
        self.assertEqual(opsconsole.audit_kind("pms_saved"), "settings")
        self.assertEqual(opsconsole.audit_kind("backup"), "other")
        self.assertTrue(opsconsole.audit_important("login_failed"))
        self.assertFalse(opsconsole.audit_important("login"))

    def test_audit_line_reads_as_a_sentence(self):
        from bellmanboard import auth, opsconsole
        owner = self.a("owner")
        auth.audit(self.conn, owner, "hotel_check",
                   target=str(self.ids["hotel"]), ip="10.0.0.9")
        auth.audit(self.conn, None, "login_failed",
                   target="bad@example.com", ip="10.0.0.10")
        rows = opsconsole.audit_search(self.conn)
        line = opsconsole.audit_line(self.conn, rows[1])
        self.assertEqual(line["kind"], "checks")
        self.assertEqual(line["colour"], "violet")
        self.assertIn("Olga Owner (Owner) ran the check of Hotel A",
                      line["sentence"])
        self.assertRegex(line["hm"], r"^\d{2}:\d{2}$")
        failed = opsconsole.audit_line(self.conn, rows[0])
        self.assertEqual(failed["kind"], "failed")
        self.assertEqual(failed["colour"], "red")
        self.assertIn("bad@example.com", failed["sentence"])
        # filters: kind and important-only
        only_failed = opsconsole.audit_search(self.conn, kind="failed")
        self.assertEqual([r["action"] for r in only_failed],
                         ["login_failed"])
        important = opsconsole.audit_search(self.conn, important=True)
        self.assertIn("login_failed", [r["action"] for r in important])
        self.assertNotIn("hotel_check",
                         [r["action"] for r in important
                          if r["action"] == "hotel_check"])

    def test_audit_page_renders_sentences(self):
        from bellmanboard import auth
        auth.audit(self.conn, self.a("owner"), "hotel_check",
                   target=str(self.ids["hotel"]))
        c = Client(self.port)
        self.assertEqual(c.login("operator@test.example")[0], 303)
        st, body, _h, _d = c.request("GET", "/operator/audit")
        self.assertEqual(st, 200)
        self.assertIn("ran the check of Hotel A", body)
        self.assertIn("Important only", body)
        self.assertIn('name="kind"', body)

    # --------------------------- item 6, data bugs: no-data, caps, pauses
    def _done_room(self, number, assignee, sessions=()):
        """A day_room marked cleaned, with the given finished sessions
        (start, end) in UTC ISO for Maria; no sessions = untimed."""
        dr = self.board[number]
        self.conn.execute("UPDATE day_rooms SET status='done', "
                          "assignee_id=? WHERE id=?",
                          (assignee, dr["id"]))
        for a, b in sessions:
            self.conn.execute(
                "INSERT INTO cleaning_sessions(hotel_id, day_room_id, "
                "cleaner_id, recorded_by, started_at, finished_at) "
                "VALUES (?,?,?,?,?,?)", (self.ids["hotel"], dr["id"],
                                         assignee, assignee, a, b))
        self.conn.commit()
        return dr

    def test_untimed_cleans_do_not_fake_an_average(self):
        from bellmanboard import stats
        maria, day = self.ids["maria"], "2026-12-08"
        # two rooms cleaned with no timed session at all, one timed 20
        self._done_room("101", maria)
        self._done_room("102", maria)
        self._done_room("103", maria, [("2026-12-08T15:00:00+00:00",
                                        "2026-12-08T15:10:00+00:00")])
        rows = {r["id"]: r for r in stats.housekeeper_stats(
            self.conn, self.ids["hotel"], day, day)}
        me = rows[maria]
        self.assertEqual(me["cleans"], 3)
        self.assertEqual(me["timed"], 1)
        self.assertEqual(me["avg"], 10.0)          # not 10/3 = 3.3
        self.assertEqual(me["within_pct"], 100)    # the one timed clean
        # a housekeeper with cleans but no times at all: no data
        self._done_room("105", self.ids["anna"])
        rows = {r["id"]: r for r in stats.housekeeper_stats(
            self.conn, self.ids["hotel"], day, day)}
        self.assertIsNone(rows[self.ids["anna"]]["avg"])
        self.assertIsNone(rows[self.ids["anna"]]["within_pct"])
        self.assertIsNone(rows[self.ids["anna"]]["efficiency"])
        # the hotel-wide metrics agree: no timed cleans -> no data
        self.conn.execute("DELETE FROM cleaning_sessions")
        self.conn.commit()
        v = stats.metric_values(self.conn, self.ids["hotel"], day, day)
        self.assertIsNone(v["avg_clean_minutes"])
        self.assertIsNone(v["within_standard_pct"])

    def test_forgotten_shift_is_capped(self):
        from bellmanboard import stats
        maria = self.ids["maria"]
        # shift started yesterday 15:00 UTC, last activity 17:00 UTC,
        # never closed; "now" in the suite is today 18:00 UTC
        self.conn.execute(
            "INSERT INTO shifts(hotel_id, account_id, date, started_at, "
            "ended_at, break_minutes, activity, source, last_activity) "
            "VALUES (?,?,?,? ,NULL,0,'rooms','app',?)",
            (self.ids["hotel"], maria, "2026-12-07",
             "2026-12-07T15:00:00+00:00", "2026-12-07T17:00:00+00:00"))
        self.conn.commit()
        rows = {r["id"]: r for r in stats.housekeeper_stats(
            self.conn, self.ids["hotel"], "2026-12-07", "2026-12-07")}
        # capped at the last activity: 2 h, not 27 h and counting
        self.assertEqual(rows[maria]["hours"], 2.0)
        rules = self.conn.execute("SELECT * FROM hotels WHERE id=?",
                                  (self.ids["hotel"],)).fetchone()
        # no activity stamp at all: at most the planned shift length
        end = stats.shift_end(rules, {"ended_at": None,
                                      "started_at":
                                      "2026-12-07T15:00:00+00:00",
                                      "last_activity": None},
                              now="2026-12-08T18:00:00+00:00")
        self.assertEqual(end, "2026-12-07T23:00:00+00:00")

    def test_same_room_gap_is_an_interrupted_clean(self):
        from bellmanboard import insights
        maria, day = self.ids["maria"], "2026-12-08"
        self.conn.execute(
            "INSERT INTO shifts(hotel_id, account_id, date, started_at, "
            "ended_at, break_minutes, activity, source) VALUES "
            "(?,?,?,'2026-12-08T15:00:00+00:00',"
            "'2026-12-08T18:00:00+00:00',0,'rooms','app')",
            (self.ids["hotel"], maria, day))
        # room 101 cleaned, a 40 min hole, then room 101 again (a check
        # sent her back), then room 102 after a real 30 min pause
        self._done_room("101", maria, [("2026-12-08T15:00:00+00:00",
                                        "2026-12-08T15:30:00+00:00"),
                                       ("2026-12-08T16:10:00+00:00",
                                        "2026-12-08T16:30:00+00:00")])
        self._done_room("102", maria, [("2026-12-08T17:00:00+00:00",
                                        "2026-12-08T17:20:00+00:00")])
        e = insights.efficiency(self.conn, self.ids["hotel"], day,
                                day)[maria]
        kinds = {(g["after"], g["before"]): g["interrupted"]
                 for g in e["gaps"]}
        self.assertTrue(kinds[("101", "101")])
        self.assertFalse(kinds[("101", "102")])
        self.assertEqual(e["gap_total"], 30)   # interrupted not a pause
        self.assertEqual(len(e["interrupted"]), 1)
        self.assertIsNotNone(e["useful_pct"])

    # --------------------- remark A: the stock builder shows structure
    def test_stock_builder_leads_with_buildings(self):
        c = Client(self.port)
        self.assertEqual(c.login("owner@test.example")[0], 303)
        st, body, _h, _d = c.request(
            "GET", "/admin/connect?step=2&hotel=%d" % self.ids["hotel"])
        self.assertEqual(st, 200)
        # the structure is spelled out: building -> floors -> rooms,
        # a numbering pattern and the building letter in front
        for text in ("Room stock builder", "One building at a time",
                     "Numbering pattern", "Building letter (optional)",
                     "Rooms per floor", "From floor", "To floor"):
            self.assertIn(text, body)
        # and the bare planned-total form no longer leads the page:
        # the builder's form comes first
        self.assertLess(body.index("Room stock builder"),
                        body.index("Planned total"))
        # the preview groups the numbers by floor for one building
        st, body, _h, _d = c.request(
            "GET", "/admin/connect/rooms?hotel=%d&building=A&floor_from=1"
            "&floor_to=2&per_floor=3&numbering=floor2&prefix=A&start=1"
            "&preview=1" % self.ids["hotel"])
        self.assertEqual(st, 200)
        self.assertIn("Preview: building A — 6 rooms", body)
        self.assertIn("A101", body)
        self.assertIn("A203", body)

    # --------------------- item 10: maintenance statistics
    def test_maintenance_stats_and_fix_shift(self):
        from datetime import datetime, timedelta, timezone
        from bellmanboard import insights, services
        gm, ivanov = self.a("gm"), self.a("ivanov")
        hid = self.ids["hotel"]
        room = self.conn.execute(
            "SELECT id FROM rooms WHERE hotel_id=? AND number='101'",
            (hid,)).fetchone()[0]
        base = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
        clock.set_now(base)
        services.start_fix_shift(self.conn, ivanov)
        t1 = services.create_ticket(self.conn, gm, "Leak", "", "normal",
                                    room)
        clock.set_now(base + timedelta(minutes=30))
        services.claim_ticket(self.conn, ivanov, t1)
        services.work_ticket(self.conn, ivanov, t1, "in_progress")
        clock.set_now(base + timedelta(hours=2))
        services.work_ticket(self.conn, ivanov, t1, "closed")
        services.end_fix_shift(self.conn, ivanov)
        taken = self.conn.execute("SELECT taken_at FROM tickets WHERE "
                                  "id=?", (t1,)).fetchone()[0]
        self.assertTrue(taken)
        data = insights.tech_stats(self.conn, hid, "2026-12-01",
                                   "2026-12-08")
        iv = [p for p in data["people"] if p["id"] == ivanov["id"]][0]
        self.assertEqual(iv["closed"], 1)
        self.assertEqual(iv["take_avg"], 30)
        self.assertEqual(iv["close_avg"], 2.0)
        self.assertEqual(iv["no_photo"], 1)
        self.assertEqual(data["team"]["opened"], 1)
        bars = insights.tech_day_bars(self.conn, hid, ivanov["id"],
                                      "2026-12-01", "2026-12-08")
        self.assertEqual(len(bars), 1)
        self.assertGreaterEqual(bars[0]["tickets"], 90)
        c = Client(self.port)
        self.assertEqual(c.login("gm@test.example")[0], 303)
        st, body, _h, _d = c.request("GET", "/stats/maintenance")
        self.assertEqual(st, 200)
        self.assertIn("Maintenance statistics", body)
        st, body, _h, _d = c.request("GET", "/stats/tech/%d"
                                     % ivanov["id"])
        self.assertEqual(st, 200)
        self.assertIn("The shift, day by day", body)
        self.assertIn("Closed without a photo", body)

    # --------------------- item 9: the personal tab
    def test_person_tab_day_bar_tabs_and_extremes(self):
        from datetime import datetime, timedelta, timezone
        from bellmanboard import hk, insights
        maria = self.a("maria")
        hk.start_shift(self.conn, maria, "rooms")
        room, _m = hk.current(self.conn, maria)
        hk.start_room(self.conn, maria, room["id"])
        base = datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)
        clock.set_now(base + timedelta(minutes=35))
        if hk.photos_needed(room["kind"]) == (0, 0):
            hk.stop_room(self.conn, maria, room["id"])
        else:
            hk.add_photos(self.conn, maria, room["id"],
                          [("p%d.jpg" % i, "image/jpeg") for i in range(6)])
        clock.set_now(base + timedelta(minutes=65))
        hk.end_shift(self.conn, maria)
        bars = insights.person_day_bars(self.conn, self.ids["hotel"],
                                        maria["id"], "2026-12-01",
                                        "2026-12-08")
        self.assertEqual(len(bars), 1)
        self.assertGreaterEqual(bars[0]["clean"], 30)
        self.assertEqual(bars[0]["segments"][0]["kind"], "clean")
        c = Client(self.port)
        self.assertEqual(c.login("gm@test.example")[0], 303)
        st, body, _h, _d = c.request("GET", "/stats/person/%d"
                                     % maria["id"])
        self.assertEqual(st, 200)
        self.assertIn("ptabs", body)
        self.assertIn("view=days", body)        # review 12.12: 3 views
        self.assertNotIn("The shift, day by day", body)
        st, body, _h, _d = c.request("GET", "/stats/person/%d?view=days"
                                     % maria["id"])
        self.assertIn("The shift, day by day", body)
        self.assertIn("daybar", body)
        self.assertIn("cleaning", body)
        self.assertIn("view=days", body.split("ptabs", 1)[1])  # kept
        st, body, _h, _d = c.request("GET", "/stats/person/%d?view=details"
                                     % maria["id"])
        self.assertIn("Fastest room", body)
        st, body, _h, _d = c.request("GET", "/stats/housekeepers")
        self.assertEqual(st, 200)
        self.assertIn("ptabs", body)
        self.assertIn("/stats/person/%d" % maria["id"], body)

    # --------------------- item 8: statistics redesign
    def test_stats_page_rating_deltas_and_colours(self):
        from bellmanboard import statspages as pages
        self.assertIn("▲", pages._delta(5, 3))
        self.assertIn("c-bad", pages._delta(5, 3, good_up=False))
        self.assertIn("—", pages._delta(None, 3))
        self.assertEqual(pages._prev_period("2026-12-08", "2026-12-08"),
                         ("2026-12-07", "2026-12-07"))
        c = Client(self.port)
        self.assertEqual(c.login("gm@test.example")[0], 303)
        st, body, _h, _d = c.request(
            "GET", "/stats?from=2026-12-01&to=2026-12-08")
        self.assertEqual(st, 200)
        self.assertIn("Rating", body)
        self.assertIn("Each employee keeps their own colour", body)
        self.assertIn("Rooms per cleaning hour", body)
        self.assertNotIn("Rooms cleaned per employee", body)
        st, body, _h, _d = c.request(
            "GET", "/stats/team?from=2026-12-01&to=2026-12-08")
        self.assertEqual(st, 200)
        self.assertIn("Team efficiency", body)
        st, body, _h, _d = c.request(
            "GET", "/stats/ops?from=2026-12-01&to=2026-12-08")
        self.assertEqual(st, 200)

    # --------------------- remark D: the Owner's journal is the service's
    def test_service_journal_keeps_hotel_staff_out(self):
        from bellmanboard import auth, opsconsole, scheduler
        owner, maria = self.a("owner"), self.a("maria")
        # hotel staff noise: a sign-in and a password change
        auth.audit(self.conn, maria, "login")
        auth.audit(self.conn, maria, "password_changed")
        # service events: a start, the daily backup, a job failing
        # and recovering, a hotel connected by the Owner
        opsconsole.system_event(self.conn, "system_started",
                                "version 2.0.0")
        scheduler._mark(self.conn, "backup", "ok", "daily.bbk")
        scheduler._mark(self.conn, "mail", "error", "SMTP down")
        scheduler._mark(self.conn, "mail", "error", "SMTP down")
        scheduler._mark(self.conn, "mail", "ok", 3)
        auth.audit(self.conn, owner, "hotel_created", detail="New Hotel")
        rows = opsconsole.service_events(self.conn)
        actions = [r["action"] for r in rows]
        self.assertEqual(actions.count("job_failed"), 1)   # not per tick
        for want in ("system_started", "backup_done", "job_recovered",
                     "hotel_created"):
            self.assertIn(want, actions)
        for noise in ("login", "password_changed"):
            self.assertNotIn(noise, actions)
        self.assertEqual(
            [r["action"] for r in opsconsole.service_events(
                self.conn, kind="error")], ["job_failed"])
        line = opsconsole.service_line(
            self.conn, [r for r in rows
                        if r["action"] == "system_started"][0])
        self.assertIn("The service started", line["sentence"])
        self.assertEqual(line["kind"], "update")
        # the page itself: service kinds, no people filter, no logins
        c = Client(self.port)
        self.assertEqual(c.login("owner@test.example")[0], 303)
        st, body, _h, _d = c.request("GET", "/operator/audit")
        self.assertEqual(st, 200)
        self.assertIn("Service journal", body)
        self.assertIn("The service started", body)
        self.assertNotIn("signed in", body)
        self.assertNotIn('name="who"', body)

    # --------------------- remark B: who reports to whom, per hotel
    def test_hierarchy_override_per_hotel(self):
        from bellmanboard import roles, services
        hid = self.ids["hotel"]
        enabled = services.hotel_enabled_roles(self.conn, hid)
        # default line: housekeeper -> HKS -> EHK -> RDM ...
        chain = roles.superior_chain("HOUSEKEEPER", enabled)
        self.assertEqual(chain[0], "HKS")
        # this hotel runs flat: housekeepers report to the FOM
        services.set_hotel_superiors(self.conn, self.a("owner"), hid,
                                     {"HOUSEKEEPER": "FOM"})
        chain = roles.superior_chain(
            "HOUSEKEEPER", enabled, services.hotel_superiors(
                self.conn, hid))
        self.assertEqual(chain[0], "FOM")
        # the other hotel keeps the default
        self.assertEqual(services.hotel_superiors(
            self.conn, self.ids["hotel_b"]), {})
        # "nobody above" cuts the line; a circle is refused
        services.set_hotel_superiors(self.conn, self.a("owner"), hid,
                                     {"FOM": "none"})
        self.assertNotIn("RDM", roles.superior_chain(
            "FOM", enabled, services.hotel_superiors(self.conn, hid)))
        with self.assertRaises(ValueError):
            services.set_hotel_superiors(
                self.conn, self.a("owner"), hid,
                {"EHK": "HOUSEKEEPER", "HOUSEKEEPER": "EHK"})
        # a hotel manager edits only his own hotel
        with self.assertRaises(PermissionError):
            services.set_hotel_superiors(
                self.conn, self.a("gm"), self.ids["hotel_b"],
                {"HOUSEKEEPER": "FOM"})
        services.set_hotel_superiors(self.conn, self.a("gm"), hid,
                                     {"HKS": "FOM"})
        # and the Settings page carries the constructor
        c = Client(self.port)
        self.assertEqual(c.login("gm@test.example")[0], 303)
        st, body, _h, _d = c.request("GET", "/settings")
        self.assertEqual(st, 200)
        self.assertIn("Who reports to whom", body)
        self.assertIn('name="sup_HOUSEKEEPER"', body)

    # --------------------- remark C: what a housekeeper can do
    def test_housekeeper_note_help_and_words_only_problem(self):
        from bellmanboard import hk
        maria = self.a("maria")
        hk.start_shift(self.conn, maria, "rooms")
        room, _m = hk.current(self.conn, maria)
        # (1) her own note lands as a housekeeping remark and a
        # manager is told
        rid = hk.report_note(self.conn, maria, "Guest asked for a crib",
                             None, room["id"])
        r = self.conn.execute("SELECT * FROM remarks WHERE id=?",
                              (rid,)).fetchone()
        self.assertEqual((r["team"], r["room_id"], r["status"]),
                         ("housekeeping", room["room_id"], "open"))
        notes = self.conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE text LIKE "
            "'Note from%'").fetchone()[0]
        self.assertGreaterEqual(notes, 1)
        # (2) a maintenance request in words alone (no photo)
        tid = hk.report_problem(self.conn, maria, "Shower leaks", None,
                                room["id"])
        self.assertEqual(self.conn.execute(
            "SELECT title FROM tickets WHERE id=?",
            (tid,)).fetchone()[0], "Shower leaks")
        # (3) she can ask for help -- once; the manager answers from
        # Plans with the usual send-help
        self.assertTrue(hk.request_help(self.conn, maria, room["id"]))
        self.assertFalse(hk.request_help(self.conn, maria, room["id"]))
        asked = self.conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE text LIKE "
            "'%asks for help%'").fetchone()[0]
        self.assertGreaterEqual(asked, 1)
        # her phone carries all three doors, and no clock anywhere
        c = Client(self.port)
        self.assertEqual(c.login("maria")[0], 303)
        st, body, _h, _d = c.request("GET", "/hk/note")
        self.assertEqual(st, 200)
        self.assertIn("Write a note", body)
        st, body, _h, _d = c.request("GET", "/hk/more")
        self.assertEqual(st, 200)
        self.assertIn("Report a problem", body)
        self.assertIn("Write a note", body)
        st, body, _h, _d = c.request("GET", "/hk")
        self.assertIn("Ask for help", body)

    def test_manager_still_uploads_the_day_file(self):
        from bellmanboard import pms
        pms.save_connection(self.conn, self.a("owner"), self.ids["hotel"],
                            system="HotelKey", source="upload", location="",
                            secret="", fmt="csv", interval_minutes=60,
                            active=True, profile={})
        status, _detail = pms.upload(
            self.conn, self.a("gm"),
            b"Room,Reservation Status\n101,Departure\n")
        self.assertEqual(status, "ok")


if __name__ == "__main__":
    unittest.main()
