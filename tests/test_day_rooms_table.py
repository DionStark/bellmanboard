"""The day's rooms are chosen in a table (type buttons and marks), not
typed as '101 checkout' lines (owner, 08.12)."""
import os
import re
import unittest

from helpers import Client, make_fixture, start_server


class DayRoomsTableTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.server, port = start_server(
            self.ids["_db"], os.path.join(os.path.dirname(self.ids["_db"]),
                                          "uploads"))
        self.c = Client(port)
        self.c.login("fom@test.example")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def test_table_not_text(self):
        st, html, _h, _d = self.c.request("GET", "/day")
        self.assertEqual(st, 200)
        self.assertNotIn("<textarea", html)
        self.assertNotIn("101 checkout", html)
        self.assertIn('class="dtile', html)
        day = re.search(r'name="date" value="([0-9-]+)"', html).group(1)
        rooms = {r["number"]: r["id"] for r in self.conn.execute(
            "SELECT id, number FROM rooms WHERE hotel_id=?",
            (self.ids["hotel"],))}
        a, b = sorted(rooms)[:2]
        st, _t, _h, _d = self.c.post("/day/manual", {
            "date": day, "k%d" % rooms[a]: "checkout",
            "k%d" % rooms[b]: "stayover", "dnd%d" % rooms[b]: "1"})
        self.assertEqual(st, 303)
        got = {r["number"]: (r["kind"], r["dnd"]) for r in self.conn.execute(
            "SELECT r.number, d.kind, d.dnd FROM day_rooms d JOIN rooms r ON "
            "r.id=d.room_id WHERE d.hotel_id=? AND d.date=?",
            (self.ids["hotel"], day))}
        self.assertEqual(got[a], ("checkout", 0))
        self.assertIn(got[b][0], ("stayover", "stayover_full"))
        self.assertEqual(got[b][1], 1)
        st, html, _h, _d = self.c.request("GET", "/day?date=" + day)
        self.assertRegex(html, r'name="k%d"[^>]*>(<option[^>]*>[^<]*</option>)*'
                         r'<option value="checkout" selected>' % rooms[a])

    def test_no_typed_lists_anywhere(self):
        root = os.path.join(os.path.dirname(__file__), "..", "bellmanboard")
        for name in os.listdir(root):
            if name.endswith(".py") and not name.startswith("i18n"):
                with open(os.path.join(root, name), encoding="utf-8") as fh:
                    text = fh.read()
                self.assertNotIn("one per line", text.lower(), name)


if __name__ == "__main__":
    unittest.main()
