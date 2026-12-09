"""One hotel back to a backup while the others keep working (owner
decision 08.12, as the draft's hotel restore point)."""
import os
import sqlite3
import tempfile
import unittest

from helpers import Client, acct, load_board, make_fixture, start_server

from bellmanboard import backup, hk, services


def jpeg(storage, name):
    os.makedirs(storage, exist_ok=True)
    with open(os.path.join(storage, name), "wb") as fh:
        fh.write(b"\xff\xd8\xff\xe0" + name.encode() * 40)


class HotelRestoreTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        load_board(self.conn, self.ids)
        self.db = self.ids["_db"]
        self.storage = os.path.join(os.path.dirname(self.db), "uploads")
        self.bdir = tempfile.mkdtemp(prefix="bb-hr-")
        self.A, self.B = self.ids["hotel"], self.ids["hotel_b"]
        self.gm = acct(self.conn, self.ids["gm"])
        self.gm_b = acct(self.conn, self.ids["gm_b"])
        maria = acct(self.conn, self.ids["maria"])
        jpeg(self.storage, "old.jpg")
        hk.report_problem(self.conn, maria, "Old leak", ("old.jpg",
                                                         "image/jpeg"))
        services.create_ticket(self.conn, self.gm_b, "B before", "",
                               "normal")
        self.bundle = backup.make_backup(self.db, self.bdir,
                                         storage_dir=self.storage)

    def tearDown(self):
        self.conn.close()

    def count(self, table, hotel):
        return self.conn.execute("SELECT COUNT(*) FROM %s WHERE hotel_id=?"
                                 % table, (hotel,)).fetchone()[0]

    def test_one_hotel_back_others_untouched(self):
        maria = acct(self.conn, self.ids["maria"])
        jpeg(self.storage, "new.jpg")
        hk.report_problem(self.conn, maria, "New leak", ("new.jpg",
                                                         "image/jpeg"))
        services.create_ticket(self.conn, self.gm_b, "B after", "", "normal")
        self.conn.execute("UPDATE hotels SET checkin_time='17:00' WHERE id=?",
                          (self.A,))
        self.conn.commit()
        a_before, b_before = (self.count("tickets", self.A),
                              self.count("tickets", self.B))
        server, port = start_server(self.db, self.storage)
        c = Client(port)
        c.login("fom@test.example")
        self.assertEqual(c.request("GET", "/rooms")[0], 200)
        server.shutdown()
        server.server_close()
        info = backup.restore_hotel(self.bundle, self.db, self.storage,
                                    self.A, self.bdir)
        self.assertEqual(self.count("tickets", self.A), a_before - 1)
        self.assertEqual(self.count("tickets", self.B), b_before)  # kept
        self.assertEqual(self.conn.execute(
            "SELECT checkin_time FROM hotels WHERE id=?",
            (self.A,)).fetchone()[0], "15:00")
        self.assertTrue(os.path.isfile(os.path.join(self.storage, "old.jpg")))
        self.assertFalse(os.path.isfile(os.path.join(self.storage,
                                                     "new.jpg")))
        self.assertTrue(info["safety_backup"])
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM sessions WHERE account_id IN (SELECT id "
            "FROM accounts WHERE hotel_id=?)", (self.A,)).fetchone()[0], 0)
        self.assertEqual(self.conn.execute("PRAGMA foreign_key_check"
                                           ).fetchall(), [])
        # the safety backup can bring the newer state back
        backup.restore_hotel(info["safety_backup"], self.db, self.storage,
                             self.A)
        self.assertEqual(self.count("tickets", self.A), a_before)

    def test_refusals_change_nothing(self):
        before = self.count("tickets", self.A)
        with self.assertRaises(backup.BackupError):
            backup.restore_hotel(self.bundle, self.db, self.storage, 9999)
        bad = os.path.join(self.bdir, "bad.bbk")
        with open(self.bundle, "rb") as fh:
            raw = bytearray(fh.read())
        raw[len(raw) // 2] ^= 0xFF
        with open(bad, "wb") as fh:
            fh.write(raw)
        with self.assertRaises(backup.BackupError):
            backup.restore_hotel(bad, self.db, self.storage, self.A)
        # a clash: hotel B now owns an id the backup gives to hotel A
        aid = self.conn.execute("SELECT id FROM hotel_standards WHERE "
                                "hotel_id=? LIMIT 1", (self.A,)).fetchone()
        if aid is None:
            services.add_standard(self.conn, self.gm, "checkout", 25)
            self.bundle = backup.make_backup(self.db, self.bdir,
                                             storage_dir=self.storage)
            aid = self.conn.execute("SELECT id FROM hotel_standards WHERE "
                                    "hotel_id=? LIMIT 1",
                                    (self.A,)).fetchone()
        self.conn.execute("UPDATE hotel_standards SET hotel_id=? WHERE id=?",
                          (self.B, aid[0]))
        self.conn.commit()
        with self.assertRaises(backup.BackupError):
            backup.restore_hotel(self.bundle, self.db, self.storage, self.A)
        self.assertEqual(self.count("tickets", self.A), before)


if __name__ == "__main__":
    unittest.main()
