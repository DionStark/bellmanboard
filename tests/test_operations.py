"""End-to-end operational scenarios by role."""
import unittest
from datetime import datetime

from bellmanboard import services, stats
from helpers import account, make_fixture


class DayFlowTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.gm = account(self.conn, self.ids, "gm")
        self.hk = account(self.conn, self.ids, "housekeeper")
        self.checker = account(self.conn, self.ids, "checker")
        services.add_room_range(self.conn, self.gm, "", 101, 104,
                                "Main", "1")
        services.add_standard(self.conn, self.gm, "Check-out clean",
                              30, "checkout")
        self.date = services.today_str()
        services.build_day(self.conn, self.gm, self.date)
        board = services.day_board(self.conn, self.gm, self.date)
        self.room = board[0]
        services.assign_room(self.conn, self.gm, self.room["id"],
                             self.hk["id"])

    def tearDown(self):
        self.conn.close()

    def test_full_clean_chain(self):
        services.start_clean(self.conn, self.hk, self.room["id"])
        services.finish_clean(self.conn, self.hk, self.room["id"])
        services.check_room(self.conn, self.checker, self.room["id"])
        board = services.day_board(self.conn, self.gm, self.date)
        row = [r for r in board if r["id"] == self.room["id"]][0]
        self.assertEqual(row["status"], "done")
        self.assertEqual(row["checked_by"], self.checker["id"])
        log = services.day_log(self.conn, self.gm, self.date)
        actions = {r["action"] for r in log}
        self.assertIn("clean_finish", actions)
        self.assertIn("room_checked", actions)

    def test_housekeeper_cannot_touch_others_room(self):
        other = services.day_board(self.conn, self.gm, self.date)[1]
        with self.assertRaises(PermissionError):
            services.start_clean(self.conn, self.hk, other["id"])

    def test_housekeeper_board_shows_only_own_rooms(self):
        rows = services.day_board(self.conn, self.hk, self.date)
        self.assertEqual([r["id"] for r in rows], [self.room["id"]])

    def test_out_of_order_room_not_on_board(self):
        rooms = services.list_rooms(self.conn, self.gm)
        services.set_room_out_of_order(self.conn, self.gm,
                                       rooms[3]["id"], True)
        date2 = "2030-01-05"
        count = services.build_day(self.conn, self.gm, date2)
        self.assertEqual(count, 3)

    def test_timers_visibility_rules(self):
        from bellmanboard import roles
        self.assertTrue(roles.sees_timers("FOM"))
        self.assertTrue(roles.sees_timers("GM"))
        self.assertFalse(roles.sees_timers("HKS"))
        self.assertFalse(roles.sees_timers("HOUSEKEEPER"))


class SpotCheckTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.gm = account(self.conn, self.ids, "gm")
        self.hk = account(self.conn, self.ids, "housekeeper")
        self.checker = account(self.conn, self.ids, "checker")
        # Make both daily triggers fall inside a wide window.
        self.conn.execute(
            "UPDATE hotels SET spot_window_start='00:00', "
            "spot_window_end='23:59', spot_checks_per_day=2 "
            "WHERE id=?", (self.gm["hotel_id"],))
        self.conn.commit()
        services.add_room(self.conn, self.gm, "101", "Main", "1")
        self.date = services.today_str()
        services.build_day(self.conn, self.gm, self.date)
        board = services.day_board(self.conn, self.gm, self.date)
        services.assign_room(self.conn, self.gm, board[0]["id"],
                             self.hk["id"])
        services.start_clean(self.conn, self.hk, board[0]["id"])
        services.finish_clean(self.conn, self.hk, board[0]["id"])

    def tearDown(self):
        self.conn.close()

    def _end_of_day(self):
        """End of the fixture's date.  Derived from self.date (the
        product clock), never from the local wall clock: the local
        date can differ from the product (UTC) date depending on the
        machine timezone and the time of day, which used to send the
        triggers to the wrong date and made these tests flaky."""
        return datetime.fromisoformat(self.date).replace(
            hour=23, minute=59, second=59)

    def test_trigger_picks_ready_room_and_photo_completes(self):
        now = self._end_of_day()
        created = services.run_spot_check_triggers(
            self.conn, self.gm["hotel_id"], now=now)
        self.assertEqual(len(created), 2)
        tasks = services.list_spot_checks(self.conn, self.gm,
                                          self.date)
        with_room = [t for t in tasks if t["room_id"]]
        self.assertEqual(len(with_room), 1)
        task = with_room[0]
        services.complete_spot_check(self.conn, self.checker,
                                     task["id"], "photo-1.jpg")
        after = [t for t in services.list_spot_checks(
            self.conn, self.gm, self.date) if t["id"] == task["id"]][0]
        self.assertEqual(after["status"], "done")
        self.assertIsNotNone(after["photo_id"])

    def test_unfinished_becomes_missed_and_reaches_handover(self):
        now = self._end_of_day()
        services.run_spot_check_triggers(self.conn, self.gm["hotel_id"],
                                         now=now)
        services.close_day_spot_checks(self.conn, self.gm["hotel_id"],
                                       self.date)
        missed = services.missed_spot_checks(self.conn, self.gm,
                                             self.date)
        self.assertEqual(len(missed), 2)


class SuppliesTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.gm = account(self.conn, self.ids, "gm")
        # Panel supplies are viewed by staff roles that hold
        # supplies.view (a technician here); housekeepers meet
        # supplies in the staff bot, which is out of this build.
        self.hk = account(self.conn, self.ids, "petrov")

    def tearDown(self):
        self.conn.close()

    def test_categories_items_and_deactivation(self):
        cat = services.add_supply_category(self.conn, self.gm,
                                           "Bathroom")
        sub = services.add_supply_subcategory(self.conn, self.gm, cat,
                                              "Paper")
        item = services.add_supply_item(
            self.conn, self.gm, "Toilet Paper", "rolls", 24, cat, sub)
        services.update_supply_item(self.conn, self.gm, item,
                                    par_level=30)
        rows = services.list_supplies(self.conn, self.hk)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["category_name"], "Bathroom")
        self.assertEqual(rows[0]["par_level"], 30)
        services.set_supply_item_active(self.conn, self.gm, item, False)
        self.assertEqual(services.list_supplies(self.conn, self.hk),
                         [])
        self.assertEqual(len(services.list_supplies(
            self.conn, self.gm, include_inactive=True)), 1)


class GuestRequestsTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.fom = account(self.conn, self.ids, "fom")
        self.hks = account(self.conn, self.ids, "hks")
        self.checker = account(self.conn, self.ids, "checker")

    def tearDown(self):
        self.conn.close()

    def test_all_managers_can_work_requests_checker_cannot(self):
        rid = services.create_guest_request(
            self.conn, self.fom, "Extra towels")
        self.assertEqual(len(services.list_guest_requests(
            self.conn, self.hks)), 1)
        services.set_guest_request_status(self.conn, self.hks, rid,
                                          "done")
        row = services.list_guest_requests(self.conn, self.fom)[0]
        self.assertEqual(row["status"], "done")
        self.assertEqual(row["done_by"], self.hks["id"])
        with self.assertRaises(PermissionError):
            services.list_guest_requests(self.conn, self.checker)


class ReportsAndStatsTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.gm = account(self.conn, self.ids, "gm")
        self.gss = account(self.conn, self.ids, "gss")
        self.fom = account(self.conn, self.ids, "fom")
        self.hk = account(self.conn, self.ids, "housekeeper")
        services.add_room(self.conn, self.gm, "101", "Main", "1")
        services.add_standard(self.conn, self.gm, "Check-out clean",
                              30, "checkout")
        self.date = services.today_str()
        services.build_day(self.conn, self.gm, self.date)
        board = services.day_board(self.conn, self.gm, self.date)
        services.assign_room(self.conn, self.gm, board[0]["id"],
                             self.hk["id"])
        services.start_clean(self.conn, self.hk, board[0]["id"])
        services.finish_clean(self.conn, self.hk, board[0]["id"])
        services.add_laundry(self.conn, self.gm, self.hk["id"], 3, 90,
                             self.date)
        services.add_public_area(self.conn, self.gm, self.hk["id"],
                                 "Lobby", 45, self.date)

    def tearDown(self):
        self.conn.close()

    def test_template_learns_assigns_and_generates_live_numbers(self):
        tpl = services.create_report_template(
            self.conn, self.gm, "Daily operations", "daily.txt",
            "Report: {{cleans_total}} cleans, {{laundry_loads}} loads")
        services.assign_template(self.conn, self.gm, tpl, "GSS")
        run_id, body = services.generate_report(
            self.conn, self.gss, tpl, self.date, self.date)
        self.assertIn("cleans_total: 1", body)
        self.assertIn("laundry_loads: 3", body)
        with self.assertRaises(PermissionError):
            services.generate_report(self.conn, self.fom, tpl,
                                     self.date, self.date)

    def test_stats_per_person_and_team(self):
        people = stats.per_person(self.conn, self.gm["hotel_id"],
                                  self.date, self.date)
        self.assertEqual(len(people), 1)
        self.assertEqual(people[0]["cleans"], 1)
        self.assertEqual(people[0]["laundry_loads"], 3)
        self.assertEqual(people[0]["area_minutes"], 45)
        team = stats.team_productivity(self.conn, self.gm["hotel_id"],
                                       self.date, self.date)
        self.assertEqual(team[0]["cleans"], 1)
        values = stats.metric_values(self.conn, self.gm["hotel_id"],
                                     self.date, self.date)
        self.assertEqual(values["cleans_total"], 1)

    def test_handover_comments(self):
        services.add_handover_comment(self.conn, self.gm,
                                      "Guest in 101 asked for a late "
                                      "checkout", self.date)
        rows = services.handover_comments(self.conn, self.fom,
                                          self.date)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["author_name"], "Grace Manager")


if __name__ == "__main__":
    unittest.main()
