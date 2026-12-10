"""Owner decisions of 08.12: 25% manager checks with photo, phone
inspection screen, PMS status write-back, forgotten-shift
countermeasures, manager alerts, overtime, Lost & Found from the
phone, 7-day photo retention, the phone app's script and room
statistics."""
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from helpers import JPEG, Client, acct, load_board, make_fixture, start_server

from bellmanboard import clock, hk, pms, services, stats


class RulesTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.board = load_board(self.conn, self.ids)
        self.hid = self.ids["hotel"]
        self.gm = acct(self.conn, self.ids["gm"])
        self.maria = acct(self.conn, self.ids["maria"])

    def tearDown(self):
        clock.set_now(None)
        self.conn.close()

    def clean(self, who, n=1):
        done = []
        for _i in range(n):
            room, _m = hk.current(self.conn, who)
            if room is None:
                break
            hk.start_room(self.conn, who, room["id"])
            if hk.photos_needed(room["kind"]) == (0, 0):
                hk.stop_room(self.conn, who, room["id"])
            else:
                hk.add_photos(self.conn, who, room["id"], [
                    ("p%d.jpg" % i, "image/jpeg") for i in range(6)])
            done.append(room)
        return done

    def test_writeback_queue_retry_and_supersede(self):
        owner = acct(self.conn, self.ids["owner"])
        pms.save_connection(self.conn, owner, self.hid, system="HotelKey",
                            source="upload", location="", secret="Bearer x",
                            fmt="csv", interval_minutes=60, active=True,
                            profile={})
        with self.assertRaises(ValueError):
            pms.save_writeback(self.conn, owner, self.hid, True,
                               "http://pms.example/x", "POST", "")
        pms.save_writeback(self.conn, owner, self.hid, True,
                           "https://pms.example/rooms/{room}", "PUT",
                           '{"room": "{room}", "status": "{status}"}')
        self.conn.execute("UPDATE hotels SET inspect_percent=0")
        self.conn.commit()
        hk.start_shift(self.conn, self.maria, "rooms")
        room = self.clean(self.maria)[0]
        q = pms.outbox_state(self.conn, self.hid)
        self.assertEqual((q[0]["room_number"], q[0]["status"]),
                         (room["number"], "clean"))
        calls = []

        def fail(c, r, s):
            raise OSError("down")
        self.assertEqual(pms.send_outbox(self.conn, fail), 0)
        row = pms.outbox_state(self.conn, self.hid)[0]
        self.assertEqual(row["attempts"], 1)
        self.assertIsNone(row["sent_at"])
        clock.set_now(clock.now_utc() + timedelta(minutes=2))
        pms.send_outbox(self.conn, lambda c, r, s: calls.append((r, s)))
        self.assertEqual(calls, [(room["number"], "clean")])
        # PMS down while statuses pile up; back: oldest first, and a room's
        # older status is replaced by its newer one (never sent after it)
        for room_no, st in (("102", "dirty"), ("103", "clean"),
                            ("102", "clean"), ("103", "inspected")):
            pms.queue_status(self.conn, self.hid, room_no, st)
        self.conn.commit()
        pms.send_outbox(self.conn, fail)
        calls.clear()
        clock.set_now(clock.now_utc() + timedelta(minutes=10))
        pms.send_outbox(self.conn, lambda c, r, s: calls.append((r, s)))
        self.assertEqual(calls, [("102", "clean"), ("103", "inspected")])
        self.assertEqual(pms._render('{"r": "{room}"}', 'a"b', "clean"),
                         '{"r": "a\\"b"}')

    def test_idle_shift_is_closed_at_last_action_and_flagged(self):
        start = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
        clock.set_now(start)
        hk.start_shift(self.conn, self.maria, "rooms")
        hk.touch(self.conn, self.maria)
        clock.set_now(start + timedelta(minutes=50))
        alerts = hk.manager_alerts(self.conn, self.hid)
        self.assertTrue(any("forgot End Shift" in a[1] for a in alerts))
        clock.set_now(start + timedelta(hours=2))
        self.assertEqual(hk.close_idle_shifts(self.conn, self.hid), 0)
        clock.set_now(start + timedelta(hours=3, minutes=1))
        self.assertEqual(hk.close_idle_shifts(self.conn, self.hid), 1)
        s = self.conn.execute("SELECT * FROM shifts WHERE account_id=?",
                              (self.ids["maria"],)).fetchone()
        self.assertEqual(s["ended_at"], s["last_activity"])
        self.assertEqual(s["auto_closed"], 1)
        self.assertTrue(any("closed it at the last action" in a[1]
                            for a in hk.manager_alerts(self.conn, self.hid)))

    def test_trainee_is_not_idle_while_her_trainer_works(self):
        start = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
        clock.set_now(start)
        day = clock.hotel_today(self.conn, self.hid)
        hk.set_training(self.conn, self.gm, day, self.ids["anna"],
                        self.ids["maria"])
        anna = acct(self.conn, self.ids["anna"])
        hk.start_shift(self.conn, anna, "rooms")
        hk.start_shift(self.conn, self.maria, "rooms")   # the trainee
        for h in range(1, 6):
            clock.set_now(start + timedelta(hours=h))
            hk.touch(self.conn, anna)
            self.assertEqual(hk.close_idle_shifts(self.conn, self.hid), 0)
            self.assertFalse(any("Maria" in a[1] and "forgot" in a[1]
                                 for a in hk.manager_alerts(self.conn,
                                                            self.hid)))
        # the trainer stops: three hours later both are closed
        clock.set_now(start + timedelta(hours=8, minutes=1))
        self.assertEqual(hk.close_idle_shifts(self.conn, self.hid), 2)

    def test_overtime_and_break_warnings(self):
        start = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)
        clock.set_now(start)
        hk.start_shift(self.conn, self.maria, "laundry")
        clock.set_now(start + timedelta(hours=5, minutes=5))
        hk.touch(self.conn, self.maria)
        self.assertTrue(hk.needs_break(self.conn, self.maria))
        texts = [a[1] for a in hk.manager_alerts(self.conn, self.hid)]
        self.assertTrue(any("without a break" in t for t in texts))
        clock.set_now(start + timedelta(hours=8, minutes=30))
        hk.touch(self.conn, self.maria)
        texts = [a[1] for a in hk.manager_alerts(self.conn, self.hid)]
        self.assertTrue(any("overtime" in t for t in texts))
        hk.end_shift(self.conn, self.maria)
        ot = hk.overtime_summary(self.conn, self.gm, "2026-12-07",
                                 "2026-12-13")
        self.assertEqual(ot[0][2], 0.5)            # daily overtime

    def test_lost_and_found_from_the_phone(self):
        hk.start_shift(self.conn, self.maria, "rooms")
        room, _m = hk.current(self.conn, self.maria)
        with self.assertRaises(ValueError):
            hk.report_found(self.conn, self.maria, "Phone", None)
        iid = hk.report_found(self.conn, self.maria, "Black phone",
                              ("f.jpg", "image/jpeg"), room["id"])
        item = self.conn.execute("SELECT * FROM lost_found WHERE id=?",
                                 (iid,)).fetchone()
        self.assertEqual((item["description"], item["room_id"]),
                         ("Black phone", room["room_id"]))

    def test_photos_are_kept_seven_days(self):
        storage = tempfile.mkdtemp()
        for name in ("old.jpg", "new.jpg"):
            with open(os.path.join(storage, name), "wb") as fh:
                fh.write(b"x")
        dr = self.board["101"]["id"]
        now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
        for name, at in (("old.jpg", now - timedelta(days=8)),
                         ("new.jpg", now - timedelta(days=2))):
            self.conn.execute(
                "INSERT INTO clean_photos(hotel_id, day_room_id, phase, "
                "stored_name, uploaded_by, uploaded_at) VALUES "
                "(?,?,'before',?,?,?)", (self.hid, dr, name,
                                          self.ids["gm"], clock.iso(at)))
        self.conn.commit()
        clock.set_now(now)
        self.assertEqual(services.purge_old_photos(self.conn, storage), 1)
        self.assertEqual(sorted(os.listdir(storage)), ["new.jpg"])

    def test_room_statistics(self):
        self.conn.execute("UPDATE hotels SET inspect_percent=0")
        self.conn.commit()
        hk.start_shift(self.conn, self.maria, "rooms")
        cleaned = self.clean(self.maria, 3)
        day = services.today(self.conn, self.gm)
        rows = stats.room_stats(self.conn, self.hid, day, day)
        nums = {r["number"]: r for r in rows}
        for r in cleaned:
            self.assertEqual(nums[r["number"]]["cleans"], 1)
        days, people = stats.room_history(self.conn, self.hid,
                                          cleaned[0]["room_id"], day, day)
        self.assertEqual(days[0][1], 1)
        self.assertEqual(people[0][0], "Maria")


class PhoneHttpTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.board = load_board(self.conn, self.ids)
        self.server, self.port = start_server(self.ids["_db"])

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def test_script_only_on_phone_pages_and_files_served(self):
        c = Client(self.port)
        c.login("gm@test.example")
        # His own landing carries only the asked-once push card
        # (owner, 10.12); every other panel page still runs no script.
        st, _t, h, _d = c.request("GET", "/rooms")
        self.assertIn("script-src 'self'", h["Content-Security-Policy"])
        st, _t, h, _d = c.request("GET", "/floorplan")
        self.assertIn("script-src 'none'", h["Content-Security-Policy"])
        m = Client(self.port)
        m.login("maria")
        st, page, h, _d = m.request("GET", "/hk")
        self.assertIn("script-src 'self'", h["Content-Security-Policy"])
        self.assertIn('src="/assets/app.js"', page)
        self.assertIn('rel="manifest"', page)
        for path, ctype in (("/assets/app.js", "javascript"),
                            ("/sw.js", "javascript"),
                            ("/hk/manifest.webmanifest", "manifest"),
                            ("/assets/icon-192.png", "image/png"),
                            ("/hk/offline", "text/html")):
            st, _t, h, _d = Client(self.port).request("GET", path)
            self.assertEqual(st, 200, path)
            self.assertIn(ctype, h["Content-Type"], path)
        st, body, _h, _d = m.request("GET", "/hk/state")
        self.assertIn('"sig"', body)

    def test_manager_checks_on_phone_with_photo(self):
        self.conn.execute("UPDATE hotels SET inspect_percent=100")
        self.conn.commit()
        maria = acct(self.conn, self.ids["maria"])
        hk.start_shift(self.conn, maria, "rooms")
        room, _m = hk.current(self.conn, maria)
        hk.start_room(self.conn, maria, room["id"])
        if hk.photos_needed(room["kind"]) == (0, 0):
            hk.stop_room(self.conn, maria, room["id"])
        else:
            hk.add_photos(self.conn, maria, room["id"],
                          [("p%d.jpg" % i, "image/jpeg") for i in range(6)])
        c = Client(self.port)
        c.login("fom@test.example")
        st, page, _h, _d = c.request("GET", "/inspect")
        self.assertIn(room["number"], page)
        st, page, _h, _d = c.request("GET", "/inspect/%d" % room["id"])
        self.assertNotIn('value="pass"', page)          # photo first
        c.upload("/inspect/photo", {"id": room["id"], "client_id": "abc"},
                 [("photos", "i.jpg", JPEG)])
        c.request("GET", "/inspect/%d" % room["id"])
        c.upload("/inspect/photo", {"id": room["id"], "client_id": "abc"},
                 [("photos", "i.jpg", JPEG)])          # retry: no copy
        self.assertEqual(len(services.inspection_photos(self.conn,
                                                        room["id"])), 1)
        st, page, _h, _d = c.request("GET", "/inspect/%d" % room["id"])
        self.assertIn('value="pass"', page)
        c.post("/inspect/decide", {"id": room["id"], "result": "pass"})
        st2 = self.conn.execute("SELECT status FROM day_rooms WHERE id=?",
                                (room["id"],)).fetchone()[0]
        self.assertEqual(st2, "done")
        st, page, _h, _d = c.request("GET", "/stats/rooms")
        self.assertEqual(st, 403)     # FOM: no statistics
        g = Client(self.port)
        g.login("gm@test.example")
        st, page, _h, _d = g.request("GET", "/stats/rooms")
        self.assertEqual(st, 200)
        self.assertIn(room["number"], page)
        st, page, _h, _d = g.request(
            "GET", "/stats/rooms?room=%s" % room["number"])
        self.assertIn("Who cleaned it", page)

    def test_found_item_and_photo_dedupe_over_http(self):
        m = Client(self.port)
        m.login("maria")
        m.request("GET", "/hk/start")
        m.post("/hk/shift/start", {"activity": "rooms"})
        room, _m = hk.current(self.conn, acct(self.conn, self.ids["maria"]))
        m.request("GET", "/hk")
        m.post("/hk/room/start", {"id": room["id"]})
        if hk.photos_needed(room["kind"]) != (0, 0):
            for _i in range(2):
                m.upload("/hk/room/photos", {"id": room["id"],
                                             "client_id": "same"},
                         [("photos", "a.jpg", JPEG)])
            self.assertEqual(hk.photo_counts(self.conn, room["id"])["before"],
                             1)
        m.request("GET", "/hk/found")
        st, _t, h, _d = m.upload("/hk/found", {"text": "Ring",
                                               "room": room["id"]},
                                 [("photo", "r.jpg", JPEG)])
        self.assertEqual(st, 303)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM lostfound_photos").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
