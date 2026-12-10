"""Out of order is counted by unique rooms and real periods (review 3.4):
two OOO tickets on one room are one room out; the room returns to
service only when the last one is closed; a ticket switched to OOO later
counts from that moment; a manual OOO is not lost when a ticket closes."""
import unittest
from datetime import datetime, timedelta, timezone

from helpers import acct, make_fixture

from bellmanboard import clock, services, stats


class OooHistoryTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.gm = acct(self.conn, self.ids["gm"])
        self.hid = self.gm["hotel_id"]
        # keep exactly six rooms in the hotel for the control figure
        rooms = [r["id"] for r in self.conn.execute(
            "SELECT id FROM rooms WHERE hotel_id=? ORDER BY id", (self.hid,))]
        self.room = rooms[0]
        self.other = rooms[1]
        self.total = len(rooms)

    def tearDown(self):
        clock.set_now(None)
        self.conn.close()

    def at(self, hours):
        clock.set_now(self.start + timedelta(hours=hours))

    def ooo_today(self, day=None):
        day = day or services.today(self.conn, self.gm)
        d = stats.team_scores(self.conn, self.hid, day, day)[0][0]
        return d["ooo"], d["parts"].get("in_service")

    def flag(self, room_id):
        return self.conn.execute("SELECT out_of_order FROM rooms WHERE id=?",
                                 (room_id,)).fetchone()[0]

    def ticket(self, room_id, ooo=True):
        tid = services.create_ticket(self.conn, self.gm, "Leak", "",
                                     "normal", room_id)
        if ooo:
            services.triage_ticket(self.conn, self.gm, tid, "ooo")
        return tid

    def close(self, tid):
        services.work_ticket(self.conn, self.gm, tid, "closed")

    def test_two_tickets_one_room(self):
        self.start = datetime(2026, 12, 8, 16, 0, tzinfo=timezone.utc)
        self.at(0)
        t1 = self.ticket(self.room)
        self.at(1)
        t2 = self.ticket(self.room)
        self.at(2)
        n, pct = self.ooo_today()
        self.assertEqual(n, 1)
        expect = round(100.0 * (self.total - 1) / self.total)
        self.assertEqual(pct, expect)
        # the daily summary (page and xlsx) agrees with the chart
        from bellmanboard import staffing
        summ = staffing.day_summary(self.conn, self.gm,
                                    services.today(self.conn, self.gm))
        self.assertEqual(len(summ["ooo"]), 1)
        self.assertEqual(summ["in_service_pct"], expect)
        board = self.conn.execute(
            "SELECT SUM(out_of_order) FROM rooms WHERE hotel_id=?",
            (self.hid,)).fetchone()[0]
        self.assertEqual(board, 1)
        self.close(t1)
        self.assertEqual(self.flag(self.room), 1)       # still out
        self.at(3)
        self.close(t2)
        self.assertEqual(self.flag(self.room), 0)       # back in service
        n, _p = self.ooo_today()
        self.assertEqual(n, 1)          # it was out during the day
        # the next day it is not counted any more
        nxt = (datetime.fromisoformat(services.today(self.conn, self.gm))
               + timedelta(days=1)).date().isoformat()
        self.at(30)
        self.assertEqual(self.ooo_today(nxt)[0], 0)

    def test_ticket_switched_to_ooo_later(self):
        self.start = datetime(2026, 12, 6, 16, 0, tzinfo=timezone.utc)
        self.at(0)
        tid = self.ticket(self.room, ooo=False)         # Dec 6, normal
        self.at(48)                                     # Dec 8
        services.triage_ticket(self.conn, self.gm, tid, "ooo")
        self.at(49)
        self.assertEqual(self.ooo_today("2026-12-06")[0], 0)
        self.assertEqual(self.ooo_today("2026-12-07")[0], 0)
        self.assertEqual(self.ooo_today("2026-12-08")[0], 1)
        # taking the status off returns the room
        services.triage_ticket(self.conn, self.gm, tid, "")
        self.assertEqual(self.flag(self.room), 0)

    def test_manual_ooo_survives_ticket_close(self):
        self.start = datetime(2026, 12, 8, 16, 0, tzinfo=timezone.utc)
        self.at(0)
        # the manual flag is set from the room stock -- the Owner's
        # page since 09.12 (evening)
        owner = acct(self.conn, self.ids["owner"])
        services.set_room_out_of_order(self.conn, owner, self.other, True,
                                       hotel_id=self.hid)
        tid = self.ticket(self.other)
        self.at(1)
        self.close(tid)
        self.assertEqual(self.flag(self.other), 1)
        self.assertEqual(self.ooo_today()[0], 1)

    def test_crossing_local_midnight(self):
        # 23:00 hotel time on Dec 8, closed at 01:00 on Dec 9
        self.start = datetime(2026, 12, 8, 23, 0, tzinfo=clock.hotel_tz(
            self.conn, self.hid))
        self.at(0)
        tid = self.ticket(self.room)
        self.at(2)                                      # 01:00 Dec 9 local
        self.close(tid)
        self.assertEqual(self.ooo_today("2026-12-08")[0], 1)
        self.assertEqual(self.ooo_today("2026-12-09")[0], 1)
        self.assertEqual(self.ooo_today("2026-12-10")[0], 0)


if __name__ == "__main__":
    unittest.main()
