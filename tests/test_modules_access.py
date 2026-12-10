"""Remaining modules (guest requests, lost & found, announcements,
incidents, rounds, minibar, laundry, supplies editing) and the page
access each owner decision implies, checked over HTTP in English and
French."""
import unittest

from helpers import Client, acct, day, load_board, make_fixture, start_server

from bellmanboard import modules, services

# role -> (pages that must open, pages that must be refused)
ACCESS = {
    "gm": (["/staff", "/payroll", "/settings", "/stats", "/history",
            "/reports"], ["/admin/hotels", "/operator", "/room-stock"]),
    "agm": (["/stats", "/payroll", "/settings", "/staff"],
            ["/admin/hotels"]),
    "rdm": (["/stats", "/history", "/settings", "/staff"],
            ["/payroll", "/room-stock", "/admin/hotels"]),
    "fom": (["/rooms", "/tickets", "/guest-requests", "/handover",
             "/day-log", "/reports", "/rooms/tv", "/floorplan"],
            ["/staff", "/settings", "/stats", "/history", "/payroll"]),
    "ehk": (["/supplies", "/settings", "/day", "/guest-requests",
             "/minibar"], ["/stats", "/staff", "/payroll"]),
    # 10.12: the report archive is every hotel role's except the
    # housekeeper's
    "hks": (["/rooms", "/day", "/handover", "/room-inspections",
             "/reports", "/m/reports"],
            ["/day-log", "/stats", "/rooms/tv", "/reports/daily"]),
    "gsm": (["/guest-requests", "/day-log", "/lost-found"],
            ["/handover", "/stats", "/day"]),
    "gss": (["/guest-requests", "/day-log", "/reports", "/m/reports"],
            ["/stats", "/reports/daily"]),
    "checker": (["/room-inspections", "/photos", "/rooms"],
                ["/tickets", "/day-log", "/stats", "/rooms/tv"]),
    "ivanov": (["/tickets", "/maintenance-plan", "/handover", "/rounds"],
               ["/photos", "/stats", "/day-log", "/guest-requests"]),
    "operator": (["/operator", "/operator/errors", "/operator/hotels"],
                 ["/rooms", "/admin/hotels", "/staff"]),
    "owner": (["/admin/hotels", "/admin/operators", "/operator"],
              ["/rooms", "/stats", "/operator/hotels"]),
}


class ModulesAccessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn, cls.ids = make_fixture()
        cls.board = load_board(cls.conn, cls.ids)
        cls.server, cls.port = start_server(cls.ids["_db"])

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.conn.close()

    def a(self, key):
        return acct(self.conn, self.ids[key])

    def test_page_access_follows_owner_decisions(self):
        for key, (allowed, refused) in ACCESS.items():
            c = Client(self.port)
            self.assertEqual(c.login("%s@test.example" % key)[0], 303, key)
            for path in allowed:
                st, *_ = c.request("GET", path)
                self.assertEqual(st, 200, "%s should open %s" % (key, path))
            for path in refused:
                st, *_ = c.request("GET", path)
                self.assertEqual(st, 403, "%s must not open %s"
                                 % (key, path))

    def test_french_interface_renders(self):
        self.conn.execute("UPDATE accounts SET lang='fr' WHERE id=?",
                          (self.ids["fom"],))
        self.conn.commit()
        c = Client(self.port)
        c.login("fom@test.example")
        for path, word in (("/rooms", "Chambres"), ("/tickets",
                                                    "Tickets de réparation"),
                           ("/handover", "Passation")):
            st, body, *_ = c.request("GET", path)
            self.assertEqual(st, 200)
            self.assertIn(word, body)
        self.conn.execute("UPDATE accounts SET lang='en' WHERE id=?",
                          (self.ids["fom"],))
        self.conn.commit()

    def test_guest_request_assign_and_done(self):
        gsm = self.a("gsm")
        rid = services.create_guest_request(self.conn, gsm, "Extra pillows",
                                            self.board["101"]["room_id"])
        with self.assertRaises(ValueError):
            services.assign_guest_request(self.conn, gsm, rid,
                                          self.ids["maria"])
        services.assign_guest_request(self.conn, gsm, rid, self.ids["fom"])
        row = self.conn.execute("SELECT status, assignee_id FROM "
                                "guest_requests WHERE id=?",
                                (rid,)).fetchone()
        self.assertEqual((row[0], row[1]), ("in_progress", self.ids["fom"]))
        services.set_guest_request_status(self.conn, gsm, rid, "done")
        self.assertEqual(services.list_guest_requests(self.conn, gsm), [])
        with self.assertRaises(PermissionError):
            services.create_guest_request(self.conn, self.a("ivanov"), "x")

    def test_lost_found_status_and_search(self):
        fos = self.a("fos")
        iid = services.add_lost_found(self.conn, fos, "Black umbrella_50%")
        self.assertEqual(len(services.list_lost_found(self.conn, fos,
                                                      "umbrella")), 1)
        self.assertEqual(len(services.list_lost_found(self.conn, fos,
                                                      "%")), 1)
        self.assertEqual(len(services.list_lost_found(self.conn, fos,
                                                      "zzz")), 0)
        services.set_lost_found_status(self.conn, fos, iid, "returned",
                                       "to guest")
        with self.assertRaises(ValueError):
            services.set_lost_found_status(self.conn, fos, iid, "sold")
        with self.assertRaises(PermissionError):
            services.add_lost_found(self.conn, self.a("hks"), "x")

    def test_announcements_audience_and_ack(self):
        gm, hks = self.a("gm"), self.a("hks")
        aid = services.add_announcement(self.conn, gm, "For supervisors",
                                        "HKS")
        services.add_announcement(self.conn, gm, "For front desk", "FOS")
        texts = [a["text"] for a in services.list_announcements(self.conn,
                                                                hks)]
        self.assertIn("For supervisors", texts)
        self.assertNotIn("For front desk", texts)
        services.ack_announcement(self.conn, hks, aid)
        services.ack_announcement(self.conn, hks, aid)
        row = [a for a in services.list_announcements(self.conn, gm)
               if a["id"] == aid][0]
        self.assertEqual(row["acks"], 1)

    def test_incidents_rounds_minibar(self):
        fos, ivanov, ehk, checker = (self.a("fos"), self.a("ivanov"),
                                     self.a("ehk"), self.a("checker"))
        iid = modules.add_incident(self.conn, fos, "Water on floor",
                                   "safety", "high")
        modules.resolve_incident(self.conn, fos, iid, "Mopped, sign placed")
        with self.assertRaises(PermissionError):
            modules.add_incident(self.conn, ivanov, "x")
        rid = modules.save_route(self.conn, self.a("gm"), "Night round",
                                 "Lobby\nPool\nParking")
        with self.assertRaises(ValueError):
            modules.record_round(self.conn, ivanov, rid, {"Lobby": "ok"})
        modules.record_round(self.conn, ivanov, rid, {
            "Lobby": "ok", "Pool": "issue", "Parking": "ok"}, "Pool gate")
        mid = modules.add_minibar_item(self.conn, ehk, "Water", 3.5)
        modules.record_minibar(self.conn, checker,
                               self.board["101"]["room_id"], mid, 2)
        rows = modules.minibar_day(self.conn, ehk, day(self.conn, self.ids))
        self.assertEqual(rows[0]["quantity"] * rows[0]["price"], 7.0)
        with self.assertRaises(PermissionError):
            modules.record_minibar(self.conn, self.a("gss"),
                                   self.board["101"]["room_id"], mid, 1)

    def test_laundry_and_supplies_editing(self):
        ehk = self.a("ehk")
        services.add_laundry(self.conn, ehk, self.ids["maria"], 3, 90,
                             item="Towels")
        with self.assertRaises(ValueError):
            services.add_laundry(self.conn, ehk, self.ids["maria"], 1, 5000)
        with self.assertRaises(LookupError):
            services.add_laundry(self.conn, ehk, self.ids["gm_b"], 1, 10)
        cat = services.add_supply_category(self.conn, ehk, "Bath")
        sub = services.add_supply_subcategory(self.conn, ehk, cat, "Soap")
        other = services.add_supply_category(self.conn, ehk, "Kitchen")
        item = services.add_supply_item(self.conn, ehk, "Bar soap", "pcs", 5,
                                        cat, sub)
        with self.assertRaises(ValueError):
            services.update_supply_item(self.conn, ehk, item,
                                        category_id=other,
                                        subcategory_id=sub)
        services.update_supply_item(self.conn, ehk, item, name="Soap bar",
                                    par_level=8)
        row = self.conn.execute("SELECT name, par_level FROM supply_items "
                                "WHERE id=?", (item,)).fetchone()
        self.assertEqual((row[0], row[1]), ("Soap bar", 8))

    def test_owner_role_toggle_closes_sessions(self):
        c = Client(self.port)
        c.login("gss@test.example")
        st, *_ = c.request("GET", "/guest-requests")
        self.assertEqual(st, 200)
        owner = self.a("owner")
        services.set_hotel_role_enabled(self.conn, owner, self.ids["hotel"],
                                        "GSS", False)
        st, body, h, _ = c.request("GET", "/guest-requests")
        self.assertEqual(h.get("Location"), "/login")
        self.assertEqual(Client(self.port).login("gss@test.example")[1],
                         "/login?error=1")
        services.set_hotel_role_enabled(self.conn, owner, self.ids["hotel"],
                                        "GSS", True)
        with self.assertRaises(ValueError):
            services.set_hotel_role_enabled(self.conn, owner,
                                            self.ids["hotel"], "GM", False)


if __name__ == "__main__":
    unittest.main()
