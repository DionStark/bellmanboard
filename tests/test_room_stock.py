"""Room stock per hotel: numbering builder, Owner onboarding path
(owner-only since 09.12 evening), safe room deletion, and erasing a
whole hotel."""
import os
import unittest

from helpers import (Client, acct, load_board, make_fixture, start_server)

from bellmanboard import services


class RoomStockTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.owner = acct(self.conn, self.ids["owner"])
        self.gm = acct(self.conn, self.ids["gm"])

    def tearDown(self):
        self.conn.close()

    def numbers(self, hid):
        return [r["number"] for r in self.conn.execute(
            "SELECT number FROM rooms WHERE hotel_id=? ORDER BY id", (hid,))]

    def test_numbering_schemes(self):
        p = services.plan_room_numbers("", 2, 3, 3, "floor2")
        self.assertEqual([n for n, _b, _f in p],
                         ["201", "202", "203", "301", "302", "303"])
        self.assertEqual(p[3][2], "3")
        p = services.plan_room_numbers("Tower", 1, 1, 2, "floor3")
        self.assertEqual([n for n, _b, _f in p], ["1001", "1002"])
        self.assertEqual(p[0][1], "Tower")
        p = services.plan_room_numbers("", 1, 2, 2, "sequential", "WW-")
        self.assertEqual([n for n, _b, _f in p],
                         ["WW-1", "WW-2", "WW-3", "WW-4"])
        for bad in [(3, 2, 5, "floor2"), (1, 1, 0, "floor2"),
                    (1, 1, 120, "floor2"), (1, 1, 5, "nope")]:
            with self.assertRaises(ValueError):
                services.plan_room_numbers("", *bad)

    def test_owner_builds_new_hotel(self):
        hid = services.create_hotel(self.conn, self.owner, "Pilot",
                                    ["GM"], "America/Edmonton", 30)
        planned = services.plan_room_numbers("", 2, 4, 8, "floor2")
        planned += services.plan_room_numbers("Annex", 1, 1, 6,
                                              "sequential", "A")
        self.assertEqual(services.add_planned_rooms(
            self.conn, self.owner, hid, planned), 30)
        summary = services.room_stock_summary(self.conn, hid)
        self.assertEqual(sum(r["n"] for r in summary), 30)
        self.assertIn("A6", self.numbers(hid))
        # duplicates are refused as a whole, nothing half-written
        with self.assertRaises(ValueError):
            services.add_planned_rooms(self.conn, self.owner, hid,
                                       services.plan_room_numbers(
                                           "", 4, 5, 8, "floor2"))
        self.assertEqual(len(self.numbers(hid)), 30)

    def test_stock_is_owner_only(self):
        # since 09.12 (evening) no hotel role builds the room stock,
        # not even the GM for the GM's own hotel
        planned = services.plan_room_numbers("", 3, 3, 2, "floor2")
        services.add_planned_rooms(self.conn, self.owner,
                                   self.ids["hotel"], planned)
        self.assertIn("301", self.numbers(self.ids["hotel"]))
        for key in ("gm", "agm", "om", "fom", "ehk", "operator"):
            with self.assertRaises(PermissionError, msg=key):
                services.add_planned_rooms(self.conn, acct(
                    self.conn, self.ids[key]), self.ids["hotel"], planned)

    def test_delete_room_only_when_unused(self):
        load_board(self.conn, self.ids)          # puts 101..103 to work
        used = self.conn.execute(
            "SELECT id FROM rooms WHERE hotel_id=? AND number='101'",
            (self.ids["hotel"],)).fetchone()[0]
        free = services.add_room(self.conn, self.owner, "199", "", "1",
                                 hotel_id=self.ids["hotel"])
        with self.assertRaises(ValueError):
            services.delete_room(self.conn, self.owner, used,
                                 hotel_id=self.ids["hotel"])
        services.delete_room(self.conn, self.owner, free,
                             hotel_id=self.ids["hotel"])
        self.assertNotIn("199", self.numbers(self.ids["hotel"]))
        b_room = self.conn.execute(
            "SELECT id FROM rooms WHERE hotel_id=?",
            (self.ids["hotel_b"],)).fetchone()[0]
        with self.assertRaises(LookupError):
            services.delete_room(self.conn, self.owner, b_room,
                                 hotel_id=self.ids["hotel"])

    def test_delete_hotel_erases_everything_and_spares_others(self):
        load_board(self.conn, self.ids)
        hid, other = self.ids["hotel"], self.ids["hotel_b"]
        before_b = services.hotel_footprint(self.conn, other)
        with self.assertRaises(ValueError):
            services.delete_hotel(self.conn, self.owner, hid, "Hotel")
        with self.assertRaises(PermissionError):
            services.delete_hotel(self.conn, self.gm, hid, "Hotel A")
        services.delete_hotel(self.conn, self.owner, hid, "Hotel A")
        self.assertEqual(services.hotel_footprint(self.conn, hid), {})
        self.assertEqual(services.hotel_footprint(self.conn, other),
                         before_b)
        self.assertEqual(self.conn.execute(
            "PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM accounts WHERE hotel_id=?",
            (hid,)).fetchone()[0], 0)


class RoomStockHttpTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.server, self.port = start_server(self.ids["_db"])

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def test_owner_flow_and_access(self):
        c = Client(self.port)
        c.login("owner@test.example")
        st, _t, h, _d = c.post("/admin/hotels/create", {
            "name": "Pilot", "tz": "America/Edmonton", "planned": "12",
            "roles": "GM"})
        self.assertEqual(st, 303)
        self.assertIn("/admin/rooms?hotel=", h.get("Location"))
        hid = int(h["Location"].split("hotel=")[1].split("&")[0])
        st, page, _h, _d = c.request(
            "GET", "/admin/rooms?hotel=%d&preview=1&floor_from=2&floor_to=3"
            "&per_floor=6&numbering=floor2&start=1" % hid)
        self.assertEqual(st, 200)
        self.assertIn("206", page)
        self.assertNotIn("WW-", page)
        st, _t, _h, _d = c.post("/admin/rooms/build", {
            "hotel": hid, "floor_from": "2", "floor_to": "3",
            "per_floor": "6", "numbering": "floor2", "start": "1"})
        self.assertEqual(st, 303)
        n = self.conn.execute("SELECT COUNT(*) FROM rooms WHERE hotel_id=?",
                              (hid,)).fetchone()[0]
        self.assertEqual(n, 12)
        # wrong confirmation keeps the hotel
        c.post("/admin/hotels/delete", {"hotel": hid, "confirm": "pilot"})
        self.assertIsNotNone(self.conn.execute(
            "SELECT 1 FROM hotels WHERE id=?", (hid,)).fetchone())
        st, _t, h, _d = c.post("/admin/hotels/delete",
                               {"hotel": hid, "confirm": "Pilot"})
        self.assertEqual(st, 303)
        self.assertIsNone(self.conn.execute(
            "SELECT 1 FROM hotels WHERE id=?", (hid,)).fetchone())
        backups = os.listdir(self.server.app.backup_dir)
        self.assertTrue(any(f.endswith(".bbk") for f in backups))

    def test_owner_groups_hotels_into_a_chain(self):
        c = Client(self.port)
        c.login("owner@test.example")
        st, _t, _h, _d = c.post("/admin/chains/save", {
            "name": "Prairie Inns", "owner": "J. Smith",
            "contact": "js@example.com"})
        self.assertEqual(st, 303)
        cid = self.conn.execute("SELECT id FROM chains WHERE name=?",
                                ("Prairie Inns",)).fetchone()[0]
        for hid in (self.ids["hotel"], self.ids["hotel_b"]):
            st, _t, _h, _d = c.post("/admin/hotels/chain",
                                    {"hotel": hid, "chain": cid})
            self.assertEqual(st, 303)
        st, page, _h, _d = c.request("GET", "/admin/hotels")
        self.assertEqual(st, 200)
        self.assertIn("Prairie Inns", page)
        self.assertIn("J. Smith", page)
        # same name twice is refused
        c.post("/admin/chains/save", {"name": "prairie inns"})
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM chains").fetchone()[0], 1)
        # a hotel back to independent, then removing the chain keeps hotels
        c.post("/admin/hotels/chain", {"hotel": self.ids["hotel_b"],
                                       "chain": ""})
        self.assertIsNone(self.conn.execute(
            "SELECT chain_id FROM hotels WHERE id=?",
            (self.ids["hotel_b"],)).fetchone()[0])
        c.post("/admin/chains/delete", {"id": cid})
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM hotels WHERE id IN (?,?)",
            (self.ids["hotel"], self.ids["hotel_b"])).fetchone()[0], 2)
        self.assertIsNone(self.conn.execute(
            "SELECT chain_id FROM hotels WHERE id=?",
            (self.ids["hotel"],)).fetchone()[0])
        # a chain gives hotel staff nothing: GM still cannot open owner pages
        g = Client(self.port)
        g.login("gm@test.example")
        self.assertEqual(g.post("/admin/chains/save",
                                {"name": "X"})[0], 403)

    def test_hotel_staff_cannot_reach_owner_pages(self):
        for key in ("gm", "fom", "operator"):
            c = Client(self.port)
            c.login("%s@test.example" % key)
            st, _t, _h, _d = c.request(
                "GET", "/admin/rooms?hotel=%d" % self.ids["hotel_b"])
            self.assertEqual(st, 403, key)
            st, _t, _h, _d = c.post("/admin/hotels/delete", {
                "hotel": self.ids["hotel_b"], "confirm": "Hotel B"})
            self.assertEqual(st, 403, key)
        self.assertIsNotNone(self.conn.execute(
            "SELECT 1 FROM hotels WHERE id=?",
            (self.ids["hotel_b"],)).fetchone())

    def test_stock_page_has_no_hotel_specific_defaults(self):
        # the room stock is the Owner's page since 09.12 (evening)
        c = Client(self.port)
        c.login("owner@test.example")
        st, page, _h, _d = c.request(
            "GET", "/admin/rooms?hotel=%d" % self.ids["hotel"])
        self.assertEqual(st, 200)
        self.assertNotIn('value="Main"', page)
        self.assertNotIn("WW-", page)


if __name__ == "__main__":
    unittest.main()
