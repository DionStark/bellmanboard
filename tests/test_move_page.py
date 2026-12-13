"""Owner -> System -> Server move: plan + week-ahead notice, buttons
that run the steps in the background (owner, 13.12)."""
import os
import sys
import time
import unittest
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import Client, load_board, make_fixture, start_server

from bellmanboard import clock, maintenance, moveops


class MovePageTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        load_board(self.conn, self.ids)
        self.db = self.ids["_db"]
        self.server, self.port = start_server(self.db)
        self.owner = Client(self.port)
        self.owner.login("owner@test.example")

    def tearDown(self):
        maintenance.turn_off(self.db)
        maintenance.clear_plan(self.db)
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def wait(self):
        for _ in range(200):
            st = moveops.status(self.db)
            if st and not st["running"]:
                return st
            time.sleep(0.1)
        self.fail("step did not finish")

    def test_page_plan_notice_and_steps(self):
        st, body, _h, _d = self.owner.request("GET", "/operator/move")
        self.assertEqual(st, 200)
        self.assertIn("How modern teams move a live service", body)
        self.assertIn("Litestream", body)
        start = clock.now_utc() + timedelta(days=3)
        local = start.astimezone(clock.tz("America/Vancouver"))
        st, _b, h, _d = self.owner.post("/operator/move/plan", {
            "day": local.strftime("%Y-%m-%d"), "time": "02:00",
            "tz": "America/Vancouver", "minutes": "20", "note": ""})
        self.assertEqual(st, 303)
        gm = Client(self.port)
        gm.login("gm@test.example")
        st, body, _h, _d = gm.request("GET", "/rooms")
        self.assertIn("Planned maintenance", body)
        self.assertIn("bb-notice plan", body)
        # a GM never sees the owner's page
        self.assertEqual(gm.request("GET", "/operator/move")[0], 403)

        # rehearsal runs in the background and proves the copy
        self.owner.request("GET", "/operator/move")
        self.owner.post("/operator/move/run", {"kind": "rehearsal"})
        st = self.wait()
        self.assertEqual(st["state"], "ok", st)
        self.assertTrue(st["size"] > 0)
        # the final export refuses outside maintenance
        self.owner.request("GET", "/operator/move")
        self.owner.post("/operator/move/run", {"kind": "export"})
        self.assertEqual(self.wait()["state"], "fail")
        # maintenance needs the tick box, then the export works
        self.owner.request("GET", "/operator/move")
        st, _b, _h, _d = self.owner.post("/operator/move/maintenance",
                                         {"on": "1"})
        self.assertFalse(maintenance.is_on(self.db))
        self.owner.post("/operator/move/maintenance", {"on": "1",
                                                       "sure": "1"})
        self.assertTrue(maintenance.is_on(self.db))
        # in maintenance the owner's own buttons still work (they are the
        # move itself) -- but any other save does not
        self.owner.post("/operator/move/run", {"kind": "export"})
        st = self.wait()
        self.assertEqual(st["state"], "ok", st)
        # copy without a target stays a calm failure
        self.owner.post("/operator/move/run", {"kind": "test-ssh"})
        self.assertEqual(self.wait()["state"], "fail")
