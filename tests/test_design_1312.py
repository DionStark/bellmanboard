"""Owner, 13.12: attention list first, quiet zero tiles, one button
hierarchy, status icons, folded row controls, chart norm band, dark
theme -- the markers each page must carry."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import Client, load_board, make_fixture, start_server

from bellmanboard import attention, charts


class DesignTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        load_board(self.conn, self.ids)
        self.server, self.port = start_server(self.ids["_db"])
        self.gm = Client(self.port)
        self.gm.login("gm@test.example")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def test_home_pages(self):
        st, body, _h, _d = self.gm.request("GET", "/m")
        self.assertEqual(st, 200)
        self.assertIn("attn-box", body)
        self.assertIn("tile zero", body)
        self.assertIn("Updated ", body)
        st, body, _h, _d = self.gm.request("GET", "/rooms")
        self.assertIn("attn-box", body)
        self.assertIn('class="st-ico"', body)
        self.assertIn("prefers-color-scheme: dark", body)
        # a view button is soft, a saving button keeps its colour
        self.assertIn('class="btn soft"', body)

    def test_attention_lists_red_first(self):
        self.conn.execute("UPDATE day_rooms SET urgent=1 WHERE hotel_id=?",
                          (self.ids["hotel"],))
        self.conn.commit()
        gm = dict(self.conn.execute("SELECT * FROM accounts WHERE email=?",
                                    ("gm@test.example",)).fetchone())
        from bellmanboard import services
        gm["_caps"] = services.effective_caps(self.conn, gm)
        rows = attention.items(self.conn, gm)
        self.assertTrue(rows)
        self.assertEqual(rows[0][0], attention.RED)

    def test_row_controls_fold_and_chart_band(self):
        st, body, _h, _d = self.gm.request("GET", "/supplies")
        self.assertEqual(st, 200)
        self.assertNotIn("Restock +</option>", body.split("row-edit")[0]
                         if "row-edit" in body else "")
        from bellmanboard import services
        gm = dict(self.conn.execute("SELECT * FROM accounts WHERE email=?",
                                    ("gm@test.example",)).fetchone())
        gm["_caps"] = services.effective_caps(self.conn, gm)
        services.add_lost_found(self.conn, gm, "Black umbrella", None)
        st, body, _h, _d = self.gm.request("GET", "/lost-found")
        self.assertEqual(st, 200)
        self.assertIn('class="row-edit"', body)
        html = charts.line_chart([("2026-12-%02d" % d, 80 + d)
                                  for d in range(1, 15)], "x", unit="%",
                                 band=(85, 100))
        self.assertIn("bb-band", html)
        self.assertIn("bb-wkd", html)
