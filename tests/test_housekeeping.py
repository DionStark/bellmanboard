"""Housekeeping app: the system plans every housekeeper's rooms (she
never chooses), balance by standard minutes, priority, hold, manager
pins, URGENT with pause and resume, photos 3+3, breaks, end of shift,
laundry and zones, weekly hours -- and the phone screens over HTTP."""
import unittest
from datetime import datetime, timedelta, timezone

from helpers import JPEG, Client, acct, load_board, make_fixture, start_server

from bellmanboard import clock, hk, services


class PlanningTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.gm = acct(self.conn, self.ids["gm"])
        self.maria = acct(self.conn, self.ids["maria"])
        self.anna = acct(self.conn, self.ids["anna"])
        self.board = load_board(self.conn, self.ids)
        self.hid = self.ids["hotel"]

    def tearDown(self):
        clock.set_now(None)
        self.conn.close()

    def _finish(self, who, room):
        if hk.photos_needed(room["kind"]) == (0, 0):
            hk.stop_room(self.conn, who, room["id"])
        else:
            hk.add_photos(self.conn, who, room["id"],
                          [("p%d.jpg" % i, "image/jpeg") for i in range(6)])

    def test_stayover_needs_no_photos(self):
        hk.start_shift(self.conn, self.maria, "rooms")
        so = self.board["103"]["id"]                    # a stayover
        hk.set_priority(self.conn, self.gm, so, True)
        room, _m = hk.current(self.conn, self.maria)
        self.assertEqual((room["id"], room["kind"]), (so, "stayover"))
        with self.assertRaises(ValueError):             # Start first
            hk.stop_room(self.conn, self.maria, so)
        hk.start_room(self.conn, self.maria, so)
        with self.assertRaises(ValueError):
            hk.add_photos(self.conn, self.maria, so, [("a.jpg",
                                                       "image/jpeg")])
        hk.stop_room(self.conn, self.maria, so)
        st = self.conn.execute("SELECT status FROM day_rooms WHERE id=?",
                               (so,)).fetchone()[0]
        self.assertEqual(st, "awaiting_check")
        self.assertEqual(hk.photos_needed("checkout"), (3, 3))
        self.assertEqual(hk.photos_needed("stayover_full"), (0, 0))

    def mine(self, who):
        return [r["number"] for r in hk.my_queue(self.conn, who)]

    def minutes(self, who):
        return sum(hk._minutes(self.conn, self.hid, r)
                   for r in hk.my_queue(self.conn, who))

    def test_no_rooms_before_start_shift_then_balanced_by_minutes(self):
        self.assertEqual(self.mine(self.maria), [])
        self.assertEqual(hk.current(self.conn, self.maria), (None, "waiting"))
        hk.start_shift(self.conn, self.maria, "rooms")
        self.assertEqual(len(self.mine(self.maria)), 6)
        hk.start_shift(self.conn, self.anna, "rooms")
        a, b = self.minutes(self.maria), self.minutes(self.anna)
        self.assertEqual(a + b, 130)
        self.assertLessEqual(abs(a - b), 30)        # one room at most
        self.assertEqual(set(self.mine(self.maria)) &
                         set(self.mine(self.anna)), set())

    def test_she_cannot_pick_a_room(self):
        hk.start_shift(self.conn, self.maria, "rooms")
        room, mode = hk.current(self.conn, self.maria)
        self.assertEqual(mode, "next")
        other = [r for r in hk.my_queue(self.conn, self.maria)
                 if r["id"] != room["id"]][0]
        with self.assertRaises(ValueError):
            hk.start_room(self.conn, self.maria, other["id"])
        hk.start_room(self.conn, self.maria, room["id"])
        self.assertEqual(hk.current(self.conn, self.maria)[1], "cleaning")

    def test_shown_room_stays_put_when_someone_joins(self):
        hk.start_shift(self.conn, self.maria, "rooms")
        room, _m = hk.current(self.conn, self.maria)
        hk.start_shift(self.conn, self.anna, "rooms")
        self.assertEqual(hk.current(self.conn, self.maria)[0]["id"],
                         room["id"])

    def test_priority_first_hold_and_manager_pin(self):
        hk.start_shift(self.conn, self.maria, "rooms")
        r105 = self.board["105"]["id"]
        hk.set_priority(self.conn, self.gm, r105, True)
        self.assertEqual(hk.current(self.conn, self.maria)[0]["number"],
                         "105")
        r106 = self.board["106"]["id"]
        hk.set_parked(self.conn, self.gm, r106, True)
        self.assertNotIn("106", self.mine(self.maria))
        hk.set_parked(self.conn, self.gm, r106, False)
        self.assertIn("106", self.mine(self.maria))
        services.assign_room(self.conn, self.gm, r106, self.ids["maria"])
        hk.start_shift(self.conn, self.anna, "rooms")
        self.assertIn("106", self.mine(self.maria))      # pinned stays
        with self.assertRaises(PermissionError):
            hk.set_priority(self.conn, self.maria, r105, False)

    def test_photos_three_and_three_finish_the_room(self):
        hk.start_shift(self.conn, self.maria, "rooms")
        room, _m = hk.current(self.conn, self.maria)
        with self.assertRaises(ValueError):           # Start first
            hk.add_photos(self.conn, self.maria, room["id"], [("a.jpg",
                                                               "image/jpeg")])
        hk.start_room(self.conn, self.maria, room["id"])
        with self.assertRaises(ValueError):
            hk.stop_room(self.conn, self.maria, room["id"])
        self.assertFalse(hk.add_photos(self.conn, self.maria, room["id"], [
            ("p%d.jpg" % i, "image/jpeg") for i in range(4)]))
        self.assertEqual(hk.photo_counts(self.conn, room["id"]),
                         {"before": 3, "after": 1})
        self.assertTrue(hk.add_photos(self.conn, self.maria, room["id"], [
            ("q%d.jpg" % i, "image/jpeg") for i in range(2)]))
        st = self.conn.execute("SELECT status FROM day_rooms WHERE id=?",
                               (room["id"],)).fetchone()[0]
        self.assertEqual(st, "awaiting_check")   # this hotel has checkers
        nxt, mode = hk.current(self.conn, self.maria)
        self.assertEqual(mode, "next")
        self.assertNotEqual(nxt["id"], room["id"])

    def test_failed_inspection_comes_back_to_her_with_fresh_photos(self):
        hk.start_shift(self.conn, self.maria, "rooms")
        hk.start_shift(self.conn, self.anna, "rooms")
        room, _m = hk.current(self.conn, self.maria)
        hk.start_room(self.conn, self.maria, room["id"])
        self._finish(self.maria, room)
        checker = acct(self.conn, self.ids["checker"])
        services.add_inspection_photo(self.conn, checker, room["id"],
                                      "i.jpg", "image/jpeg")
        services.check_room(self.conn, checker, room["id"], passed=False,
                            note="Dust")
        cur, mode = hk.current(self.conn, self.maria)
        self.assertEqual(cur["id"], room["id"])
        hk.start_room(self.conn, self.maria, room["id"])
        if hk.photos_needed(room["kind"]) != (0, 0):
            self.assertEqual(hk.photo_counts(self.conn, room["id"]),
                             {"before": 0, "after": 0})
            with self.assertRaises(ValueError):
                hk.stop_room(self.conn, self.maria, room["id"])

    def test_without_checker_a_quarter_of_rooms_waits_for_a_manager(self):
        services.set_hotel_role_enabled(self.conn, acct(
            self.conn, self.ids["owner"]), self.hid, "CHECKER", False)
        self.assertEqual(services.inspect_percent(self.conn, self.hid), 25)
        old = services._rand
        services._rand = lambda: 0.99          # luck never picks
        try:
            hk.start_shift(self.conn, self.maria, "rooms")
            statuses = []
            while True:
                room, _m = hk.current(self.conn, self.maria)
                if room is None:
                    break
                hk.start_room(self.conn, self.maria, room["id"])
                self._finish(self.maria, room)
                statuses.append(self.conn.execute(
                    "SELECT status FROM day_rooms WHERE id=?",
                    (room["id"],)).fetchone()[0])
        finally:
            services._rand = old
        waiting = statuses.count("awaiting_check")
        self.assertEqual(len(statuses), 6)
        self.assertEqual(waiting, int(6 * 0.25))   # never below the share
        self.assertEqual(statuses.count("done"), 6 - waiting)
        # a manager (no checker here) checks it on the phone, photo first
        fom = acct(self.conn, self.ids["fom"])
        picked = self.conn.execute(
            "SELECT id FROM day_rooms WHERE status='awaiting_check' AND "
            "hotel_id=?", (self.hid,)).fetchone()
        if picked:
            with self.assertRaises(ValueError):
                services.check_room(self.conn, fom, picked[0])
            services.add_inspection_photo(self.conn, fom, picked[0],
                                          "f.jpg", "image/jpeg")
            services.check_room(self.conn, fom, picked[0])

    def test_without_checker_the_room_is_ready_at_once(self):
        self.conn.execute("UPDATE hotels SET inspect_percent=0")
        self.conn.commit()
        hk.start_shift(self.conn, self.maria, "rooms")
        room, _m = hk.current(self.conn, self.maria)
        hk.start_room(self.conn, self.maria, room["id"])
        hk.add_photos(self.conn, self.maria, room["id"],
                      [("p%d.jpg" % i, "image/jpeg") for i in range(6)])
        st = self.conn.execute("SELECT status FROM day_rooms WHERE id=?",
                               (room["id"],)).fetchone()[0]
        self.assertEqual(st, "done")

    def test_urgent_pauses_current_room_and_resumes_after(self):
        hk.start_shift(self.conn, self.maria, "rooms")
        room, _m = hk.current(self.conn, self.maria)
        hk.start_room(self.conn, self.maria, room["id"])
        target = [r for r in hk.my_queue(self.conn, self.maria)
                  if r["id"] != room["id"]][-1]
        services.set_room_flag(self.conn, self.gm, target["id"], "urgent",
                               True)
        cur, mode = hk.current(self.conn, self.maria)
        self.assertEqual((cur["id"], mode), (target["id"], "urgent"))
        paused = self.conn.execute("SELECT paused_at FROM day_rooms WHERE "
                                   "id=?", (room["id"],)).fetchone()[0]
        self.assertTrue(paused)
        open_sessions = self.conn.execute(
            "SELECT COUNT(*) FROM cleaning_sessions WHERE day_room_id=? AND "
            "finished_at IS NULL", (room["id"],)).fetchone()[0]
        self.assertEqual(open_sessions, 0)       # paused time not counted
        hk.start_room(self.conn, self.maria, target["id"])
        self._finish(self.maria, target)
        cur, mode = hk.current(self.conn, self.maria)
        self.assertEqual((cur["id"], mode), (room["id"], "resume"))
        hk.start_room(self.conn, self.maria, room["id"])
        self.assertEqual(hk.current(self.conn, self.maria)[1], "cleaning")

    def test_urgent_skips_people_on_break(self):
        hk.start_shift(self.conn, self.maria, "rooms")
        hk.start_shift(self.conn, self.anna, "rooms")
        hk.start_break(self.conn, self.maria)
        r = self.board["104"]["id"]
        services.set_room_flag(self.conn, self.gm, r, "urgent", True)
        row = self.conn.execute("SELECT assignee_id, offered FROM day_rooms "
                                "WHERE id=?", (r,)).fetchone()
        self.assertEqual(tuple(row), (self.ids["anna"], 1))

    def test_break_and_end_shift_rules(self):
        hk.start_shift(self.conn, self.maria, "rooms")
        hk.start_shift(self.conn, self.anna, "rooms")
        room, _m = hk.current(self.conn, self.maria)
        hk.start_room(self.conn, self.maria, room["id"])
        with self.assertRaises(ValueError):
            hk.start_break(self.conn, self.maria)
        with self.assertRaises(ValueError) as cm:
            hk.end_shift(self.conn, self.maria)
        self.assertIn(room["number"], str(cm.exception))
        with self.assertRaises(ValueError):
            hk.switch_activity(self.conn, self.maria, "laundry")
        self._finish(self.maria, room)
        left = self.mine(self.maria)
        self.assertTrue(left)
        hk.end_shift(self.conn, self.maria)
        self.assertEqual(self.mine(self.maria), [])
        for n in left:
            self.assertIn(n, self.mine(self.anna))
        self.assertIsNone(hk.open_shift(self.conn, self.maria))

    def test_week_hours_follow_the_hotel_rule(self):
        start = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)  # Mon
        clock.set_now(start)
        hk.start_shift(self.conn, self.maria, "laundry")
        clock.set_now(start + timedelta(hours=4))
        hk.start_break(self.conn, self.maria)
        clock.set_now(start + timedelta(hours=4, minutes=30))
        hk.end_break(self.conn, self.maria)
        clock.set_now(start + timedelta(hours=8, minutes=30))
        hk.end_shift(self.conn, self.maria)
        rows, total, minus = hk.week_hours(self.conn, self.maria)
        self.assertTrue(minus)
        self.assertEqual(total, 8.0)
        self.assertEqual(rows[0][0].weekday(), 0)
        self.assertEqual(len(rows), 7)
        self.conn.execute("UPDATE hotels SET hours_minus_breaks=0")
        self.conn.execute("UPDATE shifts SET break_minutes=0")
        self.conn.commit()
        self.assertEqual(hk.week_hours(self.conn, self.maria)[1], 8.5)
        # payroll reads the same shift
        from bellmanboard import payroll
        sheet = payroll.timesheet(self.conn, self.gm, "2026-12-07",
                                  "2026-12-13")
        self.assertTrue(sheet)

    def test_laundry_checklist_and_zones(self):
        fom = acct(self.conn, self.ids["fom"])
        hk.add_task(self.conn, self.gm, "laundry", "Wash towels")
        hk.add_task(self.conn, self.gm, "area", "Lobby")
        with self.assertRaises(PermissionError):
            hk.add_task(self.conn, self.maria, "area", "Pool")
        wash = hk.tasks(self.conn, self.hid, "laundry")[0]["id"]
        lobby = hk.tasks(self.conn, self.hid, "area")[0]["id"]
        hk.start_shift(self.conn, self.maria, "laundry")
        with self.assertRaises(ValueError):
            hk.start_area(self.conn, self.maria, lobby)
        hk.toggle_laundry(self.conn, self.maria, wash)
        self.assertIn(wash, hk.day_marks(self.conn, self.hid, "laundry"))
        hk.switch_activity(self.conn, self.maria, "areas")
        hk.start_area(self.conn, self.maria, lobby)
        with self.assertRaises(ValueError):
            hk.end_shift(self.conn, self.maria)
        hk.finish_area(self.conn, self.maria, lobby)
        n = self.conn.execute("SELECT COUNT(*) FROM public_area_records "
                              "WHERE zone='Lobby'").fetchone()[0]
        self.assertEqual(n, 1)
        hk.end_shift(self.conn, self.maria)
        self.assertIsNotNone(fom)

    def test_problem_report_creates_ticket_with_photo(self):
        hk.start_shift(self.conn, self.maria, "rooms")
        room, _m = hk.current(self.conn, self.maria)
        # owner remark 09.12 late: words alone are a request too --
        # only an empty report (no words, no photo) is refused
        with self.assertRaises(ValueError):
            hk.report_problem(self.conn, self.maria, "", None, room["id"])
        tid = hk.report_problem(self.conn, self.maria, "Leaking tap",
                                ("x.jpg", "image/jpeg"), room["id"])
        t = self.conn.execute("SELECT * FROM tickets WHERE id=?",
                              (tid,)).fetchone()
        self.assertEqual((t["title"], t["room_id"]),
                         ("Leaking tap", room["room_id"]))
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM ticket_photos WHERE ticket_id=?",
            (tid,)).fetchone()[0], 1)
        tid2 = hk.report_problem(self.conn, self.maria, "Tap drips",
                                 None, room["id"])
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM ticket_photos WHERE ticket_id=?",
            (tid2,)).fetchone()[0], 0)

    def test_dnd_on_the_door_moves_her_on(self):
        hk.start_shift(self.conn, self.maria, "rooms")
        so = self.board["103"]["id"]                 # a stayover
        hk.set_priority(self.conn, self.gm, so, True)
        room, _m = hk.current(self.conn, self.maria)
        self.assertEqual((room["id"], hk.door_button(room)), (so, "dnd"))
        with self.assertRaises(ValueError):          # wrong button
            hk.mark_guests_in(self.conn, self.maria, so)
        other = [r for r in hk.my_queue(self.conn, self.maria)
                 if r["id"] != room["id"]][0]
        with self.assertRaises(ValueError):          # only the shown room
            hk.mark_dnd(self.conn, self.maria, other["id"])
        hk.mark_dnd(self.conn, self.maria, so)
        row = self.conn.execute("SELECT dnd, assignee_id FROM day_rooms "
                                "WHERE id=?", (so,)).fetchone()
        self.assertEqual(tuple(row), (1, None))
        nxt, _m = hk.current(self.conn, self.maria)
        self.assertNotEqual(nxt["id"], so)
        if hk.door_button(nxt) == "dnd":
            pass
        else:
            with self.assertRaises(ValueError):      # check-out: no DND
                hk.mark_dnd(self.conn, self.maria, nxt["id"])
        services.set_room_flag(self.conn, self.gm, so, "dnd", False)
        self.assertIn("103", self.mine(self.maria))
        self.assertIsNone(hk.door_button({"kind": "arrival"}))

    def test_guests_still_in_comes_back_after_a_while(self):
        start = datetime(2026, 12, 8, 17, 0, tzinfo=timezone.utc)
        clock.set_now(start)
        hk.start_shift(self.conn, self.maria, "rooms")
        room, _m = hk.current(self.conn, self.maria)
        hk.mark_guests_in(self.conn, self.maria, room["id"])
        self.assertNotIn(room["number"], self.mine(self.maria))
        self.assertNotEqual(hk.current(self.conn, self.maria)[0]["id"],
                            room["id"])
        clock.set_now(start + timedelta(minutes=hk.GUESTS_IN_RETRY - 1))
        hk.rebalance(self.conn, self.hid)
        self.assertNotIn(room["number"], self.mine(self.maria))
        clock.set_now(start + timedelta(minutes=hk.GUESTS_IN_RETRY + 1))
        hk.rebalance(self.conn, self.hid)
        self.assertIn(room["number"], self.mine(self.maria))
        # a manager can release it earlier
        nxt, _m = hk.current(self.conn, self.maria)
        hk.mark_guests_in(self.conn, self.maria, nxt["id"])
        hk.set_parked(self.conn, self.gm, nxt["id"], False)
        self.assertIn(nxt["number"], self.mine(self.maria))

    def test_manager_closes_a_forgotten_shift(self):
        start = datetime(2026, 12, 7, 14, 0, tzinfo=timezone.utc)
        clock.set_now(start)
        hk.start_shift(self.conn, self.maria, "rooms")
        hk.start_shift(self.conn, self.anna, "rooms")
        mine = self.mine(self.maria)
        clock.set_now(start + timedelta(hours=20))        # forgot
        sid = hk.open_shift(self.conn, self.maria)["id"]
        ehk = acct(self.conn, self.ids["ehk"])
        with self.assertRaises(ValueError):                # reason needed
            hk.edit_shift(self.conn, ehk, sid, "07:00", "15:00", 30, "")
        with self.assertRaises(ValueError):                # > 18 h
            hk.edit_shift(self.conn, ehk, sid, "07:00", "06:00", 0, "x" * 5)
        hk.edit_shift(self.conn, ehk, sid, "07:00", "15:30", 30,
                      "Forgot End Shift")
        self.assertIsNone(hk.open_shift(self.conn, self.maria))
        self.assertEqual(hk.week_hours(self.conn, self.maria)[1], 8.0)
        for n in mine:
            self.assertIn(n, self.mine(self.anna))
        hist = hk.shift_history(self.conn, ehk)
        self.assertEqual(hist[0]["reason"], "Forgot End Shift")
        self.assertIn("open", hist[0]["before"])
        # nobody fixes their own shift; housekeepers cannot fix at all
        with self.assertRaises(PermissionError):
            hk.edit_shift(self.conn, self.maria, sid, "07:00", "15:00", 0,
                          "mine")
        own = self.conn.execute(
            "INSERT INTO shifts(hotel_id, account_id, date, started_at, "
            "ended_at, break_minutes) VALUES (?,?,?,?,?,0)",
            (self.hid, self.ids["ehk"], "2026-12-07",
             "2026-12-07T14:00:00+00:00", "2026-12-07T22:00:00+00:00")
        ).lastrowid
        self.conn.commit()
        with self.assertRaises(PermissionError):
            hk.edit_shift(self.conn, ehk, own, "07:00", "16:00", 0, "more")
        gm_shift = self.conn.execute(
            "INSERT INTO shifts(hotel_id, account_id, date, started_at, "
            "ended_at, break_minutes) VALUES (?,?,?,?,?,0)",
            (self.hid, self.ids["gm"], "2026-12-07",
             "2026-12-07T14:00:00+00:00", "2026-12-07T22:00:00+00:00")
        ).lastrowid
        self.conn.commit()
        with self.assertRaises(PermissionError):           # GM's shift
            hk.edit_shift(self.conn, ehk, gm_shift, "07:00", "16:00", 0,
                          "change")

    def test_other_staff_cannot_use_the_app(self):
        with self.assertRaises(PermissionError):
            hk.start_shift(self.conn, self.gm, "rooms")


class HousekeepingHttpTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.board = load_board(self.conn, self.ids)
        self.server, self.port = start_server(self.ids["_db"])

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def test_full_shift_on_the_phone(self):
        c = Client(self.port)
        st, loc = c.login("maria")
        self.assertEqual(st, 303)
        st, page, _h, _d = c.request("GET", "/hk")
        self.assertIn("Start Shift", page)
        self.assertIn("width=device-width", page)
        c.request("GET", "/hk/start")
        st, _t, h, _d = c.post("/hk/shift/start", {"activity": "rooms"})
        self.assertEqual(h.get("Location"), "/hk")
        st, page, _h, _d = c.request("GET", "/hk")
        room, _m = hk.current(self.conn, acct(self.conn, self.ids["maria"]))
        self.assertIn(">%s<" % room["number"], page)
        door = hk.door_button(room)
        if door == "dnd":
            self.assertIn("Do Not Disturb", page)
            self.assertNotIn("Guests still in", page)
        elif door == "guests":
            self.assertIn("Guests still in", page)
            self.assertNotIn("Do Not Disturb", page)
        visible = page.split("</style>", 1)[1]
        for word in (" min", "timer", "Timer", "⏱", "minutes"):
            self.assertNotIn(word, visible, word)
        c.post("/hk/room/start", {"id": room["id"]})
        st, page, _h, _d = c.request("GET", "/hk")
        self.assertIn("Photos before", page)
        st, _t, h, _d = c.upload("/hk/room/photos", {"id": room["id"]}, [
            ("photos", "a.jpg", JPEG), ("photos", "b.jpg", JPEG),
            ("photos", "c.jpg", JPEG)])
        self.assertEqual(st, 303)
        st, page, _h, _d = c.request("GET", "/hk")
        self.assertIn("Photos after", page)
        c.upload("/hk/room/photos", {"id": room["id"]}, [
            ("photos", "d.jpg", JPEG), ("photos", "e.jpg", JPEG),
            ("photos", "f.jpg", JPEG)])
        st2 = self.conn.execute("SELECT status FROM day_rooms WHERE id=?",
                                (room["id"],)).fetchone()[0]
        self.assertEqual(st2, "awaiting_check")
        for path in ("/hk/plan", "/hk/hours", "/hk/more", "/hk/problem"):
            st, page, _h, _d = c.request("GET", path)
            self.assertEqual(st, 200, path)
        st, page, _h, _d = c.request("GET", "/hk/plan")
        self.assertNotIn('action="/hk/room/start"', page)   # view only
        c.request("GET", "/hk/more")
        st, _t, h, _d = c.post("/hk/shift/end")
        self.assertEqual(h.get("Location"), "/hk/ended")

    def test_cannot_end_shift_mid_room_and_french(self):
        c = Client(self.port)
        c.login("maria")
        c.request("GET", "/hk/start")
        c.post("/hk/shift/start", {"activity": "rooms"})
        room, _m = hk.current(self.conn, acct(self.conn, self.ids["maria"]))
        c.request("GET", "/hk")
        c.post("/hk/room/start", {"id": room["id"]})
        c.request("GET", "/hk/more")
        st, _t, h, _d = c.post("/hk/shift/end")
        self.assertTrue(h.get("Location", "").startswith("/hk/end?"))
        c.request("GET", "/hk/more")
        c.post("/hk/lang", {"lang": "fr"})
        st, page, _h, _d = c.request("GET", "/hk")
        self.assertIn('lang="fr"', page)
        self.assertIn("Photos avant", page)

    def test_timesheet_page_for_managers_only(self):
        c = Client(self.port)
        c.login("ehk@test.example")
        st, page, _h, _d = c.request("GET", "/timesheets")
        self.assertEqual(st, 200)
        m = Client(self.port)
        m.login("maria")
        st, _p, _h, _d = m.request("GET", "/timesheets")
        self.assertEqual(st, 403)

    def test_other_hotel_room_is_refused(self):
        c = Client(self.port)
        c.login("maria")
        c.request("GET", "/hk/start")
        c.post("/hk/shift/start", {"activity": "rooms"})
        b_room = self.conn.execute(
            "SELECT id FROM day_rooms WHERE hotel_id=?",
            (self.ids["hotel_b"],)).fetchone()
        rid = b_room[0] if b_room else 999999
        c.request("GET", "/hk")
        st, _t, h, _d = c.post("/hk/room/start", {"id": rid})
        self.assertIn("err=", h.get("Location", ""))


if __name__ == "__main__":
    unittest.main()
