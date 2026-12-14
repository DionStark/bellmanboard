"""Automatic daily reports (owner, 10.12): the day builds itself.

Numbers are checked on data written by hand, so every figure here is
known before the builder runs: states at the end of the period,
averages over measured rows with their n, no data as None.  Then the
pyramid (default, a disabled step, the hotel's own lines, the
vacation deputy), the reader cut (no time for the Housekeeping
Supervisor anywhere, a technician's own tickets), the triggers
(audit, fallback, audit after fallback, catch-up), templates that
fill themselves, the history backfill, the archive past 200, the
phone, and the 19/20 -> 21 migrations.
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import date as date_cls, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import (PASSWORD, Client, acct, make_fixture,  # noqa: E402
                     start_server)

from bellmanboard import (auth, clock, dailyreports, db, reports,  # noqa
                          services, stats, xlsxio)

DAY = "2026-12-07"          # yesterday: the fixture clock is 8 Dec


class DailyReportsTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.hid = self.ids["hotel"]
        for key, role in (("auditor", "NIGHT_AUDITOR"),
                          ("keeper", "STOREKEEPER")):
            self.ids[key] = auth.create_account(
                self.conn, email="%s@test.example" % key,
                full_name=key.title(), role=role, password=PASSWORD,
                hotel_id=self.hid)
        self.rooms = {r["number"]: r["id"] for r in self.conn.execute(
            "SELECT id, number FROM rooms WHERE hotel_id=?", (self.hid,))}
        self.server, self.port = start_server(self.ids["_db"])
        self.storage = self.server.app.storage_dir

    def tearDown(self):
        clock.set_now(None)
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    # ---------------------------------------------------------- helpers
    def a(self, key):
        return acct(self.conn, self.ids[key])

    def at(self, day, hm):
        """A hotel-local moment as the UTC stamp the database stores."""
        return services._local_hm_to_utc(self.conn, self.hid, day, hm)

    def set_local(self, day, hm):
        clock.set_now(datetime.fromisoformat(self.at(day, hm)))

    def hotel_from(self, day, backfilled=True):
        self.conn.execute(
            "UPDATE hotels SET created_at=?, reports_backfilled_at=? "
            "WHERE id=?", (self.at(day, "10:00"),
                           "2026-01-01" if backfilled else "", self.hid))
        self.conn.commit()

    def day_room(self, number, kind, status, day=DAY, **kw):
        cols = {"hotel_id": self.hid, "room_id": self.rooms[number],
                "date": day, "kind": kind, "status": status}
        cols.update(kw)
        cur = self.conn.execute(
            "INSERT INTO day_rooms(%s) VALUES (%s)"
            % (", ".join(cols), ", ".join("?" * len(cols))),
            tuple(cols.values()))
        return cur.lastrowid

    def session(self, day_room_id, who, day, start, end):
        self.conn.execute(
            "INSERT INTO cleaning_sessions(hotel_id, day_room_id, "
            "cleaner_id, recorded_by, started_at, finished_at) "
            "VALUES (?,?,?,?,?,?)",
            (self.hid, day_room_id, self.ids[who], self.ids[who],
             self.at(day, start), self.at(day, end)))

    def log(self, who, action, day=DAY, n=1):
        for _i in range(n):
            self.conn.execute(
                "INSERT INTO day_log(hotel_id, date, at, actor_id, "
                "action) VALUES (?,?,?,?,?)",
                (self.hid, day, self.at(day, "12:00"), self.ids[who],
                 action))

    def ticket(self, title, created, **kw):
        cols = {"hotel_id": self.hid, "title": title,
                "created_by": self.ids["gm"], "created_at": created}
        cols.update(kw)
        cur = self.conn.execute(
            "INSERT INTO tickets(%s) VALUES (%s)"
            % (", ".join(cols), ", ".join("?" * len(cols))),
            tuple(cols.values()))
        return cur.lastrowid

    def audit(self, day, closed_at=None, note="", marks=()):
        items = []
        for i, name in enumerate(("Arrivals", "Cash", "Round")):
            row = self.conn.execute(
                "SELECT id FROM night_audit_items WHERE hotel_id=? AND "
                "name=?", (self.hid, name)).fetchone()
            if row:
                items.append(row[0])
            else:
                items.append(self.conn.execute(
                    "INSERT INTO night_audit_items(hotel_id, name, "
                    "position) VALUES (?,?,?)",
                    (self.hid, name, i)).lastrowid)
        aid = self.conn.execute(
            "INSERT INTO night_audits(hotel_id, business_date, "
            "started_by, started_at, closed_by, closed_at, note) "
            "VALUES (?,?,?,?,?,?,?)",
            (self.hid, day, self.ids["auditor"], self.at(day, "23:00"),
             self.ids["auditor"] if closed_at else None, closed_at,
             note)).lastrowid
        for item_id, state, mnote in marks:
            self.conn.execute(
                "INSERT INTO night_audit_marks(hotel_id, audit_id, "
                "item_id, state, note, marked_by, marked_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (self.hid, aid, items[item_id], state, mnote,
                 self.ids["auditor"], self.at(day, "23:30")))
        self.conn.commit()
        return aid, items

    def run_row(self, department, day=DAY):
        return self.conn.execute(
            "SELECT * FROM report_runs WHERE hotel_id=? AND slot_key=?",
            (self.hid, "std:daily:%s:%s" % (department, day))).fetchone()

    def data(self, department, day=DAY):
        return json.loads(self.run_row(department, day)["data"])

    @staticmethod
    def kpi(data, key):
        return next(k for k in data["kpis"] if k["key"] == key)

    def value(self, department, key, day=DAY):
        return self.kpi(self.data(department, day), key)["value"]

    def build(self, day=DAY, **kw):
        self.conn.commit()
        return dailyreports.build_day(self.conn, self.hid, day,
                                      self.storage, **kw)

    # ---------------------------------------------------------- numbers
    def test_department_numbers_on_hand_written_data(self):
        ids = self.ids
        r101 = self.day_room("101", "checkout", "done",
                             assignee_id=ids["maria"],
                             checked_by=ids["checker"],
                             inspect_required=1)
        r102 = self.day_room("102", "checkout", "awaiting_check",
                             assignee_id=ids["maria"], returned_count=1,
                             inspect_required=1)
        self.day_room("103", "stayover", "pending", dnd=1)
        self.day_room("104", "arrival", "in_progress",
                      assignee_id=ids["anna"])
        self.day_room("105", "vacant_clean", "done")
        r106 = self.day_room("106", "stayover_full", "done",
                             assignee_id=ids["anna"],
                             checked_by=ids["checker"],
                             inspect_required=1)
        self.session(r101, "maria", DAY, "09:00", "09:30")   # 30
        self.session(r102, "maria", DAY, "10:00", "10:20")   # 20
        self.session(r106, "anna", DAY, "11:00", "11:40")    # 40
        self.log("maria", "guests_in", n=2)
        self.log("checker", "room_checked", n=2)
        self.log("checker", "room_returned")
        for dr, phase in ((r101, "before"), (r102, "before"),
                          (r101, "after"), (r101, "inspection")):
            self.conn.execute(
                "INSERT INTO clean_photos(hotel_id, day_room_id, phase, "
                "stored_name, uploaded_by, uploaded_at) "
                "VALUES (?,?,?,?,?,?)",
                (self.hid, dr, phase, "p.jpg", ids["maria"],
                 self.at(DAY, "09:00")))
        self.conn.execute(
            "INSERT INTO laundry_records(hotel_id, date, performer_id, "
            "loads, minutes) VALUES (?,?,?,?,?)",
            (self.hid, DAY, ids["maria"], 5, 60))
        for zone, mins in (("Lobby", 30), ("Gym", 15)):
            self.conn.execute(
                "INSERT INTO public_area_records(hotel_id, date, zone, "
                "performer_id, minutes) VALUES (?,?,?,?,?)",
                (self.hid, DAY, zone, ids["anna"], mins))
        for who in ("maria", "anna"):
            self.conn.execute(
                "INSERT INTO shifts(hotel_id, account_id, date, "
                "started_at) VALUES (?,?,?,?)",
                (self.hid, ids[who], DAY, self.at(DAY, "08:00")))
        for state, who in (("done", ids["checker"]), ("missed", None),
                           ("pending", None)):
            self.conn.execute(
                "INSERT INTO spot_check_tasks(hotel_id, date, "
                "trigger_at, room_id, status, completed_by) "
                "VALUES (?,?,?,?,?,?)",
                (self.hid, DAY, self.at(DAY, "12:00"), self.rooms["101"],
                 state, who))
        # tickets: one closed after a day, one urgent taken in 2 h, one
        # free planned one, one out-of-order from before
        self.ticket("Tap", self.at("2026-12-06", "08:00"),
                    status="closed", assignee_id=ids["ivanov"],
                    taken_at=self.at("2026-12-06", "09:00"),
                    closed_at=self.at(DAY, "08:00"),
                    closed_by=ids["ivanov"], room_id=self.rooms["101"])
        self.ticket("Heater", self.at(DAY, "08:00"), urgency="urgent",
                    assignee_id=ids["petrov"],
                    taken_at=self.at(DAY, "10:00"),
                    started_at=self.at(DAY, "10:05"))
        self.ticket("Filters", self.at(DAY, "09:00"), source="pm",
                    triage="deferred")
        self.ticket("Flood", self.at("2026-12-05", "08:00"),
                    triage="ooo", assignee_id=ids["ivanov"],
                    started_at=self.at("2026-12-05", "09:00"),
                    room_id=self.rooms["103"])
        self.conn.execute(
            "INSERT INTO room_ooo_periods(hotel_id, room_id, started_at) "
            "VALUES (?,?,?)", (self.hid, self.rooms["103"],
                               self.at("2026-12-05", "08:00")))
        self.conn.execute(
            "INSERT INTO room_ooo_periods(hotel_id, room_id, started_at, "
            "ended_at) VALUES (?,?,?,?)",
            (self.hid, self.rooms["102"], self.at(DAY, "07:00"),
             self.at(DAY, "19:00")))
        # guest requests: done in time, open overdue, old and free,
        # done late
        def greq(text, created, **kw):
            cols = {"hotel_id": self.hid, "text": text,
                    "created_by": ids["fos"], "created_at": created}
            cols.update(kw)
            self.conn.execute(
                "INSERT INTO guest_requests(%s) VALUES (%s)"
                % (", ".join(cols), ", ".join("?" * len(cols))),
                tuple(cols.values()))
        greq("Towels", self.at(DAY, "09:00"), team="housekeeping",
             due_at=self.at(DAY, "09:20"), done_at=self.at(DAY, "09:10"),
             status="done")
        greq("Taxi", self.at(DAY, "09:30"), team="frontdesk",
             due_at=self.at(DAY, "10:00"), assignee_id=ids["fos"])
        greq("Pillow", self.at("2026-12-06", "09:00"))
        greq("Ice", self.at(DAY, "08:00"), team="frontdesk",
             due_at=self.at(DAY, "09:00"), done_at=self.at(DAY, "11:00"),
             status="done")
        for sev in ("high", "low"):
            self.conn.execute(
                "INSERT INTO incidents(hotel_id, occurred_at, severity, "
                "description, reported_by) VALUES (?,?,?,?,?)",
                (self.hid, self.at(DAY, "13:00"), sev, sev + " thing",
                 ids["fos"]))
        self.conn.execute(
            "INSERT INTO lost_found(hotel_id, description, created_by, "
            "created_at) VALUES (?,?,?,?)",
            (self.hid, "Scarf", ids["fos"], self.at(DAY, "14:00")))
        route = self.conn.execute(
            "INSERT INTO round_routes(hotel_id, name, checkpoints) "
            "VALUES (?,?,?)", (self.hid, "Night", '["a","b","c"]')
        ).lastrowid
        self.conn.execute(
            "INSERT INTO round_runs(hotel_id, route_id, performed_by, "
            "performed_at, results) VALUES (?,?,?,?,?)",
            (self.hid, route, ids["auditor"], self.at(DAY, "22:00"),
             json.dumps({"a": "issue", "b": "ok", "c": "issue"})))
        # stock: towels below par, soap restocked only the NEXT day, so
        # at the end of the 7th it was below par too
        towels = self.conn.execute(
            "INSERT INTO supply_items(hotel_id, name, unit, par_level, "
            "stock) VALUES (?,?,?,?,?)",
            (self.hid, "Towels", "pcs", 10, 3)).lastrowid
        soap = self.conn.execute(
            "INSERT INTO supply_items(hotel_id, name, unit, par_level, "
            "stock) VALUES (?,?,?,?,?)",
            (self.hid, "Soap", "pcs", 5, 20)).lastrowid
        for item, delta, reason, day in (
                (towels, -4, "use", DAY), (towels, -1, "issue", DAY),
                (towels, -1, "count", DAY), (soap, -2, "use", DAY),
                (soap, 18, "restock", "2026-12-08")):
            self.conn.execute(
                "INSERT INTO supply_movements(hotel_id, item_id, delta, "
                "reason, actor_id, at) VALUES (?,?,?,?,?,?)",
                (self.hid, item, delta, reason, ids["keeper"],
                 self.at(day, "10:00")))
        for status, created, sent, received in (
                ("sent", DAY, DAY, None),
                ("received", "2026-12-05", "2026-12-05", DAY),
                ("draft", "2026-12-06", None, None)):
            self.conn.execute(
                "INSERT INTO supply_orders(hotel_id, status, created_by, "
                "created_at, sent_at, received_at) VALUES (?,?,?,?,?,?)",
                (self.hid, status, ids["keeper"], self.at(created, "09:00"),
                 self.at(sent, "10:00") if sent else None,
                 self.at(received, "11:00") if received else None))
        self.conn.execute(
            "INSERT INTO supply_requests(hotel_id, text, created_by, "
            "created_at) VALUES (?,?,?,?)",
            (self.hid, "More towels", ids["hks"], self.at(DAY, "09:00")))
        self.conn.execute(
            "INSERT INTO supply_requests(hotel_id, text, status, "
            "created_by, created_at, done_at) VALUES (?,?,?,?,?,?)",
            (self.hid, "Soap", "done", ids["hks"],
             self.at("2026-12-06", "09:00"), self.at(DAY, "12:00")))
        self.conn.execute(
            "INSERT INTO stock_counts(hotel_id, started_by, started_at, "
            "closed_at) VALUES (?,?,?,?)",
            (self.hid, ids["keeper"], self.at(DAY, "15:00"),
             self.at(DAY, "16:00")))
        self.audit(DAY, closed_at=self.at("2026-12-08", "02:00"),
                   note="Quiet night",
                   marks=((0, "done", ""), (1, "issue", "Cash short 20"),
                          (2, "skipped", "")))
        # a point added to the checklist later was never unmarked
        self.conn.execute(
            "INSERT INTO night_audit_items(hotel_id, name, position) "
            "VALUES (?,?,9)", (self.hid, "New point"))
        self.build()

        hk = self.data("housekeeping")
        for key, want in (("planned", 5), ("cleaned", 3), ("ready", 2),
                          ("awaiting_check", 1), ("in_progress", 1),
                          ("pending", 1), ("vacant_clean", 1), ("dnd", 1),
                          ("guests_in", 2), ("returned", 1),
                          ("checked", 2), ("photos_before", 2),
                          ("photos_after", 1), ("laundry_loads", 5),
                          ("public_areas", 2), ("hk_shifts", 2),
                          ("avg_clean_minutes", 30.0)):
            self.assertEqual(self.kpi(hk, key)["value"], want, key)
        self.assertEqual(self.kpi(hk, "avg_clean_minutes")["n"], 3)
        self.assertFalse(hk["empty"])
        dnd = next(l for l in hk["lists"] if l["key"] == "dnd_rooms")
        self.assertEqual([r["cells"][1] for r in dnd["rows"]], ["103"])
        self.assertEqual({r["name"] for r in hk["people"]["rows"]},
                         {"Maria", "Anna"})

        fo = self.data("front_office")
        for key, want in (("arrivals", 1), ("checkouts", 2),
                          ("stayovers", 2), ("vacant", 1),
                          ("requests_created", 3), ("requests_done", 2),
                          ("requests_open", 2), ("requests_overdue", 1),
                          ("requests_late", 1),
                          ("requests_unassigned", 1), ("incidents", 2),
                          ("incidents_high", 1), ("incidents_low", 1),
                          ("lost_found", 1), ("rounds", 1),
                          ("round_problems", 2)):
            self.assertEqual(self.kpi(fo, key)["value"], want, key)

        mt = self.data("maintenance")
        for key, want in (("opened", 2), ("closed", 1), ("open_end", 3),
                          ("in_progress", 2), ("unassigned", 1),
                          ("pm_opened", 1), ("deferred", 1),
                          ("urgent", 1), ("ooo_tickets", 1),
                          ("ooo_rooms", 2), ("ooo_rooms_end", 1),
                          ("avg_take_hours", 2.0),
                          ("avg_close_hours", 24.0)):
            self.assertEqual(self.kpi(mt, key)["value"], want, key)
        self.assertEqual(self.kpi(mt, "avg_close_hours")["n"], 1)

        st = self.data("stock")
        for key, want in (("movements", 4), ("below_par", 2),
                          ("orders_created", 1), ("orders_sent", 1),
                          ("orders_received", 1), ("orders_open", 2),
                          ("floor_requests", 1),
                          ("floor_requests_done", 1),
                          ("floor_requests_open", 1),
                          ("stock_counts", 1), ("count_differences", 1)):
            self.assertEqual(self.kpi(st, key)["value"], want, key)
        used = next(l for l in st["lists"] if l["key"] == "used")
        self.assertEqual({r["cells"][0]: r["cells"][1]
                          for r in used["rows"]},
                         {"Soap": 2, "Towels": 5})

        ins = self.data("inspections")
        for key, want in (("inspect_required", 3), ("awaiting", 1),
                          ("passed", 2), ("returned", 1),
                          ("checked_rooms", 3), ("spot_done", 1),
                          ("spot_missed", 2), ("spot_pending", 0),
                          ("photos_inspection", 1)):
            self.assertEqual(self.kpi(ins, key)["value"], want, key)
        self.assertEqual(self.kpi(ins, "first_pass_pct")["value"], 66.7)

        na = self.data("night_audit")
        for key, want in (("closed", 1), ("not_started", 0),
                          ("points_done", 1), ("points_issue", 1),
                          ("points_skipped", 1),
                          ("points_unmarked", 0)):
            self.assertEqual(self.kpi(na, key)["value"], want, key)
        problems = next(l for l in na["lists"] if l["key"] == "problems")
        self.assertEqual(problems["rows"][0]["cells"][2], "Cash short 20")

    def test_empty_day_is_honest_and_still_built(self):
        self.build()
        runs = self.conn.execute(
            "SELECT * FROM report_runs WHERE hotel_id=?",
            (self.hid,)).fetchall()
        self.assertEqual(len(runs), 6)
        for run in runs:
            data = json.loads(run["data"])
            self.assertTrue(data["empty"], run["department"])
        self.assertIsNone(self.value("housekeeping",
                                     "avg_clean_minutes"))

    def test_time_boundary_is_the_hotel_day(self):
        self.ticket("After midnight", self.at("2026-12-08", "01:30"))
        self.ticket("Old, closed later", self.at("2026-12-06", "08:00"),
                    status="closed",
                    closed_at=self.at("2026-12-08", "09:00"))
        for day, hm in ((DAY, "23:30"), ("2026-12-08", "00:30")):
            self.conn.execute(
                "INSERT INTO incidents(hotel_id, occurred_at, "
                "description, reported_by) VALUES (?,?,?,?)",
                (self.hid, self.at(day, hm), "x", self.ids["fos"]))
        self.audit(DAY, closed_at=self.at("2026-12-08", "02:00"),
                   marks=((0, "done", ""), (1, "done", ""),
                          (2, "done", "")))
        self.build()
        # the 01:30 ticket is tomorrow's; the audit closed at 02:00
        # belongs to the business date it closed
        self.assertEqual(self.value("maintenance", "opened"), 0)
        self.assertEqual(self.value("maintenance", "open_end"), 1)
        self.assertEqual(self.value("front_office", "incidents"), 1)
        self.assertEqual(self.value("night_audit", "closed"), 1)
        # the template metrics agree: open at the END, hotel window
        values = stats.metric_values(self.conn, self.hid, DAY, DAY)
        self.assertEqual(values["tickets_open_now"], 1)
        self.assertEqual(values["incidents"], 1)

    # ---------------------------------------------------------- pyramid
    def test_default_pyramid_and_the_rdm(self):
        self.build()
        for dept in dailyreports.DEPARTMENTS:
            roles = {r[0] for r in self.conn.execute(
                "SELECT to_role FROM report_deliveries WHERE run_id=?",
                (self.run_row(dept)["id"],))}
            self.assertTrue({"GM", "AGM", "OM", "RDM"} <= roles, dept)
            self.assertNotIn("HOUSEKEEPER", roles)
        self.assertEqual(len(reports.runs_for(self.conn, self.a("rdm"))),
                         6)              # never an empty archive
        self.assertEqual({r["department"] for r in reports.runs_for(
            self.conn, self.a("hks"))}, {"housekeeping", "inspections"})
        self.assertEqual({r["department"] for r in reports.runs_for(
            self.conn, self.a("keeper"))}, {"stock"})
        self.assertEqual({r["department"] for r in reports.runs_for(
            self.conn, self.a("auditor"))}, {"night_audit"})
        with self.assertRaises(PermissionError):
            reports.runs_for(self.conn, self.a("maria"))

    def test_disabled_step_and_the_hotels_own_lines(self):
        owner = self.a("owner")
        for role in ("EHK", "RDM"):
            services.set_hotel_role_enabled(self.conn, owner, self.hid,
                                            role, False)
        roles = dailyreports.department_audience(self.conn, self.hid,
                                                 "housekeeping")
        self.assertEqual(set(roles), {"HKS", "AGM", "OM", "GM"})
        # the constructor wins over the built-in line
        services.set_hotel_superiors(self.conn, owner, self.hid,
                                     {"HKS": "FOM"})
        roles = dailyreports.department_audience(self.conn, self.hid,
                                                 "housekeeping")
        self.assertIn("FOM", roles)

    def test_vacation_deputy_receives(self):
        owner = self.a("owner")
        for role in ("AGM", "OM", "RDM"):
            services.set_hotel_role_enabled(self.conn, owner, self.hid,
                                            role, False)
        today = clock.hotel_today(self.conn, self.hid)
        services.create_vacation(self.conn, self.a("gm"), today, today)
        self.assertIn("FOM", dailyreports.department_audience(
            self.conn, self.hid, "maintenance"))

    # ------------------------------------------------------- reader cut
    def _timed_day_with_template(self):
        r = self.day_room("101", "checkout", "done",
                          assignee_id=self.ids["maria"])
        self.session(r, "maria", DAY, "09:00", "09:33")
        tid = reports.create_template(
            self.conn, self.a("gm"), "Board", "b.csv",
            b"Rooms cleaned,9\nAverage clean,31\n")
        reports.assign_template(self.conn, self.a("gm"), tid, "HKS")
        self.build()
        return tid

    def test_hks_sees_no_time_anywhere(self):
        tid = self._timed_day_with_template()
        tpl_run = self.conn.execute(
            "SELECT * FROM report_runs WHERE template_id=?",
            (tid,)).fetchone()
        hks = Client(self.port)
        hks.login("hks@test.example")
        for path in ("/m/reports/%d" % self.run_row("housekeeping")["id"],
                     "/reports/run/%d" % self.run_row("housekeeping")["id"],
                     "/m/reports/%d" % tpl_run["id"]):
            st, body, _h, _d = hks.request("GET", path)
            self.assertEqual(st, 200, path)
            self.assertNotIn("Average clean", body, path)
            self.assertNotIn("Within standard", body, path)
        for run_id in (self.run_row("housekeeping")["id"], tpl_run["id"]):
            st, _b, _h, blob = hks.request("GET",
                                           "/reports/file/%d" % run_id)
            self.assertEqual(st, 200)
            text = " ".join(str(c) for row in xlsxio.read_rows(blob)
                            for c in row)
            self.assertNotIn("Average clean", text)
            self.assertNotIn("33", text)
        # the manager above her sees the time, and everybody's lines
        gm = Client(self.port)
        gm.login("gm@test.example")
        st, body, _h, _d = gm.request(
            "GET", "/reports/run/%d" % self.run_row("housekeeping")["id"])
        self.assertIn("Average clean", body)
        mine = reports.visible_data(self.conn, self.a("hks"),
                                    self.run_row("housekeeping"))
        self.assertEqual((mine["people"] or {}).get("rows"), [])
        hers = reports.visible_data(self.conn, self.a("ehk"),
                                    self.run_row("housekeeping"))
        self.assertEqual(len(hers["people"]["rows"]), 1)

    def test_technician_lists_are_his_and_the_free_ones(self):
        self.ticket("Mine", self.at(DAY, "08:00"),
                    assignee_id=self.ids["ivanov"])
        self.ticket("Colleague", self.at(DAY, "08:00"),
                    assignee_id=self.ids["petrov"])
        self.ticket("Free", self.at(DAY, "08:00"))
        self.build()
        data = reports.visible_data(self.conn, self.a("ivanov"),
                                    self.run_row("maintenance"))
        self.assertEqual(self.kpi(data, "open_end")["value"], 3)
        titles = [r["cells"][1] for l in data["lists"]
                  if l["key"] == "open_tickets" for r in l["rows"]]
        self.assertEqual(sorted(titles), ["Free", "Mine"])
        c = Client(self.port)
        c.login("ivanov@test.example")
        st, body, _h, _d = c.request(
            "GET", "/m/reports/%d" % self.run_row("maintenance")["id"])
        self.assertEqual(st, 200)
        self.assertNotIn("Colleague", body)

    def test_other_department_other_hotel_and_housekeeper(self):
        self.build()
        dailyreports.build_day(self.conn, self.ids["hotel_b"], DAY,
                               self.storage)
        foreign = self.conn.execute(
            "SELECT id FROM report_runs WHERE hotel_id=? LIMIT 1",
            (self.ids["hotel_b"],)).fetchone()[0]
        hks = Client(self.port)
        hks.login("hks@test.example")
        self.assertEqual(hks.request(
            "GET", "/m/reports/%d" % self.run_row("maintenance")["id"])[0],
            404)
        self.assertEqual(hks.request("GET",
                                     "/m/reports/%d" % foreign)[0], 404)
        self.assertEqual(hks.request(
            "GET", "/reports/file/%d" % foreign)[0], 404)
        self.assertEqual(hks.request("GET", "/reports/daily")[0], 403)
        hk = Client(self.port)
        hk.login("maria")
        for path in ("/m/reports", "/reports",
                     "/m/reports/%d" % self.run_row("housekeeping")["id"]):
            self.assertEqual(hk.request("GET", path)[0], 403, path)
        st, body, _h, _d = hk.request("GET", "/hk")
        self.assertNotIn("/m/reports", body)

    # ---------------------------------------------------------- triggers
    def test_audit_builds_once_and_the_fallback_time(self):
        self.hotel_from(DAY)
        self.audit(DAY, closed_at=self.at("2026-12-08", "01:30"),
                   marks=((0, "done", ""), (1, "done", ""),
                          (2, "done", "")))
        self.set_local("2026-12-08", "02:00")   # before the fallback
        self.assertEqual(dailyreports.run_due_reports(self.conn,
                                                      self.storage), 1)
        self.assertEqual(self.run_row("housekeeping")["trigger"],
                         "night_audit")
        self.assertEqual(dailyreports.run_due_reports(self.conn,
                                                      self.storage), 0)
        notes = self.conn.execute(
            "SELECT text, link FROM notifications WHERE account_id=?",
            (self.ids["gm"],)).fetchall()
        self.assertEqual(len(notes), 1)         # one digest, six reports
        self.assertEqual(notes[0]["link"], "/m/reports?date=" + DAY)

    def test_fallback_next_morning_then_audit_updates_same_runs(self):
        self.hotel_from(DAY)
        self.set_local("2026-12-08", "05:59")
        self.assertEqual(dailyreports.run_due_reports(self.conn,
                                                      self.storage), 0)
        self.set_local("2026-12-08", "06:01")
        self.assertEqual(dailyreports.run_due_reports(self.conn,
                                                      self.storage), 1)
        before = {r["slot_key"]: r["id"] for r in self.conn.execute(
            "SELECT id, slot_key FROM report_runs WHERE hotel_id=?",
            (self.hid,))}
        self.audit(DAY, closed_at=self.at("2026-12-08", "07:30"),
                   marks=((0, "done", ""), (1, "issue", "Late cash"),
                          (2, "done", "")))
        self.set_local("2026-12-08", "08:00")
        self.assertEqual(dailyreports.run_due_reports(self.conn,
                                                      self.storage), 1)
        after = {r["slot_key"]: r["id"] for r in self.conn.execute(
            "SELECT id, slot_key FROM report_runs WHERE hotel_id=?",
            (self.hid,))}
        self.assertEqual(before, after)         # the same runs
        run = self.run_row("night_audit")
        self.assertEqual((run["trigger"], run["revision"]),
                         ("night_audit", 2))
        self.assertEqual(self.value("night_audit", "points_issue"), 1)
        notes = [r[0] for r in self.conn.execute(
            "SELECT text FROM notifications WHERE account_id=? "
            "ORDER BY id", (self.ids["gm"],))]
        self.assertEqual(len(notes), 2)
        self.assertIn("updated", notes[1])
        # a plain rebuild with no new role disturbs nobody
        dailyreports.rebuild_day(self.conn, self.a("gm"), DAY,
                                 self.storage)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE account_id=?",
            (self.ids["gm"],)).fetchone()[0], 2)

    def test_catchup_a_few_cycles_per_tick(self):
        self.hotel_from("2026-11-20")
        self.set_local("2026-12-08", "12:00")
        first = dailyreports.run_due_reports(self.conn, self.storage)
        self.assertLessEqual(first, 7)
        for _i in range(6):
            dailyreports.run_due_reports(self.conn, self.storage)
        days = self.conn.execute(
            "SELECT COUNT(*) FROM report_days WHERE hotel_id=? AND "
            "status='built'", (self.hid,)).fetchone()[0]
        self.assertEqual(days, 18)              # 20 Nov .. 7 Dec
        self.assertEqual(dailyreports.run_due_reports(self.conn,
                                                      self.storage), 0)

    # --------------------------------------------------------- templates
    def test_assigned_template_fills_itself_without_clicks(self):
        tid = reports.create_template(self.conn, self.a("gm"), "Board",
                                      "b.csv", b"Rooms cleaned,9\n")
        reports.assign_template(self.conn, self.a("gm"), tid, "HKS")
        self.build()                            # no schedule at all
        run = self.conn.execute(
            "SELECT * FROM report_runs WHERE template_id=?",
            (tid,)).fetchone()
        self.assertIsNone(run["generated_by"])
        roles = {r[0] for r in self.conn.execute(
            "SELECT to_role FROM report_deliveries WHERE run_id=?",
            (run["id"],))}
        self.assertTrue({"HKS", "EHK", "RDM", "GM", "AGM", "OM"} <= roles)
        self.assertIn(run["id"], [r["id"] for r in reports.runs_for(
            self.conn, self.a("hks"))])

    def test_weekly_monthly_deactivated_creator_and_manual(self):
        gm = self.a("gm")
        weekly = reports.create_template(self.conn, gm, "Week", "w.csv",
                                         b"Rooms cleaned,9\n")
        reports.assign_template(self.conn, gm, weekly, "HKS")
        reports.set_template_schedule(self.conn, gm, weekly, "weekly")
        monthly = reports.create_template(self.conn, gm, "Month",
                                          "m.csv", b"Rooms cleaned,9\n")
        reports.set_template_schedule(self.conn, gm, monthly, "monthly")
        # the creator is deactivated: the system does not care
        self.conn.execute("UPDATE accounts SET active=0 WHERE id=?",
                          (self.ids["gm"],))
        self.conn.commit()
        self.build("2026-12-06")                # a Sunday
        slots = {r["slot_key"] for r in self.conn.execute(
            "SELECT slot_key FROM report_runs WHERE template_id=?",
            (weekly,))}
        self.assertEqual(slots, {"tpl:daily:%d:2026-12-06" % weekly,
                                 "tpl:weekly:%d:2026-11-30" % weekly})
        self.build("2026-11-30")                # the month's last day
        run = self.conn.execute(
            "SELECT * FROM report_runs WHERE template_id=?",
            (monthly,)).fetchone()
        self.assertEqual((run["period_from"], run["period_to"]),
                         ("2026-11-01", "2026-11-30"))
        # manual Generate and Send live on
        self.conn.execute("UPDATE accounts SET active=1 WHERE id=?",
                          (self.ids["gm"],))
        self.conn.commit()
        hks = self.a("hks")
        manual = reports.generate(self.conn, hks, weekly, "2026-12-01",
                                  "2026-12-07", self.storage)
        self.assertEqual(reports.send(self.conn, hks, manual), ["EHK"])

    def test_old_schedule_run_is_adopted_not_duplicated(self):
        gm = self.a("gm")
        tid = reports.create_template(self.conn, gm, "Old", "o.csv",
                                      b"Rooms cleaned,9\n")
        reports.set_template_schedule(self.conn, gm, tid, "daily")
        old = reports.generate(self.conn, gm, tid, DAY, DAY, self.storage)
        self.conn.execute(
            "UPDATE report_templates SET schedule_slot='2026-12-08' "
            "WHERE id=?", (tid,))
        self.conn.commit()
        self.build()
        runs = self.conn.execute(
            "SELECT * FROM report_runs WHERE template_id=?",
            (tid,)).fetchall()
        self.assertEqual([r["id"] for r in runs], [old])
        self.assertEqual(runs[0]["slot_key"],
                         "tpl:daily:%d:%s" % (tid, DAY))

    def test_manual_standard_period_and_send(self):
        hks = self.a("hks")
        run_id = dailyreports.manual_standard(
            self.conn, hks, "housekeeping", "2026-12-01", DAY)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM report_deliveries WHERE run_id=?",
            (run_id,)).fetchone()[0], 0)
        self.assertEqual(reports.send(self.conn, hks, run_id), ["EHK"])
        with self.assertRaises(PermissionError):
            dailyreports.manual_standard(self.conn, hks, "maintenance",
                                         "2026-12-01", DAY)
        with self.assertRaises(ValueError):
            dailyreports.manual_standard(self.conn, hks, "housekeeping",
                                         "2025-12-01", DAY)
        with self.assertRaises(ValueError):
            dailyreports.manual_standard(self.conn, hks, "housekeeping",
                                         DAY, "2026-12-09")

    # ---------------------------------------------------------- backfill
    def test_backfill_only_days_with_data(self):
        self.hotel_from("2026-10-01", backfilled=False)
        # the normal catch-up window is already built, so only the
        # backfill is under test
        cur = date_cls(2026, 11, 7)
        while cur <= date_cls(2026, 12, 7):
            self.conn.execute(
                "INSERT INTO report_days(hotel_id, date, status, "
                "trigger, built_at) VALUES (?,?,'built','fallback',?)",
                (self.hid, cur.isoformat(), clock.iso()))
            cur += timedelta(days=1)
        r = self.day_room("101", "checkout", "done", day="2026-10-10",
                          assignee_id=self.ids["maria"])
        self.conn.execute(
            "INSERT INTO clean_photos(hotel_id, day_room_id, phase, "
            "stored_name, uploaded_by, uploaded_at) VALUES (?,?,?,?,?,?)",
            (self.hid, r, "after", "p.jpg", self.ids["maria"],
             self.at("2026-10-10", "09:00")))
        self.ticket("Old tap", self.at("2026-10-20", "08:00"))
        tid = reports.create_template(self.conn, self.a("gm"), "Board",
                                      "b.csv", b"Rooms cleaned,9\n")
        reports.assign_template(self.conn, self.a("gm"), tid, "HKS")
        self.conn.execute("UPDATE report_templates SET created_at=? "
                          "WHERE id=?",
                          (self.at("2026-10-15", "10:00"), tid))
        self.conn.commit()
        self.set_local("2026-12-08", "12:00")
        for _i in range(12):
            dailyreports.run_due_reports(self.conn, self.storage)
        built = {r[0] for r in self.conn.execute(
            "SELECT date FROM report_days WHERE hotel_id=? AND "
            "trigger='backfill' AND status='built'", (self.hid,))}
        self.assertEqual(built, {"2026-10-10", "2026-10-20"})
        self.assertTrue(self.conn.execute(
            "SELECT reports_backfilled_at FROM hotels WHERE id=?",
            (self.hid,)).fetchone()[0])
        # no unread pile, one word to the GM contour, photos too old
        self.assertEqual(reports.inbox_count(self.conn, self.a("gm")), 0)
        notes = [r[0] for r in self.conn.execute(
            "SELECT text FROM notifications WHERE account_id=?",
            (self.ids["gm"],))]
        self.assertEqual(len(notes), 1)
        self.assertIn("2 days", notes[0])
        self.assertIsNone(self.kpi(self.data("housekeeping",
                                             "2026-10-10"),
                                   "photos_after")["value"])
        # the template is not backfilled before it existed
        tpl_days = {r[0] for r in self.conn.execute(
            "SELECT period_to FROM report_runs WHERE template_id=?",
            (tid,))}
        self.assertEqual(tpl_days, {"2026-10-20"})
        self.assertEqual(dailyreports.run_due_reports(self.conn,
                                                      self.storage), 0)

    # ----------------------------------------------------------- archive
    def test_archive_past_200_filters_and_read_marks(self):
        other = auth.create_account(
            self.conn, email="hks2@test.example", full_name="Second",
            role="HKS", password=PASSWORD, hotel_id=self.hid)
        base = date_cls(2026, 1, 1)
        for i in range(230):
            day = (base + timedelta(days=i)).isoformat()
            dept = "housekeeping" if i % 2 else "inspections"
            run_id, _c = reports.upsert_run(
                self.conn, self.hid, "", kind="standard",
                period_from=day, period_to=day,
                data={"empty": True, "kpis": [], "lists": [],
                      "people": {}, "notes": []},
                title="R", department=dept, trigger="fallback")
            reports.deliver_run(self.conn, self.hid, run_id, ["HKS"])
        self.conn.commit()
        hks = self.a("hks")
        self.assertEqual(reports.count_runs(self.conn, hks), 230)
        self.assertEqual(len(reports.runs_for(self.conn, hks, limit=25,
                                              offset=225)), 5)
        self.assertEqual(reports.count_runs(
            self.conn, hks, department="housekeeping"), 115)
        self.assertEqual(reports.count_runs(
            self.conn, hks, date="2026-01-01"), 1)
        self.assertEqual(reports.inbox_count(self.conn, hks), 230)
        first = reports.runs_for(self.conn, hks, limit=1)[0]
        reports.mark_read(self.conn, hks, first["id"])
        self.assertEqual(reports.inbox_count(self.conn, hks), 229)
        # read for her only, not for the whole role
        self.assertEqual(reports.inbox_count(
            self.conn, acct(self.conn, other)), 230)
        c = Client(self.port)
        c.login("hks@test.example")
        st, body, _h, _d = c.request("GET", "/reports?page=10")
        self.assertEqual(st, 200)
        self.assertIn("Page 10 of 10", body)

    def test_phone_and_the_night_auditor(self):
        self.audit(DAY, closed_at=self.at("2026-12-08", "02:00"),
                   marks=((0, "done", ""), (1, "done", ""),
                          (2, "done", "")))
        self.build()
        c = Client(self.port)
        c.login("auditor@test.example")
        st, body, _h, _d = c.request("GET", "/m/audit")
        self.assertEqual(st, 200)
        self.assertIn("All sections", body)     # his home, not a trap
        st, body, _h, _d = c.request("GET", "/m")
        self.assertIn("/m/reports", body)
        st, body, _h, _d = c.request("GET", "/m/reports?date=" + DAY)
        self.assertEqual(st, 200)
        self.assertIn("Night audit report", body)
        self.assertNotIn("Housekeeping report", body)
        st, body, _h, _d = c.request(
            "GET", "/m/reports/%d" % self.run_row("night_audit")["id"])
        self.assertEqual(st, 200)
        self.assertIn("Audits closed", body)
        self.assertEqual(reports.inbox_count(self.conn,
                                             self.a("auditor")), 0)
        # the storekeeper's desktop is the archive too
        k = Client(self.port)
        k.login("keeper@test.example")
        st, body, _h, _d = k.request("GET", "/reports")
        self.assertEqual(st, 200)
        self.assertIn("Stock report", body)
        self.assertNotIn("Daily summary", body)

    def test_settings_fallback_time(self):
        """Owner, 13.12: hotel operations settings are the owner's and the
        system administrator's, not the GM's."""
        c = Client(self.port)
        c.login("gm@test.example")
        st, body, _h, _d = c.request("GET", "/settings")
        self.assertNotIn('name="report_fallback"', body)
        hotel = self.conn.execute("SELECT * FROM hotels WHERE id=?",
                                  (self.hid,)).fetchone()
        form = {"hotel": self.hid, "tz": hotel["timezone"], "spots": 2,
                "win_from": "09:00", "win_to": "17:00",
                "day_report": "23:30", "report_fallback": "05:30"}
        self.assertIn(c.post("/admin/hotels/ops", form)[0], (403, 404))
        for who, page in (("owner@test.example", "/admin/hotels/%d"),
                          ("operator@test.example", "/operator/hotel/%d")):
            o = Client(self.port)
            o.login(who)
            st, body, _h, _d = o.request("GET", page % self.hid)
            self.assertEqual(st, 200, who)
            self.assertIn('name="report_fallback"', body)
            self.assertIn("next morning", body)
            self.assertEqual(o.post("/admin/hotels/ops", form)[0], 303)
        self.assertEqual(self.conn.execute(
            "SELECT report_fallback_time FROM hotels WHERE id=?",
            (self.hid,)).fetchone()[0], "05:30")


class Migration21Test(unittest.TestCase):
    def test_v20_runs_and_duplicate_deliveries_survive(self):
        path = os.path.join(tempfile.mkdtemp(prefix="bb-m21-"), "old.db")
        conn = sqlite3.connect(path)
        conn.executescript("""
        CREATE TABLE schema_meta (key TEXT PRIMARY KEY,
                                  value TEXT NOT NULL);
        INSERT INTO schema_meta VALUES ('version', '20');
        CREATE TABLE hotels (id INTEGER PRIMARY KEY, name TEXT,
                             created_at TEXT,
                             timezone TEXT DEFAULT 'America/Edmonton');
        CREATE TABLE accounts (id INTEGER PRIMARY KEY, hotel_id INTEGER,
                               email TEXT, username TEXT,
                               phone TEXT DEFAULT '', full_name TEXT,
                               role TEXT);
        CREATE TABLE report_templates (
            id INTEGER PRIMARY KEY, hotel_id INTEGER, name TEXT,
            source_name TEXT DEFAULT '', layout TEXT DEFAULT '[]',
            active INTEGER DEFAULT 1, created_by INTEGER,
            created_at TEXT, deleted_at TEXT DEFAULT '',
            schedule TEXT DEFAULT '', schedule_slot TEXT DEFAULT '');
        CREATE TABLE report_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, hotel_id INTEGER NOT
            NULL REFERENCES hotels(id), template_id INTEGER NOT NULL
            REFERENCES report_templates(id), generated_by INTEGER NOT
            NULL REFERENCES accounts(id), period_from TEXT NOT NULL,
            period_to TEXT NOT NULL, data TEXT NOT NULL DEFAULT '[]',
            stored_name TEXT NOT NULL DEFAULT '', created_at TEXT NOT
            NULL);
        CREATE TABLE report_deliveries (
            id INTEGER PRIMARY KEY AUTOINCREMENT, hotel_id INTEGER NOT
            NULL REFERENCES hotels(id), run_id INTEGER NOT NULL
            REFERENCES report_runs(id), to_role TEXT NOT NULL,
            sent_by INTEGER NOT NULL REFERENCES accounts(id),
            sent_at TEXT NOT NULL, read_at TEXT NOT NULL DEFAULT '');
        INSERT INTO hotels VALUES (1, 'Old', '2026-01-01',
                                   'America/Edmonton');
        INSERT INTO accounts VALUES (7, 1, 'e@x', NULL, '', 'Eve',
                                     'EHK');
        INSERT INTO report_templates(id, hotel_id, name, created_by,
                                     created_at)
            VALUES (3, 1, 'Weekly', 7, '2026-01-01');
        INSERT INTO report_runs(id, hotel_id, template_id, generated_by,
                                period_from, period_to, data,
                                stored_name, created_at)
            VALUES (42, 1, 3, 7, '2026-12-01', '2026-12-07',
                    '[{"label": "Rooms cleaned", "value": 9}]',
                    'report-x.xlsx', '2026-12-07T10:00:00+00:00');
        INSERT INTO report_deliveries(hotel_id, run_id, to_role,
                                      sent_by, sent_at, read_at)
            VALUES (1, 42, 'RDM', 7, '2026-12-07', '');
        INSERT INTO report_deliveries(hotel_id, run_id, to_role,
                                      sent_by, sent_at, read_at)
            VALUES (1, 42, 'RDM', 7, '2026-12-07', '2026-12-08');
        INSERT INTO report_deliveries(hotel_id, run_id, to_role,
                                      sent_by, sent_at, read_at)
            VALUES (1, 42, 'GM', 7, '2026-12-07', '');
        """)
        conn.commit()
        conn.close()
        conn = db.connect(path)
        try:
            self.assertEqual(conn.execute(
                "SELECT value FROM schema_meta WHERE key='version'"
            ).fetchone()[0], str(db.SCHEMA_VERSION))
            run = conn.execute("SELECT * FROM report_runs").fetchone()
            self.assertEqual(run["id"], 42)
            self.assertEqual((run["kind"], run["title"],
                              run["author_role"], run["trigger"],
                              run["stored_name"]),
                             ("template", "Weekly", "EHK", "manual",
                              "report-x.xlsx"))
            deliveries = conn.execute(
                "SELECT * FROM report_deliveries ORDER BY to_role"
            ).fetchall()
            self.assertEqual([d["to_role"] for d in deliveries],
                             ["GM", "RDM"])     # the duplicate collapsed
            self.assertEqual(deliveries[1]["read_at"], "2026-12-08")
            self.assertEqual(conn.execute(
                "SELECT report_fallback_time FROM hotels"
            ).fetchone()[0], "06:00")
            # a standard run has no template and no person; the slot is
            # unique per hotel
            conn.execute(
                "INSERT INTO report_runs(hotel_id, period_from, "
                "period_to, created_at, kind, department, slot_key) "
                "VALUES (1, '2026-12-07', '2026-12-07', 'x', 'standard', "
                "'housekeeping', 'std:daily:housekeeping:2026-12-07')")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO report_runs(hotel_id, period_from, "
                    "period_to, created_at, kind, slot_key) VALUES (1, "
                    "'2026-12-07', '2026-12-07', 'x', 'standard', "
                    "'std:daily:housekeeping:2026-12-07')")
        finally:
            conn.close()


    def test_v19_production_path_gets_push_and_reports(self):
        """Production before this push is schema 19: no push tables,
        old report_runs.  One connect() must land on 21 whole (the
        real cd77e4b database was also migrated by hand, 10.12)."""
        path = os.path.join(tempfile.mkdtemp(prefix="bb-m19-"), "old.db")
        conn = sqlite3.connect(path)
        conn.executescript("""
        CREATE TABLE schema_meta (key TEXT PRIMARY KEY,
                                  value TEXT NOT NULL);
        INSERT INTO schema_meta VALUES ('version', '19');
        CREATE TABLE hotels (id INTEGER PRIMARY KEY, name TEXT,
                             created_at TEXT,
                             timezone TEXT DEFAULT 'America/Edmonton');
        CREATE TABLE accounts (id INTEGER PRIMARY KEY, hotel_id INTEGER,
                               email TEXT, username TEXT,
                               phone TEXT DEFAULT '', full_name TEXT,
                               role TEXT);
        CREATE TABLE report_templates (
            id INTEGER PRIMARY KEY, hotel_id INTEGER, name TEXT,
            source_name TEXT DEFAULT '', layout TEXT DEFAULT '[]',
            active INTEGER DEFAULT 1, created_by INTEGER,
            created_at TEXT, deleted_at TEXT DEFAULT '',
            schedule TEXT DEFAULT '', schedule_slot TEXT DEFAULT '');
        CREATE TABLE report_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, hotel_id INTEGER NOT
            NULL REFERENCES hotels(id), template_id INTEGER NOT NULL
            REFERENCES report_templates(id), generated_by INTEGER NOT
            NULL REFERENCES accounts(id), period_from TEXT NOT NULL,
            period_to TEXT NOT NULL, data TEXT NOT NULL DEFAULT '[]',
            stored_name TEXT NOT NULL DEFAULT '', created_at TEXT NOT
            NULL);
        CREATE TABLE report_deliveries (
            id INTEGER PRIMARY KEY AUTOINCREMENT, hotel_id INTEGER NOT
            NULL REFERENCES hotels(id), run_id INTEGER NOT NULL
            REFERENCES report_runs(id), to_role TEXT NOT NULL,
            sent_by INTEGER NOT NULL REFERENCES accounts(id),
            sent_at TEXT NOT NULL, read_at TEXT NOT NULL DEFAULT '');
        INSERT INTO hotels VALUES (1, 'Old', '2026-01-01',
                                   'America/Edmonton');
        INSERT INTO accounts VALUES (7, 1, 'e@x', NULL, '', 'Eve',
                                     'GM');
        INSERT INTO report_templates(id, hotel_id, name, created_by,
                                     created_at)
            VALUES (3, 1, 'Weekly', 7, '2026-01-01');
        INSERT INTO report_runs(id, hotel_id, template_id, generated_by,
                                period_from, period_to, created_at)
            VALUES (42, 1, 3, 7, '2026-12-01', '2026-12-07',
                    '2026-12-07T10:00:00+00:00');
        INSERT INTO report_deliveries(hotel_id, run_id, to_role,
                                      sent_by, sent_at)
            VALUES (1, 42, 'GM', 7, '2026-12-07');
        """)
        conn.commit()
        conn.close()
        conn = db.connect(path)
        try:
            self.assertEqual(conn.execute(
                "SELECT value FROM schema_meta WHERE key='version'"
            ).fetchone()[0], str(db.SCHEMA_VERSION))
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({"push_subscriptions", "push_outbox",
                             "report_days", "report_reads"} <= tables)
            run = conn.execute("SELECT * FROM report_runs").fetchone()
            self.assertEqual((run["id"], run["kind"], run["title"]),
                             (42, "template", "Weekly"))
            self.assertEqual(conn.execute(
                "PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(conn.execute(
                "PRAGMA integrity_check").fetchone()[0], "ok")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
