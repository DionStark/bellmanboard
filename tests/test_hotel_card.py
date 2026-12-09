"""Our hotels: list with search/filters/marks, a card per hotel with
contacts, legal entity, payment, contract (+PDF, reminder), status
history, notes, checklist, passport; filled when a hotel is connected
(owner, 08.12)."""
import os
import re
import unittest
from datetime import timedelta

from helpers import Client, acct, make_fixture, start_server

from bellmanboard import backup, clock, hotelinfo


class HotelCardTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        self.db = self.ids["_db"]
        self.storage = os.path.join(os.path.dirname(self.db), "uploads")
        self.server, port = start_server(self.db, self.storage)
        self.c = Client(port)
        self.c.login("owner@test.example")
        self.A = self.ids["hotel"]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def test_connect_fill_and_find(self):
        st, html, _h, _d = self.c.request("GET", "/admin/hotels")
        self.assertEqual(st, 200)
        self.assertIn("Connect a hotel", html)
        st, _t, hdrs, _d = self.c.post("/admin/hotels/create", {
            "name": "Lakeside Inn", "city": "Banff", "planned": "40",
            "tz": "America/Edmonton", "roles": ["GM", "EHK"],
            "status": "test", "owner_name": "Pat Owner",
            "owner_phone": "+1 403 555 0199",
            "owner_email": "pat@lakeside.example"})
        self.assertEqual(st, 303)
        hid = self.conn.execute("SELECT id FROM hotels WHERE name='Lakeside "
                                "Inn'").fetchone()[0]
        st, html, _h, _d = self.c.request("GET", "/admin/hotels/%d" % hid)
        self.assertEqual(st, 200)
        for text in ("Pat Owner", "pat@lakeside.example", "Banff",
                     "Connection checklist", "Technical passport",
                     "Legal entity and payment", "hotel connected"):
            self.assertIn(text, html)
        base = "/admin/hotels/%d" % hid
        end = (clock.now_utc().date() + timedelta(days=30)).isoformat()
        self.c.post(base + "/profile", {
            "part": "contract", "contract_no": "BB-7",
            "contract_start": "2026-01-01", "contract_end": end,
            "auto_renew": "0", "contract_terms": "First month free"})
        self.c.post(base + "/profile", {
            "part": "billing", "legal_name": "Lakeside Hospitality Ltd",
            "tax_id": "123456789", "city": "Banff", "tariff_amount": "4.5",
            "tariff_unit": "room_month", "currency": "CAD",
            "payment_status": "overdue", "payment_note": "November"})
        self.c.post(base + "/contact", {"kind": "accounting",
                                        "name": "Ann Books",
                                        "email": "ann@lakeside.example",
                                        "preferred": "email"})
        self.c.post(base + "/status", {"status": "pilot",
                                       "note": "pilot starts"})
        self.c.post(base + "/note", {"text": "Called Pat, agreed on May."})
        st, html, _h, _d = self.c.request("GET", base)
        for text in ("BB-7", "First month free", "Lakeside Hospitality Ltd",
                     "Ann Books", "pilot starts", "Called Pat",
                     "ends in 30 days", "Overdue"):
            self.assertIn(text, html)
        # list: marks and filters
        st, html, _h, _d = self.c.request("GET", "/admin/hotels")
        self.assertIn("ends in 30 days", html)
        st, html, _h, _d = self.c.request("GET", "/admin/hotels?mark=debt")
        self.assertIn("Lakeside Inn", html)
        self.assertNotIn("<b>Hotel A</b>", html)
        st, html, _h, _d = self.c.request("GET", "/admin/hotels?q=banff")
        self.assertIn("Lakeside Inn", html)
        st, html, _h, _d = self.c.request("GET",
                                          "/admin/hotels?status=live")
        self.assertNotIn("Lakeside Inn</b>", html)
        # reminder: once per end date
        self.assertEqual(hotelinfo.remind_contracts(self.conn), 1)
        self.assertEqual(hotelinfo.remind_contracts(self.conn), 0)
        mail = self.conn.execute("SELECT subject FROM mail_outbox WHERE "
                                 "subject LIKE '%contract with Lakeside%'"
                                 ).fetchall()
        self.assertEqual(len(mail), 1)

    def test_contract_pdf_and_backup(self):
        base = "/admin/hotels/%d" % self.A
        boundary = "BBform"
        pdf = b"%PDF-1.4\n%test contract\n"
        st, html, _h, _d = self.c.request("GET", base)
        csrf = self.c.csrf
        body = (("--%s\r\nContent-Disposition: form-data; name=\"csrf\"\r\n"
                 "\r\n%s\r\n--%s\r\nContent-Disposition: form-data; name="
                 "\"file\"; filename=\"c.pdf\"\r\nContent-Type: application/"
                 "pdf\r\n\r\n" % (boundary, csrf, boundary)).encode() + pdf
                + ("\r\n--%s--\r\n" % boundary).encode())
        st, _t, _h, _d = self.c.request(
            "POST", base + "/contract", body=body,
            content_type="multipart/form-data; boundary=" + boundary)
        self.assertEqual(st, 303)
        st, _t, hdrs, data = self.c.request("GET", base + "/contract.pdf")
        self.assertEqual(st, 200)
        self.assertEqual(data, pdf)
        stored = hotelinfo.profile(self.conn, self.A)["contract_file"]
        bdir = os.path.join(os.path.dirname(self.db), "bk")
        bundle = backup.make_backup(self.db, bdir, storage_dir=self.storage)
        names = {f["name"] for f in backup.verify(bundle) and
                 backup._extract_checked(bundle, os.path.join(bdir, "x"))
                 ["files"]}
        self.assertIn(stored, names)
        # not a PDF -> refused
        body2 = body.replace(pdf, b"hello")
        st, _t, _h, _d = self.c.request(
            "POST", base + "/contract", body=body2,
            content_type="multipart/form-data; boundary=" + boundary)
        self.assertEqual(hotelinfo.profile(self.conn, self.A)
                         ["contract_file"], stored)      # kept the PDF

    def test_staff_cannot_open(self):
        g = Client(self.server.server_address[1])
        g.login("gm@test.example")
        st, _t, _h, _d = g.request("GET", "/admin/hotels/%d" % self.A)
        self.assertIn(st, (403, 404))


if __name__ == "__main__":
    unittest.main()
