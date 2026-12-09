"""Integrations (API, webhooks, SSO), Operator console, scheduler,
backup/restore, sign-in flows (2FA, reset, first password), and a
no-500 sweep of every page for every role."""
import base64
import hashlib
import json
import os
import random
import sqlite3

import unittest

from helpers import (PASSWORD, Client, acct, load_board, make_fixture,
                     start_server)

from bellmanboard import (auth, backup, clock, cli, integrations, opsconsole,
                          scheduler, services)


def _prime(bits, rng):
    while True:
        n = rng.getrandbits(bits) | (1 << (bits - 1)) | 1
        if all(pow(a, n - 1, n) == 1 for a in (2, 3, 5, 7, 11, 13, 17)):
            return n


def rsa_key():
    rng = random.Random(7)
    e = 65537
    while True:
        p, q = _prime(512, rng), _prime(512, rng)
        phi = (p - 1) * (q - 1)
        if p != q and phi % e:
            return p * q, e, pow(e, -1, phi)


def b64u(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_id_token(n, d, claims, kid="k1"):
    head = b64u(json.dumps({"alg": "RS256", "kid": kid}).encode())
    body = b64u(json.dumps(claims).encode())
    msg = ("%s.%s" % (head, body)).encode()
    k = (n.bit_length() + 7) // 8
    info = bytes.fromhex("3031300d060960864801650304020105000420") + \
        hashlib.sha256(msg).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(info) - 3) + b"\x00" + info
    sig = pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big")
    return "%s.%s.%s" % (head, body, b64u(sig))


class IntegrationsOpsTest(unittest.TestCase):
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

    def client(self, key):
        c = Client(self.port)
        self.assertEqual(c.login("%s@test.example" % key)[0], 303)
        return c

    # ------------------------------------------------------------ API
    def test_api_token_lifecycle(self):
        gm, owner = self.a("gm"), self.a("owner")
        with self.assertRaises(PermissionError):
            integrations.create_api_token(self.conn, gm, "BI")
        integrations.set_hotel_integration(self.conn, owner,
                                           self.ids["hotel"], "api", True)
        token = integrations.create_api_token(self.conn, gm, "BI")
        c = Client(self.port)
        st, body, *_ = c.request("GET", "/api/v1/rooms",
                                 headers={"Authorization": "Bearer " + token})
        self.assertEqual(st, 200)
        data = json.loads(body)
        self.assertTrue(all("number" in r for r in data["rooms"]))
        st, *_ = c.request("GET", "/api/v1/rooms",
                           headers={"Authorization": "Bearer bbk_wrong"})
        self.assertEqual(st, 401)
        tid = self.conn.execute("SELECT id FROM api_tokens").fetchone()[0]
        integrations.revoke_api_token(self.conn, gm, tid)
        st, *_ = c.request("GET", "/api/v1/rooms",
                           headers={"Authorization": "Bearer " + token})
        self.assertEqual(st, 401)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM api_tokens WHERE token_hash=?",
            (token,)).fetchone()[0], 0)

    # -------------------------------------------------------- webhooks
    def test_webhook_rejects_private_targets_and_signs(self):
        gm, owner = self.a("gm"), self.a("owner")
        integrations.set_hotel_integration(self.conn, owner,
                                           self.ids["hotel"], "webhooks",
                                           True)
        for url in ("http://example.com/x", "https://127.0.0.1/x",
                    "https://localhost/x", "https://10.0.0.5/x",
                    "https://169.254.169.254/latest"):
            with self.assertRaises(ValueError, msg=url):
                integrations.create_webhook(self.conn, gm, url,
                                            ["room.ready"])
        secret = integrations.create_webhook(
            self.conn, gm, "https://hooks.example.com/bb", ["ticket.created"],
            check_dns=False)
        services.create_ticket(self.conn, gm, "Hook test")
        row = self.conn.execute("SELECT * FROM webhook_deliveries ORDER BY "
                                "id DESC").fetchone()
        self.assertEqual(row["event"], "ticket.created")
        sig = integrations.sign(secret, row["payload"].encode())
        self.assertEqual(len(sig), 64)

    # ------------------------------------------------------------- SSO
    def test_sso_id_token_verification(self):
        n, e, d = rsa_key()
        jwks = {"keys": [{"kid": "k1", "kty": "RSA",
                          "n": b64u(n.to_bytes((n.bit_length() + 7) // 8,
                                               "big")),
                          "e": b64u(e.to_bytes(3, "big"))}]}
        good = {"iss": "https://idp.example", "aud": "bb-client",
                "exp": clock.now_utc().timestamp() + 300, "nonce": "N1",
                "email": "fom@test.example", "email_verified": True}
        tok = make_id_token(n, d, good)
        claims = integrations.verify_id_token(tok, jwks, good["iss"],
                                              "bb-client", "N1")
        self.assertEqual(claims["email"], "fom@test.example")
        for bad in (dict(good, aud="other"), dict(good, nonce="X"),
                    dict(good, exp=clock.now_utc().timestamp() - 3600),
                    dict(good, iss="https://evil")):
            with self.assertRaises(PermissionError):
                integrations.verify_id_token(make_id_token(n, d, bad), jwks,
                                             good["iss"], "bb-client", "N1")
        tampered = tok.split(".")
        tampered[1] = b64u(json.dumps(dict(good, email="gm@test.example"))
                           .encode())
        with self.assertRaises(PermissionError):
            integrations.verify_id_token(".".join(tampered), jwks,
                                         good["iss"], "bb-client", "N1")

    def test_sso_never_creates_accounts(self):
        n, e, d = rsa_key()
        owner = self.a("owner")
        hid = self.ids["hotel"]
        integrations.set_hotel_integration(self.conn, owner, hid, "sso", True)
        integrations.save_sso_config(
            self.conn, owner, hid, issuer="https://idp.example",
            client_id="bb", client_secret="s", authorize_url=
            "https://idp.example/auth", token_url="https://idp.example/tok",
            jwks_url="https://idp.example/jwks")
        url = integrations.sso_start(self.conn, hid, "https://bb/cb")
        state = url.split("state=")[1].split("&")[0]
        nonce = self.conn.execute("SELECT nonce FROM sso_states WHERE "
                                  "state=?", (state,)).fetchone()[0]
        jwks = {"keys": [{"kid": "k1", "kty": "RSA",
                          "n": b64u(n.to_bytes(128, "big")),
                          "e": b64u(e.to_bytes(3, "big"))}]}
        claims = {"iss": "https://idp.example", "aud": "bb",
                  "exp": clock.now_utc().timestamp() + 300, "nonce": nonce,
                  "email": "stranger@test.example"}
        with self.assertRaises(PermissionError):
            integrations.sso_finish(
                self.conn, state, "code", "https://bb/cb",
                http_post=lambda u, f: {"id_token": make_id_token(n, d,
                                                                  claims)},
                http_get=lambda u: jwks)

    # -------------------------------------------------- sign-in flows
    def test_two_factor_flow(self):
        conn, ids = self.conn, self.ids
        secret = auth.new_totp_secret()
        conn.execute("UPDATE accounts SET totp_secret=?, totp_enabled=1 "
                     "WHERE id=?", (secret, ids["ehk"]))
        conn.commit()
        c = Client(self.port)
        st, loc = c.login("ehk@test.example")
        self.assertEqual(loc, "/login/2fa")
        st, body, h, _ = c.request("POST", "/login/2fa", {"code": "000000"})
        self.assertEqual(h["Location"], "/login/2fa?error=1")
        code = auth.totp_now(secret)
        st, body, h, _ = c.request("POST", "/login/2fa", {"code": code})
        self.assertEqual(h["Location"], "/")
        st, *_ = c.request("GET", "/rooms")
        self.assertEqual(st, 200)
        c2 = Client(self.port)
        c2.login("ehk@test.example")
        st, body, h, _ = c2.request("POST", "/login/2fa", {"code": code})
        self.assertEqual(h["Location"], "/login/2fa?error=1")  # no replay
        conn.execute("UPDATE accounts SET totp_enabled=0 WHERE id=?",
                     (ids["ehk"],))
        conn.commit()

    def test_password_reset_single_use_and_no_enumeration(self):
        c = Client(self.port)
        st, body, h, _ = c.request("POST", "/forgot",
                                   {"email": "nobody@test.example"})
        self.assertEqual(h["Location"], "/forgot?sent=1")
        token = auth.create_password_reset(self.conn, "fos@test.example")
        st, body, h, _ = c.request("POST", "/reset", {
            "token": token, "password": "Brand-New-2026x"})
        self.assertTrue(h["Location"].startswith("/login?ok="))
        st, body, h, _ = c.request("POST", "/reset", {
            "token": token, "password": "Again-New-2026x"})
        self.assertIn("err=", h["Location"])
        self.assertEqual(Client(self.port).login(
            "fos@test.example", "Brand-New-2026x")[0], 303)
        auth.set_password(self.conn, self.ids["fos"], PASSWORD)

    def test_first_password_is_forced(self):
        gm = self.client("gm")
        gm.post("/staff/create", {"name": "New Front", "role": "FOS",
                                  "email": "newfos@test.example",
                                  "password": "Temp-Pass-2026x"})
        c = Client(self.port)
        c.login("newfos@test.example", "Temp-Pass-2026x")
        st, body, h, _ = c.request("GET", "/rooms")
        self.assertEqual(h.get("Location"), "/profile/first-password")
        c.request("GET", "/profile/first-password")
        st, body, h, _ = c.post("/profile/first-password", {
            "current": "Temp-Pass-2026x", "new": "Own-Choice-2026x"})
        self.assertTrue(h["Location"].startswith("/login"))
        self.assertEqual(Client(self.port).login(
            "newfos@test.example", "Own-Choice-2026x")[0], 303)

    # ------------------------------------------------------ operator
    def test_errors_recorded_scrubbed_and_explained(self):
        try:
            raise RuntimeError("password=hunter2 token=abc failed")
        except RuntimeError as exc:
            opsconsole.record_error(self.conn, exc, path="/x")
        row = self.conn.execute("SELECT message, traceback FROM error_log "
                                "ORDER BY id DESC").fetchone()
        self.assertNotIn("hunter2", row[0] + row[1])
        groups = opsconsole.error_groups(self.conn)
        self.assertTrue(groups and groups[0]["action"])
        exp = opsconsole.explain("OperationalError", "database is locked")
        self.assertIn("busy", exp["title"])

    def test_health_and_scheduler(self):
        app = self.server.app
        scheduler.run_once(app.db_path, app.backup_dir)
        checks = opsconsole.health(self.conn, app.db_path, app.backup_dir)
        titles = {c["title"]: c for c in checks}
        self.assertEqual(titles["Database integrity"]["level"], "ok")
        self.assertEqual(titles["Last backup"]["level"], "ok")
        self.assertIn("Job: spot_checks", titles)
        c = self.client("operator")
        st, body, *_ = c.request("GET", "/operator")
        self.assertEqual(st, 200)
        st, body, h, _ = c.request("GET", "/operator/bundle")
        self.assertEqual(st, 200)
        self.assertNotIn(PASSWORD, body)

    def test_backup_and_restore_cli(self):
        app = self.server.app
        target = backup.make_backup(app.db_path, app.backup_dir,
                                    storage_dir=app.storage_dir)
        copy = os.path.join(self.ids["_tmp"], "restored.db")
        files = os.path.join(self.ids["_tmp"], "restored-files")
        self.assertEqual(cli.main(["verify", "--from", target]), 0)
        self.assertEqual(cli.main(["restore", "--db", copy, "--from",
                                   target, "--storage", files]), 0)
        c = sqlite3.connect(copy)
        self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0],
                         "ok")
        c.close()
        bad = os.path.join(self.ids["_tmp"], "bad.db")
        with open(bad, "wb") as fh:
            fh.write(b"not a database" * 100)
        self.assertEqual(cli.main(["restore", "--db", copy, "--from", bad,
                                   "--storage", files]), 2)

    def test_serve_refuses_weak_secret(self):
        os.environ.pop("BB_SECRET", None)
        self.assertEqual(cli.main(["serve", "--db", os.path.join(
            self.ids["_tmp"], "x.db")]), 2)

    # ---------------------------------------------------- page sweep
    def test_no_page_errors_for_any_role(self):
        pages = ["/rooms", "/rooms/tv", "/floorplan", "/day", "/tickets",
                 "/guest-requests", "/room-inspections", "/photos",
                 "/handover", "/day-log", "/alerts", "/supplies",
                 "/maintenance-plan", "/incidents", "/rounds", "/minibar",
                 "/lost-found", "/announcements", "/reports", "/stats",
                 "/history", "/staff", "/payroll", "/room-stock",
                 "/settings", "/profile", "/admin/hotels",
                 "/admin/operators", "/operator", "/operator/errors",
                 "/operator/hotels", "/operator/audit", "/operator/mail",
                 "/stats/person/%d" % self.ids["maria"],
                 "/operator/hotel/%d" % self.ids["hotel"], "/nope"]
        for key in ("gm", "agm", "om", "rdm", "fom", "ehk", "hks", "fos",
                    "gsm", "gss", "checker", "ivanov", "owner", "operator"):
            c = self.client(key)
            for p in pages:
                st, body, *_ = c.request("GET", p)
                self.assertLess(st, 500, "%s %s" % (key, p))
                self.assertNotIn("Traceback", body)

    def test_hks_board_has_no_timers_but_gm_has(self):
        gm = self.a("gm")
        dr = self.board["106"]["id"]
        if self.conn.execute("SELECT status FROM day_rooms WHERE id=?",
                             (dr,)).fetchone()[0] == "pending":
            services.start_clean(self.conn, gm, dr)
        st, body, *_ = self.client("hks").request("GET", "/rooms")
        self.assertEqual(st, 200)
        self.assertNotIn("⏱", body)
        st, body, *_ = self.client("gm").request("GET", "/rooms")
        self.assertIn("⏱", body)
        st, body, *_ = self.client("fom").request("GET", "/rooms/tv")
        self.assertNotIn("⏱", body)


if __name__ == "__main__":
    unittest.main()
