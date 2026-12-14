"""Business rules: day plan, cleaning state machine, timers, hotel-local
day, spot checks, standards, tickets/OOO, planned maintenance, reports
and the pyramid, supplies, vacation delegation, PMS profiles."""
import json
import os
import unittest
from datetime import datetime

from helpers import acct, day, load_board, make_fixture

from bellmanboard import (clock, modules, payroll, pms, reports, roles,
                          services, stats, xlsxio)


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.gm = acct(self.conn, self.ids["gm"])
        self.board = load_board(self.conn, self.ids)

    def a(self, key):
        return acct(self.conn, self.ids[key])

    def tearDown(self):
        clock.set_now(None)
        self.conn.close()

    # ------------------------------------------------------------ day
    def test_manual_day_parsing_and_unknown_rooms(self):
        res = services.load_day(self.conn, self.gm, day(self.conn, self.ids),
                                services.parse_manual_day(
                                    "101 co\n999 stayover\n103 full dnd"))
        self.assertEqual(res["unknown"], ["999"])
        b = {r["number"]: r for r in services.day_board(
            self.conn, self.gm, day(self.conn, self.ids))}
        self.assertEqual(b["103"]["kind"], "stayover_full")
        self.assertEqual(b["103"]["dnd"], 1)

    def test_reimport_never_overwrites_started_work(self):
        hks = self.a("hks")
        services.start_clean(self.conn, hks, self.board["101"]["id"])
        services.load_day(self.conn, self.gm, day(self.conn, self.ids),
                          [("101", "stayover", {})], replace=True)
        row = self.conn.execute("SELECT kind, status FROM day_rooms WHERE "
                                "id=?", (self.board["101"]["id"],)).fetchone()
        self.assertEqual((row["kind"], row["status"]),
                         ("checkout", "in_progress"))

    def test_hotel_local_day_not_utc(self):
        # 23:30 in Edmonton is already the next day in UTC.
        local = datetime(2026, 12, 7, 23, 30,
                         tzinfo=clock.tz("America/Edmonton"))
        clock.set_now(local)
        self.assertEqual(clock.hotel_today(self.conn, self.ids["hotel"]),
                         "2026-12-07")
        self.assertEqual(clock.now_utc().date().isoformat(), "2026-12-08")

    # ----------------------------------------------- state machine
    def test_cleaning_state_machine(self):
        hks, checker = self.a("hks"), self.a("checker")
        dr = self.board["102"]["id"]
        with self.assertRaises(ValueError):
            services.finish_clean(self.conn, hks, dr)
        with self.assertRaises(ValueError):
            services.check_room(self.conn, checker, dr)
        services.start_clean(self.conn, hks, dr)
        with self.assertRaises(ValueError):
            services.start_clean(self.conn, hks, dr)
        services.finish_clean(self.conn, hks, dr)
        with self.assertRaises(ValueError):          # photo required
            services.check_room(self.conn, checker, dr, passed=False)
        services.add_inspection_photo(self.conn, checker, dr, "i.jpg",
                                      "image/jpeg")
        services.check_room(self.conn, checker, dr, passed=False)
        row = self.conn.execute("SELECT status, returned_count FROM "
                                "day_rooms WHERE id=?", (dr,)).fetchone()
        self.assertEqual((row[0], row[1]), ("pending", 1))
        services.start_clean(self.conn, hks, dr)
        services.finish_clean(self.conn, hks, dr)
        with self.assertRaises(ValueError):    # the old photo is not enough
            services.check_room(self.conn, checker, dr)
        services.add_inspection_photo(self.conn, checker, dr, "j.jpg",
                                      "image/jpeg")
        services.check_room(self.conn, checker, dr)
        sessions = self.conn.execute("SELECT COUNT(*) FROM cleaning_sessions "
                                     "WHERE day_room_id=?", (dr,)).fetchone()
        self.assertEqual(sessions[0], 2)   # re-clean kept, not overwritten

    def test_rights_on_cleaning(self):
        for key in ("ivanov", "checker", "gss", "fos"):
            with self.assertRaises(PermissionError, msg=key):
                services.start_clean(self.conn, self.a(key),
                                     self.board["105"]["id"])

    def test_dnd_blocks_start(self):
        services.set_room_flag(self.conn, self.a("fos"),
                               self.board["105"]["id"], "dnd", True)
        with self.assertRaises(ValueError):
            services.start_clean(self.conn, self.a("hks"),
                                 self.board["105"]["id"])

    def test_assign_only_housekeepers_of_the_hotel(self):
        with self.assertRaises(ValueError):
            services.assign_room(self.conn, self.a("hks"),
                                 self.board["101"]["id"], self.ids["fom"])
        with self.assertRaises(LookupError):
            services.assign_room(self.conn, self.a("hks"),
                                 self.board["101"]["id"], self.ids["gm_b"])
        services.assign_room(self.conn, self.a("hks"),
                             self.board["101"]["id"], self.ids["maria"])

    # ---------------------------------------------------- role rules
    def test_role_matrix_owner_decisions(self):
        self.assertTrue(roles.has_cap("GM", "staff.manage"))
        for r in ("AGM", "OM"):
            self.assertFalse(roles.has_cap(r, "staff.manage"), r)
            self.assertTrue(roles.has_cap(r, "stats.person"), r)
            self.assertTrue(roles.has_cap(r, "payroll.view"), r)
        self.assertFalse(roles.has_cap("RDM", "stats.person"))
        self.assertFalse(roles.has_cap("RDM", "settings.view"))
        self.assertTrue(roles.has_cap("RDM", "stats.view"))
        for cap in ("staff.view", "settings.view", "stats.view",
                    "reports.manage_templates"):
            self.assertFalse(roles.has_cap("FOM", cap), cap)
        for r in ("GM", "AGM", "OM", "RDM", "FOM", "EHK", "FOS", "GSM",
                  "GSS", "MAINTENANCE"):
            self.assertTrue(roles.sees_timers(r), r)
        for r in ("HKS", "CHECKER", "HOUSEKEEPER"):
            self.assertFalse(roles.sees_timers(r), r)
        self.assertTrue(roles.has_cap("GSM", "daylog.view"))
        self.assertTrue(roles.has_cap("GSS", "daylog.view"))
        self.assertEqual(roles.caps_for("HOUSEKEEPER"), {"hk.work"})
        self.assertTrue(roles.has_cap("OPERATOR", "platform.view_hotels"))
        self.assertNotIn("SYSADMIN", roles.ROLES)

    def test_vacation_goes_to_nearest_enabled_step(self):
        owner = acct(self.conn, self.ids["owner"])
        hid = self.ids["hotel"]
        for role in ("AGM", "OM", "RDM"):
            services.set_hotel_role_enabled(self.conn, owner, hid, role,
                                            False)
        fom = self.a("fom")
        self.assertNotIn("stats.view", services.effective_caps(self.conn,
                                                               fom))
        today = day(self.conn, self.ids)
        services.create_vacation(self.conn, self.gm, today, today)
        caps = services.effective_caps(self.conn, fom)
        self.assertIn("stats.view", caps)
        self.assertIn("payroll.view", caps)
        self.assertNotIn("staff.manage", caps)
        services.set_hotel_role_enabled(self.conn, owner, hid, "RDM", True)
        self.assertNotIn("stats.view", services.effective_caps(self.conn,
                                                               fom))
        self.assertIn("stats.person", services.effective_caps(
            self.conn, self.a("rdm")))
        with self.assertRaises(ValueError):
            services.create_vacation(self.conn, self.gm, "2027-01-01",
                                     "2027-04-01")

    def test_only_gm_manages_staff_and_not_himself(self):
        with self.assertRaises(PermissionError):
            services.create_staff(self.conn, self.a("agm"), full_name="X",
                                  role="FOM", email="x@test.example",
                                  password="Some-Pass-2026x")
        with self.assertRaises(ValueError):
            services.set_staff_active(self.conn, self.gm, self.ids["gm"],
                                      False)
        with self.assertRaises(ValueError):      # no e-mail, no login
            services.create_staff(self.conn, self.gm, full_name="Lena",
                                  role="HOUSEKEEPER", password="Lena-Pass-2026")
        hk = services.create_staff(self.conn, self.gm, full_name="Lena",
                                   role="HOUSEKEEPER", username="Lena.K",
                                   password="Lena-Pass-2026")
        row = self.conn.execute("SELECT email, username, password_hash, "
                                "must_change_password FROM accounts WHERE "
                                "id=?", (hk,)).fetchone()
        self.assertEqual((row[0], row[1], row[3]), (None, "lena.k", 1))
        self.assertTrue(row[2])

    # --------------------------------------------------- spot checks
    def test_spot_checks_fire_pick_ready_room_and_go_missed(self):
        hid = self.ids["hotel"]
        self.conn.execute("UPDATE hotels SET spot_checks_per_day=2, "
                          "spot_window_start='00:00', spot_window_end='00:02' "
                          "WHERE id=?", (hid,))
        self.conn.commit()
        hks = self.a("hks")
        dr = self.board["101"]["id"]
        services.start_clean(self.conn, hks, dr)
        services.finish_clean(self.conn, hks, dr)
        today = day(self.conn, self.ids)
        later = datetime.fromisoformat(today + "T12:00:00").replace(
            tzinfo=clock.tz("America/Edmonton"))
        created = services.run_spot_check_triggers(self.conn, hid, later)
        self.assertEqual(len(created), 2)
        tasks = self.conn.execute("SELECT * FROM spot_check_tasks WHERE "
                                  "hotel_id=?", (hid,)).fetchall()
        self.assertEqual(sum(1 for t in tasks if t["room_id"]), 1)
        services.close_day_spot_checks(self.conn, hid, today)
        missed = services.missed_spot_checks(self.conn, self.gm, today)
        self.assertEqual(len(missed), 2)
        items = services.handover_open_items(self.conn, self.gm, today)
        self.assertEqual(len(items["missed_checks"]), 2)

    def test_spot_check_needs_photo(self):
        hid = self.ids["hotel"]
        checker = self.a("checker")
        hks = self.a("hks")
        dr = self.board["101"]["id"]
        services.start_clean(self.conn, hks, dr)
        services.finish_clean(self.conn, hks, dr)
        cur = self.conn.execute(
            "INSERT INTO spot_check_tasks(hotel_id, date, trigger_at, "
            "room_id, status) VALUES (?,?,?,?, 'pending')",
            (hid, day(self.conn, self.ids), clock.iso(),
             self.board["101"]["room_id"]))
        with self.assertRaises(ValueError):
            services.complete_spot_check(self.conn, checker, cur.lastrowid,
                                         None, "image/jpeg")
        services.complete_spot_check(self.conn, checker, cur.lastrowid,
                                     "x.jpg", "image/jpeg")

    # ----------------------------------------------------- standards
    def test_new_standard_changes_the_numbers(self):
        hid = self.ids["hotel"]
        services.add_standard(self.conn, self.gm, "Check-out", 30,
                              "checkout")
        self.assertEqual(services.standard_minutes(self.conn, hid,
                                                   "checkout"), 30)
        services.add_standard(self.conn, self.gm, "Check-out, new", 25,
                              "checkout")
        self.assertEqual(services.standard_minutes(self.conn, hid,
                                                   "checkout"), 25)
        services.add_standard(self.conn, self.gm, "West Wing", 60,
                              "checkout", "West Wing")
        self.assertEqual(services.standard_minutes(
            self.conn, hid, "checkout", "West Wing"), 60)
        self.assertEqual(services.standard_minutes(
            self.conn, hid, "checkout", "Main"), 25)

    # ------------------------------------------------- tickets / OOO
    def test_triage_ooo_takes_room_out_until_closed(self):
        room_id = self.board["104"]["room_id"]
        fom, ivanov, petrov = self.a("fom"), self.a("ivanov"), self.a(
            "petrov")
        tid = services.create_ticket(self.conn, fom, "No heating", "",
                                     "urgent", room_id)
        services.triage_ticket(self.conn, fom, tid, "ooo")
        self.assertEqual(self.conn.execute(
            "SELECT out_of_order FROM rooms WHERE id=?",
            (room_id,)).fetchone()[0], 1)
        services.assign_ticket(self.conn, fom, tid, self.ids["ivanov"])
        with self.assertRaises(PermissionError):
            services.work_ticket(self.conn, petrov, tid, "closed")
        self.assertEqual(len(services.list_tickets(self.conn, petrov)), 0)
        services.work_ticket(self.conn, ivanov, tid, "in_progress")
        services.work_ticket(self.conn, ivanov, tid, "closed")
        with self.assertRaises(ValueError):
            services.work_ticket(self.conn, ivanov, tid, "closed")
        self.assertEqual(self.conn.execute(
            "SELECT out_of_order FROM rooms WHERE id=?",
            (room_id,)).fetchone()[0], 0)

    def test_soft_delete_keeps_record(self):
        tid = services.create_ticket(self.conn, self.gm, "x")
        services.delete_ticket(self.conn, self.gm, tid)
        row = self.conn.execute("SELECT deleted_at FROM tickets WHERE id=?",
                                (tid,)).fetchone()
        self.assertTrue(row[0])
        self.assertEqual(services.list_tickets(self.conn, self.gm), [])

    # ---------------------------------------------- planned maintenance
    def test_pm_creates_ticket_and_close_moves_due_date(self):
        aid = modules.add_asset(self.conn, self.a("ivanov"), "Boiler")
        sid = modules.add_schedule(self.conn, self.a("ivanov"), aid,
                                   "Service", 30)
        self.assertEqual(modules.generate_due_tickets(
            self.conn, self.ids["hotel"]), 1)
        self.assertEqual(modules.generate_due_tickets(
            self.conn, self.ids["hotel"]), 0)
        tid = self.conn.execute("SELECT open_ticket_id FROM pm_schedules "
                                "WHERE id=?", (sid,)).fetchone()[0]
        services.work_ticket(self.conn, self.a("fom"), tid, "closed")
        row = self.conn.execute("SELECT next_due, open_ticket_id FROM "
                                "pm_schedules WHERE id=?", (sid,)).fetchone()
        today = day(self.conn, self.ids)
        self.assertIsNone(row[1])
        self.assertGreater(row[0], today)

    # ------------------------------------------------------- reports
    def test_report_learn_generate_send_pyramid(self):
        sample = xlsxio.write_rows([["Housekeeping weekly"],
                                    ["Rooms cleaned", 12],
                                    ["Average clean time", 28],
                                    ["Coffee cups", 3]])
        tid = reports.create_template(self.conn, self.gm, "Weekly",
                                      "weekly.xlsx", sample)
        layout = json.loads(self.conn.execute(
            "SELECT layout FROM report_templates WHERE id=?",
            (tid,)).fetchone()[0])
        metrics = {r["label"]: r["metric"] for r in layout}
        self.assertEqual(metrics["Rooms cleaned"], "cleans_total")
        self.assertEqual(metrics["Average clean time"], "avg_clean_minutes")
        self.assertEqual(metrics["Coffee cups"], "")
        ehk = self.a("ehk")
        with self.assertRaises(PermissionError):
            reports.generate(self.conn, ehk, tid, "2026-01-01", "2026-01-31",
                             self.ids["_tmp"])
        reports.assign_template(self.conn, self.gm, tid, "EHK")
        run = reports.generate(self.conn, ehk, tid, "2026-01-01",
                               "2026-01-31", self.ids["_tmp"])
        data = json.loads(self.conn.execute(
            "SELECT data FROM report_runs WHERE id=?", (run,)).fetchone()[0])
        self.assertEqual(data[-1]["value"], reports.NO_DATA)
        self.assertEqual(reports.send(self.conn, ehk, run), ["RDM"])
        owner = acct(self.conn, self.ids["owner"])
        services.set_hotel_role_enabled(self.conn, owner, self.ids["hotel"],
                                        "RDM", False)
        self.assertEqual(reports.recipients(self.conn, ehk), ["AGM"])
        stored = self.conn.execute(
            "SELECT stored_name FROM report_runs WHERE id=?",
            (run,)).fetchone()[0]
        with open(os.path.join(self.ids["_tmp"], stored), "rb") as fh:
            rows = xlsxio.read_rows(fh.read())
        # the hotel's own file comes back, filled in place (13.12)
        self.assertEqual(rows[0][0], "Housekeeping weekly")
        self.assertEqual(rows[3], ["Coffee cups", ""])  # no data: blank
        fom = self.a("fom")
        with self.assertRaises(LookupError):
            reports.get_run_for_download(self.conn, fom, run)
        self.assertEqual(reports.get_run_for_download(
            self.conn, self.gm, run)["id"], run)

    # ------------------------------------------------------ supplies
    def test_stock_never_negative_and_below_par(self):
        ehk = self.a("ehk")
        iid = services.add_supply_item(self.conn, ehk, "Towels", "pcs", 10,
                                       stock=3)
        with self.assertRaises(ValueError):
            services.move_stock(self.conn, ehk, iid, -5, "use")
        services.move_stock(self.conn, ehk, iid, 20, "restock")
        with self.assertRaises(PermissionError):
            services.move_stock(self.conn, self.a("hks"), iid, -1, "use")

    # ------------------------------------------------------- statistics
    def test_stats_count_sessions_and_tickets_by_close_date(self):
        hks, checker = self.a("hks"), self.a("checker")
        services.assign_room(self.conn, hks, self.board["101"]["id"],
                             self.ids["maria"])
        services.start_clean(self.conn, hks, self.board["101"]["id"])
        services.finish_clean(self.conn, hks, self.board["101"]["id"])
        services.add_inspection_photo(self.conn, checker,
                                      self.board["101"]["id"], "k.jpg",
                                      "image/jpeg")
        services.check_room(self.conn, checker, self.board["101"]["id"])
        today = day(self.conn, self.ids)
        v = stats.metric_values(self.conn, self.ids["hotel"], today, today)
        self.assertEqual(v["cleans_total"], 1)
        self.assertEqual(v["cleaning_sessions"], 1)
        people = stats.per_person(self.conn, self.ids["hotel"], today, today)
        self.assertEqual(people[0]["name"], "Maria")

    # ------------------------------------------------------ payroll
    def test_payroll_hours_times_rate(self):
        services.update_staff_details(self.conn, self.gm, self.ids["fom"],
                                      hourly_rate=20)
        today = day(self.conn, self.ids)
        payroll.add_shift(self.conn, self.gm, self.ids["fom"], today,
                          "07:00", "15:30", 30)
        lines, people = payroll.timesheet(self.conn, self.gm, today, today)
        self.assertEqual(people[0]["hours"], 8.0)
        self.assertEqual(people[0]["pay"], 160.0)
        with self.assertRaises(PermissionError):
            payroll.timesheet(self.conn, self.a("rdm"), today, today)

    # ------------------------------------------------------------ PMS
    def test_hotelkey_profile_maps_export(self):
        csv_data = (b"Room,Room Type,Reservation Status,Front Desk Status,"
                    b"DND\n101,KING,Departure,Occupied,No\n102,QQ,Stayover,"
                    b"Occupied,Yes\n103,KING,Arrival,Vacant,No\n104,KING,"
                    b"Out of Order,Vacant,No\n105,KING,Mystery,Vacant,No\n")
        prof = pms.profile_of(None)
        preview = pms.preview(csv_data, "csv", prof)
        self.assertEqual(preview["mapped"], 3)
        self.assertEqual(len(preview["problems"]), 1)
        status, detail = pms.import_data(self.conn, self.ids["hotel"],
                                         csv_data, "csv", prof, "upload")
        self.assertEqual(status, "ok")
        b = {r["number"]: r for r in services.day_board(
            self.conn, self.gm, day(self.conn, self.ids))}
        self.assertEqual(b["102"]["dnd"], 1)
        self.assertEqual(b["102"]["occupied"], 1)

    def test_pms_folder_cannot_escape_drop_dir(self):
        os.environ["BB_PMS_DROP_DIR"] = self.ids["_tmp"]
        owner = acct(self.conn, self.ids["owner"])
        with self.assertRaises(ValueError):
            pms.save_connection(self.conn, owner, self.ids["hotel"],
                                system="HotelKey", source="folder",
                                location="../../etc", secret="", fmt="csv",
                                interval_minutes=60, active=True, profile={})
        with self.assertRaises(PermissionError):
            pms.save_connection(self.conn, self.a("fom"), self.ids["hotel"],
                                system="HotelKey", source="upload",
                                location="", secret="", fmt="csv",
                                interval_minutes=60, active=True, profile={})

    def test_xlsx_reader_refuses_zip_bomb(self):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("xl/worksheets/sheet1.xml", "0" * (30 * 1024 * 1024))
        with self.assertRaises(ValueError):
            xlsxio.read_rows(buf.getvalue())


if __name__ == "__main__":
    unittest.main()
