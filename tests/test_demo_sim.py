"""The test hotel's month and living day (owner, 10.12).

The fixture is the production test hotel's shape -- twenty rooms,
every role, eight housekeepers -- beside a real hotel B that the
simulation must never touch.  The month is seeded once for the class;
the live day is walked on frozen clocks through a morning, a working
day, a night and the next morning.
"""
import os
import unittest
from datetime import datetime, timedelta

from helpers import PASSWORD, acct, make_fixture

from bellmanboard import (auth, clock, dailyreports, demosim, reports,
                          services, stats)


def make_test_hotel():
    conn, ids = make_fixture()
    hid = ids["hotel"]
    conn.execute("UPDATE hotels SET name=? WHERE id=?",
                 (demosim.TEST_HOTEL_NAME, hid))
    conn.commit()
    owner = acct(conn, ids["owner"])
    services.add_room_range(conn, owner, "", 107, 112, "Main", "1",
                            hotel_id=hid)
    services.add_room_range(conn, owner, "", 201, 208, "Main", "2",
                            hotel_id=hid)
    for key, role in (("store", "STOREKEEPER"), ("na", "NIGHT_AUDITOR")):
        ids[key] = auth.create_account(
            conn, email="%s@test.example" % key, full_name=key.title(),
            role=role, password=PASSWORD, hotel_id=hid)
    for name in ("sofia", "olga", "petra", "lucia", "emma", "ivana"):
        ids[name] = auth.create_account(
            conn, email="", full_name=name.title(), role="HOUSEKEEPER",
            password=PASSWORD, hotel_id=hid, username=name)
    storage = os.path.join(ids["_tmp"], "uploads")
    os.makedirs(storage, exist_ok=True)
    return conn, ids, storage


def local(conn, hid, day, hm):
    h, m = map(int, hm.split(":"))
    d = datetime.fromisoformat(day)
    return datetime(d.year, d.month, d.day, h, m,
                    tzinfo=clock.hotel_tz(conn, hid))


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids, self.storage = make_test_hotel()
        self.hid, self.real = self.ids["hotel"], self.ids["hotel_b"]

    def tearDown(self):
        clock.set_now(None)
        self.conn.close()

    def test_a_real_hotel_is_refused_by_name_not_by_id(self):
        for call in (lambda: demosim.guard(self.conn, self.real),
                     lambda: demosim.seed_month(self.conn, self.real,
                                                self.storage, days=2),
                     lambda: demosim.tick_hotel(self.conn, self.real,
                                                self.storage),
                     lambda: demosim.set_enabled(self.conn, self.real,
                                                 True),
                     lambda: demosim.inventory(self.conn, self.real)):
            with self.assertRaises(demosim.SimRefused):
                call()
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=?",
            (self.real,)).fetchone()[0], 0)

    def test_a_stray_enabled_row_cannot_simulate_a_real_hotel(self):
        self.conn.execute(
            "INSERT INTO demo_sim(hotel_id, enabled, seeded_from, "
            "seeded_through, created_at, updated_at) VALUES "
            "(?,1,'2026-12-01','2026-12-07',?,?)",
            (self.real, clock.iso(), clock.iso()))
        self.conn.commit()
        self.assertEqual(demosim.run_due(self.conn, self.storage), 0)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM shifts WHERE hotel_id=?",
            (self.real,)).fetchone()[0], 0)

    def test_the_live_day_wants_a_seed_and_the_switch(self):
        with self.assertRaises(demosim.SimRefused):
            demosim.set_enabled(self.conn, self.hid, True)
        self.assertEqual(demosim.tick_hotel(self.conn, self.hid,
                                            self.storage), 0)

    def test_thread_clock_and_suppression_stay_in_the_thread(self):
        import threading
        seen = {}
        moment = local(self.conn, self.hid, "2026-12-01", "09:00")
        with clock.at(moment):
            self.assertEqual(clock.now_utc(), moment.astimezone(
                clock.now_utc().tzinfo))
            t = threading.Thread(
                target=lambda: seen.setdefault("now", clock.now_utc()))
            t.start()
            t.join()
        self.assertNotEqual(seen["now"].date().isoformat(), "2026-12-01")

    def test_metric_catalogue_labels_all_have_real_values(self):
        values = stats.metric_values(self.conn, self.hid, "2026-12-01",
                                     "2026-12-07")
        self.assertTrue(set(stats.METRIC_LABELS) <= set(values))
        for key in ("rooms_checked", "guest_requests_late",
                    "stock_below_par_end", "night_audit_problems",
                    "rooms_out_of_order_end", "pm_tickets_closed"):
            self.assertIn(key, values)


class MonthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn, cls.ids, cls.storage = make_test_hotel()
        cls.hid = cls.ids["hotel"]
        cls.result = demosim.seed_month(cls.conn, cls.hid, cls.storage,
                                        days=30)

    @classmethod
    def tearDownClass(cls):
        clock.set_now(None)
        cls.conn.close()

    def q(self, sql, args=None):
        return self.conn.execute(sql, args or (self.hid,)).fetchall()

    def one(self, sql, args=None):
        return self.q(sql, args)[0][0]

    def test_a_whole_month_of_every_department(self):
        self.assertEqual(self.result["new_days"], 30)
        self.assertEqual(self.result["through"], "2026-12-07")
        counts = demosim.inventory(self.conn, self.hid)["counts"]
        for table in ("day_rooms", "cleaning_sessions", "clean_photos",
                      "shifts", "shift_breaks", "tickets",
                      "guest_requests", "incidents", "round_runs",
                      "minibar_records", "laundry_records",
                      "public_area_records", "spot_check_tasks",
                      "handover_comments", "announcements", "lost_found",
                      "remarks", "night_audits", "supply_movements",
                      "supply_orders", "stock_counts", "supply_requests",
                      "room_ooo_periods", "day_reports", "hk_help"):
            self.assertGreater(counts[table], 0, table)
        self.assertEqual(counts["night_audits"], 30)
        self.assertEqual(self.one(
            "SELECT COUNT(*) FROM night_audits WHERE hotel_id=? AND "
            "closed_at IS NOT NULL"), 30)
        self.assertGreater(self.one(
            "SELECT SUM(returned_count) FROM day_rooms WHERE hotel_id=?"),
            0)
        self.assertGreater(self.one(
            "SELECT COUNT(*) FROM day_log WHERE hotel_id=? AND "
            "action='urgent_on'"), 0)
        self.assertGreater(self.one(
            "SELECT COUNT(*) FROM day_log WHERE hotel_id=? AND "
            "action='dnd_on'"), 0)
        self.assertGreater(self.one(
            "SELECT COUNT(*) FROM tickets WHERE hotel_id=? AND "
            "source='pm'"), 0)
        self.assertGreater(self.one(
            "SELECT COUNT(*) FROM guest_requests WHERE hotel_id=? AND "
            "done_at>due_at"), 0)          # some requests honestly late
        # today is not seeded and not reported final
        self.assertEqual(self.one(
            "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND "
            "date='2026-12-08'"), 0)
        self.assertEqual(self.one(
            "SELECT COUNT(*) FROM report_days WHERE hotel_id=? AND "
            "date='2026-12-08'"), 0)

    def test_every_existing_person_really_worked(self):
        people = demosim.roster(self.conn, self.hid)
        self.assertEqual(self.result["missing_roles"], [])
        for role, accounts in people.items():
            for a in accounts:
                self.assertGreater(self.one(
                    "SELECT COUNT(*) FROM shifts WHERE hotel_id=? AND "
                    "account_id=?", (self.hid, a["id"])), 0,
                    (role, a["full_name"]))
        # 12.12: in a house of six or more the last two housekeepers
        # are its laundry and public-area attendants; everybody else
        # cleans rooms
        hks = people["HOUSEKEEPER"]
        specialists = hks[-2:] if len(hks) >= 6 else []
        for a in hks:
            if a in specialists:
                self.assertGreater(self.one(
                    "SELECT COUNT(*) FROM shifts WHERE hotel_id=? AND "
                    "account_id=? AND activity IN ('laundry', 'areas')",
                    (self.hid, a["id"])), 0, a["full_name"])
                continue
            self.assertGreater(self.one(
                "SELECT COUNT(*) FROM cleaning_sessions WHERE hotel_id=? "
                "AND cleaner_id=?", (self.hid, a["id"])), 0,
                a["full_name"])
        for a in people["MAINTENANCE"]:
            self.assertGreater(self.one(
                "SELECT COUNT(*) FROM tickets WHERE hotel_id=? AND "
                "closed_by=?", (self.hid, a["id"])), 0, a["full_name"])
        self.assertGreater(self.one(
            "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND "
            "checked_by=?", (self.hid, people["CHECKER"][0]["id"])), 0)
        self.assertGreater(self.one(
            "SELECT COUNT(*) FROM supply_movements WHERE hotel_id=? AND "
            "actor_id=?", (self.hid, people["STOREKEEPER"][0]["id"])), 0)
        self.assertEqual(self.one(
            "SELECT COUNT(*) FROM night_audits WHERE hotel_id=? AND "
            "closed_by=?", (self.hid, people["NIGHT_AUDITOR"][0]["id"])),
            30)

    def test_times_are_honest_and_photos_keep_seven_days(self):
        now = clock.now_utc()
        cutoff = clock.iso(now - timedelta(days=7))
        for table in ("clean_photos", "ticket_photos"):
            self.assertEqual(self.one(
                "SELECT COUNT(*) FROM %s WHERE hotel_id=? AND "
                "uploaded_at<?" % table, (self.hid, cutoff)), 0, table)
            self.assertGreater(self.one(
                "SELECT COUNT(*) FROM %s WHERE hotel_id=?" % table), 0)
        # no completed thing in the future
        for sql in ("SELECT MAX(finished_at) FROM cleaning_sessions "
                    "WHERE hotel_id=?",
                    "SELECT MAX(closed_at) FROM tickets WHERE hotel_id=?",
                    "SELECT MAX(done_at) FROM guest_requests WHERE "
                    "hotel_id=?",
                    "SELECT MAX(closed_at) FROM night_audits WHERE "
                    "hotel_id=?",
                    "SELECT MAX(ended_at) FROM shifts WHERE hotel_id=?"):
            self.assertLessEqual(self.one(sql), clock.iso(now), sql)
        # a check-out takes longer than a stayover, and the standard
        # is met often but not always
        values = stats.metric_values(self.conn, self.hid, "2026-11-08",
                                     "2026-12-07")
        self.assertTrue(35 < values["within_standard_pct"] < 95,
                        values["within_standard_pct"])
        by_kind = {}
        for c in stats.room_cleans(self.conn, self.hid, "2026-11-08",
                                   "2026-12-07"):
            by_kind.setdefault(c["kind"], []).append(c["minutes"])
        avg = {k: sum(v) / len(v) for k, v in by_kind.items()}
        self.assertGreater(avg["checkout"], avg["stayover"] + 5)
        # nothing left the app
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM mail_outbox").fetchone()[0], 0)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM push_outbox").fetchone()[0], 0)
        self.assertEqual(self.one(
            "SELECT COUNT(*) FROM notifications WHERE hotel_id=? AND "
            "read_at IS NULL"), 0)

    def test_reports_for_every_role_and_the_templates(self):
        people = demosim.roster(self.conn, self.hid)
        for role, accounts in people.items():
            if role == "HOUSEKEEPER":
                with self.assertRaises(PermissionError):
                    reports.runs_for(self.conn, accounts[0])
                continue
            runs = reports.runs_for(self.conn, accounts[0])
            self.assertGreater(len(runs), 0, role)
            self.assertTrue(any(r["kind"] == "standard" for r in runs),
                            role)
            self.assertTrue(any(r["kind"] == "template" for r in runs),
                            role)
        self.assertEqual(self.one(
            "SELECT COUNT(*) FROM report_days WHERE hotel_id=? AND "
            "status='built'"), 30)
        for name, role_keys, _schedule, rows in demosim.TEMPLATES:
            tpl = self.conn.execute(
                "SELECT id FROM report_templates WHERE hotel_id=? AND "
                "name=?", (self.hid, name)).fetchone()
            self.assertIsNotNone(tpl, name)
            self.assertEqual(set(reports.template_roles(self.conn,
                                                        tpl["id"])),
                             set(role_keys), name)
            self.assertGreaterEqual(self.one(
                "SELECT COUNT(*) FROM report_runs WHERE hotel_id=? AND "
                "template_id=?", (self.hid, tpl["id"])), 30, name)
        # the supervisor's template carries no time even on paper
        hks_rows = next(rows for name, _r, _s, rows in demosim.TEMPLATES
                        if name == "Shift and rooms")
        self.assertFalse({m for _l, m in hks_rows} & reports.TIME_METRICS)

    def test_second_seed_makes_nothing_new_and_b_touched_not(self):
        before = demosim.inventory(self.conn, self.hid)["counts"]
        again = demosim.seed_month(self.conn, self.hid, self.storage,
                                   days=30)
        self.assertTrue(again["already"])
        self.assertEqual(again["new_days"], 0)
        self.assertEqual(demosim.inventory(self.conn,
                                           self.hid)["counts"], before)
        real = self.ids["hotel_b"]
        for table in demosim.OPERATIONAL:
            self.assertEqual(self.conn.execute(
                "SELECT COUNT(*) FROM %s WHERE hotel_id=?" % table,
                (real,)).fetchone()[0], 0, table)


class LiveDayTests(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids, self.storage = make_test_hotel()
        self.hid = self.ids["hotel"]
        demosim.seed_month(self.conn, self.hid, self.storage, days=4)
        demosim.set_enabled(self.conn, self.hid, True)

    def tearDown(self):
        clock.set_now(None)
        self.conn.close()

    def tick(self, day, hm):
        now = local(self.conn, self.hid, day, hm)
        clock.set_now(now)
        return demosim.tick_hotel(self.conn, self.hid, self.storage,
                                  now=now)

    def one(self, sql, args=None):
        return self.conn.execute(sql, args or (self.hid,)).fetchone()[0]

    def active(self):
        return self.one("SELECT COUNT(*) FROM cleaning_sessions WHERE "
                        "hotel_id=? AND finished_at IS NULL")

    def day_state(self, day, now):
        """(rooms the queue could give out, rooms housekeepers on
        shift and not on a break, cleans running)."""
        free = demosim._Day(self.conn, self.hid, self.storage,
                            day)._free_rooms(now)
        hands = self.one(
            "SELECT COUNT(*) FROM shifts s JOIN accounts a ON "
            "a.id=s.account_id WHERE s.hotel_id=? AND s.ended_at IS NULL "
            "AND s.activity='rooms' AND a.role='HOUSEKEEPER' AND NOT "
            "EXISTS (SELECT 1 FROM shift_breaks b WHERE b.shift_id=s.id "
            "AND b.ended_at IS NULL)")
        return free, hands, self.active()

    def assert_working(self, day, hm):
        """The owner's 10.12 rule, by state and not by the minute: if
        the queue has a room it could give out and a rooms housekeeper
        is on shift and not on a break, somebody is in a room -- the
        only honest exception is the walk between two doors, so eight
        minutes later the timer must be running, the work gone or
        everybody on a break.  A board that is done, DND cards and a
        late check-out are not free work and pass as they are."""
        now = local(self.conn, self.hid, day, hm)
        free, hands, active = self.day_state(day, now)
        if active or not free or not hands:
            return active
        later = now + timedelta(minutes=8)
        clock.set_now(later)
        demosim.tick_hotel(self.conn, self.hid, self.storage, now=later)
        free, hands, active = self.day_state(day, later)
        self.assertTrue(
            active or not free or not hands,
            "%s %s: %d free rooms, %d housekeepers, nobody in a room "
            "eight minutes later either" % (day, hm, len(free), hands))
        return active

    def test_a_day_lives_and_a_repeated_tick_duplicates_nothing(self):
        hid = self.hid
        self.tick("2026-12-08", "07:00")
        self.assertGreater(self.one(
            "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND "
            "date='2026-12-08'"), 0)       # the morning board
        self.tick("2026-12-08", "10:30")
        # people in rooms, timers on -- or the two minutes of trolley
        # between two doors, never an idle morning: the pacing test
        # below walks the whole day on this rule
        self.assert_working("2026-12-08", "10:30")
        self.assertGreater(self.one(
            "SELECT COUNT(*) FROM shifts WHERE hotel_id=? AND "
            "ended_at IS NULL"), 5)         # and a house on shift
        self.assertGreater(self.one(
            "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND "
            "date='2026-12-08' AND status IN ('done','awaiting_check') "
            "AND kind<>'vacant_clean'"), 0)
        counts = demosim.inventory(self.conn, hid)["counts"]
        self.assertEqual(self.tick("2026-12-08", "10:30"), 0)
        self.assertEqual(demosim.inventory(self.conn, hid)["counts"],
                         counts)
        # nothing completed is in the future at half past ten
        self.assertLessEqual(self.one(
            "SELECT MAX(finished_at) FROM cleaning_sessions WHERE "
            "hotel_id=?"), clock.iso())
        self.tick("2026-12-08", "19:00")
        self.assertEqual(self.one(
            "SELECT COUNT(*) FROM cleaning_sessions WHERE hotel_id=? "
            "AND finished_at IS NULL"), 0)
        self.assertGreater(self.one(
            "SELECT COUNT(*) FROM guest_requests WHERE hotel_id=? AND "
            "created_at>=?", (hid, services._local_hm_to_utc(
                self.conn, hid, "2026-12-08", "00:00"))), 0)
        self.tick("2026-12-08", "23:40")
        night = self.conn.execute(
            "SELECT a.role FROM shifts s JOIN accounts a ON "
            "a.id=s.account_id WHERE s.hotel_id=? AND s.ended_at IS NULL",
            (hid,)).fetchall()
        self.assertEqual([r["role"] for r in night], ["NIGHT_AUDITOR"])
        # the night: the audit closes the day, the reports job builds it
        self.tick("2026-12-09", "03:00")
        self.assertIsNotNone(self.conn.execute(
            "SELECT closed_at FROM night_audits WHERE hotel_id=? AND "
            "business_date='2026-12-08'", (hid,)).fetchone()["closed_at"])
        dailyreports.run_due_reports(self.conn, self.storage)
        self.assertEqual(self.one(
            "SELECT COUNT(*) FROM report_days WHERE hotel_id=? AND "
            "date='2026-12-08' AND status='built'"), 1)
        # the next morning opens by itself
        self.tick("2026-12-09", "09:45")
        self.assertGreater(self.one(
            "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND "
            "date='2026-12-09'"), 0)
        self.assertGreater(self.one(
            "SELECT COUNT(*) FROM shifts WHERE hotel_id=? AND "
            "date='2026-12-09' AND ended_at IS NULL"), 3)
        # the switch really switches it off
        demosim.set_enabled(self.conn, hid, False)
        counts = demosim.inventory(self.conn, hid)["counts"]
        self.assertEqual(self.tick("2026-12-09", "15:00"), 0)
        self.assertEqual(demosim.run_due(self.conn, self.storage), 0)
        self.assertEqual(demosim.inventory(self.conn, hid)["counts"],
                         counts)
        # and the real hotel beside it stayed empty through all of it
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=?",
            (self.ids["hotel_b"],)).fetchone()[0], 0)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM mail_outbox").fetchone()[0], 0)


    def test_the_working_day_never_stands_idle_in_front_of_free_rooms(self):
        # The live check of 10.12, 10:10 in the hotel: sixteen people
        # on shift, nine rooms pending, not one timer running -- the
        # dawn board was done by quarter past nine and the rest waited
        # for uniform random minutes.  Four days walked at the hours
        # the owner looks, light days and full ones: while free work
        # and a housekeeper exist, somebody is in a room.
        looked = working = 0
        for day in ("2026-12-08", "2026-12-09", "2026-12-10",
                    "2026-12-11"):
            for hm in ("09:30", "10:10", "10:30", "12:00", "14:00"):
                self.tick(day, hm)
                looked += 1
                working += bool(self.assert_working(day, hm))
                # a repeated tick at the same minute makes nothing new
                counts = demosim.inventory(self.conn, self.hid)["counts"]
                self.tick(day, hm)
                self.assertEqual(
                    demosim.inventory(self.conn, self.hid)["counts"],
                    counts, (day, hm))
            # the evening winds down and the night is an honest night
            self.tick(day, "19:00")
            self.assertEqual(self.active(), 0, day)
            self.tick(day, "23:40")
            self.assertEqual(self.active(), 0, day)
            night = self.conn.execute(
                "SELECT a.role FROM shifts s JOIN accounts a ON "
                "a.id=s.account_id WHERE s.hotel_id=? AND "
                "s.ended_at IS NULL", (self.hid,)).fetchall()
            self.assertEqual([r["role"] for r in night],
                             ["NIGHT_AUDITOR"], day)
        # not a rule that passes by never applying: most of the hours
        # looked at really had a timer running
        self.assertGreaterEqual(working, looked // 2, (working, looked))

    def test_a_day_already_running_on_the_old_pacing_comes_alive(self):
        # Production on 10.12: today's plan was already stored with
        # the old random minutes, so the fix has to revive the running
        # day, not only tomorrow's.  Rebuild that morning: a few rooms
        # free at dawn, the rest gated to late morning, one room a
        # manager set a time on by hand.
        day = "2026-12-08"
        self.tick(day, "07:00")
        rows = self.conn.execute(
            "SELECT id FROM day_rooms WHERE hotel_id=? AND date=? AND "
            "status='pending' ORDER BY id", (self.hid, day)).fetchall()
        self.assertGreater(len(rows), 6)
        manual = rows[-1]["id"]
        late = services._local_hm_to_utc(self.conn, self.hid, day, "11:45")
        for r in rows[3:]:
            self.conn.execute("UPDATE day_rooms SET not_before=? WHERE "
                              "id=?", (late, r["id"]))
        by_hand = services._local_hm_to_utc(self.conn, self.hid, day,
                                            "15:00")
        self.conn.execute(
            "UPDATE day_rooms SET not_before=?, priority_manual=2 WHERE "
            "id=?", (by_hand, manual))
        self.conn.commit()
        self.tick(day, "10:10")
        free, hands, _active = self.day_state(
            day, local(self.conn, self.hid, day, "10:10"))
        self.assertGreater(hands, 0)        # the crew is in, the doors
        self.assertEqual(free, [])          # of the old plan are shut
        # the fix lands: the day has no pacing marker yet
        self.conn.execute("DELETE FROM demo_sim_events WHERE hotel_id=? "
                          "AND date=? AND event_key='pacing:2'",
                          (self.hid, day))
        self.conn.commit()
        self.tick(day, "10:10")
        self.assert_working(day, "10:10")
        self.assertGreater(self.active(), 0)
        # what a person decided by hand was not the simulation's to move
        self.assertEqual(self.conn.execute(
            "SELECT not_before FROM day_rooms WHERE id=?",
            (manual,)).fetchone()[0], by_hand)
        # and the revived day still ends like a day, once
        counts = demosim.inventory(self.conn, self.hid)["counts"]
        self.tick(day, "10:18")
        self.tick(day, "10:18")
        self.assertGreaterEqual(
            demosim.inventory(self.conn, self.hid)["counts"]
            ["cleaning_sessions"], counts["cleaning_sessions"])
        self.tick(day, "23:40")
        self.assertEqual(self.active(), 0)


if __name__ == "__main__":
    unittest.main()
