"""Disk care (owner, 09.12): health line, alert once per level per day,
safe clean-up that never touches backups or referenced files, button."""
import os
import tempfile
import time
import unittest
from datetime import timedelta
from unittest import mock

from helpers import Client, acct, load_board, make_fixture, start_server

from bellmanboard import clock, diskcare, hk, opsconsole


class DiskCareTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        load_board(self.conn, self.ids)
        self.db = self.ids["_db"]
        self.storage = os.path.join(os.path.dirname(self.db), "uploads")
        os.makedirs(self.storage, exist_ok=True)
        self.bdir = os.path.join(os.path.dirname(self.db), "backups")
        os.makedirs(self.bdir, exist_ok=True)

    def tearDown(self):
        self.conn.close()

    def put(self, name, age_h=0):
        path = os.path.join(self.storage, name)
        with open(path, "wb") as fh:
            fh.write(b"\xff\xd8\xff\xe0" + name.encode() * 30)
        # relative to the test clock, not the wall clock: the suite runs at
        # a fixed moment, so wall-clock ages stopped matching after 08.12
        t = clock.now_utc().timestamp() - age_h * 3600
        os.utime(path, (t, t))
        return path

    def test_cleanup_safe(self):
        maria = acct(self.conn, self.ids["maria"])
        hk.start_shift(self.conn, maria, "rooms")
        room, _m = hk.current(self.conn, maria)
        hk.start_room(self.conn, maria, room["id"])
        kept = self.put("kept.jpg", age_h=100)
        hk.add_photos(self.conn, maria, room["id"],
                      [("kept.jpg", "image/jpeg")])
        orphan = self.put("orphan.jpg", age_h=100)
        fresh = self.put("fresh.jpg", age_h=1)        # upload in progress
        daily = os.path.join(self.bdir, "bellmanboard-20261201-0300.bbk")
        open(daily, "wb").write(b"x" * 100)
        pre = os.path.join(os.path.dirname(self.bdir), "pre-update")
        os.makedirs(pre, exist_ok=True)
        for i in range(8):
            p = os.path.join(pre, "bellmanboard-%d.bbk" % i)
            open(p, "wb").write(b"y" * 50)
            os.utime(p, (time.time() - 1000 + i, time.time() - 1000 + i))
        self.conn.execute(
            "INSERT INTO error_log(at, request_id, fingerprint, kind, "
            "message, method, path, traceback) VALUES (?,?,?,?,?,?,?,?)",
            (clock.iso(clock.now_utc() - timedelta(days=200)), "r", "f",
             "X", "old", "GET", "/", ""))
        self.conn.commit()
        res = diskcare.cleanup(self.conn, self.db, self.storage, self.bdir)
        self.assertTrue(os.path.exists(kept))
        self.assertTrue(os.path.exists(fresh))
        self.assertFalse(os.path.exists(orphan))
        self.assertTrue(os.path.exists(daily))            # never touched
        self.assertEqual(len(os.listdir(pre)), diskcare.KEEP_PRE_UPDATE)
        self.assertEqual(res["items"]["error_log"], 1)
        self.assertGreater(res["freed"], 0)

    def test_health_line_and_alert_once(self):
        low = mock.Mock(free=5, total=100, used=95)
        with mock.patch("shutil.disk_usage", return_value=low):
            checks = opsconsole.health(self.conn, self.db, self.bdir)
            line = [c for c in checks if c["title"] == "Disk space"][0]
            self.assertEqual(line["level"], "bad")
            self.assertIn("Free up space", line["action"])
            first = diskcare.watch(self.conn, os.path.dirname(self.db))
            again = diskcare.watch(self.conn, os.path.dirname(self.db))
        self.assertIn("alert sent", first)
        self.assertIn("already", again)
        n = self.conn.execute("SELECT COUNT(*) FROM mail_outbox WHERE "
                              "subject LIKE '%disk almost full%'").fetchone()
        self.assertGreaterEqual(n[0], 1)

    def test_button(self):
        server, port = start_server(self.db, self.storage)
        server.app.backup_dir = self.bdir
        try:
            c = Client(port)
            c.login("operator@test.example")
            st, html, _h, _d = c.request("GET", "/operator")
            self.assertIn("Free up space", html)
            st, _t, hdrs, _d = c.post("/operator/cleanup", {})
            self.assertEqual(st, 303)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
