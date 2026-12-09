"""Plans page: the 'Give' control makes sense (owner, 08.12). With nobody
on a shift there is a plain note, not an empty list; otherwise the list
asks to choose a housekeeper, and a queued room can go back to the
system."""
import os
import unittest

from helpers import Client, acct, load_board, make_fixture, start_server

from bellmanboard import hk


class PlansGiveTest(unittest.TestCase):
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

    def plans(self):
        st, html, _h, _d = self.c.request("GET", "/plans")
        self.assertEqual(st, 200)
        return html

    def test_nobody_on_shift(self):
        html = self.plans()
        self.assertIn("Nobody on a shift", html)
        self.assertNotIn("/plans/give", html)
        self.assertNotIn(">System<", html)

    def test_choose_and_back_to_system(self):
        maria = acct(self.conn, self.ids["maria"])
        hk.start_shift(self.conn, maria, "rooms")
        html = self.plans()
        self.assertIn("Choose a housekeeper", html)
        self.assertIn("Back to the system", html)
        room = self.conn.execute(
            "SELECT id FROM day_rooms WHERE assignee_id=? AND "
            "status='pending' LIMIT 1", (maria["id"],)).fetchone()
        self.assertIsNotNone(room)
        calls = []
        real = hk.give_room
        hk.give_room = lambda conn, acc, rid, to: calls.append((rid, to))
        try:
            st, _t, _h, _d = self.c.post("/plans/give", {"id": room["id"],
                                                         "to": "system"})
        finally:
            hk.give_room = real
        self.assertEqual(st, 303)
        self.assertEqual(calls, [(str(room["id"]), None)])

if __name__ == "__main__":
    unittest.main()
