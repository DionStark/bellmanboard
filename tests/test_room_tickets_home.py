"""Owner remarks, 10.12 morning.

A floor-plan tile opens the room and its repair tickets -- description,
notes and photos included, also when the room has no task that day.
Maintenance signs in on a phone to the main card grid, while his
Repairs card keeps his working app and his desktop home does not move.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import Client, acct, day, load_board, make_fixture, start_server

from bellmanboard import clock, services, web

PHONE = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like "
                       "Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"}
DESKTOP = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


class RoomTicketsAndMaintenanceHomeTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.board = load_board(self.conn, self.ids)
        self.today = day(self.conn, self.ids)
        cur = self.conn.execute(
            "INSERT INTO rooms(hotel_id, number, building, floor, "
            "room_type) VALUES (?,?,?,?,?)",
            (self.ids["hotel"], "107", "Main", "1", "King"))
        self.no_task_room = cur.lastrowid
        self.conn.commit()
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
        status, body, _headers, _data = c.request("GET", path)
        self.assertEqual(status, 200, path)
        return body

    def seed_tickets(self):
        room = self.board["101"]
        gm = self.a("gm")
        ticket = services.create_ticket(
            self.conn, gm, "Leaking tap",
            "The bathroom tap leaks under the sink.", "urgent",
            room["room_id"])
        self.conn.execute(
            "UPDATE tickets SET assignee_id=?, triage='urgent' WHERE id=?",
            (self.ids["ivanov"], ticket))
        self.conn.execute(
            "INSERT INTO remarks(hotel_id, created_by, created_at, text, "
            "room_id, ticket_id) VALUES (?,?,?,?,?,?)",
            (self.ids["hotel"], self.ids["ehk"],
             "2026-12-08T17:30:00+00:00",
             "Water is already reaching the carpet.", room["room_id"],
             ticket))
        cur = self.conn.execute(
            "INSERT INTO ticket_photos(hotel_id, ticket_id, phase, "
            "stored_name, uploaded_by, uploaded_at) VALUES (?,?,?,?,?,?)",
            (self.ids["hotel"], ticket, "problem", "leak.jpg",
             self.ids["ehk"], "2026-12-08T17:31:00+00:00"))
        photo = cur.lastrowid

        recent = services.create_ticket(
            self.conn, gm, "Lamp replaced", "Bedside lamp was dead.",
            "normal", room["room_id"])
        self.conn.execute(
            "UPDATE tickets SET status='closed', assignee_id=?, "
            "closed_by=?, closed_at='2026-12-07T18:00:00+00:00' "
            "WHERE id=?", (self.ids["ivanov"], self.ids["ivanov"], recent))
        old = services.create_ticket(
            self.conn, gm, "Ancient curtain", "", "low", room["room_id"])
        self.conn.execute(
            "UPDATE tickets SET status='closed', assignee_id=?, "
            "closed_by=?, closed_at='2026-11-20T18:00:00+00:00' "
            "WHERE id=?", (self.ids["ivanov"], self.ids["ivanov"], old))
        colleague = services.create_ticket(
            self.conn, gm, "Petrov's private job", "", "normal",
            room["room_id"])
        self.conn.execute("UPDATE tickets SET assignee_id=? WHERE id=?",
                          (self.ids["petrov"], colleague))
        quiet = services.create_ticket(
            self.conn, gm, "Window latch", "The latch does not catch.",
            "normal", self.no_task_room)
        self.conn.commit()
        return ticket, photo, quiet

    def test_floorplan_room_card_and_phone_show_the_tickets(self):
        ticket, photo, quiet = self.seed_tickets()
        room = self.board["101"]
        tech = self.client("ivanov@test.example")

        floorplan = self.get(tech, "/floorplan?date=" + self.today)
        self.assertIn('<a class="room st-', floorplan)
        self.assertIn('href="/rooms/card/%d?date=%s"'
                      % (room["room_id"], self.today), floorplan)
        self.assertIn('href="/rooms/card/%d?date=%s"'
                      % (self.no_task_room, self.today), floorplan)
        self.assertNotIn('<div class="room st-', floorplan)

        for path in ("/rooms/card/%d?date=%s" % (room["room_id"], self.today),
                     "/rooms/%d" % room["id"],
                     "/m/rooms/%d" % room["id"]):
            body = self.get(tech, path)
            self.assertIn("Repair tickets", body, path)
            self.assertIn('href="/fix/%d"' % ticket, body, path)
            self.assertIn("Leaking tap", body, path)
            self.assertIn("The bathroom tap leaks under the sink.", body)
            self.assertIn("Priority: Urgent", body, path)
            self.assertIn("Assigned to Ivanov", body, path)
            self.assertIn("Water is already reaching the carpet.", body)
            self.assertIn('/tickets/photo/%d' % photo, body, path)
            self.assertIn("Lamp replaced", body, path)
            self.assertNotIn("Ancient curtain", body, path)
            # The room card keeps the ticket list's record visibility.
            self.assertNotIn("Petrov's private job", body, path)
            self.assertNotIn("Petrov&#x27;s private job", body, path)

        for path in ("/rooms/card/%d?date=%s"
                     % (self.no_task_room, self.today),
                     "/m/rooms/card/%d?date=%s"
                     % (self.no_task_room, self.today)):
            body = self.get(tech, path)
            self.assertIn("107", body, path)
            self.assertIn("No task today", body, path)
            self.assertIn("King", body, path)
            self.assertIn("Window latch", body, path)
            self.assertIn("The latch does not catch.", body, path)
            self.assertIn('href="/fix/%d"' % quiet, body, path)

        # A Room Checker may open the room and create a ticket, but the
        # role matrix gives her no tickets.view: no section, no leak.
        checker = self.client("checker@test.example")
        for path in ("/rooms/%d" % room["id"], "/m/rooms/%d" % room["id"]):
            body = self.get(checker, path)
            self.assertNotIn("Repair tickets", body, path)
            self.assertNotIn("Leaking tap", body, path)
            self.assertNotIn("Water is already reaching", body, path)

    def test_maintenance_phone_home_is_the_grid_desktop_unchanged(self):
        maintenance = self.a("ivanov")
        self.assertEqual(web.home_for(maintenance, phone=True), "/m")
        self.assertEqual(web.home_for(maintenance, phone=False), "/fix")
        self.assertEqual(web.home_for(self.a("maria"), phone=True), "/hk")

        tech = self.client("ivanov@test.example")
        status, _body, headers, _data = tech.request(
            "GET", "/", headers=PHONE)
        self.assertEqual((status, headers.get("Location")), (303, "/m"))
        status, _body, headers, _data = tech.request(
            "GET", "/", headers=DESKTOP)
        self.assertEqual((status, headers.get("Location")), (303, "/fix"))

        grid = self.get(tech, "/m")
        for href, label in (("/m/rooms", "Rooms"),
                            ("/fix", "Repairs"),
                            ("/m/stock", "Stock"),
                            ("/m/remarks", "Remarks"),
                            ("/m/notes", "Notifications"),
                            ("/handover", "Handover"),
                            ("/incidents", "Incidents"),
                            ("/rounds", "Rounds")):
            self.assertIn('href="%s"' % href, grid, label)
            self.assertIn(label, grid)
        self.assertNotIn('href="/m/tickets"', grid)
        self.assertIn('<a class="mark" href="/" aria-label="Home"', grid)

        # a section on the phone, his home on a desktop (live check,
        # 10.12): the chevron there, the logo here
        _st, repairs, _h, _d = tech.request("GET", "/fix", headers=PHONE)
        self.assertIn('class="back back-button" href="/m"', repairs)
        self.assertIn("Start Shift", repairs)
        _st, repairs, _h, _d = tech.request("GET", "/fix",
                                            headers=DESKTOP)
        self.assertIn('<a class="mark" href="/" aria-label="Home"',
                      repairs)
        self.assertNotIn("back-button", repairs)

        # The panel and platform logo go through /, so the same logo
        # respects phone versus desktop; a housekeeper's logo is a link
        # too.  Phone detail screens put the back chevron in that slot.
        self.assertIn('<a class="brand" href="/" aria-label="Home">',
                      self.get(tech, "/rooms"))
        owner = self.client("owner@test.example")
        self.assertIn('<a class="brand" href="/" aria-label="Home">',
                      self.get(owner, "/admin/hotels"))
        maria = self.client("maria")
        self.assertIn('<a class="mark" href="/" aria-label="Home"',
                      self.get(maria, "/hk"))
        gm = self.client("gm@test.example")
        self.assertIn('class="back back-button" href="/m"',
                      self.get(gm, "/inspect"))


if __name__ == "__main__":
    unittest.main()
