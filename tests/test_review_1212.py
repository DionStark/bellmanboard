"""Review of 12.12 -- regressions for the bugs the review found."""
import os
import sys
import unittest
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import JPEG, Client, acct, load_board, make_fixture, \
    start_server

from bellmanboard import clock, hk, insights, services


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.board = load_board(self.conn, self.ids)

    def tearDown(self):
        clock.set_now(None)
        self.conn.close()

    def test_photos_page_with_a_photo_opens(self):
        """The feed's day titles lost their month names in a refactor:
        the panel Photos page crashed as soon as one photo existed."""
        maria = acct(self.conn, self.ids["maria"])
        hk.start_shift(self.conn, maria, "rooms")
        room, _mode = hk.current(self.conn, maria)
        hk.start_room(self.conn, maria, room["id"])
        server, port = start_server(self.ids["_db"])
        try:
            c = Client(port)
            c.login("maria")
            c.request("GET", "/hk")
            c.upload("/hk/room/photos", {"id": room["id"]},
                     {"photos": ("a.jpg", JPEG)})
            gm = Client(port)
            gm.login("gm@test.example")
            st, body, _h, _d = gm.request("GET", "/photos")
            self.assertEqual(st, 200)
            self.assertIn("/photos/file/", body)
        finally:
            server.shutdown()
            server.server_close()

    def test_useful_time_agrees_with_the_day_bars(self):
        """Laundry written down on a rooms shift has minutes but no
        clock time: the period's useful time and the day bar must count
        it the same way (it was 58 % on top, 11 % in the bars)."""
        maria = acct(self.conn, self.ids["maria"])
        hk.start_shift(self.conn, maria, "rooms")
        t0 = clock.now_utc()
        sid = self.conn.execute("SELECT id FROM shifts").fetchone()[0]
        self.conn.execute("UPDATE shifts SET started_at=? WHERE id=?",
                          (clock.iso(t0 - timedelta(minutes=240)), sid))
        dr = self.board["101"]
        self.conn.execute(
            "INSERT INTO cleaning_sessions(hotel_id, day_room_id, "
            "cleaner_id, recorded_by, started_at, finished_at) VALUES "
            "(?,?,?,?,?,?)", (self.ids["hotel"], dr["id"], self.ids["maria"],
                              self.ids["maria"],
                              clock.iso(t0 - timedelta(minutes=230)),
                              clock.iso(t0 - timedelta(minutes=200))))
        day = services.today(self.conn, maria)
        self.conn.execute(
            "INSERT INTO laundry_records(hotel_id, date, performer_id, "
            "loads, minutes) VALUES (?,?,?,?,?)",
            (self.ids["hotel"], day, self.ids["maria"], 3, 90))
        self.conn.commit()
        e = insights.efficiency(self.conn, self.ids["hotel"], day, day)
        me = e[self.ids["maria"]]
        bars = insights.person_day_bars(self.conn, self.ids["hotel"],
                                        self.ids["maria"], day, day)
        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0]["other"], 90)          # placed, not idle
        self.assertEqual(me["other"], bars[0]["other"])
        self.assertEqual(me["between"], bars[0]["between"])
        self.assertEqual(me["useful_pct"], bars[0]["useful"])


if __name__ == "__main__":
    unittest.main()
