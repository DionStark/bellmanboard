"""Per-hotel health check (owner, 08.12): by hand from System, nightly at
a quiet hour; checks only read (staff never notice); history, a hint per
problem, a downloadable report."""
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta

from helpers import (Client, acct, load_board, make_fixture, start_server)

from bellmanboard import backup, clock, hk, hotelcheck, xlsxio


def jpeg(storage, name):
    os.makedirs(storage, exist_ok=True)
    with open(os.path.join(storage, name), "wb") as fh:
        fh.write(b"\xff\xd8\xff\xe0" + name.encode() * 20)


class HotelChecksTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        load_board(self.conn, self.ids)
        self.db = self.ids["_db"]
        self.storage = os.path.join(os.path.dirname(self.db), "uploads")
        self.bdir = tempfile.mkdtemp(prefix="bb-hc-")
        self.A = self.ids["hotel"]

    def tearDown(self):
        clock.set_now(None)
        self.conn.close()

    def by_title(self, results):
        return {r["title"]: r for r in results}

    def test_finds_problems_with_hints(self):
        maria = acct(self.conn, self.ids["maria"])
        hk.start_shift(self.conn, maria, "rooms")
        room, _m = hk.current(self.conn, maria)
        hk.start_room(self.conn, maria, room["id"])
        jpeg(self.storage, "x.jpg")
        hk.add_photos(self.conn, maria, room["id"], [("x.jpg", "image/jpeg")])
        os.unlink(os.path.join(self.storage, "x.jpg"))
        res = self.by_title(hotelcheck.check_hotel(
            self.db, self.A, self.storage, self.bdir))
        self.assertEqual(res["Photos and files"]["level"], "warn")
        self.assertIn("1 missing", res["Photos and files"]["detail"])
        self.assertEqual(res["Latest backup"]["level"], "bad")  # none yet
        self.assertTrue(res["Latest backup"]["action"])
        self.assertEqual(res["Records agree"]["level"], "ok")
        self.assertEqual(res["General Manager"]["level"], "ok")
        for r in res.values():
            if r["level"] != "ok":
                self.assertTrue(r["action"], r["title"])

    def test_read_only_and_does_not_block_staff(self):
        before = os.path.getmtime(self.db)
        size = os.path.getsize(self.db)
        # a long write by staff in progress: the check still finishes
        staff = sqlite3.connect(self.db, timeout=1)
        staff.execute("BEGIN IMMEDIATE")
        staff.execute("UPDATE hotels SET name=name WHERE id=?", (self.A,))
        results = hotelcheck.check_hotel(self.db, self.A, self.storage,
                                         self.bdir)
        staff.commit()
        staff.close()
        self.assertTrue(results)
        self.assertEqual(os.path.getsize(self.db), size)
        self.assertEqual(os.path.getmtime(self.db), before)
        ro = hotelcheck._readonly(self.db)
        with self.assertRaises(sqlite3.OperationalError):
            ro.execute("UPDATE hotels SET name='x'")
        ro.close()

    def test_history_page_report_and_nightly(self):
        backup.make_backup(self.db, self.bdir, storage_dir=self.storage)
        server, port = start_server(self.db, self.storage)
        server.app.backup_dir = self.bdir
        try:
            c = Client(port)
            c.login("operator@test.example")
            st, html, _h, _d = c.request("GET", "/operator/hotel-checks")
            self.assertEqual(st, 200)
            self.assertIn("Check all hotels", html)
            st, _t, hdrs, _d = c.post("/operator/hotel-checks/run",
                                      {"hotel": str(self.A)})
            self.assertEqual(st, 303)
            loc = hdrs["Location"]
            st, html, _h, _d = c.request("GET", loc)
            self.assertEqual(st, 200)
            for title in ("Hotel data", "Connections", "People and access",
                          "Backup"):
                self.assertIn(title, html)
            st, _t, hdrs, data = c.request("GET", loc + ".xlsx")
            self.assertEqual(st, 200)
            rows = xlsxio.read_rows(data)
            self.assertEqual(rows[0][0], "Hotel check")
            st, _t, _h, _d = c.post("/operator/hotel-checks/run",
                                    {"hotel": "all"})
            self.assertEqual(st, 303)
            # hotel staff cannot open it
            g = Client(port)
            g.login("gm@test.example")
            st, _t, _h, _d = g.request("GET", "/operator/hotel-checks")
            self.assertIn(st, (403, 404))
        finally:
            server.shutdown()
            server.server_close()
        n = self.conn.execute("SELECT COUNT(*) FROM hotel_checks").fetchone()
        self.assertGreaterEqual(n[0], 3)
        tz = clock.hotel_tz(self.conn, self.A)
        day = datetime.fromisoformat(clock.hotel_today(self.conn, self.A))
        clock.set_now((day + timedelta(days=1)).replace(hour=14, tzinfo=tz))
        self.assertEqual(hotelcheck.nightly(self.conn, self.db, self.storage,
                                            self.bdir), 0)   # not quiet
        clock.set_now((day + timedelta(days=1)).replace(hour=3, minute=10,
                                                        tzinfo=tz))
        made = hotelcheck.nightly(self.conn, self.db, self.storage, self.bdir)
        self.assertGreaterEqual(made, 1)
        self.assertEqual(hotelcheck.nightly(self.conn, self.db, self.storage,
                                            self.bdir), 0)   # once a night


if __name__ == "__main__":
    unittest.main()
