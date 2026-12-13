"""Moving to another server (owner, 13.12): read-only maintenance, a
verified export, an import that proves the copy, the settings check."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import JPEG, Client, acct, load_board, make_fixture, \
    start_server

from bellmanboard import cli, hk, maintenance, migrate


class MigrateTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        load_board(self.conn, self.ids)
        self.db = self.ids["_db"]
        self.storage = os.path.join(os.path.dirname(self.db), "uploads")
        os.makedirs(self.storage, exist_ok=True)
        self.tmp = tempfile.mkdtemp(prefix="bb-move-")
        self.env = os.path.join(self.tmp, "env.production")
        with open(self.env, "w") as fh:
            fh.write("BB_SECRET=%s\nBB_PUBLIC_URL=https://app.example.com\n"
                     "BB_SMTP_HOST=smtp.example.com\n" % ("s" * 40))
        # one real photo in the data
        maria = acct(self.conn, self.ids["maria"])
        hk.start_shift(self.conn, maria, "rooms")
        room, _m = hk.current(self.conn, maria)
        hk.start_room(self.conn, maria, room["id"])
        self.server, self.port = start_server(self.db)
        c = Client(self.port)
        c.login("maria")
        c.request("GET", "/hk")
        c.upload("/hk/room/photos", {"id": room["id"]},
                 {"photos": ("a.jpg", JPEG)})

    def tearDown(self):
        maintenance.turn_off(self.db)
        maintenance.announce(self.db, "")
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_maintenance_is_read_only_and_calm(self):
        gm = Client(self.port)
        gm.login("gm@test.example")
        maintenance.announce(self.db, "Planned maintenance tonight 02:00")
        st, body, _h, _d = gm.request("GET", "/rooms")
        self.assertIn("Planned maintenance tonight 02:00", body)
        maintenance.turn_on(self.db)
        st, body, _h, _d = gm.request("GET", "/rooms")
        self.assertEqual(st, 200)
        self.assertIn("bb-notice down", body)
        st, body, h, _d = gm.post("/announcements/create",
                                  {"text": "x", "audience": "all"})
        self.assertEqual(st, 503)
        self.assertEqual(h.get("Retry-After"), "120")
        # the phone's photo queue is told to retry later, never 'rejected'
        st, body, _h, _d = gm.request("POST", "/hk/room/photos", {},
                                      headers={"X-BB-Queue": "1"})
        self.assertEqual(st, 503)
        self.assertIn('"retry"', body)
        maintenance.turn_off(self.db)
        st, body, _h, _d = gm.request("GET", "/rooms")
        self.assertNotIn("bb-notice down", body)

    def test_move_is_proven_identical(self):
        out = os.path.join(self.tmp, "move")
        # the final export refuses while people can still save
        self.assertEqual(cli.main(["migrate-export", "--db", self.db,
                                   "--out", out, "--env", self.env]), 2)
        maintenance.turn_on(self.db)
        self.assertEqual(cli.main(["migrate-export", "--db", self.db,
                                   "--out", out, "--env", self.env]), 0)
        info, _b = migrate._load(out)
        self.assertTrue(info["files"])
        with open(os.path.join(out, "migration.json")) as fh:
            self.assertNotIn("s" * 40, fh.read())    # no secret written
        new = os.path.join(self.tmp, "new")
        os.makedirs(new)
        new_db = os.path.join(new, "bellmanboard.db")
        new_files = os.path.join(new, "uploads")
        self.assertEqual(cli.main(["migrate-import", "--from", out, "--db",
                                   new_db, "--storage", new_files,
                                   "--env", self.env]), 0)
        # a second import onto a server with data is refused
        self.assertEqual(cli.main(["migrate-import", "--from", out, "--db",
                                   new_db, "--storage", new_files]), 2)
        # a photo damaged on the way is caught
        victim = os.path.join(new_files, sorted(info["files"])[0])
        with open(victim, "ab") as fh:
            fh.write(b"x")
        lines = migrate.compare(info, new_db, new_files, self.env)
        self.assertFalse(migrate.passed(lines))
        # a lost setting is caught, by name only
        with open(self.env, "w") as fh:
            fh.write("BB_SECRET=%s\n" % ("s" * 40))
        lines = migrate.compare(info, new_db, new_files, self.env)
        text = migrate.report_text(lines)
        self.assertIn("BB_PUBLIC_URL", text)
        self.assertNotIn("s" * 40, text)

    def test_changed_row_is_caught(self):
        maintenance.turn_on(self.db)
        out = os.path.join(self.tmp, "move")
        path, info = migrate.export(self.db, self.storage, out)
        new_db = os.path.join(self.tmp, "n.db")
        migrate.import_(out, new_db, os.path.join(self.tmp, "nu"))
        import sqlite3
        c = sqlite3.connect(new_db)
        c.execute("UPDATE hotels SET name='Other' WHERE id=?",
                  (self.ids["hotel"],))
        c.commit()
        c.close()
        lines = migrate.compare(info, new_db, os.path.join(self.tmp, "nu"))
        self.assertIn("hotels", migrate.report_text(lines))
        self.assertFalse(migrate.passed(lines))
