"""Security over HTTP: every role x every POST route, the attacks found by
the audit (C-1, C-2, H-1..H-4, M-1..M-3), cross-hotel isolation,
sessions, CSRF, headers."""
import sqlite3
import unittest

from helpers import (JPEG, PASSWORD, Client, acct, load_board, make_fixture,
                     start_server)

from bellmanboard import auth, roles, services

TABLES_TO_WATCH = None


def snapshot(db_path):
    c = sqlite3.connect(db_path)
    names = [r[0] for r in c.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN "
        "('sessions','audit_log','error_log','login_attempts','job_runs',"
        "'account_security','login_challenges')")]
    snap = {n: c.execute("SELECT * FROM %s ORDER BY 1" % n).fetchall()
            for n in names}
    c.close()
    return snap


class SecurityHttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn, cls.ids = make_fixture()
        cls.board = load_board(cls.conn, cls.ids)
        cls.server, cls.port = start_server(cls.ids["_db"])
        cls.app = cls.server.app

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.conn.close()

    def client(self, key):
        c = Client(self.port)
        email = "%s@test.example" % key
        status, _ = c.login(email)
        self.assertEqual(status, 303, key)
        return c

    # -- the audit's critical findings ----------------------------------
    def test_c1_housekeeping_cannot_create_gm(self):
        for key in ("hks", "fom", "ehk", "checker", "ivanov", "agm", "om"):
            c = self.client(key)
            before = snapshot(self.ids["_db"])
            st, *_ = c.post("/staff/create", {
                "name": "Evil", "role": "GM", "email": "evil-%s@x.example"
                % key, "password": "Evil-Pass-2026x"})
            self.assertEqual(st, 403, key)
            self.assertEqual(before, snapshot(self.ids["_db"]), key)

    def test_c2_no_cross_hotel_gm_creation(self):
        for key in ("hks", "gm", "operator"):
            c = self.client(key)
            st, *_ = c.post("/admin/hotels/gm", {
                "hotel": self.ids["hotel_b"], "name": "T",
                "email": "takeover-%s@b.example" % key,
                "password": "Take-Over-2026x"})
            self.assertEqual(st, 403, key)
        n = self.conn.execute("SELECT COUNT(*) FROM accounts WHERE email "
                              "LIKE 'takeover-%'").fetchone()[0]
        self.assertEqual(n, 0)

    def test_m1_backup_only_operator_tooling(self):
        c = self.client("hks")
        st, *_ = c.post("/operator/backup")
        self.assertEqual(st, 403)

    def test_h1_cleaning_needs_right_and_order(self):
        c = self.client("ivanov")
        st, *_ = c.post("/rooms/finish", {"id": self.board["105"]["id"]})
        self.assertEqual(st, 403)
        c = self.client("checker")
        st, *_ = c.post("/rooms/check", {"id": self.board["105"]["id"],
                                         "result": "pass"})
        self.assertEqual(st, 303)  # refused with a message, not done
        row = self.conn.execute("SELECT status FROM day_rooms WHERE id=?",
                                (self.board["105"]["id"],)).fetchone()
        self.assertEqual(row[0], "pending")

    def test_h3_password_change_needs_current_and_policy(self):
        c = self.client("gss")
        st, body, h, _ = c.post("/profile/password",
                                {"current": "wrong", "new": "Another-2026x"})
        self.assertIn("err=", h.get("Location", ""))
        st, body, h, _ = c.post("/profile/password",
                                {"current": PASSWORD, "new": "1"})
        self.assertIn("err=", h.get("Location", ""))
        self.assertEqual(Client(self.port).login("gss@test.example")[0], 303)

    def test_h4_security_headers_and_cookie(self):
        c = Client(self.port)
        st, body, h, _ = c.request("POST", "/login", {
            "email": "gm@test.example", "password": PASSWORD})
        cookie = h.get("Set-Cookie", "")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        st, body, h, _ = c.request("GET", "/rooms")
        self.assertIn("frame-ancestors 'none'",
                      h["Content-Security-Policy"])
        self.assertEqual(h["X-Frame-Options"], "DENY")
        self.assertEqual(h["X-Content-Type-Options"], "nosniff")
        self.assertEqual(h["Cache-Control"], "no-store")
        self.assertEqual(h["Server"], "BellmanBoard")

    def test_session_token_is_not_stored_in_clear(self):
        c = self.client("gm")
        raw = c.cookies["bb_session"]
        n = self.conn.execute("SELECT COUNT(*) FROM sessions WHERE token=?",
                              (raw,)).fetchone()[0]
        self.assertEqual(n, 0)

    def test_csrf_and_origin(self):
        c = self.client("gm")
        st, *_ = c.post("/tickets/create", {"title": "x"}, with_csrf=False)
        self.assertEqual(st, 403)
        st, *_ = c.request("POST", "/tickets/create", {
            "title": "x", "csrf": c.csrf},
            headers={"Origin": "https://evil.example"})
        self.assertEqual(st, 403)
        st, *_ = c.post("/logout", with_csrf=False)
        self.assertEqual(st, 403)

    def test_body_limit(self):
        c = self.client("gm")
        st, *_ = c.request("POST", "/tickets/create", body=b"",
                           headers={"Content-Length": str(50 * 1024 * 1024),
                                    "Content-Type":
                                    "application/x-www-form-urlencoded"})
        self.assertEqual(st, 413)

    # -- every role x every POST route -------------------------------
    def test_every_post_route_refuses_roles_without_the_right(self):
        roles_to_try = ["agm", "om", "rdm", "fom", "ehk", "hks", "fos",
                        "gsm", "gss", "checker", "ivanov"]
        handler_cls = None
        for key in roles_to_try:
            c = self.client(key)
            account = acct(self.conn, self.ids[key])
            for route in self.app.routes:
                if route.method != "POST" or route.public or \
                        route.cap == "AUTH":
                    continue
                if "(?P" in route.regex.pattern:
                    continue
                cap = route.cap
                caps = [x[6:] if x.startswith("HOTEL:") else x for x in (
                    cap if isinstance(cap, (tuple, list)) else [cap])]
                if any(roles.has_cap(account, x) for x in caps):
                    continue
                path = route.regex.pattern.strip("^$")
                before = snapshot(self.ids["_db"])
                st, *_ = c.post(path, {"id": "1", "hotel": "1",
                                       "name": "x", "role": "GM"})
                self.assertEqual(st, 403, "%s %s" % (key, path))
                self.assertEqual(before, snapshot(self.ids["_db"]),
                                 "%s changed data via %s" % (key, path))
        del handler_cls

    # -- isolation between hotels -------------------------------------
    def test_hotel_b_cannot_touch_hotel_a(self):
        gm_a = acct(self.conn, self.ids["gm"])
        tid = services.create_ticket(self.conn, gm_a, "A-only", "", "normal")
        gid = services.create_guest_request(self.conn, gm_a, "A request")
        c = self.client("gm_b")
        attempts = [
            ("/tickets/close", {"id": tid}),
            ("/tickets/delete", {"id": tid}),
            ("/tickets/assign", {"id": tid, "person": self.ids["ivanov"]}),
            ("/guest-requests/status", {"id": gid, "status": "done"}),
            ("/guest-requests/delete", {"id": gid}),
            ("/rooms/assign", {"id": self.board["101"]["id"],
                               "person": self.ids["maria"]}),
            ("/rooms/start", {"id": self.board["101"]["id"]}),
            ("/staff/role", {"id": self.ids["fom"], "role": "GM"}),
            ("/staff/active", {"id": self.ids["gm"], "active": "0"}),
        ]
        for path, fields in attempts:
            before = snapshot(self.ids["_db"])
            st, *_ = c.post(path, fields)
            self.assertIn(st, (403, 404), path)
            self.assertEqual(before, snapshot(self.ids["_db"]), path)

    def test_photo_and_report_files_are_hotel_bound(self):
        a = self.client("checker")
        board = load_board(self.conn, self.ids, "101 checkout")
        gm = acct(self.conn, self.ids["gm"])
        dr = board["101"]["id"]
        st = self.conn.execute("SELECT status FROM day_rooms WHERE id=?",
                               (dr,)).fetchone()[0]
        if st == "pending":
            services.start_clean(self.conn, gm, dr)
            services.finish_clean(self.conn, gm, dr)
        st, *_ = a.upload("/photos/upload", {"id": dr, "phase": "after"},
                          {"photo": ("p.jpg", JPEG)})
        self.assertEqual(st, 303)
        pid = self.conn.execute("SELECT MAX(id) FROM clean_photos").fetchone()[0]
        st, body, h, data = a.request("GET", "/photos/file/%d" % pid)
        self.assertEqual(st, 200)
        self.assertTrue(data.startswith(b"\xff\xd8"))
        b = self.client("gm_b")
        st, *_ = b.request("GET", "/photos/file/%d" % pid)
        self.assertEqual(st, 404)

    def test_upload_rejects_non_images(self):
        a = self.client("checker")
        st, body, h, _ = a.upload("/photos/upload", {
            "id": self.board["101"]["id"], "phase": "after"},
            {"photo": ("evil.html", b"<script>alert(1)</script>")})
        self.assertIn("err=", h.get("Location", ""))

    def test_housekeeper_signs_in_to_app_only(self):
        c = Client(self.port)
        st, loc = c.login("anna")
        self.assertEqual(st, 303)
        st, _t, h, _d = c.request("GET", "/")
        self.assertEqual(h.get("Location"), "/hk")
        st, page, _h, _d = c.request("GET", "/hk")
        self.assertEqual(st, 200)
        self.assertIn("Start Shift", page)
        for path in ("/rooms", "/day", "/tickets", "/staff", "/settings",
                     "/stats", "/history", "/hk-setup"):
            st, _t, _h, _d = c.request("GET", path)
            self.assertEqual(st, 403, path)

    def test_lockout_after_failures(self):
        for _i in range(auth.LOCK_EMAIL_AFTER):
            Client(self.port).login("fos@test.example", "wrong-password1")
        st, loc = Client(self.port).login("fos@test.example")
        self.assertEqual(loc, "/login?error=1")
        self.conn.execute("DELETE FROM login_attempts")
        self.conn.commit()

    def test_role_change_and_block_kill_open_sessions(self):
        c = self.client("gsm")
        st, *_ = c.request("GET", "/guest-requests")
        self.assertEqual(st, 200)
        gm = self.client("gm")
        gm.post("/staff/role", {"id": self.ids["gsm"], "role": "GSS"})
        st, body, h, _ = c.request("GET", "/guest-requests")
        self.assertEqual(st, 303)
        self.assertEqual(h["Location"], "/login")
        gm.post("/staff/role", {"id": self.ids["gsm"], "role": "GSM"})

    def test_operator_view_is_audited_and_read_only(self):
        c = self.client("operator")
        st, body, *_ = c.request("GET", "/operator/hotel/%d"
                                 % self.ids["hotel"])
        self.assertEqual(st, 200)
        n = self.conn.execute(
            "SELECT COUNT(*) FROM audit_log WHERE action="
            "'operator_viewed_hotel'").fetchone()[0]
        self.assertGreaterEqual(n, 1)
        st, *_ = c.post("/tickets/create", {"title": "x"})
        self.assertEqual(st, 403)

    def test_errors_are_neutral_and_recorded(self):
        c = self.client("gm")
        st, body, h, _ = c.request("GET", "/day-log?person=abc&from=x")
        self.assertIn(st, (200, 400))
        self.assertNotIn("Traceback", body)


if __name__ == "__main__":
    unittest.main()
