"""Access by role x hotel x person x action, on the server (review 6).
Every page a role has no right to answers 403/redirect for every hotel
role; delegation stops when its window ends; a technician sees his own
and free tickets only; logs never hold passwords, reset links or keys."""
import os
import re
import unittest
from datetime import datetime, timedelta, timezone

from helpers import PASSWORD, Client, acct, load_board, make_fixture, \
    start_server

from bellmanboard import clock, roles, services

ROLES = ["gm", "agm", "om", "rdm", "fom", "ehk", "hks", "fos", "gsm", "gss",
         "checker", "ivanov"]


class AccessMatrixTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.board = load_board(self.conn, self.ids)
        self.server, self.port = start_server(self.ids["_db"])
        self.app = self.server.app

    def tearDown(self):
        clock.set_now(None)
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def client(self, key):
        c = Client(self.port)
        email = self.conn.execute("SELECT email, username FROM accounts "
                                  "WHERE id=?", (self.ids[key],)).fetchone()
        c.login(email[0] or email[1])
        return c

    def test_every_page_follows_the_role_matrix(self):
        """GET of every page without parameters, for every hotel role:
        200 exactly when the role has the right (server-side)."""
        wrong = []
        for key in ROLES:
            c = self.client(key)
            a = acct(self.conn, self.ids[key])
            caps = services.effective_caps(self.conn, a)
            for route in self.app.routes:
                if route.method != "GET" or route.public or \
                        "(?P" in route.regex.pattern or route.raw:
                    continue
                path = route.regex.pattern.strip("^$")
                if path.endswith((".xlsx", ".csv", ".js", ".json")) or \
                        path.startswith(("/admin", "/operator", "/api")):
                    continue
                cap = route.cap
                need = [x[6:] if x.startswith("HOTEL:") else x for x in (
                    cap if isinstance(cap, (tuple, list)) else [cap])]
                allowed = cap == "AUTH" or any(x in caps for x in need)
                st, _t, h, _d = c.request("GET", path)
                ok = (st == 200) if allowed else (st in (303, 403, 404))
                if not ok:
                    wrong.append("%s GET %s -> %s (allowed=%s)" % (
                        key, path, st, allowed))
        self.assertEqual(wrong, [], "\n".join(wrong[:20]))

    def test_timers_and_personal_stats_only_for_allowed_roles(self):
        for key in ROLES:
            a = acct(self.conn, self.ids[key])
            caps = services.effective_caps(self.conn, a)
            c = self.client(key)
            st = c.request("GET", "/stats/housekeepers")[0]
            self.assertEqual(st == 200, "stats.person" in caps, key)
            st = c.request("GET", "/stats")[0]
            self.assertEqual(st == 200, "stats.view" in caps, key)
        hk_page = Client(self.port)
        hk_page.login("maria")
        st, page, _h, _d = hk_page.request("GET", "/hk")
        self.assertNotRegex(page, r"\b\d+ ?min\b.*standard")

    def test_delegation_ends_with_its_window(self):
        owner = acct(self.conn, self.ids["owner"])
        for role in ("AGM", "OM", "RDM"):
            services.set_hotel_role_enabled(self.conn, owner,
                                            self.ids["hotel"], role, False)
        gm = acct(self.conn, self.ids["gm"])
        today = clock.hotel_today(self.conn, self.ids["hotel"])
        services.create_vacation(self.conn, gm, today, today)
        fom = acct(self.conn, self.ids["fom"])
        c = self.client("fom")
        self.assertEqual(c.request("GET", "/stats")[0], 200)  # delegated
        clock.set_now(datetime.now(timezone.utc) + timedelta(days=2))
        self.assertNotIn("stats.view", services.effective_caps(self.conn,
                                                               fom))
        self.assertIn(c.request("GET", "/stats")[0], (303, 403))

    def test_technician_sees_his_and_free_tickets_only(self):
        gm = acct(self.conn, self.ids["gm"])
        free = services.create_ticket(self.conn, gm, "Free", "", "normal")
        mine = services.create_ticket(self.conn, gm, "Mine", "", "normal")
        other = services.create_ticket(self.conn, gm, "Other", "", "normal")
        iv = acct(self.conn, self.ids["ivanov"])
        pe = acct(self.conn, self.ids["petrov"])
        services.claim_ticket(self.conn, iv, mine)
        services.claim_ticket(self.conn, pe, other)
        seen = {t["id"] for t in services.list_tickets(self.conn, iv)}
        self.assertIn(free, seen)
        self.assertIn(mine, seen)
        self.assertNotIn(other, seen)
        c = self.client("ivanov")
        self.assertIn(c.request("GET", "/fix/%d" % other)[0], (403, 404))
        self.assertEqual(c.request("GET", "/fix/%d" % mine)[0], 200)
        st, *_ = c.post("/fix/done", {"id": other})
        self.assertIn(st, (303, 403, 404))
        row = self.conn.execute("SELECT status FROM tickets WHERE id=?",
                                (other,)).fetchone()
        self.assertNotEqual(row[0], "closed")

    def test_blocked_account_with_open_session(self):
        c = self.client("fom")
        self.assertEqual(c.request("GET", "/rooms")[0], 200)
        g = self.client("gm")
        g.post("/staff/active", {"id": self.ids["fom"], "active": "0"})
        self.assertEqual(self.conn.execute(
            "SELECT active FROM accounts WHERE id=?",
            (self.ids["fom"],)).fetchone()[0], 0)
        st, _t, h, _d = c.request("GET", "/rooms")
        self.assertEqual(st, 303)
        self.assertIn("/login", h.get("Location", ""))

    def test_logs_hold_no_passwords_links_or_keys(self):
        # a failed and a good login, a reset request, a password change
        bad = Client(self.port)
        bad.request("GET", "/login")
        bad.post("/login", {"email": "gm@test.example",
                            "password": "Wrong-Secret-123"}, with_csrf=False)
        Client(self.port).post("/forgot", {"email": "gm@test.example"},
                               with_csrf=False)
        token = self.conn.execute(
            "SELECT body FROM mail_outbox ORDER BY id DESC").fetchone()[0]
        token = re.search(r"token=([A-Za-z0-9_\-]+)", token).group(1)
        c = self.client("gm")
        c.post("/profile/password", {"current": PASSWORD,
                                     "new": "Fresh-Secret-2026x"})
        secrets_ = ["Wrong-Secret-123", "Fresh-Secret-2026x", PASSWORD,
                    token, os.environ.get("BB_SECRET", "x" * 40)]
        dump = []
        for table in ("audit_log", "day_log", "error_log", "job_runs",
                      "notifications"):
            try:
                rows = self.conn.execute("SELECT * FROM %s" % table)
            except Exception:  # noqa: BLE001 - table not in this version
                continue
            for r in rows:
                dump.append(" ".join(str(v) for v in tuple(r)))
        text = "\n".join(dump)
        for s in secrets_:
            if s:
                self.assertNotIn(s, text, "a secret is in the logs")
        logs = os.path.join(os.path.dirname(self.ids["_db"]), "logs")
        if os.path.isdir(logs):
            for name in os.listdir(logs):
                with open(os.path.join(logs, name), errors="replace") as fh:
                    body = fh.read()
                for s in secrets_:
                    if s:
                        self.assertNotIn(s, body, name)


if __name__ == "__main__":
    unittest.main()
