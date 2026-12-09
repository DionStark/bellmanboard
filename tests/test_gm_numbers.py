"""GM figures checked by hand on a small day (review section 4).

Hotel A (Edmonton, Room Checker on: every finished room is checked).
Standards: check-out 30, stayover 15, arrival 10 min.  Check-in 15:00.
Day D = Sunday 6 Dec 2026, local times:

  08:00  Maria and Anna start their shifts
  Maria: 101 check-out 08:10-08:40 -> checked OK 09:00 (ready 09:00)
         102 check-out 08:45-09:00, interrupted: sent to help Anna on 105
         09:00-09:20 (help), back on 102 09:20-09:35 -> checked OK 09:50
         103 stayover: Do Not Disturb at 10:00, left
         break 11:00-11:30, End Shift 12:00          -> 3.5 h
  Anna:  105 check-out 08:30-09:20 (Maria helped) -> RETURNED 09:40,
         re-clean 10:00-10:10 -> checked OK 10:30   (60 min, over 30)
         104 arrival 10:15-10:25 -> never checked (cleaned, not ready)
         106 stayover 10:30-10:40 -> checked OK 10:50
         forgot End Shift; the FOM sets 12:30 with a reason -> 4.5 h
  11:00  repair ticket on 102, still open the next day
Day D+1: no data at all.  Day D+2 (today): one room in progress.

Hand results for D (definitions in docs/FORMULAS.md):
  to clean 6; cleaned 5 (101 102 105 104 106); ready 4 (104 waits)
  cleaning time (main housekeeper, pauses out, re-clean in):
      101=30 102=30 105=60 104=10 106=10 -> 140 min, 28.0 per room
  within standard: 101 102 104 106 = 4 of 5 = 80.0 %
  help: Maria 1 time, 20 min.  Returns: 1 (105, Anna)
  ready by check-in: due 101 102 105 104 -> 3 of 4 = 75 %
  DND left: 1 of 2 stayovers.  Repairs: opened 1, closed 0
  team score parts: cleaned 5/6=83.3, speed 115/(140+20)=71.9,
  quality 100-1/5=80, check-in 75, repairs 0, in service 100,
  service 50, hours 100 -> average 70
  period D..D+2: D = 70, D+1 = no score (not zero), D+2 = still open;
  the period's score is the closed days' average: 70
"""
import json
import unittest
from datetime import datetime

from helpers import acct, make_fixture

from bellmanboard import clock, hk, services, staffing, stats, xlsxio


class GmNumbersTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.hid = self.ids["hotel"]
        self.tz = clock.hotel_tz(self.conn, self.hid)
        self.gm = acct(self.conn, self.ids["gm"])
        self.fom = acct(self.conn, self.ids["fom"])
        self.chk = acct(self.conn, self.ids["checker"])
        self.m = acct(self.conn, self.ids["maria"])
        self.a = acct(self.conn, self.ids["anna"])
        self.D = "2026-12-06"
        self.play()

    def tearDown(self):
        clock.set_now(None)
        self.conn.close()

    def at(self, hm, day=None):
        d = datetime.fromisoformat(day or self.D)
        h, mi = map(int, hm.split(":"))
        clock.set_now(d.replace(hour=h, minute=mi, tzinfo=self.tz))

    def dr(self, number, day=None):
        return self.conn.execute(
            "SELECT dr.* FROM day_rooms dr JOIN rooms r ON r.id=dr.room_id "
            "WHERE dr.hotel_id=? AND dr.date=? AND r.number=?",
            (self.hid, day or self.D, number)).fetchone()

    def photos(self, who, number):
        r = self.dr(number)
        n = sum(hk.photos_needed(r["kind"]))
        if n:
            hk.add_photos(self.conn, who, r["id"],
                          [("%s-%d.jpg" % (number, i), "image/jpeg")
                           for i in range(n)])
        else:
            hk.stop_room(self.conn, who, r["id"])

    def check(self, hm, number, passed=True):
        self.at(hm)
        r = self.dr(number)
        services.add_inspection_photo(self.conn, self.chk, r["id"],
                                      "chk-%s-%s.jpg" % (number, hm),
                                      "image/jpeg")
        services.check_room(self.conn, self.chk, r["id"], passed=passed)

    def start(self, who, number, hm):
        self.at(hm)
        room, _mode = hk.current(self.conn, who)
        self.assertEqual(room["id"], self.dr(number)["id"],
                         "%s expected %s" % (who["full_name"], number))
        hk.start_room(self.conn, who, room["id"])

    def play(self):
        self.at("07:00")
        services.load_day(self.conn, self.gm, self.D,
                          services.parse_manual_day(
                              "101 checkout\n102 checkout\n103 stayover\n"
                              "104 arrival\n105 checkout\n106 stayover"))
        for n in ("101", "102", "103"):
            services.assign_room(self.conn, self.fom, self.dr(n)["id"],
                                 self.m["id"])
        for n in ("105", "104", "106"):
            services.assign_room(self.conn, self.fom, self.dr(n)["id"],
                                 self.a["id"])
        self.at("08:00")
        hk.start_shift(self.conn, self.m, "rooms")
        hk.start_shift(self.conn, self.a, "rooms")
        self.start(self.m, "101", "08:10")
        self.start(self.a, "105", "08:30")
        self.at("08:40")
        self.photos(self.m, "101")
        self.start(self.m, "102", "08:45")
        self.check("09:00", "101")
        # Maria is interrupted: sent to help Anna on 105
        self.at("09:00")
        hk.send_help(self.conn, self.fom, self.dr("105")["id"], self.m["id"])
        h = hk.open_help(self.conn, self.m)
        hk.start_help(self.conn, self.m, h["id"])
        self.at("09:20")
        self.photos(self.a, "105")               # finishes 105, help ends
        self.start(self.m, "102", "09:20")       # resume
        self.at("09:35")
        self.photos(self.m, "102")
        self.check("09:40", "105", passed=False)  # returned to Anna
        self.check("09:50", "102")
        self.start(self.a, "105", "10:00")        # re-clean
        self.at("10:00")
        room, _mo = hk.current(self.conn, self.m)
        hk.mark_dnd(self.conn, self.m, self.dr("103")["id"])
        self.at("10:10")
        self.photos(self.a, "105")
        self.start(self.a, "104", "10:15")
        self.at("10:25")
        self.photos(self.a, "104")
        self.start(self.a, "106", "10:30")
        self.check("10:30", "105")
        self.at("10:40")
        self.photos(self.a, "106")
        self.check("10:50", "106")
        self.at("11:00")
        hk.start_break(self.conn, self.m)
        self.tid = services.create_ticket(self.conn, self.fom, "Lamp", "",
                                          "normal", self.dr("102")["room_id"])
        self.at("11:30")
        hk.end_break(self.conn, self.m)
        self.at("12:00")
        hk.end_shift(self.conn, self.m)
        self.at("13:00")
        sid = self.conn.execute("SELECT id FROM shifts WHERE account_id=? "
                                "AND ended_at IS NULL",
                                (self.a["id"],)).fetchone()[0]
        hk.edit_shift(self.conn, self.fom, sid, "08:00", "12:30", 0,
                      "forgot End Shift")
        # D+2 = today: one room in progress
        self.T = "2026-12-08"
        self.at("08:00", self.T)
        services.load_day(self.conn, self.gm, self.T,
                          services.parse_manual_day("101 checkout"))
        hk.start_shift(self.conn, self.m, "rooms")
        hk.rebalance(self.conn, self.hid)
        room, _mo = hk.current(self.conn, self.m)
        hk.start_room(self.conn, self.m, room["id"])
        self.at("09:00", self.T)

    # ------------------------------------------------------------ checks
    def test_daily_summary_and_export(self):
        s = staffing.day_summary(self.conn, self.gm, self.D)
        self.assertEqual(s["rooms"], 6)
        self.assertEqual(s["done"], 4)
        self.assertEqual(s["waiting_check"], ["104"])
        self.assertEqual(s["not_ready"], ["103"])
        self.assertEqual(s["refused"], ["103"])
        self.assertEqual(s["returned"], 1)
        self.assertEqual(s["checked"], 4)
        rows = xlsxio.read_rows(staffing_xlsx(self))
        flat = {str(r[0]): r[1] for r in rows if len(r) > 1}
        self.assertEqual(str(flat["Cleaned"]), "4")
        self.assertEqual(flat["Waiting for a check"], "104")

    def test_statistics_page_figures(self):
        v = stats.metric_values(self.conn, self.hid, self.D, self.D)
        self.assertEqual(v["cleans_total"], 5)
        self.assertEqual(v["rooms_ready"], 4)
        self.assertEqual(v["avg_clean_minutes"], 28.0)
        self.assertEqual(v["within_standard_pct"], 80.0)
        self.assertEqual(v["over_standard"], 1)
        self.assertEqual(v["rooms_returned"], 1)
        self.assertEqual(v["help_minutes"], 20)
        self.assertEqual((v["tickets_opened"], v["tickets_closed"]), (1, 0))
        people = {p["name"]: p for p in
                  stats.per_person(self.conn, self.hid, self.D, self.D)}
        m, a = people["Maria"], people["Anna"]
        self.assertEqual((m["cleans"], m["minutes"], m["avg"]),
                         (2, 60, 30.0))
        self.assertEqual((m["helping"], m["help_minutes"]), (1, 20))
        self.assertEqual(m["within_pct"], 100.0)
        self.assertEqual((a["cleans"], a["minutes"]), (3, 80))
        self.assertEqual(a["within_pct"], 66.7)

    def test_housekeeper_page_figures(self):
        rows = {r["name"]: r for r in stats.housekeeper_stats(
            self.conn, self.hid, self.D, self.D)}
        m, a = rows["Maria"], rows["Anna"]
        self.assertEqual((m["cleans"], m["minutes"], m["help_minutes"]),
                         (2, 60, 20))
        self.assertEqual(m["hours"], 3.5)
        self.assertEqual((a["cleans"], a["minutes"], a["returned"]),
                         (3, 80, 1))
        self.assertEqual(a["hours"], 4.5)

    def test_team_efficiency_by_hand(self):
        days, tot = stats.team_scores(self.conn, self.hid, self.D, self.T)
        d, empty, today = days
        self.assertEqual((d["rooms"], d["cleaned"], d["ready"]), (6, 5, 4))
        self.assertEqual(d["parts"], {"completion": 83, "speed": 72,
                                      "quality": 80, "on_time": 75,
                                      "repairs": 0, "in_service": 100,
                                      "service": 50, "hours": 100})
        self.assertEqual(d["score"], 70)
        self.assertEqual((d["late"], d["due"]), (1, 4))
        self.assertIsNone(empty["score"])          # a day without data
        self.assertTrue(today["open"])
        self.assertEqual(tot["score"], 70)          # closed days only

    def test_room_page_counts_cleans_not_sessions(self):
        rooms = {r["number"]: r for r in stats.room_stats(
            self.conn, self.hid, self.D, self.D)}
        self.assertEqual(rooms["102"]["cleans"], 1)   # paused once
        self.assertEqual(rooms["105"]["cleans"], 1)   # helped + re-clean
        self.assertEqual(rooms["105"]["minutes"], 60)


def staffing_xlsx(test):
    from bellmanboard.staffpages import daily_xlsx

    class R:
        account = test.gm
        conn = test.conn
        query = {"date": test.D}
    return daily_xlsx(R()).body


if __name__ == "__main__":
    unittest.main()
