"""Statistics and photos open the way each manager last left them; a
quick choice like "This week" stays relative (owner decision 08.12)."""
import unittest
from datetime import date, datetime, timedelta, timezone

from helpers import Client, make_fixture, start_server

from bellmanboard import clock


class SavedViewsTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.server, self.port = start_server(self.ids["_db"])

    def tearDown(self):
        clock.set_now(None)
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def test_view_is_remembered_per_person(self):
        clock.set_now(datetime(2026, 12, 9, 18, 0, tzinfo=timezone.utc))
        gm = Client(self.port)
        gm.login("gm@test.example")
        today = date.fromisoformat(clock.hotel_today(self.conn,
                                                     self.ids["hotel"]))
        monday = today - timedelta(days=today.weekday())
        gm.request("GET", "/stats?from=%s&to=%s" % (monday, today))
        st, _t, h, _d = gm.request("GET", "/stats")
        self.assertEqual(st, 303)
        self.assertIn("from=%s" % monday, h["Location"])
        # a week later "This week" means the new week
        clock.set_now(datetime(2026, 12, 16, 18, 0, tzinfo=timezone.utc))
        today2 = date.fromisoformat(clock.hotel_today(self.conn,
                                                      self.ids["hotel"]))
        monday2 = today2 - timedelta(days=today2.weekday())
        gm.login("gm@test.example")        # a new sign-in a week later
        st, _t, h, _d = gm.request("GET", "/stats")
        self.assertIn("from=%s" % monday2, h["Location"])
        # picked dates stay dates; filters kept on photos
        gm.request("GET", "/photos?from=2026-12-01&to=2026-12-03&kind=after")
        st, _t, h, _d = gm.request("GET", "/photos")
        self.assertIn("from=2026-12-01", h["Location"])
        self.assertIn("kind=after", h["Location"])
        # another manager is not affected
        fom = Client(self.port)
        fom.login("agm@test.example")
        st, *_ = fom.request("GET", "/stats")
        self.assertEqual(st, 200)


if __name__ == "__main__":
    unittest.main()
