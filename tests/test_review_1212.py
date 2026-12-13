"""Review of 12.12 -- regressions for the bugs the review found."""
import os
import sys
import unittest
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import JPEG, Client, acct, load_board, make_fixture, \
    start_server

from bellmanboard import clock, hk, insights, services


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.board = load_board(self.conn, self.ids)

    def tearDown(self):
        clock.set_now(None)
        self.conn.close()

    def test_photos_page_with_a_photo_opens(self):
        """The feed's day titles lost their month names in a refactor:
        the panel Photos page crashed as soon as one photo existed."""
        maria = acct(self.conn, self.ids["maria"])
        hk.start_shift(self.conn, maria, "rooms")
        room, _mode = hk.current(self.conn, maria)
        hk.start_room(self.conn, maria, room["id"])
        server, port = start_server(self.ids["_db"])
        try:
            c = Client(port)
            c.login("maria")
            c.request("GET", "/hk")
            c.upload("/hk/room/photos", {"id": room["id"]},
                     {"photos": ("a.jpg", JPEG)})
            gm = Client(port)
            gm.login("gm@test.example")
            st, body, _h, _d = gm.request("GET", "/photos")
            self.assertEqual(st, 200)
            self.assertIn("/photos/file/", body)
        finally:
            server.shutdown()
            server.server_close()

    def test_useful_time_agrees_with_the_day_bars(self):
        """Laundry written down on a rooms shift has minutes but no
        clock time: the period's useful time and the day bar must count
        it the same way (it was 58 % on top, 11 % in the bars)."""
        maria = acct(self.conn, self.ids["maria"])
        hk.start_shift(self.conn, maria, "rooms")
        t0 = clock.now_utc()
        sid = self.conn.execute("SELECT id FROM shifts").fetchone()[0]
        self.conn.execute("UPDATE shifts SET started_at=? WHERE id=?",
                          (clock.iso(t0 - timedelta(minutes=240)), sid))
        dr = self.board["101"]
        self.conn.execute(
            "INSERT INTO cleaning_sessions(hotel_id, day_room_id, "
            "cleaner_id, recorded_by, started_at, finished_at) VALUES "
            "(?,?,?,?,?,?)", (self.ids["hotel"], dr["id"], self.ids["maria"],
                              self.ids["maria"],
                              clock.iso(t0 - timedelta(minutes=230)),
                              clock.iso(t0 - timedelta(minutes=200))))
        day = services.today(self.conn, maria)
        self.conn.execute(
            "INSERT INTO laundry_records(hotel_id, date, performer_id, "
            "loads, minutes) VALUES (?,?,?,?,?)",
            (self.ids["hotel"], day, self.ids["maria"], 3, 90))
        self.conn.commit()
        e = insights.efficiency(self.conn, self.ids["hotel"], day, day)
        me = e[self.ids["maria"]]
        bars = insights.person_day_bars(self.conn, self.ids["hotel"],
                                        self.ids["maria"], day, day)
        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0]["other"], 90)          # placed, not idle
        self.assertEqual(me["other"], bars[0]["other"])
        self.assertEqual(me["between"], bars[0]["between"])
        self.assertEqual(me["useful_pct"], bars[0]["useful"])


if __name__ == "__main__":
    unittest.main()


class DesktopHelpTest(unittest.TestCase):
    """12.12 evening: the menu grouped by purpose, and every menu
    section, section tab and statistics figure explains itself on
    hover -- in plain words, in both languages, without a script."""

    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.server, self.port = start_server(self.ids["_db"])

    def tearDown(self):
        self.server.shutdown()
        self.conn.close()

    def test_menu_zones_and_tips(self):
        import re
        from bellmanboard import helptips, web
        c = Client(self.port)
        c.login("gm@test.example")
        st, body, _h, _d = c.request("GET", "/stats")
        self.assertEqual(st, 200)
        side = body.split('<aside class="sidebar">')[1].split("</aside>")[0]
        for zone in ("Work now", "Analysis", "Setup"):
            self.assertIn('<div class="side-label">%s</div>' % zone, side)
        # every section the GM sees has a tip
        for label in re.findall(r"<span>([^<]+)</span></a>", side):
            self.assertIn(label, helptips.SECTIONS, label)
        self.assertEqual(side.count("data-tip="),
                         side.count('class="nav-item'))
        # every page in a menu section has a tab tip
        for _label, _ico, paths in web.NAV_GROUPS:
            for path in paths:
                if not path.startswith("/operator"):
                    self.assertIn(path, helptips.TABS, path)
        tabs = body.split('<nav class="subtabs"')[1].split("</nav>")[0]
        self.assertEqual(tabs.count("data-tip="), tabs.count("<a "))
        self.assertIn('class="bb-kpi" data-tip=', body)
        self.assertIn('class="tip-i"', body)
        self.assertNotIn("<script", body)
        # French
        from bellmanboard import i18n
        i18n.set_lang("fr")
        try:
            self.assertEqual(helptips.tip(i18n._("Rooms cleaned")),
                             helptips.LABELS["Rooms cleaned"][1])
        finally:
            i18n.set_lang("en")


class DemoHotelsGuardTest(unittest.TestCase):
    """12.12: five named demo hotels may be simulated; a name that is
    merely close to one of them never is."""

    def test_named_demo_hotels_only(self):
        from bellmanboard import demosim
        conn, ids = make_fixture()
        try:
            hid = ids["hotel"]
            conn.execute("UPDATE hotels SET name=? WHERE id=?",
                         ("Demo Harbour Inn", hid))
            self.assertEqual(demosim.guard(conn, hid)["id"], hid)
            for name in ("Demo Harbour Inn ", "demo harbour inn",
                         "Harbour Inn"):
                conn.execute("UPDATE hotels SET name=? WHERE id=?",
                             (name, hid))
                with self.assertRaises(demosim.SimRefused):
                    demosim.guard(conn, hid)
        finally:
            conn.close()


class PhonePhotosPagingTest(unittest.TestCase):
    """Issue #2: a day with more than 120 photos pages on the phone."""

    def test_older_link_reaches_photo_121(self):
        from bellmanboard import mobilepages
        conn, ids = make_fixture()
        server, port = start_server(ids["_db"])
        old = mobilepages.PHOTO_PAGE
        mobilepages.PHOTO_PAGE = 2
        try:
            maria = acct(conn, ids["maria"])
            load_board(conn, ids)
            hk.start_shift(conn, maria, "rooms")
            room, _m = hk.current(conn, maria)
            hk.start_room(conn, maria, room["id"])
            m = Client(port)
            m.login("maria")
            m.request("GET", "/hk")
            for i in range(5):
                m.upload("/hk/room/photos", {"id": room["id"]},
                         {"photos": ("p%d.jpg" % i, JPEG)})
            c = Client(port)
            c.login("gm@test.example")
            st, body, _h, _d = c.request("GET", "/m/photos")
            self.assertEqual(st, 200)
            self.assertIn("p=1", body)
            self.assertNotIn("Newer", body)
            st, body, _h, _d = c.request("GET", "/m/photos?p=2")
            self.assertIn("Newer", body)
            self.assertNotIn(">Older<", body)
        finally:
            mobilepages.PHOTO_PAGE = old
            server.shutdown()
            server.server_close()
            conn.close()
