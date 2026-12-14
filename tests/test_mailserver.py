"""The product's own mail server page (owner, 13.12): owner and system
administrator only; DNS states from real lookups; mailboxes."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import Client, make_fixture, start_server

from bellmanboard import dnsquery, mailpages, mailserver

HOTEL_ROLES = ("gm", "agm", "om", "rdm", "fom", "ehk", "hks", "fos", "gsm",
               "gss", "checker", "ivanov", "maria")
DKIM = '"v=DKIM1; h=sha256; k=rsa; " "p=MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIB"'


def fake_dns(table):
    def lookup(name, rtype):
        recs = table.get((name, rtype))
        if recs is None:
            return dnsquery.Answer("nxdomain", [])
        return dnsquery.Answer("ok", list(recs))
    return lookup


class MailServerTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.dir = tempfile.mkdtemp(prefix="bb-mail-")
        for f in ("users", "mailboxes", "senders", "aliases"):
            open(os.path.join(self.dir, f), "w").close()
        with open(os.path.join(self.dir, "dkim.txt"), "w") as fh:
            fh.write('mail._domainkey IN TXT ( %s )' % DKIM)
        self.env = {"BB_MAIL_DOMAIN": "bellmanboard.com",
                    "BB_MAIL_HOST": "mail.bellmanboard.com",
                    "BB_MAIL_IP": "137.220.38.112", "BB_MAIL_DIR": self.dir}
        self.old = {k: os.environ.get(k) for k in self.env}
        os.environ.update(self.env)
        self.cfg = mailserver.config()
        # checks are not run against the network in tests
        key = (self.cfg["domain"], self.cfg["host"], self.cfg["ip"],
               self.cfg["dir"])
        mailpages._CACHE[key] = {
            "at": 9e12, "dns": mailserver.dns_state(self.cfg, fake_dns({})),
            "out25": {"state": "blocked", "detail": "no answer"},
            "services": {"postfix": "active", "dovecot": "active",
                         "opendkim": "active"},
            "ports": {25: True, 465: True, 587: True, 993: True},
            "tls": {"state": "ok", "detail": "valid 80 more days"},
            "queue": 0}
        self.reload = mailserver.reload_postfix
        mailserver.reload_postfix = lambda runner=None: True
        self.server, self.port = start_server(self.ids["_db"])

    def tearDown(self):
        mailserver.reload_postfix = self.reload
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        mailpages._CACHE.clear()
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def test_access_matrix(self):
        for who in ("owner@test.example", "operator@test.example"):
            c = Client(self.port)
            c.login(who)
            st, body, _h, _d = c.request("GET", "/operator/mail")
            self.assertEqual(st, 200, who)
            self.assertIn("Mail server", body)
            st, body, _h, _d = c.request("GET", "/operator")
            self.assertIn('href="/operator/mail"', body)
        for key in HOTEL_ROLES:
            c = Client(self.port)
            c.login(key if key == "maria" else "%s@test.example" % key)
            st, body, _h, _d = c.request("GET", "/operator/mail")
            self.assertIn(st, (403, 404), key)
            self.assertNotIn("Mail server", body)
            st, _b, _h, _d = c.request("POST", "/operator/mail/create", {
                "local": "x", "password": "y" * 14, "again": "y" * 14})
            self.assertIn(st, (403, 404), key)
            st, body, _h, _d = c.request("GET", "/")
            self.assertNotIn("/operator/mail", body)
        # the service layer refuses too, whoever calls it
        gm = self.conn.execute("SELECT * FROM accounts WHERE email=?",
                               ("gm@test.example",)).fetchone()
        with self.assertRaises(PermissionError):
            mailserver.create_box(self.conn, self.cfg, gm, "x", "", "a" * 14,
                                  "a" * 14)

    def test_dns_states(self):
        d = "bellmanboard.com"
        rows = {r["key"]: r for r in mailserver.dns_state(
            self.cfg, fake_dns({}))}
        self.assertTrue(all(r["state"] == "missing" for r in rows.values()))
        self.assertEqual(rows["mx"]["want"], "mail.bellmanboard.com")
        self.assertEqual(rows["mx"]["priority"], 10)
        self.assertIn("ip4:137.220.38.112", rows["spf"]["want"])
        self.assertTrue(rows["dkim"]["want"].startswith("v=DKIM1"))
        self.assertEqual(rows["dkim"]["host_field"], "mail._domainkey")
        wrong = fake_dns({
            (d, "MX"): ["10 fwd1.porkbun.com", "20 fwd2.porkbun.com"],
            (d, "TXT"): ["v=spf1 include:_spf.porkbun.com ~all"],
            ("_dmarc." + d, "TXT"): ["v=DMARC1; p=none"],
            ("mail._domainkey." + d, "TXT"): ["v=DKIM1; k=rsa; p=OTHERKEY"],
            ("mail." + d, "A"): ["1.2.3.4"],
            (dnsquery.ptr_name("137.220.38.112"), "PTR"):
                ["137.220.38.112.vultrusercontent.com"]})
        rows = {r["key"]: r for r in mailserver.dns_state(self.cfg, wrong)}
        for key in ("mx", "spf", "dmarc", "dkim", "a", "ptr"):
            self.assertEqual(rows[key]["state"], "wrong", key)
        self.assertIn("forwarding", rows["mx"]["note"])
        good = fake_dns({
            (d, "MX"): ["10 mail.bellmanboard.com"],
            (d, "TXT"): ["v=spf1 mx ip4:137.220.38.112 -all", "google-x"],
            ("_dmarc." + d, "TXT"): ["v=DMARC1; p=quarantine; rua=mailto:"
                                     "dmarc@bellmanboard.com"],
            ("mail._domainkey." + d, "TXT"): [
                "v=DKIM1; h=sha256; k=rsa; p=MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8"
                "AMIIB"],
            ("mail." + d, "A"): ["137.220.38.112"],
            (dnsquery.ptr_name("137.220.38.112"), "PTR"):
                ["mail.bellmanboard.com"]})
        rows = {r["key"]: r for r in mailserver.dns_state(self.cfg, good)}
        self.assertTrue(all(r["state"] == "ok" for r in rows.values()),
                        {k: r["state"] for k, r in rows.items()})
        # the page names the missing records and the blocked port 25
        c = Client(self.port)
        c.login("owner@test.example")
        st, body, _h, _d = c.request("GET", "/operator/mail")
        self.assertIn("Outbound port 25 is blocked", body)
        self.assertIn("Reverse DNS", body)
        self.assertIn("mail._domainkey", body)
        self.assertNotIn("Mail works:", body)

    def test_create_reset_delete_mailbox(self):
        c = Client(self.port)
        c.login("owner@test.example")
        c.request("GET", "/operator/mail")
        st, _b, h, _d = c.post("/operator/mail/create", {
            "local": "info", "name": "BellmanBoard",
            "password": "a-long-secret-1", "again": "a-long-secret-1"})
        self.assertEqual(st, 303)
        users = open(os.path.join(self.dir, "users")).read()
        self.assertIn("info@bellmanboard.com:{PBKDF2}$1$", users)
        self.assertNotIn("a-long-secret-1", users)
        stored = users.split(":", 1)[1].split("::")[0]
        self.assertTrue(mailserver.verify_password("a-long-secret-1",
                                                   stored))
        self.assertIn("info@bellmanboard.com OK",
                      open(os.path.join(self.dir, "mailboxes")).read())
        self.assertIn("postmaster@bellmanboard.com info@bellmanboard.com",
                      open(os.path.join(self.dir, "aliases")).read())
        # never in the database, the audit or the page
        dump = "\n".join(self.conn.iterdump())
        self.assertNotIn("a-long-secret-1", dump)
        st, body, _h, _d = c.request("GET", "/operator/mail")
        self.assertIn("info@bellmanboard.com", body)
        self.assertNotIn("a-long-secret-1", body)
        # reserved names and mismatched passwords are refused
        c.post("/operator/mail/create", {"local": "postmaster",
                                         "password": "b" * 14,
                                         "again": "b" * 14})
        c.post("/operator/mail/create", {"local": "sales",
                                         "password": "b" * 14,
                                         "again": "c" * 14})
        self.assertNotIn("sales@", open(os.path.join(self.dir,
                                                     "users")).read())
        box = self.conn.execute("SELECT id FROM mail_boxes WHERE "
                                "address='info@bellmanboard.com'").fetchone()
        c.post("/operator/mail/password", {"id": box[0],
                                           "password": "a-new-secret-22",
                                           "again": "a-new-secret-22"})
        stored = open(os.path.join(self.dir, "users")).read() \
            .split(":", 1)[1].split("::")[0]
        self.assertTrue(mailserver.verify_password("a-new-secret-22",
                                                   stored))
        st, _b, _h, _d = c.post("/operator/mail/delete", {"id": box[0],
                                                          "sure": "1"})
        self.assertEqual(open(os.path.join(self.dir, "users")).read(), "")
        self.assertEqual(open(os.path.join(self.dir, "mailboxes")).read(),
                         "")
