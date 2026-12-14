"""Next block 09.12 -- small targeted tests only (testing split: the full,
load, extreme and security tests are Miko's, see docs/TESTS-FOR-MIKO.md).

Night Auditor rights and checklist, photo remarks (maintenance ->
ticket, housekeeper -> redo, fixed with a photo, other hotel refused),
and that the phone screens open for the roles that need them."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import JPEG, PASSWORD, Client, acct, load_board, make_fixture, \
    start_server

from bellmanboard import auth, clock, hk, nightaudit, remarks, roles, \
    services
from datetime import datetime, timezone


def _photo(storage, name="p.jpg"):
    os.makedirs(storage, exist_ok=True)
    with open(os.path.join(storage, name), "wb") as fh:
        fh.write(JPEG)
    return (name, "image/jpeg")


class NextBlockTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.board = load_board(self.conn, self.ids)
        self.storage = os.path.join(self.ids["_tmp"], "uploads")
        self.ids["na"] = auth.create_account(
            self.conn, email="na@test.example", full_name="Nina Night",
            role="NIGHT_AUDITOR", password=PASSWORD,
            hotel_id=self.ids["hotel"], created_by=self.ids["owner"])

    def tearDown(self):
        clock.set_now(None)
        self.conn.close()

    def a(self, key):
        return acct(self.conn, self.ids[key])

    # ------------------------------------------------------ night auditor
    def test_night_auditor_rights(self):
        caps = roles.caps_for("NIGHT_AUDITOR")
        for need in ("nightaudit.perform", "guest_requests.manage",
                     "tickets.create", "incidents.manage",
                     "lostfound.manage", "rounds.perform",
                     "handover.comment"):
            self.assertIn(need, caps)
        for never in ("staff.view", "staff.manage", "stats.view",
                      "stats.person", "settings.view", "payroll.view",
                      "timers.view"):
            self.assertNotIn(never, caps)
        self.assertEqual(roles.SUPERIOR["NIGHT_AUDITOR"], "FOM")

    def test_checklist_closes_into_morning_handover(self):
        # 02:00 Edmonton on 9 Dec closes the business date 8 Dec
        clock.set_now(datetime(2026, 12, 9, 9, 0, tzinfo=timezone.utc))
        na = self.a("na")
        hid = self.ids["hotel"]
        self.assertEqual(nightaudit.business_date(self.conn, hid),
                         "2026-12-08")
        nightaudit.start(self.conn, na)
        _a, rows, _d = nightaudit.progress(self.conn, na)
        first, second = rows[0][0], rows[1][0]
        with self.assertRaises(ValueError):        # a problem needs a note
            nightaudit.mark(self.conn, na, first["id"], "issue", "")
        nightaudit.mark(self.conn, na, first["id"], "issue",
                        "Room 104 no-show not posted")
        with self.assertRaises(ValueError):        # points left
            nightaudit.close(self.conn, na, "")
        # still the same audit after "midnight" passes and a restart
        clock.set_now(datetime(2026, 12, 9, 11, 0, tzinfo=timezone.utc))
        _a, rows, done = nightaudit.progress(self.conn, na)
        self.assertEqual(done, 1)
        for it, m in rows:
            if m is None:
                nightaudit.mark(self.conn, na, it["id"], "done")
        morning = nightaudit.close(self.conn, na, "Quiet night")
        self.assertEqual(morning, "2026-12-09")
        notes = self.conn.execute(
            "SELECT text FROM handover_comments WHERE hotel_id=? AND date=?",
            (hid, morning)).fetchall()
        self.assertTrue(any("Room 104 no-show" in n["text"] and
                            "Quiet night" in n["text"] for n in notes))
        fom_note = self.conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE account_id=?",
            (self.ids["fom"],)).fetchone()[0]
        self.assertEqual(fom_note, 1)
        with self.assertRaises(ValueError):        # closed is closed
            nightaudit.mark(self.conn, na, second["id"], "done")

    # ------------------------------------------------------- photo remarks
    def test_remark_to_maintenance_is_a_ticket(self):
        ehk = self.a("ehk")
        room = self.board["101"]["room_id"]
        rid = remarks.create(self.conn, ehk, self.storage, "Leaking tap",
                             _photo(self.storage), "person:%d"
                             % self.ids["ivanov"], room)
        r = remarks.get_row(self.conn, rid)
        t = self.conn.execute("SELECT * FROM tickets WHERE id=?",
                              (r["ticket_id"],)).fetchone()
        self.assertEqual(t["assignee_id"], self.ids["ivanov"])
        self.assertEqual(t["room_id"], room)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM ticket_photos WHERE ticket_id=?",
            (t["id"],)).fetchone()[0], 1)
        # assignee and his manager (EHK is the sender: skipped) notified
        n = self.conn.execute("SELECT COUNT(*) FROM notifications WHERE "
                              "account_id=?", (self.ids["ivanov"],)
                              ).fetchone()[0]
        self.assertEqual(n, 1)
        services.work_ticket(self.conn, self.a("ivanov"), t["id"], "closed")
        self.assertEqual(remarks.get_row(self.conn, rid)["status"], "fixed")
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE account_id=? AND text "
            "LIKE 'Fixed by%'", (self.ids["ehk"],)).fetchone()[0], 1)

    def test_remark_to_housekeeper_sends_room_back(self):
        gm = self.a("gm")
        dr = self.board["102"]
        self.conn.execute("UPDATE day_rooms SET status='done' WHERE id=?",
                          (dr["id"],))
        self.conn.commit()
        rid = remarks.create(self.conn, self.a("hks"), self.storage,
                             "Hair in the bathroom", _photo(self.storage),
                             "person:%d" % self.ids["maria"], dr["room_id"])
        row = self.conn.execute("SELECT * FROM day_rooms WHERE id=?",
                                (dr["id"],)).fetchone()
        self.assertEqual(row["status"], "pending")
        self.assertEqual(row["assignee_id"], self.ids["maria"])
        self.assertEqual(row["priority"], 1)
        self.assertEqual(remarks.get_row(self.conn, rid)["day_room_id"],
                         dr["id"])
        # she cleans it again: finishing the room fixes the remark
        maria = self.a("maria")
        hk.start_shift(self.conn, maria, "rooms")
        self.conn.execute("UPDATE day_rooms SET status='in_progress', "
                          "started_at=? WHERE id=?", (clock.iso(), dr["id"]))
        self.conn.commit()
        services.finish_clean(self.conn, hk._actor(maria), dr["id"])
        self.assertEqual(remarks.get_row(self.conn, rid)["status"], "fixed")
        del gm

    def test_plain_remark_fixed_with_photo_and_isolation(self):
        fom = self.a("fom")
        rid = remarks.create(self.conn, fom, self.storage, "Lobby lamp off",
                             _photo(self.storage), "person:%d"
                             % self.ids["gss"])
        gss = self.a("gss")
        with self.assertRaises(ValueError):
            remarks.fix(self.conn, gss, rid, None)
        remarks.fix(self.conn, gss, rid, _photo(self.storage, "f.jpg"),
                    "bulb changed")
        self.assertEqual(remarks.get_row(self.conn, rid)["status"], "fixed")
        # another hotel's people are never accepted, nor offered
        with self.assertRaises(LookupError):
            remarks.create(self.conn, fom, self.storage, "x",
                           _photo(self.storage), "person:%d"
                           % self.ids["fom_b"])
        _teams, people = remarks.recipients(self.conn, fom)
        self.assertNotIn("person:%d" % self.ids["fom_b"],
                         [p[0] for p in people])
        with self.assertRaises(LookupError):
            remarks.get(self.conn, self.a("gm_b"), rid)
        with self.assertRaises(PermissionError):    # no right to send
            remarks.create(self.conn, self.a("ivanov"), self.storage, "x",
                           _photo(self.storage), "team:frontdesk")


    def test_remark_to_any_place_and_department(self):
        """Owner 09.12: a public area, the laundry, the stock room --
        anything, for any department."""
        gm = self.a("gm")
        zone = hk.add_task(self.conn, gm, "area", "Lobby")
        zone_id = self.conn.execute(
            "SELECT id FROM hk_tasks WHERE hotel_id=? AND name='Lobby'",
            (self.ids["hotel"],)).fetchone()["id"]
        del zone
        maria = self.a("maria")
        hk.start_shift(self.conn, maria, "areas")
        fom = self.a("fom")
        teams, _people = remarks.recipients(self.conn, fom)
        keys = [t[0] for t in teams]
        for k in ("team:public_areas", "team:stock", "team:guestservice",
                  "team:management", "team:maintenance"):
            self.assertIn(k, keys)
        self.assertNotIn("team:laundry", keys)     # nobody on laundry now
        room_id, place = remarks.resolve_where(
            self.conn, self.ids["hotel"], "zone:%d" % zone_id, "by the lift")
        self.assertEqual((room_id, place), (None, "Lobby · by the lift"))
        rid = remarks.create(self.conn, fom, self.storage, "Sofa stained",
                             _photo(self.storage), "team:public_areas",
                             room_id, place=place)
        self.assertEqual(remarks.get_row(self.conn, rid)["place"],
                         "Lobby · by the lift")
        # the housekeeper doing public areas sees it in her app and fixes
        mine = [r["id"] for r in remarks.open_for_housekeeper(self.conn,
                                                              maria)]
        self.assertIn(rid, mine)
        remarks.fix(self.conn, maria, rid, _photo(self.storage, "f.jpg"))
        self.assertEqual(remarks.get_row(self.conn, rid)["status"], "fixed")
        # stock: no room, a fixed place
        _r, place = remarks.resolve_where(self.conn, self.ids["hotel"],
                                          "place:storage", "")
        rid2 = remarks.create(self.conn, fom, self.storage,
                              "Out of bath towels", _photo(self.storage),
                              "team:stock", None, place=place)
        self.assertIn(rid2, [r["id"] for r in remarks.listing(
            self.conn, self.a("ehk"), "mine")])
        # another hotel's zone is refused
        gm_b = self.a("gm_b")
        hk.add_task(self.conn, gm_b, "area", "Pool")
        pool = self.conn.execute("SELECT id FROM hk_tasks WHERE name='Pool'"
                                 ).fetchone()["id"]
        with self.assertRaises(LookupError):
            remarks.resolve_where(self.conn, self.ids["hotel"],
                                  "zone:%d" % pool)


    def test_guest_request_reaches_the_doer(self):
        from bellmanboard import guestreq
        fos = self.a("fos")
        room = self.board["103"]["room_id"]
        maria = self.a("maria")
        hk.start_shift(self.conn, maria, "rooms")
        gid = guestreq.create(self.conn, fos, "Two extra towels", room,
                              "person:%d" % self.ids["maria"])
        self.assertIn(gid, [g["id"] for g in guestreq.for_housekeeper(
            self.conn, maria)])
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE account_id=?",
            (self.ids["maria"],)).fetchone()[0], 1)
        guestreq.finish(self.conn, maria, gid)
        g = self.conn.execute("SELECT * FROM guest_requests WHERE id=?",
                              (gid,)).fetchone()
        self.assertEqual(g["status"], "done")
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE account_id=? AND text "
            "LIKE 'Done by%'", (self.ids["fos"],)).fetchone()[0], 1)
        # to maintenance -> a ticket; closing it closes the request
        gid2 = guestreq.create(self.conn, fos, "TV remote dead", room,
                               "team:maintenance")
        tid = self.conn.execute("SELECT ticket_id FROM guest_requests WHERE "
                                "id=?", (gid2,)).fetchone()[0]
        self.assertTrue(tid)
        services.work_ticket(self.conn, self.a("gm"), tid, "closed")
        self.assertEqual(self.conn.execute(
            "SELECT status FROM guest_requests WHERE id=?",
            (gid2,)).fetchone()[0], "done")
        # FOS can close a request now; late requests alert once
        gid3 = guestreq.create(self.conn, fos, "Late check-out 14:00", room)
        clock.set_now(clock.now_utc() + __import__("datetime").timedelta(
            minutes=25))
        self.assertEqual(guestreq.alert_overdue(self.conn), 1)
        self.assertEqual(guestreq.alert_overdue(self.conn), 0)
        guestreq.finish(self.conn, fos, gid3)
        # another hotel's person is refused
        with self.assertRaises(LookupError):
            guestreq.create(self.conn, fos, "x", None,
                            "person:%d" % self.ids["fom_b"])


    def test_stock_for_the_managers(self):
        from bellmanboard import stock
        ehk = self.a("ehk")
        self.ids["store"] = auth.create_account(
            self.conn, email="store@test.example", full_name="Stan Store",
            role="STOREKEEPER", password=PASSWORD,
            hotel_id=self.ids["hotel"], created_by=self.ids["owner"])
        store = self.a("store")
        self.assertNotIn("rooms.view", roles.caps_for("STOREKEEPER"))
        self.assertEqual(roles.SUPERIOR["STOREKEEPER"], "EHK")
        services.add_supply_item(self.conn, ehk, "Bath towel", "pcs", 50)
        item = self.conn.execute("SELECT id FROM supply_items").fetchone()[0]
        stock.move(self.conn, store, item, 60, "restock")
        stock.move(self.conn, store, item, -20, "use")     # 40 < par 50
        stock.move(self.conn, store, item, -1, "use")      # still low
        n = self.conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE account_id=? AND text "
            "LIKE 'Below par%'", (self.ids["store"],)).fetchone()[0]
        self.assertEqual(n, 1)                             # told once
        rows = stock.purchase_list(self.conn, store)
        self.assertEqual(rows[0]["need"], 11)
        stock.save_supplier(self.conn, store, "Linen Co")
        sid = self.conn.execute("SELECT id FROM suppliers").fetchone()[0]
        stock.set_item_supplier(self.conn, store, item, sid)
        oid = stock.orders_from_list(self.conn, store)[0]
        self.assertEqual(stock.orders_from_list(self.conn, store), [])
        stock.set_order_status(self.conn, store, oid, "sent")
        stock.set_order_status(self.conn, store, oid, "received")
        self.assertEqual(self.conn.execute(
            "SELECT stock FROM supply_items").fetchone()[0], 50)
        cid = stock.start_count(self.conn, store)
        stock.save_counts(self.conn, store, cid, {item: 47})
        self.assertEqual(stock.close_count(self.conn, store, cid),
                         [("Bath towel", 50, 47)])
        # a housekeeper asks from the floor; the team gets a task
        rid = stock.request(self.conn, self.a("maria"), "", item, 5,
                            "floor 1 closet")
        self.assertTrue(self.conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE account_id=? AND text "
            "LIKE 'Running low%'", (self.ids["store"],)).fetchone()[0])
        stock.finish_request(self.conn, store, rid, issue=True)
        self.assertEqual(self.conn.execute(
            "SELECT stock FROM supply_items").fetchone()[0], 42)
        with self.assertRaises(LookupError):          # other hotel's item
            stock.request(self.conn, self.a("gm_b"), "", item, 1)


    def test_housekeeper_efficiency_and_pauses(self):
        """Owner 09.12: fast rooms but a long pause after -- it shows."""
        from bellmanboard import insights
        from datetime import timedelta
        maria = self.a("maria")
        hk.start_shift(self.conn, maria, "rooms")
        t0 = clock.now_utc()
        sid = self.conn.execute("SELECT id FROM shifts").fetchone()[0]
        self.conn.execute("UPDATE shifts SET started_at=? WHERE id=?",
                          (clock.iso(t0 - timedelta(minutes=120)), sid))
        for i, (a, b) in enumerate(((115, 95), (40, 20))):  # 55 min pause
            dr = self.board[["101", "102"][i]]
            self.conn.execute(
                "INSERT INTO cleaning_sessions(hotel_id, day_room_id, "
                "cleaner_id, recorded_by, started_at, finished_at) VALUES "
                "(?,?,?,?,?,?)", (self.ids["hotel"], dr["id"],
                                  self.ids["maria"], self.ids["maria"],
                                  clock.iso(t0 - timedelta(minutes=a)),
                                  clock.iso(t0 - timedelta(minutes=b))))
        self.conn.commit()
        day = services.today(self.conn, maria)
        e = insights.efficiency(self.conn, self.ids["hotel"], day, day)
        me = e[self.ids["maria"]]
        self.assertEqual(me["gaps"][0]["minutes"], 55)
        self.assertEqual((me["gaps"][0]["after"], me["gaps"][0]["before"]),
                         ("101", "102"))
        self.assertEqual(me["useful_pct"], 33)          # 40 of 120 min
        # 20 min with no room now -> supervisors told once
        self.assertEqual(insights.alert_long_pauses(self.conn), 1)
        self.assertEqual(insights.alert_long_pauses(self.conn), 0)
        self.assertTrue(self.conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE account_id=? AND text "
            "LIKE 'Maria%no room%'", (self.ids["hks"],)).fetchone()[0])


class PhoneScreensTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        load_board(self.conn, self.ids)
        self.ids["na"] = auth.create_account(
            self.conn, email="na@test.example", full_name="Nina Night",
            role="NIGHT_AUDITOR", password=PASSWORD,
            hotel_id=self.ids["hotel"], created_by=self.ids["owner"])
        self.server, self.port = start_server(self.ids["_db"])

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def client(self, email):
        c = Client(self.port)
        c.login(email)
        return c

    def test_screens_per_role(self):
        cases = {
            "gm@test.example": ["/m", "/m/rooms", "/m/remark", "/m/remarks",
                                "/m/tickets", "/m/requests", "/m/audit",
                                "/night-audit", "/remarks", "/stats/ops",
                                "/stats/housekeepers", "/menu", "/me"],
            "na@test.example": ["/m", "/m/audit", "/m/requests",
                                "/m/tickets", "/m/rooms", "/night-audit"],
            "gss@test.example": ["/m", "/m/requests", "/m/rooms",
                                 "/m/remark", "/m/stock/request"],
            "ehk@test.example": ["/m/stock", "/m/stock/count",
                                 "/supplies/purchase", "/supplies/orders",
                                 "/supplies/count", "/supplies/requests",
                                 "/supplies/suppliers", "/m/photos"],
            "owner@test.example": ["/m", "/m/hotels",
                                   "/m/hotels/%d" % self.ids["hotel"],
                                   "/m/system"],
        }
        for email, paths in cases.items():
            c = self.client(email)
            for path in paths:
                st, body, _h, _d = c.request("GET", path)
                self.assertEqual(st, 200, (email, path))
                self.assertNotIn("monospace", body)
        na = self.client("na@test.example")
        for path in ("/m/remark", "/stats", "/staff", "/settings"):
            self.assertEqual(na.request("GET", path)[0], 403, path)
        # a phone lands on /m after signing in
        c = Client(self.port)
        c.login("fom@test.example")
        st, _b, h, _d = c.request("GET", "/", headers={
            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like "
                          "Mac OS X) Mobile/15E148"})
        self.assertEqual(h.get("Location"), "/m")

    def test_housekeeper_sees_her_photos(self):
        """Owner 09.12: the photo slots showed a tick, not the picture."""
        maria = acct(self.conn, self.ids["maria"])
        hk.start_shift(self.conn, maria, "rooms")
        room, _mode = hk.current(self.conn, maria)
        hk.start_room(self.conn, maria, room["id"])
        c = Client(self.port)
        c.login("maria")
        c.request("GET", "/hk")
        st, _b, _h, _d = c.upload("/hk/room/photos", {"id": room["id"]},
                                  {"photos": ("a.jpg", JPEG)})
        st, body, _h, _d = c.request("GET", "/hk")
        m = re.search(r'/hk/photo/(\d+)', body)
        self.assertIsNotNone(m)
        self.assertEqual(c.request("GET", m.group(0))[0], 200)
        anna = Client(self.port)
        anna.login("anna")
        self.assertEqual(anna.request("GET", m.group(0))[0], 404)

    def test_no_two_factor_for_anybody(self):
        """Owner, 09.12: two-factor sign-in removed for every role, even
        with the old server switch still set and an old key stored."""
        os.environ["BB_REQUIRE_2FA"] = "1"
        try:
            self.conn.execute("UPDATE accounts SET totp_enabled=1 WHERE id=?",
                              (self.ids["gm"],))
            self.conn.commit()
            for email in ("gm@test.example", "owner@test.example",
                          "operator@test.example"):
                st, loc = Client(self.port).login(email)
                self.assertEqual((st, loc), (303, "/"), email)
            self.assertEqual(Client(self.port).request(
                "GET", "/login/2fa")[0], 404)
        finally:
            os.environ.pop("BB_REQUIRE_2FA", None)

    def test_room_photos_easy_to_find(self):
        """Owner 09.12: tap a room, see its photos; a Photos screen."""
        maria = acct(self.conn, self.ids["maria"])
        hk.start_shift(self.conn, maria, "rooms")
        room, _mode = hk.current(self.conn, maria)
        hk.start_room(self.conn, maria, room["id"])
        c = Client(self.port)
        c.login("maria")
        c.request("GET", "/hk")
        c.upload("/hk/room/photos", {"id": room["id"]},
                 {"photos": ("a.jpg", JPEG)})
        pid = self.conn.execute("SELECT id FROM clean_photos").fetchone()[0]
        gm = Client(self.port)
        gm.login("gm@test.example")
        for path in ("/rooms/%d" % room["id"], "/m/rooms/%d" % room["id"],
                     "/m/photos"):
            st, body, _h, _d = gm.request("GET", path)
            self.assertEqual(st, 200, path)
            self.assertIn("/photos/file/%d" % pid, body, path)
        st, body, _h, _d = gm.request("GET", "/rooms")
        # a manager's click opens the room beside the board (13.12),
        # with a link from there to its full card and photos
        self.assertIn("room=%d" % room["id"], body)
        st, body, _h, _d = gm.request("GET", "/rooms?room=%d" % room["id"])
        self.assertIn('href="/rooms/%d?date=' % room["id"], body)

    def test_remark_through_the_phone_form(self):
        c = self.client("ehk@test.example")
        c.request("GET", "/m/remark")
        st, _b, h, _d = c.upload("/m/remark", {
            "text": "Stain on carpet, floor 1", "target": "team:maintenance",
            "room": ""}, {"photo": ("a.jpg", JPEG)})
        self.assertEqual(st, 303)
        self.assertTrue(h["Location"].startswith("/m/remarks/"))
        st, body, _h, _d = c.request("GET", h["Location"].split("?")[0])
        self.assertEqual(st, 200)
        self.assertIn("Stain on carpet", body)
        self.assertIn("/photo/remark/", body)


if __name__ == "__main__":
    unittest.main()
