"""Owner tasks 09.12 evening, second batch (docs/HANDOFF-MIKO.md) --
small targeted tests only (testing split: the full, load, extreme and
security tests are Miko's, see docs/TESTS-FOR-MIKO.md).

Item 3 of the list: the desktop panel no longer carries the "Room
checks on the phone" / "Repairs on the phone" buttons; the phone
screens themselves keep working.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import Client, acct, load_board, make_fixture, start_server

from bellmanboard import clock


class Owner0912bTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.board = load_board(self.conn, self.ids)
        self.server, self.port = start_server(self.ids["_db"])

    def tearDown(self):
        clock.set_now(None)
        self.server.shutdown()
        self.conn.close()

    def a(self, key):
        return acct(self.conn, self.ids[key])

    # ------------------------------------------- item 3: desktop buttons
    def test_desktop_has_no_phone_buttons(self):
        c = Client(self.port)
        st, _loc = c.login("gm@test.example")
        self.assertEqual(st, 303)
        for path in ("/rooms", "/tickets"):
            st, body, _h, _d = c.request("GET", path)
            self.assertEqual(st, 200, path)
            self.assertNotIn("on the phone", body)
            self.assertNotIn('href="/inspect"', body.split(
                'class="subtabs"')[-1].split("</nav>")[0]
                if 'class="subtabs"' in body else "")
        # the phone screens themselves are unchanged
        st = c.request("GET", "/inspect")[0]
        self.assertEqual(st, 200)
        st = c.request("GET", "/fix")[0]
        self.assertEqual(st, 200)


if __name__ == "__main__":
    unittest.main()
