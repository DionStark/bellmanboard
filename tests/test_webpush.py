"""Real Web Push (owner, 10.12): asked once, then a manual switch.

The cryptography is hand-written because the project is standard
library only, so it is pinned to published vectors here.  Delivery is
tested with a fake transport; no test talks to a push service.
"""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import (Client, PASSWORD, acct, load_board,
                     make_fixture, start_server)

from bellmanboard import auth, clock, services, webpush

P256DH = webpush.b64url(b"\x04" + b"\x11" * 32 + b"\x22" * 32)
AUTH = webpush.b64url(b"\x33" * 16)


class CryptoTest(unittest.TestCase):
    # RFC 6979 Appendix A.2.5, NIST P-256.
    X = int("C9AFA9D845BA75166B5C215767B1D6934E50C3DB36E89B127B8A622B120F6721",
            16)

    def test_rfc6979_vector_and_rejection_loop(self):
        self.assertEqual(
            webpush.public_point(self.X),
            (int("60FED4BA255A9D31C961EB74C6356D68C049B8923B61FA6CE669622E"
                 "60F29FB6", 16),
             int("7903FE1008B8BC99A41AE9E95628BC64F2F1B20C2D7E9F5177A3C294"
                 "D4462299", 16)))
        signature = webpush.sign_es256(self.X, b"sample")
        self.assertEqual(
            signature.hex(),
            "efd48b2aacb6a8fd1140dd9cd45e81d69d2c877b56aaf991c34d0ea84eaf3716"
            "f7cb1c942d657c41d436c7a1b6e29f65f3e900dbb9aff4064dc4ab2f843acda8")
        # A published P-256 vector whose first RFC 6979 candidate is
        # rejected: the loop must move on, not use an out-of-range nonce.
        rejected = webpush.sign_es256(self.X, b"wv[vnX")
        self.assertEqual(
            rejected.hex(),
            "efd9073b652e76da1b5a019c0e4a2e3fa529b035a6abb91ef67f0ed7a1f21234"
            "3db4706c9d9f4a4fe13bb5e08ef0fab53a57dbab2061c83a35fa411c68d2ba33")
        public = webpush.public_key_bytes(self.X)
        self.assertTrue(webpush.verify_es256(public, b"sample", signature))
        self.assertFalse(webpush.verify_es256(public, b"Sample", signature))
        self.assertFalse(webpush.verify_es256(
            public, b"sample", signature[:-1] + bytes([signature[-1] ^ 1])))


class WebPushTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.board = load_board(self.conn, self.ids)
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

    def subscribe(self, key="ivanov", endpoint="https://push.example/device-1"):
        return webpush.subscribe(self.conn, self.a(key), endpoint, P256DH,
                                 AUTH, check_dns=False)

    def test_vapid_key_is_made_once_and_token_verifies(self):
        first = webpush.public_key(self.conn)
        self.assertEqual(first, webpush.public_key(self.conn))
        self.assertEqual(len(webpush.unb64url(first)), 65)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM schema_meta WHERE key='vapid_private_key'"
        ).fetchone()[0], 1)
        header = webpush.vapid_authorization(
            self.conn, "https://web.push.apple.com/QABC")
        self.assertTrue(header.startswith("vapid t="))
        token, key = header[8:].split(", k=")
        self.assertEqual(key, first)
        head, claims, signature = token.split(".")
        self.assertEqual(json.loads(webpush.unb64url(head)),
                         {"alg": "ES256", "typ": "JWT"})
        claims = json.loads(webpush.unb64url(claims))
        self.assertEqual(claims["aud"], "https://web.push.apple.com")
        self.assertEqual(claims["sub"], "https://bellmanboard.com")
        self.assertGreater(claims["exp"], int(clock.now_utc().timestamp()))
        self.assertLessEqual(
            claims["exp"] - int(clock.now_utc().timestamp()), 24 * 3600)
        self.assertTrue(webpush.verify_es256(
            webpush.unb64url(key), (head + "." + token.split(".")[1]).encode(),
            webpush.unb64url(signature)))

    def test_notify_queues_empty_push_and_dead_devices_are_deleted(self):
        self.subscribe()
        self.subscribe(endpoint="https://push.example/dead")
        note = services.notify(self.conn, self.ids["hotel"],
                               self.ids["ivanov"], "Urgent repair: leak",
                               "/fix/7")
        self.conn.commit()
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM push_outbox WHERE notification_id=?",
            (note,)).fetchone()[0], 2)
        seen = []

        def transport(endpoint, headers, body):
            seen.append((endpoint, headers, body))
            return 410 if endpoint.endswith("/dead") else 201

        result = webpush.deliver_pending(self.conn, transport)
        self.assertIn("sent 1", result)
        self.assertIn("devices gone 1", result)
        self.assertEqual([body for _e, _h, body in seen], [b"", b""])
        headers = seen[0][1]
        self.assertTrue(headers["Authorization"].startswith("vapid t="))
        self.assertEqual(headers["TTL"], str(webpush.TTL_SECONDS))
        self.assertEqual(headers["Topic"], "bb")
        self.assertNotIn("Content-Encoding", headers)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM push_subscriptions").fetchone()[0], 1)
        self.assertTrue(self.conn.execute(
            "SELECT last_ok_at FROM push_subscriptions").fetchone()[0])
        self.assertEqual(self.conn.execute(
            "SELECT status FROM push_outbox").fetchone()[0], "sent")

        services.notify(self.conn, self.ids["hotel"], self.ids["ivanov"],
                        "Another", "/fix")
        self.conn.commit()
        webpush.deliver_pending(self.conn, lambda *_args: 503)
        row = self.conn.execute(
            "SELECT * FROM push_outbox ORDER BY id DESC").fetchone()
        self.assertEqual((row["status"], row["attempts"], row["error"]),
                         ("queued", 1, "HTTP 503"))
        self.assertGreater(row["next_at"], clock.iso())

    def test_urgent_ticket_reaches_the_same_notification_point(self):
        self.subscribe()
        ticket = services.create_ticket(
            self.conn, self.a("gm"), "Burst pipe", "", "urgent",
            self.board["101"]["room_id"])
        row = self.conn.execute(
            "SELECT n.text, n.link FROM notifications n JOIN push_outbox o "
            "ON o.notification_id=n.id WHERE n.account_id=?",
            (self.ids["ivanov"],)).fetchone()
        self.assertEqual(row["text"], "Urgent repair: Burst pipe")
        self.assertEqual(row["link"], "/fix/%d" % ticket)
        # A guest request announces to its own audience, not twice.
        before = self.conn.execute(
            "SELECT COUNT(*) FROM notifications").fetchone()[0]
        services.create_ticket(self.conn, self.a("gm"), "Guest leak", "",
                               "urgent", self.board["102"]["room_id"],
                               announce=False)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM notifications").fetchone()[0], before)

    def test_routes_subscription_alert_isolation_and_switch(self):
        tech = self.client("ivanov@test.example")
        status, body, _h, _d = tech.request("GET", "/push/config")
        self.assertEqual(status, 200)
        self.assertEqual(len(webpush.unb64url(json.loads(body)["publicKey"])),
                         65)
        with mock.patch.object(webpush, "_public_host", lambda url: url):
            status, body, _h, _d = tech.post("/push/subscribe", {
                "endpoint": "https://push.example/phone",
                "p256dh": P256DH, "auth": AUTH})
        self.assertEqual((status, json.loads(body)), (200, {"ok": True}))
        services.notify(self.conn, self.ids["hotel"], self.ids["ivanov"],
                        "Only Ivanov", "/fix/3")
        self.conn.commit()
        _s, body, _h, _d = tech.request("GET", "/push/alert")
        self.assertEqual(json.loads(body)["notification"]["text"],
                         "Only Ivanov")
        self.assertEqual(json.loads(body)["notification"]["tag"], "bb")
        other = self.client("petrov@test.example")
        _s, body, _h, _d = other.request("GET", "/push/alert")
        self.assertIsNone(json.loads(body)["notification"])
        # Another account cannot remove Ivanov's device.
        other.post("/push/unsubscribe",
                   {"endpoint": "https://push.example/phone"})
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM push_subscriptions").fetchone()[0], 1)
        tech.post("/push/unsubscribe",
                  {"endpoint": "https://push.example/phone"})
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM push_subscriptions").fetchone()[0], 0)

    def test_asked_once_card_manual_switch_and_no_dead_button(self):
        tech = self.client("ivanov@test.example")
        _s, home, _h, _d = tech.request("GET", "/m")
        self.assertIn('id="bb-push-first" class="card pad" hidden', home)
        self.assertIn("Turn on notifications?", home)
        self.assertIn("Not now", home)
        self.assertNotIn("bb-allow-notify", home)
        self.assertIn('/assets/push.js', home)
        _s, account, _h, _d = tech.request("GET", "/me")
        self.assertIn('id="bb-push-settings"', account)
        self.assertIn("Notifications on this device", account)
        _s, profile, headers, _d = tech.request("GET", "/profile")
        self.assertIn('id="bb-push-settings"', profile)
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        # Rooms is not the technician's landing, so for him it still
        # runs no script and carries no card.
        _s, _rooms, headers, _d = tech.request("GET", "/rooms")
        self.assertIn("script-src 'none'", headers["Content-Security-Policy"])
        self.assertNotIn("bb-push-first", _rooms)

        assets = os.path.join(os.path.dirname(__file__), "..",
                              "bellmanboard", "assets")
        js = open(os.path.join(assets, "push.js")).read()
        # Both answers write the asked flag before anything else can
        # show the card again; settings remain the manual way back.
        self.assertIn('get(ASKED) || get(OFF)', js)
        self.assertGreaterEqual(js.count('set(ASKED, "1")'), 4)
        self.assertIn('data-push-later', js)
        self.assertIn('set(OFF, "1")', js)
        self.assertIn('userVisibleOnly: true', js)
        sw = open(os.path.join(assets, "sw.js")).read()
        self.assertIn('addEventListener("push"', sw)
        self.assertIn('fetch("/push/alert"', sw)
        self.assertIn('tag: "bb"', sw)
        app = open(os.path.join(assets, "app.js")).read()
        self.assertNotIn("askNotify", app)
        self.assertIn('tag: "bb"', app)      # poller and push replace

    def test_desktop_first_entry_asks_once_on_the_own_landing_only(self):
        for key, role in (("store", "STOREKEEPER"),
                          ("na", "NIGHT_AUDITOR")):
            auth.create_account(
                self.conn, email="%s@test.example" % key,
                full_name=key.title(), role=role, password=PASSWORD,
                hotel_id=self.ids["hotel"], created_by=self.ids["owner"])
        # Every hotel desktop landing that is a panel page: Rooms for
        # most, Supplies for the storekeeper, the checklist for the
        # night auditor.  Same hidden card, same account flag in
        # push.js, the script allowed on that page and nowhere else.
        for login, landing, other in (
                ("gm@test.example", "/rooms", "/floorplan"),
                ("store@test.example", "/supplies", "/supplies/orders"),
                ("na@test.example", "/night-audit", "/rooms")):
            c = self.client(login)
            status, body, headers, _d = c.request("GET", landing)
            self.assertEqual(status, 200, (login, landing))
            self.assertIn('id="bb-push-first" class="card card-pad mt" '
                          'hidden', body, landing)
            self.assertIn("Turn on notifications?", body)
            self.assertIn("will reach this device", body)
            self.assertIn("Not now", body)
            self.assertEqual(body.count('/assets/push.js'), 1, landing)
            self.assertIn("script-src 'self'",
                          headers["Content-Security-Policy"], landing)
            _s, body, headers, _d = c.request("GET", other)
            self.assertNotIn("bb-push-first", body, other)
            self.assertNotIn('/assets/push.js', body, other)
            self.assertIn("script-src 'none'",
                          headers["Content-Security-Policy"], other)
        # The platform has no hotel notifications and no card.
        owner = self.client("owner@test.example")
        _s, body, headers, _d = owner.request("GET", "/admin/hotels")
        self.assertNotIn("bb-push-first", body)
        self.assertIn("script-src 'none'", headers["Content-Security-Policy"])
        # No PushManager (an iPhone Safari tab): push.js keeps the
        # card hidden instead of showing a dead button.
        assets = os.path.join(os.path.dirname(__file__), "..",
                              "bellmanboard", "assets")
        js = open(os.path.join(assets, "push.js")).read()
        self.assertIn('"PushManager" in window', js)
        self.assertIn("if (first) { first.hidden = true; }", js)


if __name__ == "__main__":
    unittest.main()
