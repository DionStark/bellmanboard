"""Mail actually leaves the building (review 3.3): from the user's action
to the message in a local SMTP receiver, through the normal scheduler.
Three chains: password reset, a report sent to the manager above, a
change of an approved shift.  Then: mail server down, restart with mail
in the queue, server back.  A reset link works once."""
import os
import re
import unittest
from datetime import timedelta

from helpers import Client, acct, make_fixture, start_server
from smtp_sink import SmtpSink

from bellmanboard import clock, mailer, reports, scheduler, staffing, xlsxio


class MailDeliveryTest(unittest.TestCase):
    def setUp(self):
        self.sink = SmtpSink()
        self.env = {"BB_SMTP_HOST": "127.0.0.1",
                    "BB_SMTP_PORT": str(self.sink.port),
                    "BB_SMTP_SECURITY": "none"}
        self.old_env = {k: os.environ.get(k) for k in self.env}
        os.environ.update(self.env)
        self.conn, self.ids = make_fixture()
        self.server, self.port = start_server(self.ids["_db"])
        self.app = self.server.app

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()
        self.sink.close()
        clock.set_now(None)
        for k, v in self.old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def tick(self):
        """One normal scheduler run (what the server does every minute)."""
        scheduler.run_once(self.app.db_path, self.app.backup_dir,
                           self.app.storage_dir)

    def wait_for(self, addr, n=1):
        import time
        for _i in range(50):
            if len(self.sink.to(addr)) >= n:
                return
            time.sleep(0.1)

    def status(self, addr):
        return [r[0] for r in self.conn.execute(
            "SELECT status FROM mail_outbox WHERE to_addr=? ORDER BY id",
            (addr,))]

    def test_password_reset_arrives_and_link_works_once(self):
        c = Client(self.port)
        c.request("GET", "/forgot")
        c.post("/forgot", {"email": "gm@test.example"}, with_csrf=False)
        self.tick()
        self.wait_for("gm@test.example")
        mails = self.sink.to("gm@test.example")
        self.assertEqual(len(mails), 1)
        self.assertEqual(self.status("gm@test.example"), ["sent"])
        token = re.search(r"token=([A-Za-z0-9_\-]+)", mails[0]).group(1)
        st, _t, h, _d = c.post("/reset", {"token": token,
                                          "password": "New-Pass-2026xx"},
                               with_csrf=False)
        self.assertIn("/login", h.get("Location", ""))
        self.assertNotIn("err=", h.get("Location", ""))
        st, _t, h, _d = c.post("/reset", {"token": token,
                                          "password": "Other-Pass-2026x"},
                               with_csrf=False)
        self.assertIn("err=", h.get("Location", ""))     # second use refused
        st, loc = Client(self.port).login("gm@test.example",
                                          "New-Pass-2026xx")
        self.assertEqual(st, 303)
        # a repeated run does not send it again
        self.tick()
        self.assertEqual(len(self.sink.to("gm@test.example")), 1)

    def test_report_reaches_the_manager_above(self):
        gm = acct(self.conn, self.ids["gm"])
        sample = xlsxio.write_rows([["Weekly"], ["Rooms cleaned", 1]])
        tid = reports.create_template(self.conn, gm, "Weekly", "w.xlsx",
                                      sample)
        ehk = acct(self.conn, self.ids["ehk"])
        reports.assign_template(self.conn, gm, tid, "EHK")
        run = reports.generate(self.conn, ehk, tid, "2026-01-01",
                               "2026-01-31", self.ids["_tmp"])
        targets = reports.send(self.conn, ehk, run)
        to = [r[0] for r in self.conn.execute(
            "SELECT email FROM accounts WHERE hotel_id=? AND role=? AND "
            "active=1", (ehk["hotel_id"], targets[0]))]
        self.assertTrue(to)
        self.tick()
        for addr in to:
            self.wait_for(addr)
            self.assertEqual(len(self.sink.to(addr)), 1, addr)
            self.assertIn("report", self.sink.to(addr)[0])

    def test_shift_change_mail(self):
        gm = acct(self.conn, self.ids["gm"])
        day = (clock.hotel_now(self.conn, gm["hotel_id"]).date()
               + timedelta(days=1)).isoformat()
        staffing.approve(self.conn, gm, day, [self.ids["fom"]], "08:00")
        staffing.approve(self.conn, gm, day, [self.ids["fom"]], "09:30")
        self.tick()
        addr = "fom@test.example"
        self.wait_for(addr, 2)
        mails = self.sink.to(addr)
        self.assertEqual(len(mails), 2)
        self.assertIn("09:30", mails[1])

    def test_server_down_restart_then_back(self):
        self.sink.down = True
        c = Client(self.port)
        c.post("/forgot", {"email": "fom@test.example"}, with_csrf=False)
        self.tick()
        row = self.conn.execute(
            "SELECT status, attempts, error, next_at FROM mail_outbox WHERE "
            "to_addr='fom@test.example'").fetchone()
        self.assertEqual(row["status"], "queued")
        self.assertEqual(row["attempts"], 1)
        self.assertTrue(row["error"])
        self.assertNotIn("token=", row["error"])
        state = mailer.queue_state(self.conn)
        # other mail of the moment (a scheduled report at this hour of the
        # real clock) may wait in the same queue: this one is among them
        self.assertGreaterEqual(state["pending"], 1)
        self.assertTrue(state["last_error"])
        # the app restarts with the message still queued
        self.server.shutdown()
        self.server.server_close()
        self.server, self.port = start_server(self.ids["_db"])
        self.app = self.server.app
        self.sink.down = False
        self.tick()                          # too early: waits for backoff
        self.assertEqual(self.sink.to("fom@test.example"), [])
        clock.set_now(clock.now_utc() + timedelta(minutes=2))
        self.tick()
        self.wait_for("fom@test.example")
        self.assertEqual(len(self.sink.to("fom@test.example")), 1)
        self.assertEqual(self.status("fom@test.example"), ["sent"])
        self.tick()                          # processed again: no repeat
        self.assertEqual(len(self.sink.to("fom@test.example")), 1)

    def test_one_message_is_never_sent_by_two_workers(self):
        mailer.queue(self.conn, "x@test.example", "Hi", "Body")
        self.conn.commit()
        row = self.conn.execute("SELECT id FROM mail_outbox WHERE "
                                "to_addr='x@test.example'").fetchone()
        self.assertTrue(mailer._claim(self.conn, row["id"]))
        self.assertFalse(mailer._claim(self.conn, row["id"]))
        # a crashed worker's claim expires and the message goes out
        clock.set_now(clock.now_utc() + timedelta(minutes=6))
        self.assertIn("sent 1", mailer.deliver_pending(self.conn))
        self.assertEqual(len(self.sink.to("x@test.example")), 1)

    def test_refused_address_fails_for_good(self):
        self.sink.refuse.add("ghost@test.example")
        mailer.queue(self.conn, "ghost@test.example", "Hi", "Body")
        self.conn.commit()
        mailer.deliver_pending(self.conn)
        self.assertEqual(self.status("ghost@test.example"), ["failed"])


if __name__ == "__main__":
    unittest.main()
