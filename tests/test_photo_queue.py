"""Phone photo queue, server side (review 3.1).  The phone deletes its
copy only when the server answers status "saved" for that client id;
every other answer says what to do next.  A repeat of the same photo
never makes a second copy, also when the first answer was lost."""
import json
import os
import unittest

from helpers import JPEG, Client, acct, load_board, make_fixture, start_server

from bellmanboard import hk, web

Q = {"X-BB-Queue": "1"}


class PhotoQueueTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.board = load_board(self.conn, self.ids)
        self.server, self.port = start_server(self.ids["_db"])
        self.storage = self.server.app.storage_dir
        self.maria = acct(self.conn, self.ids["maria"])
        hk.start_shift(self.conn, self.maria, "rooms")
        self.room, _m = hk.current(self.conn, self.maria)
        hk.start_room(self.conn, self.maria, self.room["id"])
        self.m = Client(self.port)
        self.m.login("maria")
        self.m.request("GET", "/hk")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def send(self, client, cid, data=JPEG, room=None, csrf=None):
        fields = {"id": room or self.room["id"], "client_id": cid}
        if csrf is not None:
            fields["csrf"] = csrf
        st, text, _h, _d = client.upload("/hk/room/photos", fields,
                                         {"photos": ("p.jpg", data)}, Q)
        return st, json.loads(text)

    def photos(self):
        return self.conn.execute(
            "SELECT COUNT(*) FROM clean_photos WHERE day_room_id=?",
            (self.room["id"],)).fetchone()[0]

    def files(self):
        return len(os.listdir(self.storage)) if os.path.isdir(
            self.storage) else 0

    def test_saved_once_even_when_sent_twice(self):
        st, ans = self.send(self.m, "a1")
        self.assertEqual((st, ans["status"]), (200, "saved"))
        # the answer was lost: the phone sends the same photo again
        st, ans = self.send(self.m, "a1")
        self.assertEqual((st, ans["status"]), (200, "saved"))
        self.assertTrue(ans["duplicate"])
        self.assertEqual(self.photos(), 1)
        self.assertEqual(self.files(), 1)            # no orphan file

    def test_bad_file_is_rejected_and_nothing_kept(self):
        st, ans = self.send(self.m, "b1", data=b"not an image at all")
        self.assertEqual((st, ans["status"]), (422, "rejected"))
        self.assertTrue(ans["message"])
        self.assertEqual(self.photos(), 0)
        self.assertEqual(self.files(), 0)
        # a corrected retake with a new id is accepted
        st, ans = self.send(self.m, "b2")
        self.assertEqual(ans["status"], "saved")

    def test_too_large_is_rejected(self):
        old = web.MAX_UPLOAD
        web.MAX_UPLOAD = 100
        try:
            st, ans = self.send(self.m, "c1", data=JPEG * 5)
        finally:
            web.MAX_UPLOAD = old
        self.assertEqual((st, ans["status"]), (413, "rejected"))
        self.assertEqual(self.photos(), 0)

    def test_session_ended_and_stale_page(self):
        gone = Client(self.port)                     # no session
        gone.csrf = self.m.csrf
        st, ans = self.send(gone, "d1")
        self.assertEqual((st, ans["status"]), (401, "login"))
        st, ans = self.send(self.m, "d1", csrf="0" * 64)
        self.assertEqual((st, ans["status"]), (403, "csrf"))
        self.assertEqual(self.photos(), 0)
        # after signing in again the same photo goes through
        self.m.login("maria")
        self.m.request("GET", "/hk")
        st, ans = self.send(self.m, "d1")
        self.assertEqual(ans["status"], "saved")
        self.assertEqual(self.photos(), 1)

    def test_another_person_cannot_add_to_her_room(self):
        a = Client(self.port)
        a.login("anna")
        a.request("GET", "/hk")
        st, ans = self.send(a, "e1")
        self.assertEqual(ans["status"], "rejected")
        self.assertIn(st, (403, 404, 422))
        self.assertEqual(self.photos(), 0)

    def test_last_required_photo_finishes_the_room(self):
        need = sum(hk.photos_needed(self.room["kind"]))
        for i in range(need):
            st, ans = self.send(self.m, "f%d" % i)
            self.assertEqual(ans["status"], "saved", ans)
        status = self.conn.execute(
            "SELECT status FROM day_rooms WHERE id=?",
            (self.room["id"],)).fetchone()[0]
        self.assertIn(status, ("done", "awaiting_check"))
        # a late repeat of the last photo after the room is finished is
        # still "saved" (the first answer), not an error
        st, ans = self.send(self.m, "f%d" % (need - 1))
        self.assertEqual(ans["status"], "saved")
        self.assertEqual(self.photos(), need)


if __name__ == "__main__":
    unittest.main()
