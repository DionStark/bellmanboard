"""Owner remark 10.12 (Issue #3): a way back on every
non-home screen, in every shell, always to a deterministic parent --
never browser history, and never at the cost of work in progress."""
import html
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import Client, acct, load_board, make_fixture, start_server

from bellmanboard import clock, hk, services, web


class BackButtonsTest(unittest.TestCase):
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

    def client(self, login):
        c = Client(self.port)
        self.assertEqual(c.login(login)[0], 303, login)
        return c

    def get(self, c, path):
        st, body, _h, _d = c.request("GET", path)
        self.assertEqual(st, 200, path)
        return body

    def assert_back(self, body, href, where):
        pattern = (r'<a class="btn small back-button" href="%s">'
                   r'<span aria-hidden="true">←</span> Back</a>'
                   % re.escape(html.escape(href, quote=True)))
        self.assertRegex(body, pattern, "%s should go back to %s"
                         % (where, href))
        self.assertNotIn("history.back", body)

    def assert_phone_back(self, body, href, where):
        # The owner kept the existing bare chevron; only coverage changed.
        pattern = (r'<a class="back back-button" href="%s" '
                   r'aria-label="Back"><svg ' % re.escape(
                       html.escape(href, quote=True)))
        self.assertRegex(body, pattern, "%s should go back to %s"
                         % (where, href))
        self.assertNotIn("history.back", body)

    def test_phone_shells_have_the_existing_arrow_everywhere(self):
        room = self.board["101"]
        self.conn.execute(
            "UPDATE day_rooms SET status='awaiting_check', "
            "finished_at='2026-12-08T17:00:00+00:00' WHERE id=?",
            (room["id"],))
        self.conn.commit()
        ticket = services.create_ticket(
            self.conn, self.a("gm"), "Leaking tap", "",
            "normal", room["room_id"])
        gm = self.client("gm@test.example")
        self.assertNotIn("back-button", self.get(gm, "/m"))
        self.assert_phone_back(self.get(gm, "/m/rooms"), "/m", "/m/rooms")
        self.assert_phone_back(self.get(gm, "/m/rooms/%d" % room["id"]),
                         "/m/rooms", "phone room")
        self.assert_phone_back(self.get(gm, "/inspect"), "/m", "/inspect")
        self.assert_phone_back(self.get(gm, "/inspect/%d" % room["id"]),
                         "/inspect", "room check")
        self.assert_phone_back(self.get(gm, "/fix"), "/m", "manager /fix")
        self.assert_phone_back(self.get(gm, "/fix/%d" % ticket), "/fix",
                         "repair ticket")

        maintenance = self.client("ivanov@test.example")
        # Owner, later on 10.12: Maintenance's phone home is the /m
        # grid, so his working list returns there and a ticket to
        # /fix.  On a desktop /fix is his home itself -- the logo,
        # no arrow (tests/test_logo_home.py).
        phone = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS "
                               "18_0 like Mac OS X) Mobile/15E148"}
        _st, body, _h, _d = maintenance.request("GET", "/fix",
                                                headers=phone)
        self.assert_phone_back(body, "/m", "maintenance repairs")
        self.assertNotIn("back-button", self.get(maintenance, "/fix"))
        self.assert_phone_back(self.get(maintenance, "/fix/%d" % ticket),
                         "/fix", "maintenance ticket")

    def test_housekeeper_back_keeps_the_clean_in_progress(self):
        maria = self.a("maria")
        hk.start_shift(self.conn, maria, "rooms")
        room, _mode = hk.current(self.conn, maria)
        hk.start_room(self.conn, maria, room["id"])
        c = self.client("maria")
        # /hk is her home even mid-clean (owner, 10.12): the logo,
        # not an arrow; the plan is the section, and its arrow brings
        # her back to the room she is cleaning
        body = self.get(c, "/hk")
        self.assertIn('<a class="mark" href="/" aria-label="Home"', body)
        self.assertNotIn("back-button", body)
        self.assert_phone_back(self.get(c, "/hk/plan"), "/hk", "housekeeper plan")
        row = self.conn.execute(
            "SELECT status, paused_at FROM day_rooms WHERE id=?",
            (room["id"],)).fetchone()
        self.assertEqual(row["status"], "in_progress")
        self.assertIsNone(row["paused_at"])
        self.assertIsNotNone(hk.open_shift(self.conn, maria))
        self.assertEqual(hk.current(self.conn, maria)[0]["id"], room["id"])

    def test_desktop_details_and_sections(self):
        gm = self.client("gm@test.example")
        self.assertNotIn("back-button", self.get(gm, "/rooms"))
        cases = (
            ("/rooms/%d" % self.board["101"]["id"], "/rooms"),
            ("/day", "/rooms"),
            ("/stats/person/%d" % self.ids["maria"],
             "/stats/housekeepers"),
            ("/stats/tech/%d" % self.ids["ivanov"],
             "/stats/maintenance"),
            ("/stats/maintenance", "/stats"),
            ("/supplies/purchase", "/supplies"),
            ("/reports/daily", "/reports"),
            ("/training", "/staff"),
            ("/profile", "/rooms"),
            ("/menu", "/rooms"),
        )
        for path, parent in cases:
            self.assert_back(self.get(gm, path), parent, path)

    def test_owner_admin_and_wizard(self):
        owner = self.client("owner@test.example")
        hid = self.ids["hotel"]
        self.assertNotIn("back-button", self.get(owner, "/admin/hotels"))
        cases = (
            ("/admin/hotels/%d" % hid, "/admin/hotels"),
            ("/admin/rooms?hotel=%d" % hid, "/admin/hotels/%d" % hid),
            ("/admin/hotels/delete?hotel=%d" % hid,
             "/admin/hotels/%d" % hid),
            ("/admin/operators", "/admin/hotels"),
            ("/operator/audit", "/operator"),
            ("/admin/connect", "/admin/hotels"),
            ("/admin/connect?step=2&hotel=%d" % hid,
             "/admin/connect?step=1&hotel=%d" % hid),
            ("/admin/connect?step=3&hotel=%d" % hid,
             "/admin/connect?step=2&hotel=%d" % hid),
            ("/admin/connect?step=done&hotel=%d" % hid,
             "/admin/connect?step=5&hotel=%d" % hid),
        )
        for path, parent in cases:
            self.assert_back(self.get(owner, path), parent, path)

    def test_notifications_are_not_called_messages(self):
        # The Account row opens this person's one-way notification box,
        # not the Announcements feed and not a conversation.
        checker = self.client("checker@test.example")
        for path in ("/me", "/m/notes", "/notifications"):
            body = self.get(checker, path)
            self.assertIn("Notifications", body, path)
            self.assertNotIn("Messages", body, path)
        self.assertIn("Announcements", self.get(checker, "/announcements"))

        maria = self.client("maria")
        for path in ("/me", "/hk/more", "/notifications"):
            body = self.get(maria, path)
            self.assertIn("Notifications", body, path)
            self.assertNotIn("Messages", body, path)

    def test_parent_map_for_detail_pages_without_fixture_rows(self):
        operator = self.a("operator")
        self.assertEqual(web.back_target(operator, "/operator/error/9"),
                         "/operator/errors")
        self.assertEqual(web.back_target(operator, "/operator/hotel/9"),
                         "/operator/hotels")
        self.assertEqual(
            web.back_target(operator, "/operator/hotel-checks/9"),
            "/operator/hotel-checks")
        self.assertIsNone(web.back_target(operator, "/operator"))
        gm = self.a("gm")
        self.assertEqual(web.back_target(gm, "/supplies/item/9"),
                         "/supplies")
        self.assertIsNone(web.back_target(gm, "/profile/first-password"))


if __name__ == "__main__":
    unittest.main()
