"""Three backup states (owner task 08.12): complete, incomplete (a file
was already gone from disk when the copy was made) and damaged.  The
verify command and the operator console tell them apart; an incomplete
copy restores with a warning, a damaged one never touches live data."""
import contextlib
import hashlib
import io
import os
import shutil
import tempfile
import unittest

from helpers import Client, acct, load_board, make_fixture, start_server

from bellmanboard import backup, cli, hk, opsconsole, scheduler


def jpeg(storage, name):
    os.makedirs(storage, exist_ok=True)
    with open(os.path.join(storage, name), "wb") as fh:
        fh.write(b"\xff\xd8\xff\xe0" + name.encode() * 50)


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue() + err.getvalue()


def tree_hash(db, storage):
    h = hashlib.sha256()
    with open(db, "rb") as fh:
        h.update(fh.read())
    for name in sorted(os.listdir(storage)):
        with open(os.path.join(storage, name), "rb") as fh:
            h.update(name.encode() + fh.read())
    return h.hexdigest()


class BackupStatesTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        load_board(self.conn, self.ids)
        self.db = self.ids["_db"]
        self.storage = os.path.join(os.path.dirname(self.db), "uploads")
        self.dir = tempfile.mkdtemp(prefix="bb-states-")
        maria = acct(self.conn, self.ids["maria"])
        hk.start_shift(self.conn, maria, "rooms")
        room, _m = hk.current(self.conn, maria)
        hk.start_room(self.conn, maria, room["id"])
        jpeg(self.storage, "kept.jpg")
        jpeg(self.storage, "gone.jpg")
        hk.add_photos(self.conn, maria, room["id"],
                      [("kept.jpg", "image/jpeg"), ("gone.jpg", "image/jpeg")])
        self.kept_id = self.conn.execute(
            "SELECT id FROM clean_photos WHERE stored_name='kept.jpg'"
        ).fetchone()[0]

    def tearDown(self):
        self.conn.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def console_restore_line(self):
        scheduler.run_once(self.db, self.dir, self.storage)
        checks = opsconsole.health(self.conn, self.db, self.dir)
        return [c for c in checks if c["title"] == "Restore check"][0]

    def test_complete(self):
        bundle = backup.make_backup(self.db, self.dir,
                                    storage_dir=self.storage)
        code, out = run_cli("verify", "--from", bundle)
        self.assertEqual(code, 0)
        self.assertIn("Complete backup", out)
        line = self.console_restore_line()
        self.assertEqual(line["level"], "ok")
        self.assertIn("Complete backup", line["detail"])

    def test_incomplete_one_file_missing(self):
        os.unlink(os.path.join(self.storage, "gone.jpg"))  # DB keeps the row
        bundle = backup.make_backup(self.db, self.dir,
                                    storage_dir=self.storage)
        code, out = run_cli("verify", "--from", bundle)
        self.assertEqual(code, 0)
        self.assertIn("Incomplete backup", out)
        self.assertIn("1 file missing", out)
        self.assertNotIn("OK", out)
        line = self.console_restore_line()
        self.assertEqual(line["level"], "warn")
        self.assertIn("Incomplete backup", line["detail"])
        self.assertIn("1 file missing", line["detail"])
        self.conn.close()
        code, out = run_cli("restore", "--db", self.db, "--from", bundle,
                            "--storage", self.storage)
        self.assertEqual(code, 0)
        self.assertIn("Incomplete backup", out)
        self.assertIn("1 file missing", out)
        server, port = start_server(self.db, self.storage)
        try:
            c = Client(port)
            c.login("fom@test.example")
            st, _t, hdrs, data = c.request(
                "GET", "/photos/file/%d" % self.kept_id)
            self.assertEqual(st, 200)
            self.assertTrue(data.startswith(b"\xff\xd8"))
        finally:
            server.shutdown()
            server.server_close()
        self.conn = __import__("sqlite3").connect(self.db)

    def test_damaged_stops_before_live_data(self):
        bundle = backup.make_backup(self.db, self.dir,
                                    storage_dir=self.storage)
        with open(bundle, "rb") as fh:
            raw = bytearray(fh.read())
        raw[len(raw) // 2] ^= 0xFF
        with open(bundle, "wb") as fh:
            fh.write(raw)
        code, out = run_cli("verify", "--from", bundle)
        self.assertEqual(code, 2)
        self.assertIn("Damaged backup", out)
        line = self.console_restore_line_without_new_backup(bundle)
        self.assertEqual(line["level"], "bad")
        self.assertIn("Damaged backup", line["detail"])
        self.conn.close()
        before = tree_hash(self.db, self.storage)
        code, out = run_cli("restore", "--db", self.db, "--from", bundle,
                            "--storage", self.storage)
        self.assertEqual(code, 2)
        self.assertIn("Damaged backup", out)
        self.assertEqual(tree_hash(self.db, self.storage), before)
        self.conn = __import__("sqlite3").connect(self.db)

    def console_restore_line_without_new_backup(self, bundle):
        # the daily check looks at the newest backup: run only that job
        try:
            detail = backup.verify_latest(self.dir)
            status = "ok"
        except backup.BackupError as exc:
            status, detail = "error", "BackupError: %s" % exc
        scheduler._mark(self.conn, "backup_check", status, detail)
        checks = opsconsole.health(self.conn, self.db, self.dir)
        return [c for c in checks if c["title"] == "Restore check"][0]


if __name__ == "__main__":
    unittest.main()
