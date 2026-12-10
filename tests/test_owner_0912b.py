"""Owner tasks 09.12 evening, second batch (docs/HANDOFF-MIKO.md) --
small targeted tests only (testing split: the full, load, extreme and
security tests are Miko's, see docs/TESTS-FOR-MIKO.md).

Item 3 of the list: the desktop panel no longer carries the "Room
checks on the phone" / "Repairs on the phone" buttons; the phone
screens themselves keep working.

Item 1 (last line): the PMS connection form tells the browser not to
autofill it -- the login no longer lands in "Address or folder" and a
saved password no longer lands in "Authorization header".

Item 1 (owner-only part): the room stock and the PMS connection belong
to the platform Owner alone -- GM/AGM/OM lose `roomstock.manage` and
`pms.manage`, the forms live on the hotel card, and managers still
upload the day file on the Day page.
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

    # -------------------------------------- item 1: PMS form autofill
    def test_pms_form_disables_autofill(self):
        from bellmanboard import pms
        owner = self.a("owner")
        pms.save_connection(self.conn, owner, self.ids["hotel"],
                            system="HotelKey", source="upload", location="",
                            secret="", fmt="csv", interval_minutes=60,
                            active=True, profile={})
        c = Client(self.port)
        st, _loc = c.login("owner@test.example")
        self.assertEqual(st, 303)
        st, body, _h, _d = c.request(
            "GET", "/admin/hotels/%d" % self.ids["hotel"])
        self.assertEqual(st, 200)
        self.assertIn('action="/pms/save" autocomplete="off"', body)
        self.assertIn('name="location" autocomplete="off"', body)
        self.assertIn('name="secret" autocomplete="new-password"', body)
        self.assertIn('action="/pms/writeback" autocomplete="off"', body)

    # --------------------------------- item 1: stock + PMS owner-only
    def test_gm_contour_lost_stock_and_pms_caps(self):
        from bellmanboard import roles
        for role in ("GM", "AGM", "OM"):
            self.assertNotIn("roomstock.manage", roles.caps_for(role), role)
            self.assertNotIn("pms.manage", roles.caps_for(role), role)

    def test_gm_cannot_save_pms_connection(self):
        from bellmanboard import pms
        with self.assertRaises(PermissionError):
            pms.save_connection(self.conn, self.a("gm"), self.ids["hotel"],
                                system="HotelKey", source="upload",
                                location="", secret="", fmt="csv",
                                interval_minutes=60, active=True, profile={})
        with self.assertRaises(PermissionError):
            pms.save_writeback(self.conn, self.a("agm"), self.ids["hotel"],
                               True, "https://x.example/hook", "POST", "")

    def test_gm_cannot_touch_room_stock(self):
        from bellmanboard import services
        with self.assertRaises(PermissionError):
            services.add_room(self.conn, self.a("gm"), "999")
        with self.assertRaises(PermissionError):
            services.add_planned_rooms(
                self.conn, self.a("om"), self.ids["hotel"],
                [("998", "", "1")])
        rid = services.add_room(self.conn, self.a("owner"), "997",
                                hotel_id=self.ids["hotel"])
        self.assertTrue(rid)

    def test_gm_pages_have_no_pms_or_stock_forms(self):
        c = Client(self.port)
        self.assertEqual(c.login("gm@test.example")[0], 303)
        st, body, _h, _d = c.request("GET", "/settings")
        self.assertEqual(st, 200)
        self.assertNotIn('action="/pms/save"', body)
        st = c.request("GET", "/room-stock")[0]
        self.assertEqual(st, 403)
        st = c.post("/pms/save", {"hotel": self.ids["hotel"]})[0]
        self.assertEqual(st, 403)

    def test_manager_still_uploads_the_day_file(self):
        from bellmanboard import pms
        pms.save_connection(self.conn, self.a("owner"), self.ids["hotel"],
                            system="HotelKey", source="upload", location="",
                            secret="", fmt="csv", interval_minutes=60,
                            active=True, profile={})
        status, _detail = pms.upload(
            self.conn, self.a("gm"),
            b"Room,Reservation Status\n101,Departure\n")
        self.assertEqual(status, "ok")


if __name__ == "__main__":
    unittest.main()
