"""Owner decisions of 08.12 (evening): clean-after / late check-out,
PMS priority with manual override, departures first, GPS at Start Shift,
managers' Plans page, linen change on stayovers, Maintenance phone
screen, staffing for tomorrow with GM approval, daily summary."""
import unittest
from datetime import date, datetime, timedelta, timezone

from helpers import JPEG, Client, acct, load_board, make_fixture, start_server

from bellmanboard import clock, hk, pms, services, staffing


class PlanningRulesTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.board = load_board(self.conn, self.ids)
        self.hid = self.ids["hotel"]
        self.gm = acct(self.conn, self.ids["gm"])
        self.maria = acct(self.conn, self.ids["maria"])
        self.anna = acct(self.conn, self.ids["anna"])

    def tearDown(self):
        clock.set_now(None)
        self.conn.close()

    def mine(self, who):
        return [r["number"] for r in hk.my_queue(self.conn, who)]

    def test_departures_first(self):
        hk.start_shift(self.conn, self.maria, "rooms")
        kinds = [r["kind"] for r in hk.my_queue(self.conn, self.maria)]
        self.assertEqual(kinds[:3], ["checkout"] * 3)
        self.assertEqual(kinds[-1], "stayover")

    def test_clean_after_time(self):
        now = clock.hotel_now(self.conn, self.hid).replace(
            hour=10, minute=0, second=0, microsecond=0)
        clock.set_now(now.astimezone(timezone.utc))
        hk.start_shift(self.conn, self.maria, "rooms")
        r101 = self.board["101"]["id"]
        hk.set_clean_after(self.conn, self.gm, r101, "13:00")
        self.assertNotIn("101", self.mine(self.maria))
        self.assertNotEqual(hk.current(self.conn, self.maria)[0]["number"],
                            "101")
        clock.set_now((now + timedelta(hours=3, minutes=1)).astimezone(
            timezone.utc))
        hk.rebalance(self.conn, self.hid)
        self.assertIn("101", self.mine(self.maria))
        with self.assertRaises(ValueError):
            hk.set_clean_after(self.conn, self.gm, r101, "25:99")

    def test_pms_priority_and_late_checkout_but_manager_wins(self):
        recs = [{"Room": "101", "Status": "Departure", "VIP": "Yes",
                 "LateCO": "1:00 PM"},
                {"Room": "102", "Status": "Departure", "VIP": "",
                 "LateCO": ""}]
        prof = {"room_field": "Room", "kind_field": "Status",
                "kind_values": {"Departure": "checkout"},
                "priority_field": "VIP", "priority_values": ["yes"],
                "after_field": "LateCO"}
        entries, problems = pms.map_records(recs, prof)
        self.assertEqual(problems, [])
        self.assertEqual(entries[0][2]["priority"], True)
        self.assertEqual(entries[0][2]["not_before"], "13:00")
        day = services.today(self.conn, self.gm)
        services._load_day(self.conn, self.hid, None, day, entries, "pms",
                           False)
        row = self.conn.execute("SELECT priority, not_before FROM day_rooms "
                                "WHERE id=?", (self.board["101"]["id"],)
                                ).fetchone()
        self.assertEqual(row["priority"], 1)
        self.assertTrue(row["not_before"])
        hk.set_priority(self.conn, self.gm, self.board["101"]["id"], False)
        services._load_day(self.conn, self.hid, None, day, entries, "pms",
                           False)
        self.assertEqual(self.conn.execute(
            "SELECT priority FROM day_rooms WHERE id=?",
            (self.board["101"]["id"],)).fetchone()[0], 0)
        self.assertEqual(pms._time_of("2026-12-08T11:30"), "11:30")
        self.assertEqual(pms._time_of("12:15 AM"), "00:15")
        self.assertEqual(pms._time_of("soon"), "")

    def test_location_at_start(self):
        self.conn.execute("UPDATE hotels SET lat=53.5461, lng=-113.4938, "
                          "geo_radius_m=300 WHERE id=?", (self.hid,))
        self.conn.commit()
        hk.start_shift(self.conn, self.maria, "rooms",
                       {"lat": "53.5465", "lng": "-113.4940", "acc": "20"})
        hk.start_shift(self.conn, self.anna, "rooms",
                       {"lat": "53.6000", "lng": "-113.4938", "acc": "15"})
        rows = {r["account_id"]: r for r in self.conn.execute(
            "SELECT * FROM shifts")}
        self.assertEqual(rows[self.ids["maria"]]["start_geo"], "ok")
        self.assertEqual(rows[self.ids["anna"]]["start_geo"], "far")
        self.assertGreater(rows[self.ids["anna"]]["start_distance_m"], 5000)
        alerts = hk.location_alerts(self.conn, self.hid)
        self.assertEqual(len(alerts), 1)
        self.assertIn("openstreetmap.org", alerts[0][2])
        self.assertIn("Anna", alerts[0][1])
        hk.end_shift(self.conn, self.anna)
        hk.start_shift(self.conn, self.anna, "laundry", {"status": "denied"})
        self.assertEqual(len(hk.location_alerts(self.conn, self.hid)), 2)
        with self.assertRaises(ValueError):
            hk.set_location(self.conn, self.gm, "95", "0", "300")

    def test_plans_move_and_give(self):
        hk.start_shift(self.conn, self.maria, "rooms")
        hk.start_shift(self.conn, self.anna, "rooms")
        crews, pool = hk.plans(self.conn, self.gm)
        self.assertEqual(len(crews), 2)
        q = [r["id"] for r in hk.my_queue(self.conn, self.maria)]
        last = q[-1]
        hk.move_in_queue(self.conn, self.gm, last, -1)
        q2 = [r["id"] for r in hk.my_queue(self.conn, self.maria)]
        self.assertEqual(q2.index(last), len(q) - 2)
        hk.give_room(self.conn, self.gm, last, self.ids["anna"])
        self.assertIn(last, [r["id"] for r in
                             hk.my_queue(self.conn, self.anna)])
        self.assertNotIn(last, [r["id"] for r in
                                hk.my_queue(self.conn, self.maria)])
        hk.rebalance(self.conn, self.hid)
        self.assertIn(last, [r["id"] for r in
                             hk.my_queue(self.conn, self.anna)])
        hk.give_room(self.conn, self.gm, last, None)
        with self.assertRaises(PermissionError):
            hk.move_in_queue(self.conn, self.maria, q[0], 1)

    def test_linen_change_every_third_night(self):
        today = date.fromisoformat(services.today(self.conn, self.gm))
        room = self.board["106"]["room_id"]
        for i, kind in ((3, "arrival"), (2, "stayover"), (1, "stayover")):
            self.conn.execute(
                "INSERT INTO day_rooms(hotel_id, room_id, date, kind, status)"
                " VALUES (?,?,?,?,'done')",
                (self.hid, room, (today - timedelta(days=i)).isoformat(),
                 kind))
        self.conn.commit()
        self.assertTrue(services._linen_due(self.conn, self.hid, room,
                                            today.isoformat()))
        self.assertFalse(services._linen_due(
            self.conn, self.hid, room,
            (today - timedelta(days=1)).isoformat()))
        self.conn.execute("UPDATE hotels SET linen_every_nights=0")
        self.assertFalse(services._linen_due(self.conn, self.hid, room,
                                             today.isoformat()))

    def test_staffing_recommend_and_approve(self):
        tomorrow = (date.fromisoformat(services.today(self.conn, self.gm))
                    + timedelta(days=1)).isoformat()
        f = staffing.forecast(self.conn, self.hid, tomorrow)
        self.assertEqual(f["source"], "estimate")
        self.assertEqual(f["minutes"], 130)
        self.assertEqual(f["needed"], 1)
        hk.start_shift(self.conn, self.maria, "laundry")
        clock.set_now(clock.now_utc() + timedelta(hours=2))
        hks, others = staffing.candidates(self.conn, self.gm, tomorrow)
        self.assertNotEqual(hks[0]["name"], "Maria")   # fewest hours first
        self.assertTrue(any(o["role"] == "FOM" for o in others))
        with self.assertRaises(PermissionError):
            staffing.approve(self.conn, acct(self.conn, self.ids["fom"]),
                             tomorrow, [self.ids["anna"]], "08:00")
        staffing.approve(self.conn, self.gm, tomorrow,
                         [self.ids["anna"], self.ids["fom"]], "07:30")
        self.assertEqual(staffing.my_next_shift(self.conn, self.anna),
                         (tomorrow, "07:30"))
        with self.assertRaises(PermissionError):
            staffing.approve(self.conn, self.gm, tomorrow,
                             [self.ids["gm_b"]], "08:00")

    def test_people_hear_about_their_shift(self):
        tomorrow = (date.fromisoformat(services.today(self.conn, self.gm))
                    + timedelta(days=1)).isoformat()
        staffing.approve(self.conn, self.gm, tomorrow,
                         [self.ids["anna"], self.ids["fom"]], "08:00")
        notes = services.unread_notifications(self.conn, self.anna)
        self.assertEqual(len(notes), 1)
        self.assertIn("08:00", notes[0]["text"])
        mails = self.conn.execute("SELECT to_addr FROM mail_outbox").fetchall()
        self.assertEqual([m[0] for m in mails], ["fom@test.example"])
        staffing.approve(self.conn, self.gm, tomorrow,
                         [self.ids["anna"], self.ids["fom"]], "08:00")
        self.assertEqual(len(services.unread_notifications(self.conn,
                                                           self.anna)), 1)
        staffing.approve(self.conn, self.gm, tomorrow, [self.ids["fom"]],
                         "07:00")
        texts = [n["text"] for n in services.unread_notifications(
            self.conn, self.anna)]
        self.assertTrue(any("cancelled" in t for t in texts))
        fom = acct(self.conn, self.ids["fom"])
        self.assertTrue(any("07:00" in n["text"] for n in
                            services.unread_notifications(self.conn, fom)))
        services.mark_notifications_read(self.conn, self.anna)
        self.assertEqual(services.unread_notifications(self.conn,
                                                       self.anna), [])

    def test_housekeeper_statistics(self):
        from bellmanboard import stats
        self.conn.execute("UPDATE hotels SET inspect_percent=100")
        self.conn.commit()
        start = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
        clock.set_now(start)
        hk.start_shift(self.conn, self.maria, "rooms")
        hk.start_shift(self.conn, self.anna, "rooms")
        room, _m = hk.current(self.conn, self.maria)
        hk.start_room(self.conn, self.maria, room["id"])
        aroom, _m = hk.current(self.conn, self.anna)
        hk.send_help(self.conn, self.gm, room["id"], self.ids["anna"])
        h = hk.open_help(self.conn, self.anna)
        hk.start_help(self.conn, self.anna, h["id"])
        clock.set_now(start + timedelta(minutes=20))
        hk.add_photos(self.conn, self.maria, room["id"],
                      [("p%d.jpg" % i, "image/jpeg") for i in range(6)])
        checker = acct(self.conn, self.ids["checker"])
        services.add_inspection_photo(self.conn, checker, room["id"],
                                      "c.jpg", "image/jpeg")
        services.check_room(self.conn, checker, room["id"], passed=False)
        clock.set_now(start + timedelta(hours=2))
        day = services.today(self.conn, self.gm)
        rows = {r["name"]: r for r in stats.housekeeper_stats(
            self.conn, self.hid, day, day)}
        m, a = rows["Maria"], rows["Anna"]
        self.assertEqual(m["returned"], 1)
        self.assertEqual(a["help_sessions"], 1)
        self.assertEqual(a["help_minutes"], 20)
        self.assertEqual(m["hours"], 2.0)
        self.assertEqual(m["cleans"], 0)        # sent back: not finished

    def test_photos_sorted_by_date_and_time(self):
        start = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
        clock.set_now(start)
        hk.start_shift(self.conn, self.maria, "rooms")
        room, _m = hk.current(self.conn, self.maria)
        hk.start_room(self.conn, self.maria, room["id"])
        for i in range(6):
            clock.set_now(start + timedelta(minutes=5 * i))
            hk.add_photos(self.conn, self.maria, room["id"],
                          [("p%d.jpg" % i, "image/jpeg")])
        clock.set_now(start + timedelta(hours=1))
        day = services.today(self.conn, self.gm)
        rows, total = services.photo_feed(self.conn, self.gm, day, day)
        self.assertEqual(total, 6)
        stamps = [r["at"] for r in rows]
        self.assertEqual(stamps, sorted(stamps, reverse=True))
        old, _t = services.photo_feed(self.conn, self.gm, day, day,
                                      newest=False)
        self.assertEqual([r["at"] for r in old], sorted(stamps))
        after, n = services.photo_feed(self.conn, self.gm, day, day,
                                       kind="after")
        self.assertTrue(0 < n < 6)
        self.assertTrue(all(r["kind"] == "after" for r in after))
        none, n = services.photo_feed(self.conn, self.gm, "2020-01-01",
                                      "2020-01-02")
        self.assertEqual(n, 0)
        with self.assertRaises(LookupError):
            services.photo_file_row(self.conn, self.gm, "nope", rows[0]["id"])

    def test_team_efficiency_score(self):
        from bellmanboard import stats
        start = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
        clock.set_now(start)
        hk.start_shift(self.conn, self.maria, "rooms")
        room, _m = hk.current(self.conn, self.maria)
        hk.start_room(self.conn, self.maria, room["id"])
        clock.set_now(start + timedelta(minutes=25))
        hk.add_photos(self.conn, self.maria, room["id"],
                      [("p%d.jpg" % i, "image/jpeg") for i in range(6)])
        clock.set_now(start + timedelta(hours=1))
        day = services.today(self.conn, self.gm)
        days, tot = stats.team_scores(self.conn, self.hid, day, day)
        self.assertEqual(len(days), 1)
        d = days[0]
        self.assertGreaterEqual(d["cleaned"], 1)
        self.assertTrue(d["open"])              # today is still running
        self.assertNotIn("completion", d["parts"])
        self.assertIn("speed", d["parts"])
        clock.set_now(start + timedelta(days=1))  # tomorrow: judged fully
        d = stats.team_scores(self.conn, self.hid, day, day)[0][0]
        self.assertFalse(d["open"])
        self.assertIn("completion", d["parts"])
        self.assertTrue(0 <= d["score"] <= 100)
        self.assertEqual(stats.team_scores(self.conn, self.hid, day, day)[1]
                         ["score"], d["score"])
        for v in d["parts"].values():
            self.assertTrue(0 <= v <= 100)
        # an empty period has no score, not zero
        e, et = stats.team_scores(self.conn, self.hid, "2020-01-01",
                                  "2020-01-03")
        self.assertEqual([x["score"] for x in e], [None, None, None])
        self.assertIsNone(et["score"])

    def test_daily_summary(self):
        hk.start_shift(self.conn, self.maria, "rooms")
        room, _m = hk.current(self.conn, self.maria)
        hk.start_room(self.conn, self.maria, room["id"])
        hk.add_photos(self.conn, self.maria, room["id"],
                      [("p%d.jpg" % i, "image/jpeg") for i in range(6)])
        s = staffing.day_summary(self.conn, self.gm,
                                 services.today(self.conn, self.gm))
        self.assertEqual(s["rooms"], 6)
        self.assertIn(room["number"], s["waiting_check"])
        self.assertEqual(len(s["not_ready"]), 5)
        self.assertEqual(s["per_person"][0][:2], ("Maria", 1))

    def test_manager_sends_help_and_it_is_released(self):
        hk.start_shift(self.conn, self.maria, "rooms")
        hk.start_shift(self.conn, self.anna, "rooms")
        mroom, _m = hk.current(self.conn, self.maria)
        hk.start_room(self.conn, self.maria, mroom["id"])
        aroom, _m = hk.current(self.conn, self.anna)
        hk.start_room(self.conn, self.anna, aroom["id"])
        with self.assertRaises(PermissionError):
            hk.send_help(self.conn, self.maria, mroom["id"], self.ids["anna"])
        hk.send_help(self.conn, self.gm, mroom["id"], self.ids["anna"])
        room, mode = hk.current(self.conn, self.anna)
        self.assertEqual((room["id"], mode), (mroom["id"], "help"))
        self.assertTrue(self.conn.execute(
            "SELECT paused_at FROM day_rooms WHERE id=?",
            (aroom["id"],)).fetchone()[0])            # her room waits
        h = hk.open_help(self.conn, self.anna)
        hk.start_help(self.conn, self.anna, h["id"])
        with self.assertRaises(ValueError):           # busy helping
            hk.end_shift(self.conn, self.anna)
        hk.add_photos(self.conn, self.maria, mroom["id"],
                      [("p%d.jpg" % i, "image/jpeg") for i in range(6)]) \
            if hk.photos_needed(mroom["kind"]) != (0, 0) else \
            hk.stop_room(self.conn, self.maria, mroom["id"])
        self.assertIsNone(hk.open_help(self.conn, self.anna))
        n = self.conn.execute(
            "SELECT COUNT(*) FROM cleaning_sessions WHERE cleaner_id=? AND "
            "helping=1 AND finished_at IS NOT NULL",
            (self.ids["anna"],)).fetchone()[0]
        self.assertEqual(n, 1)
        room, mode = hk.current(self.conn, self.anna)
        self.assertEqual((room["id"], mode), (aroom["id"], "resume"))

    def test_training_day(self):
        day = services.today(self.conn, self.gm)
        ehk = acct(self.conn, self.ids["ehk"])
        with self.assertRaises(PermissionError):
            hk.set_training(self.conn, self.maria, day, self.ids["maria"])
        hk.set_training(self.conn, ehk, day, self.ids["maria"],
                        self.ids["anna"], "first day")
        with self.assertRaises(ValueError):           # one per day
            hk.set_training(self.conn, ehk, day, self.ids["maria"])
        hk.set_training(self.conn, ehk, day, self.ids["fom"], None, "FOS")
        self.assertEqual(hk.training_today(self.conn, self.anna)[0],
                         "trainee")
        hk.start_shift(self.conn, self.maria, "rooms")
        hk.start_shift(self.conn, self.anna, "rooms")
        self.assertEqual(self.mine(self.anna), [])   # works beside trainer
        self.assertEqual(len(self.mine(self.maria)), 6)
        self.assertEqual(len(hk.trainings(self.conn, self.hid, day)), 2)

    def test_maintenance_takes_untaken_ticket(self):
        mt = acct(self.conn, self.ids["ivanov"])
        tid = services.create_ticket(self.conn, self.gm, "Leak", "", "urgent",
                                     self.board["101"]["room_id"])
        self.assertTrue(any(t["id"] == tid for t in
                            services.list_tickets(self.conn, mt)))
        services.claim_ticket(self.conn, mt, tid)
        with self.assertRaises(ValueError):
            services.claim_ticket(self.conn, mt, tid)
        services.work_ticket(self.conn, mt, tid, "in_progress")
        services.work_ticket(self.conn, mt, tid, "closed")


class PlanningHttpTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.board = load_board(self.conn, self.ids)
        self.server, self.port = start_server(self.ids["_db"])

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def test_pages(self):
        g = Client(self.port)
        g.login("gm@test.example")
        for path in ("/plans", "/staffing", "/reports/daily", "/fix",
                     "/hk-setup", "/training", "/stats/housekeepers",
                     "/stats", "/stats/team", "/stats/team?from=2026-11-01&to=2026-11-30",
                     "/photos", "/photos?from=2026-12-01&to=2026-12-08&kind=after&order=old&page=2",
                     "/photos?kind=found&who=1&room=101",
                     "/stats/person/%d" % self.ids["maria"]):
            st, page, _h, _d = g.request("GET", path)
            self.assertEqual(st, 200, path)
        st, _t, h, data = g.request("GET", "/reports/daily.xlsx")
        self.assertEqual(st, 200)
        self.assertTrue(data[:2] == b"PK")
        tomorrow = (date.fromisoformat(services.today(
            self.conn, acct(self.conn, self.ids["gm"]))) + timedelta(days=1)
                    ).isoformat()
        g.request("GET", "/staffing")
        g.post("/staffing/approve", {"date": tomorrow, "start": "08:00",
                                     "p": [self.ids["maria"],
                                           self.ids["fom"]]})
        m = Client(self.port)
        m.login("maria")
        st, page, _h, _d = m.request("GET", "/hk")
        self.assertIn("You are on shift on %s from 08:00." % tomorrow, page)
        st, body, _h, _d = m.request("GET", "/hk/state")
        self.assertIn("on shift", body)
        f = Client(self.port)
        f.login("fom@test.example")
        st, page, _h, _d = f.request("GET", "/plans")
        self.assertEqual(st, 200)
        self.assertIn('href="/notifications"', page)
        st, page, _h, _d = f.request("GET", "/notifications")
        self.assertIn("08:00", page)
        self.assertEqual(f.request("GET", "/staffing")[0], 403)
        self.assertEqual(f.request("GET", "/stats/housekeepers")[0], 403)

    def test_maintenance_phone_flow(self):
        gm = acct(self.conn, self.ids["gm"])
        tid = services.create_ticket(self.conn, gm, "Broken lamp", "", "urgent",
                                     self.board["102"]["room_id"])
        m = Client(self.port)
        st, loc = m.login("ivanov@test.example")
        st, _t, h, _d = m.request("GET", "/")
        self.assertEqual(h.get("Location"), "/fix")
        st, page, _h, _d = m.request("GET", "/fix")
        self.assertIn("Broken lamp", page)
        st, body, _h, _d = m.request("GET", "/fix/state")
        self.assertIn("Urgent repair", body)
        m.request("GET", "/fix/%d" % tid)
        m.post("/fix/take", {"id": tid})
        m.request("GET", "/fix/%d" % tid)
        m.post("/fix/start", {"id": tid})
        m.request("GET", "/fix/%d" % tid)
        st, _t, h, _d = m.upload("/fix/done", {"id": tid},
                                 [("photo", "done.jpg", JPEG)])
        self.assertEqual(st, 303)
        t = self.conn.execute("SELECT status FROM tickets WHERE id=?",
                              (tid,)).fetchone()
        self.assertEqual(t[0], "closed")
        self.assertEqual(self.conn.execute(
            "SELECT phase FROM ticket_photos WHERE ticket_id=?",
            (tid,)).fetchone()[0], "done")


if __name__ == "__main__":
    unittest.main()
