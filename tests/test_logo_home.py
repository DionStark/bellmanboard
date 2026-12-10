"""Owner's exact logo rule, 10.12 07:55: on every role the BB logo
goes to the main page that appears after that worker signs in, on
that device.  Sign-in, an already-signed-in /login and every logo
therefore go through /; only root chooses the landing page."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import (Client, PASSWORD, load_board, make_fixture,
                     start_server)

from bellmanboard import auth, clock, roles

PHONE = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like "
                       "Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"}
DESKTOP = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

# role -> (fixture login, phone landing, desktop landing)
MATRIX = {
    "OWNER": ("owner@test.example", "/m", "/admin/hotels"),
    "OPERATOR": ("operator@test.example", "/m", "/operator"),
    "GM": ("gm@test.example", "/m", "/rooms"),
    "AGM": ("agm@test.example", "/m", "/rooms"),
    "OM": ("om@test.example", "/m", "/rooms"),
    "RDM": ("rdm@test.example", "/m", "/rooms"),
    "FOM": ("fom@test.example", "/m", "/rooms"),
    "EHK": ("ehk@test.example", "/m", "/rooms"),
    "HKS": ("hks@test.example", "/m", "/rooms"),
    "FOS": ("fos@test.example", "/m", "/rooms"),
    "GSM": ("gsm@test.example", "/m", "/rooms"),
    "GSS": ("gss@test.example", "/m", "/rooms"),
    "NIGHT_AUDITOR": ("na@test.example", "/m/audit", "/night-audit"),
    "STOREKEEPER": ("store@test.example", "/m", "/supplies"),
    "CHECKER": ("checker@test.example", "/m", "/rooms"),
    "MAINTENANCE": ("ivanov@test.example", "/m", "/fix"),
    "HOUSEKEEPER": ("maria", "/hk", "/hk"),
}


class LogoHomeTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        load_board(self.conn, self.ids)
        for key, role in (("na", "NIGHT_AUDITOR"),
                          ("store", "STOREKEEPER")):
            auth.create_account(
                self.conn, email="%s@test.example" % key,
                full_name=key.title(), role=role, password=PASSWORD,
                hotel_id=self.ids["hotel"], created_by=self.ids["owner"])
        self.server, self.port = start_server(self.ids["_db"])

    def tearDown(self):
        clock.set_now(None)
        self.server.shutdown()
        self.conn.close()

    def signed_in(self, login, headers):
        c = Client(self.port)
        status, _body, out, _data = c.request(
            "POST", "/login", {"email": login, "password": PASSWORD},
            headers=headers)
        self.assertEqual((status, out.get("Location")), (303, "/"), login)
        return c

    def test_every_role_logo_equals_the_page_after_login(self):
        self.assertEqual(set(MATRIX), set(roles.ROLES))
        for role, (login, phone, desktop) in MATRIX.items():
            for headers, landing in ((PHONE, phone), (DESKTOP, desktop)):
                c = self.signed_in(login, headers)
                status, _body, out, _data = c.request(
                    "GET", "/", headers=headers)
                self.assertEqual((status, out.get("Location")),
                                 (303, landing), (role, headers))
                # An already-signed-in visit to /login takes the same
                # device-aware road, not a desktop shortcut.
                status, _body, out, _data = c.request(
                    "GET", "/login", headers=headers)
                self.assertEqual((status, out.get("Location")), (303, "/"),
                                 role)
                status, body, _out, _data = c.request(
                    "GET", landing, headers=headers)
                self.assertEqual(status, 200, (role, landing))
                if landing == "/fix":
                    # The working list's top-left slot is now the back
                    # chevron to the phone grid; no dead logo remains.
                    self.assertIn('class="back back-button" href="/m"', body)
                else:
                    self.assertRegex(
                        body,
                        r'<a class="(?:brand|mark)" href="/"[^>]*>',
                        (role, landing))

    def test_every_rendered_logo_is_the_root_link(self):
        # Auth card: a real, properly closed link.
        _s, login, _h, _d = Client(self.port).request("GET", "/login")
        self.assertIn('<a class="brand" href="/" style=', login)
        self.assertRegex(login, r'Hotel operations panel</div></div></a>')

        gm = self.signed_in("gm@test.example", PHONE)
        for path in ("/m", "/rooms", "/profile"):
            status, body, _h, _d = gm.request("GET", path, headers=PHONE)
            self.assertEqual(status, 200, path)
            self.assertRegex(body, r'<a class="(?:brand|mark)" href="/"',
                             path)
        # Detail/list phone shells put the owner's back chevron in the
        # logo slot; neither renders a dead BB block.
        for path in ("/fix", "/inspect"):
            status, body, _h, _d = gm.request("GET", path, headers=PHONE)
            self.assertEqual(status, 200, path)
            self.assertIn('class="back back-button" href="/m"', body)
            self.assertNotIn('class="mark"', body)

        owner = self.signed_in("owner@test.example", DESKTOP)
        _s, body, _h, _d = owner.request("GET", "/admin/hotels",
                                         headers=DESKTOP)
        self.assertIn('<a class="brand" href="/" aria-label="Home">', body)
        maria = self.signed_in("maria", PHONE)
        _s, body, _h, _d = maria.request("GET", "/hk", headers=PHONE)
        self.assertIn('<a class="mark" href="/" aria-label="Home"', body)
        # No shell computes a private home for its logo any more.
        root = os.path.join(os.path.dirname(__file__), "..", "bellmanboard")
        for name in ("web.py", "hkpages.py", "mobilepages.py",
                     "fixpages.py", "inspectpages.py"):
            with open(os.path.join(root, name)) as fh:
                source = fh.read()
            self.assertNotRegex(
                source, r'class=\\?"(?:brand|mark)\\?" href=\\?"%s' % "%s",
                name)


if __name__ == "__main__":
    unittest.main()
