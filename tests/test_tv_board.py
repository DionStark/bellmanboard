"""TV board for a second screen (owner, 08.12): own window, refreshes
itself (fragment ?part=1), floors, arrival/urgent marks, never times."""
import os
import re
import unittest

from helpers import Client, load_board, make_fixture, start_server


class TvBoardTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        load_board(self.conn, self.ids)
        self.server, port = start_server(
            self.ids["_db"], os.path.join(os.path.dirname(self.ids["_db"]),
                                          "uploads"))
        self.c = Client(port)
        self.c.login("fom@test.example")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def test_window_and_live_part(self):
        st, html, hdrs, _d = self.c.request("GET", "/rooms")
        self.assertIn('href="/rooms/tv" target="bellman-tv"', html)
        st, html, hdrs, _d = self.c.request("GET", "/rooms/tv")
        self.assertEqual(st, 200)
        self.assertIn('<script src="/assets/tv.js"', html)
        self.assertIn("script-src 'self'", hdrs["Content-Security-Policy"])
        self.assertIn('class="tv-screen"', html)
        self.assertIn("tv-floor", html)
        self.assertIn('class="mk arr"', html)          # 104 is an arrival
        st, part, hdrs, _d = self.c.request("GET", "/rooms/tv?part=1")
        self.assertEqual(st, 200)
        self.assertNotIn("<html", part)
        self.assertIn("tv-counts", part)
        self.assertEqual(hdrs.get("Cache-Control"), "no-store")
        self.assertIsNone(re.search(r"\b\d{1,2}:\d{2}\b", part))  # no times
        st, js, _h, _d = self.c.request("GET", "/assets/tv.js")
        self.assertEqual(st, 200)
        self.assertIn("setInterval(refresh", js)

    def test_other_pages_still_run_no_script(self):
        # /rooms is this account's own landing and carries the
        # asked-once push card (owner, 10.12); the rest of the panel
        # still runs no script at all.
        st, _t, hdrs, _d = self.c.request("GET", "/floorplan")
        self.assertIn("script-src 'none'", hdrs["Content-Security-Policy"])


if __name__ == "__main__":
    unittest.main()
