"""Owner, 13.12: a manager changes a room by hand from its card -- DND,
guests in, urgent, priority, hold, clean-after, status, person, type."""
import os
import unittest

from helpers import Client, load_board, make_fixture, start_server


class RoomControlsTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        load_board(self.conn, self.ids)
        self.server, port = start_server(
            self.ids["_db"], os.path.join(os.path.dirname(self.ids["_db"]),
                                          "uploads"))
        self.c = Client(port)
        self.c.login("gm@test.example")
        self.dr = self.conn.execute(
            "SELECT d.id FROM day_rooms d JOIN rooms r ON r.id=d.room_id "
            "WHERE d.hotel_id=? AND r.number='102'",
            (self.ids["hotel"],)).fetchone()[0]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def row(self):
        return self.conn.execute("SELECT * FROM day_rooms WHERE id=?",
                                 (self.dr,)).fetchone()

    def test_card_has_controls_and_they_work(self):
        st, html, _h, _d = self.c.request("GET", "/rooms/%d" % self.dr)
        self.assertEqual(st, 200)
        for text in ("Change this room", "/rooms/flag", "/rooms/priority",
                     "/rooms/park", "/rooms/after", "/rooms/status",
                     "Clean first (priority)"):
            self.assertIn(text, html)
        self.assertEqual(self.c.post("/rooms/flag", {
            "id": self.dr, "flag": "dnd", "value": "1"})[0], 303)
        self.assertEqual(self.row()["dnd"], 1)
        self.assertEqual(self.c.post("/rooms/priority", {
            "id": self.dr, "on": "1", "back": "/rooms/%d" % self.dr})[0],
            303)
        self.assertEqual(self.row()["priority"], 1)
        self.assertEqual(self.c.post("/rooms/status", {
            "id": self.dr, "status": "done"})[0], 303)
        self.assertEqual(self.row()["status"], "done")
        st, html, _h, _d = self.c.request("GET", "/rooms?room=%d" % self.dr)
        self.assertIn('name="flag" value="dnd"', html)     # DND on a ready room
        self.assertEqual(self.c.post("/rooms/status", {
            "id": self.dr, "status": "pending"})[0], 303)
        self.assertEqual(self.row()["status"], "pending")
        log = [r[0] for r in self.conn.execute(
            "SELECT action FROM day_log WHERE hotel_id=?",
            (self.ids["hotel"],))]
        self.assertIn("status_set_ready", log)
        self.assertIn("status_set_to_clean", log)

    def test_tools_are_in_sight(self):
        st, html, _h, _d = self.c.request("GET", "/rooms")
        for href in ('href="/plans"', 'href="/training"', "/day?date="):
            self.assertIn(href, html)
        self.assertIn("send help", html)
        st, html, _h, _d = self.c.request("GET", "/rooms/%d" % self.dr)
        self.assertIn("Send help", html)
        st, html, _h, _d = self.c.request("GET", "/plans")
        self.assertIn("Trainers today", html)
        self.assertIn('href="/training"', html)

    def _maria_cleaning(self):
        from helpers import acct
        from bellmanboard import hk
        maria = acct(self.conn, self.ids["maria"])
        hk.start_shift(self.conn, maria, "rooms")
        room, _m = hk.current(self.conn, maria)
        hk.start_room(self.conn, maria, room["id"])
        return maria, room["id"]

    def test_give_room_now_pauses_her_current_room(self):
        from bellmanboard import hk
        maria, cur = self._maria_cleaning()
        target = self.conn.execute(
            "SELECT d.id FROM day_rooms d JOIN rooms r ON r.id=d.room_id "
            "WHERE d.hotel_id=? AND d.status='pending' AND d.id<>? LIMIT 1",
            (self.ids["hotel"], cur)).fetchone()[0]
        st, html, _h, _d = self.c.request("GET", "/rooms/%d" % target)
        self.assertIn("/rooms/rush", html)
        self.assertEqual(self.c.post("/rooms/rush", {
            "id": target, "who": self.ids["maria"], "when": "now"})[0], 303)
        self.assertIsNotNone(self.conn.execute(
            "SELECT paused_at FROM day_rooms WHERE id=?", (cur,)
        ).fetchone()[0])
        room, mode = hk.current(self.conn, maria)
        self.assertEqual((room["id"], mode), (target, "urgent"))
        row = self.conn.execute("SELECT * FROM day_rooms WHERE id=?",
                                (target,)).fetchone()
        self.assertEqual((row["assignee_id"], row["pinned"], row["priority"]),
                         (self.ids["maria"], 1, 1))

    def test_give_room_next(self):
        from helpers import acct
        from bellmanboard import hk
        maria = acct(self.conn, self.ids["maria"])
        hk.start_shift(self.conn, maria, "rooms")
        rooms = [r[0] for r in self.conn.execute(
            "SELECT id FROM day_rooms WHERE hotel_id=? AND status='pending' "
            "ORDER BY id DESC", (self.ids["hotel"],))]
        target = rooms[0]
        self.assertEqual(self.c.post("/rooms/rush", {
            "id": target, "who": self.ids["maria"], "when": "next"})[0], 303)
        room, mode = hk.current(self.conn, maria)
        self.assertEqual((room["id"], mode), (target, "next"))

    def test_controls_open_on_the_board_itself(self):
        st, html, _h, _d = self.c.request("GET", "/rooms")
        self.assertIn("room=%d" % self.dr, html)         # tile opens here
        st, html, _h, _d = self.c.request("GET", "/rooms?room=%d" % self.dr)
        self.assertEqual(st, 200)
        self.assertIn('id="rc"', html)
        self.assertIn("/rooms/rush", html)
        self.assertIn("Room 102", html)

    def test_housekeeper_dnd_on_a_stayover_door(self):
        """Owner, 13.12: she sees the DND sign on a stayover, presses DND
        in her app and goes on; the board then says DND by itself."""
        from helpers import acct
        from bellmanboard import hk, services
        from bellmanboard.pages import display_state
        gm = acct(self.conn, self.ids["gm"])
        maria = acct(self.conn, self.ids["maria"])
        hk.start_shift(self.conn, maria, "rooms")
        day = services.today(self.conn, gm)
        so = next(r for r in services.day_board(self.conn, gm, day)
                  if r["kind"] in hk.STAYOVER_KINDS)
        hk.rush_room(self.conn, gm, so["id"], self.ids["maria"])
        cur, _m = hk.current(self.conn, maria)
        self.assertEqual(cur["id"], so["id"])
        self.assertEqual(hk.door_button(cur), "dnd")
        hk.mark_dnd(self.conn, maria, so["id"])
        after = next(r for r in services.day_board(self.conn, gm, day)
                     if r["id"] == so["id"])
        self.assertEqual(display_state(after)[0], "dnd")
        nxt, _m = hk.current(self.conn, maria)
        self.assertTrue(nxt is None or nxt["id"] != so["id"])

    def test_repair_ticket_from_the_room_panel(self):
        back = "/rooms?room=%d" % self.dr
        st, html, _h, _d = self.c.request("GET", back)
        self.assertIn("Send to Maintenance", html)
        rid = self.conn.execute("SELECT room_id FROM day_rooms WHERE id=?",
                                (self.dr,)).fetchone()[0]
        st, _t, h, _d = self.c.post("/tickets/create", {
            "title": "Tap leaks", "urgency": "urgent", "room": rid,
            "back": back})
        self.assertEqual(st, 303)
        self.assertIn("/rooms?room=", h.get("Location", ""))
        self.assertEqual(self.conn.execute(
            "SELECT urgency FROM tickets WHERE room_id=? AND title='Tap "
            "leaks'", (rid,)).fetchone()[0], "urgent")

    def test_board_grouped_by_floor(self):
        st, html, _h, _d = self.c.request("GET", "/rooms")
        self.assertIn('class="bd-floor"', html)

    def test_out_of_sale_says_why_and_what_to_do(self):
        from helpers import acct
        from bellmanboard import services
        gm = acct(self.conn, self.ids["gm"])
        rid = self.conn.execute("SELECT room_id FROM day_rooms WHERE id=?",
                                (self.dr,)).fetchone()[0]
        tid = services.create_ticket(self.conn, gm, "Pipe burst", "",
                                     "urgent", rid)
        self.conn.execute("UPDATE tickets SET triage='ooo' WHERE id=?",
                          (tid,))
        services._sync_room_ooo(self.conn, rid)
        self.conn.commit()
        st, html, _h, _d = self.c.request("GET", "/rooms?room=%d" % self.dr)
        self.assertIn("A repair keeps it out of sale", html)
        self.assertIn("Pipe burst", html)
        self.assertIn("Repair done: close it, room back on sale", html)
        self.assertNotIn("Work on the board", html)

    def test_reports_upload_is_first(self):
        st, html, _h, _d = self.c.request("GET", "/reports")
        self.assertLess(html.index("/reports/upload"),
                        html.index("Report archive"))

    def test_housekeeper_cannot_set_status(self):
        from helpers import acct
        from bellmanboard import services
        maria = acct(self.conn, self.ids["maria"])
        with self.assertRaises(PermissionError):
            services.set_room_status_manual(self.conn, maria, self.dr,
                                            "done")


if __name__ == "__main__":
    unittest.main()
