"""Owner, 10.12: the night auditor's checklist is his main page, the
one he sees when he signs in -- and it reads as a required checklist
even before it is started, not as bare text."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import (Client, PASSWORD, acct, load_board, make_fixture,
                     start_server)

from bellmanboard import auth, clock, nightaudit, web

PHONE = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like "
                       "Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"}
DESKTOP = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
BOX = re.compile(r'<input type="checkbox" class="audit-box" disabled'
                 r'( checked)? ')


class NightAuditHomeTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        load_board(self.conn, self.ids)
        self.ids["na"] = auth.create_account(
            self.conn, email="na@test.example", full_name="Nina Night",
            role="NIGHT_AUDITOR", password=PASSWORD,
            hotel_id=self.ids["hotel"], created_by=self.ids["owner"])
        self.server, self.port = start_server(self.ids["_db"])

    def tearDown(self):
        clock.set_now(None)
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def client(self, login, headers=None):
        c = Client(self.port)
        status, _b, out, _d = c.request(
            "POST", "/login", {"email": login, "password": PASSWORD},
            headers=headers)
        self.assertEqual((status, out.get("Location")), (303, "/"), login)
        c.request("GET", "/profile", headers=headers)   # the CSRF token
        return c

    def get(self, c, path, headers=None):
        status, body, _h, _d = c.request("GET", path, headers=headers)
        self.assertEqual(status, 200, path)
        return body

    def test_the_checklist_is_his_home_on_both_devices(self):
        na = acct(self.conn, self.ids["na"])
        self.assertEqual(web.home_for(na, phone=True), "/m/audit")
        self.assertEqual(web.home_for(na, phone=False), "/night-audit")
        # Nobody else moved.
        self.assertEqual(web.home_for(acct(self.conn, self.ids["fom"]),
                                      phone=True), "/m")
        self.assertEqual(web.home_for(acct(self.conn, self.ids["fom"])),
                         "/rooms")
        self.assertEqual(web.home_for(acct(self.conn, self.ids["ivanov"])),
                         "/fix")
        for headers, landing in ((PHONE, "/m/audit"),
                                 (DESKTOP, "/night-audit")):
            c = self.client("na@test.example", headers)
            for path in ("/", "/login"):
                status, _b, out, _d = c.request("GET", path,
                                                headers=headers)
                self.assertEqual(status, 303, path)
                # Root is the landing itself; a signed-in /login goes
                # through root, exactly like the logo.
                self.assertEqual(out.get("Location"),
                                 landing if path == "/" else "/", path)
            body = self.get(c, landing, headers)
            # The checklist is already there, before any start, and
            # the logo points home; a home screen has no arrow back.
            self.assertIn("Not started yet", body)
            self.assertIn("Night round is done", body)
            self.assertRegex(body, r'<a class="(?:brand|mark)" href="/"' )
            self.assertNotIn("back-button", body, landing)
        # Not a trap: the phone checklist leads to the grid with every
        # section he may open, the panel keeps its side menu.
        phone = self.client("na@test.example", PHONE)
        self.assertIn('href="/m"', self.get(phone, "/m/audit", PHONE))
        self.assertIn("All sections", self.get(phone, "/m/audit", PHONE))
        grid = self.get(phone, "/m", PHONE)
        for path in ("/m/rooms", "/m/tickets", "/m/requests", "/m/audit"):
            self.assertIn('href="%s"' % path, grid, path)
            self.get(phone, path, PHONE)
        desk = self.client("na@test.example", DESKTOP)
        panel = self.get(desk, "/night-audit", DESKTOP)
        for path in ("/rooms", "/night-audit"):
            self.assertIn('href="%s"' % path, panel, path)
        self.get(desk, "/rooms", DESKTOP)
        # His account screen comes back to his own home.
        self.assertIn('class="back back-button" href="/m/audit"',
                      self.get(phone, "/me", PHONE))

    def test_required_boxes_before_the_start_and_the_same_work_after(self):
        points = len(nightaudit.DEFAULT_ITEMS)
        for landing, start, mark, close in (
                ("/m/audit", "/m/audit/start", "/m/audit/mark",
                 "/m/audit/close"),
                ("/night-audit", "/night-audit/start",
                 "/night-audit/mark", "/night-audit/close")):
            c = self.client("na@test.example")
            body = self.get(c, landing)
            # Before the start: one empty, inactive box per point,
            # every point called required, and why -- no bare text and
            # no marking controls yet.
            boxes = BOX.findall(body)
            self.assertEqual(len(boxes), points, landing)
            self.assertEqual(boxes, [""] * points, landing)
            self.assertEqual(body.count("Required"), points, landing)
            self.assertIn("Every point is required", body)
            self.assertIn("Start the night audit", body)
            self.assertNotIn('value="done"', body, landing)
            status, _b, out, _d = c.post(start)
            self.assertEqual((status, out.get("Location")),
                             (303, landing), start)
            body = self.get(c, landing)
            # After the start the boxes stay and the old controls are
            # all there, one form per point.
            self.assertEqual(len(BOX.findall(body)), points, landing)
            for value in ("done", "issue", "skipped"):
                self.assertEqual(body.count('value="%s"' % value), points,
                                 (landing, value))
            self.assertIn("Close the audit and hand over", body)
            items = nightaudit.items(self.conn, self.ids["hotel"])
            # Closing is still refused while points are unmarked.
            status, _b, out, _d = c.post(close, {"note": "too soon"})
            self.assertEqual(status, 303)
            self.assertIn("err=", out.get("Location", ""), close)
            self.assertIsNone(nightaudit.current(
                self.conn, acct(self.conn, self.ids["na"]))["closed_at"])
            # A problem still needs its note.
            c.post(mark, {"item": items[0]["id"], "state": "issue",
                          "note": ""})
            self.assertEqual(nightaudit.progress(
                self.conn, acct(self.conn, self.ids["na"]))[2], 0)
            for n, it in enumerate(items):
                c.post(mark, {"item": it["id"],
                              "state": "issue" if n == 0 else "done",
                              "note": "till is short" if n == 0 else ""})
            body = self.get(c, landing)
            self.assertEqual(BOX.findall(body), [" checked"] * points,
                             landing)
            self.assertNotIn(">Required<", body, landing)
            status, _b, out, _d = c.post(close, {"note": "quiet night"})
            self.assertEqual(status, 303, close)
            self.assertTrue(out.get("Location", "").startswith(landing))
            self.assertTrue(nightaudit.current(
                self.conn, acct(self.conn, self.ids["na"]))["closed_at"])
            # Tomorrow's audit for the other device.
            self.conn.execute("DELETE FROM night_audit_marks")
            self.conn.execute("DELETE FROM night_audits")
            self.conn.commit()

    def test_other_roles_keep_their_way_back_and_their_rights(self):
        # The FOM also performs the audit when the hotel has no night
        # auditor: for her it is a section, with the way back kept.
        fom = self.client("fom@test.example", PHONE)
        self.assertIn('class="back back-button" href="/m"',
                      self.get(fom, "/m/audit", PHONE))
        desk = self.client("fom@test.example", DESKTOP)
        panel = self.get(desk, "/night-audit", DESKTOP)
        self.assertIn('class="btn small back-button" href="/rooms"', panel)
        self.assertEqual(len(BOX.findall(panel)),
                         len(nightaudit.DEFAULT_ITEMS))
        # A role without the audit gains nothing from the new routes.
        tech = self.client("ivanov@test.example")
        for path in ("/m/audit", "/night-audit"):
            self.assertEqual(tech.request("GET", path)[0], 403, path)
        for path in ("/night-audit/start", "/night-audit/mark",
                     "/night-audit/close"):
            self.assertEqual(tech.post(path)[0], 403, path)


if __name__ == "__main__":
    unittest.main()
