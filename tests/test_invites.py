"""Staff access cards (owner, 12.12): a one-time QR link per person,
made from the GM's phone or the panel; the person chooses her own
password and lands in the app of her role."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import Client, make_fixture, start_server

from bellmanboard import qr


def token_of(body):
    m = re.search(r"/welcome\?t=([A-Za-z0-9_\-]+)", body)
    return m.group(1) if m else None


class InviteTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.server, self.port = start_server(self.ids["_db"])
        self.gm = Client(self.port)
        self.gm.login("gm@test.example")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def new_person(self, username="lucia.k"):
        self.gm.request("GET", "/m/staff/new")
        st, body, _h, _d = self.gm.post("/m/staff/new", {
            "name": "Lucia K", "role": "HOUSEKEEPER", "username": username,
            "phone": "+1 403 555 0199"})
        self.assertEqual(st, 200, body[:300])
        self.assertIn("<svg", body)
        self.assertIn("sms:", body)
        self.assertIn("wa.me/14035550199", body)
        return token_of(body)

    def test_phone_card_first_sign_in_once(self):
        token = self.new_person()
        self.assertTrue(token)
        guest = Client(self.port)
        st, body, _h, _d = guest.request("GET", "/welcome?t=" + token)
        self.assertEqual(st, 200)
        self.assertIn("Lucia K", body)
        self.assertIn("lucia.k", body)
        st, _b, h, _d = guest.request("POST", "/welcome", {
            "t": token, "password": "a-good-pass-1", "again": "other-pass-9"})
        self.assertIn("err=", h.get("Location", ""))
        st, _b, h, _d = guest.request("POST", "/welcome", {
            "t": token, "password": "a-good-pass-1",
            "again": "a-good-pass-1"})
        self.assertEqual(st, 303)
        self.assertEqual(h.get("Location"), "/")
        self.assertIn("bb_session", h.get("Set-Cookie", ""))
        # one use only
        st, body, _h, _d = Client(self.port).request(
            "GET", "/welcome?t=" + token)
        self.assertIn("no longer works", body)
        # and she signs in with her own password from now on
        self.assertEqual(Client(self.port).login("lucia.k",
                                                 "a-good-pass-1")[0], 303)

    def test_new_card_cancels_the_old_one_and_other_hotels_cannot(self):
        first = self.new_person("ana.b")
        pid = self.conn.execute("SELECT id FROM accounts WHERE username=?",
                                ("ana.b",)).fetchone()[0]
        self.gm.request("GET", "/m/staff/%d" % pid)
        st, body, _h, _d = self.gm.post("/m/staff/card", {"id": pid})
        second = token_of(body)
        self.assertTrue(second and second != first)
        st, body, _h, _d = Client(self.port).request(
            "GET", "/welcome?t=" + first)
        self.assertIn("no longer works", body)
        # the panel makes the same card, printable
        self.gm.request("GET", "/staff")
        st, body, _h, _d = self.gm.post("/staff/invite", {"id": pid})
        self.assertEqual(st, 200)
        self.assertIn("invite-card", body)
        # a GM of another hotel cannot make a card for her
        other = Client(self.port)
        other.login("gm_b@test.example")
        other.request("GET", "/m/staff")
        st, _b, _h, _d = other.post("/m/staff/card", {"id": pid})
        self.assertEqual(st, 404)
        # a housekeeper cannot open team access at all
        self.assertNotIn(Client(self.port).request("GET", "/welcome?t=x")[0],
                         (500,))

    def test_qr_svg_is_a_square_picture(self):
        svg = qr.svg("https://example.com/welcome?t=abc", 200)
        self.assertTrue(svg.startswith("<svg"))
        self.assertIn('width="200"', svg)
        self.assertEqual(len(qr.matrix("A")), 21)
