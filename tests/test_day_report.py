"""The GM's end-of-day summary arrives by itself (review 4): at the
hotel's set time, once per day, also after a server outage; a manager
can send it earlier; each hotel by its own clock."""
import unittest
from datetime import datetime, timedelta

from helpers import acct, load_board, make_fixture

from bellmanboard import clock, staffing


class DayReportTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.board = load_board(self.conn, self.ids)
        self.hid = self.ids["hotel"]
        self.tz = clock.hotel_tz(self.conn, self.hid)
        self.day = clock.hotel_today(self.conn, self.hid)
        self.gm = self.ids["gm"]

    def tearDown(self):
        clock.set_now(None)
        self.conn.close()

    def at(self, hm, days=0):
        d = datetime.fromisoformat(self.day) + timedelta(days=days)
        h, m = map(int, hm.split(":"))
        clock.set_now(d.replace(hour=h, minute=m, tzinfo=self.tz))

    def reports(self):
        return self.conn.execute("SELECT * FROM day_reports WHERE hotel_id=?",
                                 (self.hid,)).fetchall()

    def notes(self):
        return self.conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE account_id=? AND link "
            "LIKE '/reports/daily%'", (self.gm,)).fetchone()[0]

    def test_once_at_the_set_time(self):
        self.at("18:00")
        self.assertEqual(staffing.run_day_reports(self.conn), 0)
        self.at("23:31")
        self.assertEqual(staffing.run_day_reports(self.conn), 1)
        self.assertEqual(staffing.run_day_reports(self.conn), 0)  # repeat
        rows = self.reports()
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]["sent_by"])
        self.assertEqual(self.notes(), 1)
        mails = self.conn.execute(
            "SELECT COUNT(*) FROM mail_outbox WHERE to_addr='gm@test.example' "
            "AND subject LIKE '%daily summary%'").fetchone()[0]
        self.assertEqual(mails, 1)

    def test_catch_up_after_outage(self):
        self.at("08:00", days=1)              # the server was off at 23:30
        self.assertEqual(staffing.run_day_reports(self.conn), 1)
        self.assertEqual(self.reports()[0]["date"], self.day)

    def test_manager_sends_earlier_still_one_report(self):
        self.at("16:00")
        fom = acct(self.conn, self.ids["fom"])
        staffing.deliver_day_report(self.conn, self.hid, self.day,
                                    sender=fom)
        self.at("23:45")
        self.assertEqual(staffing.run_day_reports(self.conn), 0)
        rows = self.reports()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["sent_by"], self.ids["fom"])
        self.assertEqual(self.notes(), 1)

    def test_each_hotel_by_its_own_clock(self):
        self.conn.execute("UPDATE hotels SET timezone='Pacific/Auckland' "
                          "WHERE id=?", (self.ids["hotel_b"],))
        self.conn.commit()
        self.at("23:40")                      # hotel A closes its day
        staffing.run_day_reports(self.conn)
        b = self.conn.execute("SELECT COUNT(*) FROM day_reports WHERE "
                              "hotel_id=?", (self.ids["hotel_b"],)
                              ).fetchone()[0]
        self.assertEqual(b, 0)                # B has no board: nothing
        self.assertEqual(len(self.reports()), 1)


if __name__ == "__main__":
    unittest.main()
