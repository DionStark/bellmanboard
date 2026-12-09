"""A sent daily summary stays as it was sent (owner task 08.12): the page
and the xlsx read the saved snapshot; only an explicit resend refreshes it.
Before the first sending the page shows live figures."""
import os
import re
import unittest
from datetime import datetime, timedelta

from helpers import Client, acct, load_board, make_fixture, start_server

from bellmanboard import clock, services, staffing, xlsxio


def repairs_open(html):
    m = re.search(r"closed · (\d+) still open", html)
    return int(m.group(1)) if m else None


def xlsx_repairs_open(data):
    for row in xlsxio.read_rows(data):
        if row and row[0] == "Repairs open":
            return int(float(row[1]))
    return None


class DayReportSnapshotTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        load_board(self.conn, self.ids)
        self.hid = self.ids["hotel"]
        self.tz = clock.hotel_tz(self.conn, self.hid)
        self.day = clock.hotel_today(self.conn, self.hid)
        self.conn.execute("UPDATE tickets SET status='closed' WHERE "
                          "hotel_id=?", (self.hid,))
        self.conn.commit()
        self.server, port = start_server(
            self.ids["_db"], os.path.join(os.path.dirname(self.ids["_db"]),
                                          "uploads"))
        self.c = Client(port)

    def tearDown(self):
        clock.set_now(None)
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def at(self, hm, days=0):
        d = datetime.fromisoformat(self.day) + timedelta(days=days)
        h, m = map(int, hm.split(":"))
        clock.set_now(d.replace(hour=h, minute=m, tzinfo=self.tz))

    def open_day(self, day):
        st, html, _h, _d = self.c.request("GET", "/reports/daily?date=" + day)
        self.assertEqual(st, 200)
        st, _t, _h, data = self.c.request("GET",
                                          "/reports/daily.xlsx?date=" + day)
        self.assertEqual(st, 200)
        return repairs_open(html), xlsx_repairs_open(data)

    def test_sent_report_keeps_its_figures(self):
        self.at("23:31")
        staffing.deliver_day_report(self.conn, self.hid, self.day)
        self.at("09:00", days=1)                       # next hotel day
        gm = acct(self.conn, self.ids["gm"])
        services.create_ticket(self.conn, gm, "Broken lamp", "", "normal")
        self.c.login("gm@test.example")
        self.assertEqual(self.open_day(self.day), (0, 0))      # yesterday
        today = clock.hotel_today(self.conn, self.hid)
        self.assertEqual(self.open_day(today), (1, 1))         # live
        # viewing and downloading only read the snapshot
        row = staffing.day_report_row(self.conn, self.hid, self.day)
        self.assertEqual(row["times_sent"], 1)

    def test_explicit_resend_refreshes_snapshot(self):
        self.at("16:00")
        staffing.deliver_day_report(self.conn, self.hid, self.day)
        fom = acct(self.conn, self.ids["fom"])
        services.create_ticket(self.conn, fom, "Door", "", "normal")
        self.c.login("fom@test.example")
        self.assertEqual(self.open_day(self.day), (0, 0))
        st, _t, _h, _d = self.c.post("/reports/daily/send",
                                     {"date": self.day})
        self.assertEqual(st, 303)
        self.assertEqual(self.open_day(self.day), (1, 1))


if __name__ == "__main__":
    unittest.main()
