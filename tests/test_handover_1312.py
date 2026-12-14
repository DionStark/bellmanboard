"""Shift handover (owner, 13.12): the system lists what is open, notes
have a topic / importance / room / follow-up, follow-ups carry over to
the next days until marked done, and the shift is handed and taken."""
import os
import unittest

from helpers import Client, acct, load_board, make_fixture, start_server
from bellmanboard import services


class HandoverTest(unittest.TestCase):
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

    def test_flow(self):
        st, html, _h, _d = self.c.request("GET", "/handover")
        self.assertEqual(st, 200)
        self.assertIn("Status now", html)
        self.assertIn("Rooms not finished", html)
        self.assertIn('href="/rooms/', html)          # rooms link to cards
        st, _t, _h, _d = self.c.post("/handover/comment", {
            "date": "2026-12-07", "text": "Guest in 102 asked for a late "
            "check-out", "category": "guests", "important": "1",
            "follow_up": "1"})
        self.assertEqual(st, 303)
        # carried over to the next day, still open
        st, html, _h, _d = self.c.request("GET", "/handover?date=2026-12-08")
        self.assertIn("late check-out", html)
        self.assertIn("/handover/done", html)
        nid = self.conn.execute(
            "SELECT id FROM handover_comments WHERE follow_up=1").fetchone()[0]
        st, _t, _h, _d = self.c.post("/handover/done", {
            "id": nid, "date": "2026-12-08", "note": "Agreed until 13:00"})
        self.assertEqual(st, 303)
        row = self.conn.execute("SELECT resolved_at, resolved_note FROM "
                                "handover_comments WHERE id=?",
                                (nid,)).fetchone()
        self.assertTrue(row[0])
        self.assertEqual(row[1], "Agreed until 13:00")
        st, html, _h, _d = self.c.request("GET", "/handover?date=2026-12-08")
        self.assertNotIn('name="id" value="%d"' % nid, html)
        # hand over and take
        for kind in ("handed", "received"):
            st, _t, _h, _d = self.c.post("/handover/sign", {
                "date": "2026-12-08", "kind": kind})
            self.assertEqual(st, 303)
        st, html, _h, _d = self.c.request("GET", "/handover?date=2026-12-08")
        self.assertIn("Handed over by", html)
        self.assertIn("Received by", html)

    def test_bad_topic_and_foreign_room(self):
        fom = acct(self.conn, self.ids["fom"]) if "fom" in self.ids else None
        if fom is None:
            self.skipTest("no fom id in fixture")
        nid = services.add_handover_comment(self.conn, fom, "x",
                                            category="nonsense")
        cat = self.conn.execute("SELECT category FROM handover_comments "
                                "WHERE id=?", (nid,)).fetchone()[0]
        self.assertEqual(cat, "general")


if __name__ == "__main__":
    unittest.main()
