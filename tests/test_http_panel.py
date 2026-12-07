"""HTTP-level tests: the real panel over a socket, including the
acceptance scenario through the browser-facing routes."""
import http.client
import os
import re
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bellmanboard import auth, db, webpanel  # noqa: E402
from helpers import PASSWORD  # noqa: E402


class Client:
    def __init__(self, port):
        self.port = port
        self.cookie = None

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port,
                                          timeout=10)
        hdrs = dict(headers or {})
        if self.cookie:
            hdrs["Cookie"] = self.cookie
        if body is not None and not isinstance(body, bytes):
            hdrs.setdefault("Content-Type",
                            "application/x-www-form-urlencoded")
        conn.request(method, path, body=body, headers=hdrs)
        resp = conn.getresponse()
        data = resp.read().decode("utf-8", "replace")
        set_cookie = resp.getheader("Set-Cookie")
        if set_cookie and "bb_session=" in set_cookie:
            self.cookie = set_cookie.split(";")[0]
        conn.close()
        return resp.status, data

    def login(self, email):
        status, _ = self.request(
            "POST", "/login",
            "email=%s&password=%s" % (email, PASSWORD))
        assert status == 303, status

    def csrf(self, page_html):
        m = re.search(r'name="csrf" value="([0-9a-f]+)"', page_html)
        return m.group(1) if m else None


class HttpPanelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="bb2-http-")
        cls.db_path = os.path.join(cls.tmp, "http.db")
        conn = db.connect(cls.db_path)
        owner_id = auth.create_account(
            conn, email="owner@test.example", full_name="Olga Owner",
            role="OWNER", password=PASSWORD)
        owner = conn.execute("SELECT * FROM accounts WHERE id=?",
                             (owner_id,)).fetchone()
        from bellmanboard import roles, services
        hotel_id = services.create_hotel(
            conn, owner, "HTTP Hotel", roles.hotel_roles())
        cls.hotel_id = hotel_id

        def mk(email, name, role):
            return auth.create_account(
                conn, email=email, full_name=name, role=role,
                password=PASSWORD, hotel_id=hotel_id,
                created_by=owner_id)
        cls.gm_id = mk("gm@test.example", "Grace Manager", "GM")
        cls.iv_id = mk("ivanov@test.example", "Ivan Ivanov",
                       "MAINTENANCE")
        cls.pe_id = mk("petrov@test.example", "Petr Petrov",
                       "MAINTENANCE")
        gm = conn.execute("SELECT * FROM accounts WHERE id=?",
                          (cls.gm_id,)).fetchone()
        services.add_room(conn, gm, "101", "Main", "1")
        room = services.list_rooms(conn, gm)[0]
        t1 = services.create_ticket(conn, gm, "Leaking tap", "", "urgent",
                                    room["id"])
        services.assign_ticket(conn, gm, t1, cls.iv_id)
        t2 = services.create_ticket(conn, gm, "Broken lamp", "",
                                    "normal", room["id"])
        services.assign_ticket(conn, gm, t2, cls.pe_id)
        cls.t1, cls.t2 = t1, t2
        conn.close()
        panel = webpanel.Panel(cls.db_path, cls.tmp, "http-secret")
        cls.server = webpanel.ThreadingHTTPServer(
            ("127.0.0.1", 0), webpanel.make_handler(panel))
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def test_ivanov_sees_only_his_ticket_over_http(self):
        c = Client(self.port)
        c.login("ivanov@test.example")
        status, body = c.request("GET", "/tickets")
        self.assertEqual(status, 200)
        self.assertIn("Leaking tap", body)
        self.assertNotIn("Broken lamp", body)

    def test_ivanov_forbidden_from_gm_pages(self):
        c = Client(self.port)
        c.login("ivanov@test.example")
        for path in ("/stats", "/staff", "/settings",
                     "/admin/hotels"):
            status, _ = c.request("GET", path)
            self.assertEqual(status, 403, path)

    def test_gm_pages_all_open(self):
        c = Client(self.port)
        c.login("gm@test.example")
        for path in ("/rooms", "/stats", "/tickets",
                     "/guest-requests", "/supplies", "/day-log",
                     "/handover", "/room-inspections", "/reports",
                     "/staff", "/settings", "/room-stock",
                     "/announcements", "/lost-found", "/photos",
                     "/history", "/day", "/profile"):
            status, _ = c.request("GET", path)
            self.assertEqual(status, 200, path)

    def test_post_without_csrf_is_refused(self):
        c = Client(self.port)
        c.login("ivanov@test.example")
        status, _ = c.request(
            "POST", "/tickets/close",
            "ticket_id=%d" % self.t1)
        self.assertEqual(status, 403)
        conn = db.connect(self.db_path)
        row = conn.execute("SELECT status FROM tickets WHERE id=?",
                           (self.t1,)).fetchone()
        conn.close()
        self.assertEqual(row["status"], "open")

    def test_petrov_cannot_close_ivanovs_ticket_over_http(self):
        c = Client(self.port)
        c.login("petrov@test.example")
        _, page = c.request("GET", "/tickets")
        token = c.csrf(page)
        self.assertIsNotNone(token)
        status, _ = c.request(
            "POST", "/tickets/close",
            "ticket_id=%d&csrf=%s" % (self.t1, token))
        self.assertEqual(status, 403)

    def test_role_change_ends_open_session(self):
        c = Client(self.port)
        c.login("ivanov@test.example")
        status, _ = c.request("GET", "/tickets")
        self.assertEqual(status, 200)
        conn = db.connect(self.db_path)
        auth.set_role(conn, self.iv_id, "HOUSEKEEPER",
                      hotel_id=self.hotel_id)
        conn.close()
        status, _ = c.request("GET", "/tickets")
        # Session is dead after the role change: bounced to login.
        self.assertEqual(status, 303)
        auth_conn = db.connect(self.db_path)
        auth.set_role(auth_conn, self.iv_id, "MAINTENANCE",
                      hotel_id=self.hotel_id)
        auth_conn.close()

    def test_design_stylesheet_is_the_prototype_css(self):
        c = Client(self.port)
        c.login("gm@test.example")
        _, body = c.request("GET", "/rooms")
        self.assertIn("--navy:#0d2149", body)
        self.assertIn('class="topbar"', body)
        self.assertIn('class="sidebar"', body)
        self.assertIn('class="card status-tile', body)


if __name__ == "__main__":
    unittest.main()
