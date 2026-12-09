"""Backup bundle details (review 3.2): a photo saved while the backup is
being made never leaves the bundle inconsistent; after a restore the
7-day photo rule applies again (Lost & Found photos stay)."""
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from helpers import acct, load_board, make_fixture

from bellmanboard import backup, clock, hk, services


def jpeg(storage, name):
    os.makedirs(storage, exist_ok=True)
    with open(os.path.join(storage, name), "wb") as fh:
        fh.write(b"\xff\xd8\xff\xe0" + name.encode() * 50)


class BackupBundleTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        load_board(self.conn, self.ids)
        self.storage = os.path.join(os.path.dirname(self.ids["_db"]),
                                    "uploads")
        self.dir = tempfile.mkdtemp(prefix="bb-bk-")
        self.maria = acct(self.conn, self.ids["maria"])
        hk.start_shift(self.conn, self.maria, "rooms")
        self.room, _m = hk.current(self.conn, self.maria)
        hk.start_room(self.conn, self.maria, self.room["id"])
        jpeg(self.storage, "a.jpg")
        hk.add_photos(self.conn, self.maria, self.room["id"],
                      [("a.jpg", "image/jpeg")])

    def tearDown(self):
        clock.set_now(None)
        self.conn.close()

    def test_photo_saved_during_backup(self):
        real = backup._snapshot

        def snapshot_then_upload(db_path, target):
            real(db_path, target)
            # the phone sends a photo right after the snapshot was taken
            jpeg(self.storage, "late.jpg")
            c = sqlite3.connect(db_path)
            c.execute("INSERT INTO clean_photos(hotel_id, day_room_id, phase,"
                      " stored_name, uploaded_by, uploaded_at) VALUES "
                      "(?,?,?,?,?,?)", (self.maria["hotel_id"],
                                        self.room["id"], "before",
                                        "late.jpg", self.maria["id"],
                                        clock.iso()))
            c.commit()
            c.close()
        backup._snapshot = snapshot_then_upload
        try:
            path = backup.make_backup(self.ids["_db"], self.dir,
                                      storage_dir=self.storage)
        finally:
            backup._snapshot = real
        info = backup.verify(path)                 # consistent bundle
        self.assertEqual(info["files"], 1)          # a.jpg only
        self.assertEqual(info["missing"], [])
        # and the next backup has the late photo
        path2 = backup.make_backup(self.ids["_db"], self.dir,
                                   storage_dir=self.storage)
        self.assertEqual(backup.verify(path2)["files"], 2)

    def test_retention_applies_after_restore(self):
        jpeg(self.storage, "item.jpg")
        hk.report_found(self.conn, self.maria, "Watch",
                        ("item.jpg", "image/jpeg"), self.room["id"])
        path = backup.make_backup(self.ids["_db"], self.dir,
                                  storage_dir=self.storage)
        target = tempfile.mkdtemp(prefix="bb-rs-")
        rdb = os.path.join(target, "bb.db")
        rfiles = os.path.join(target, "uploads")
        backup.restore(path, rdb, rfiles)
        self.assertEqual(sorted(os.listdir(rfiles)), ["a.jpg", "item.jpg"])
        # ten days later the hourly job runs on the restored copy
        from bellmanboard import db
        rconn = db.connect(rdb)
        clock.set_now(datetime.now(timezone.utc) + timedelta(days=10))
        services.purge_old_photos(rconn, rfiles)
        rconn.close()
        self.assertEqual(sorted(os.listdir(rfiles)), ["item.jpg"])

    def test_rotation_keeps_the_newest(self):
        for _i in range(4):
            backup.make_backup(self.ids["_db"], self.dir, keep=2,
                               storage_dir=self.storage)
        self.assertEqual(len(backup.list_backups(self.dir)), 2)


if __name__ == "__main__":
    unittest.main()
