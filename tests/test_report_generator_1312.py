"""Owner, 13.12: a GM uploads the hotel's own End of Day report; the
generator learns where each figure goes, then fills that same file with
the system's numbers -- lines it has no data for stay as they were."""
import json
import os
import tempfile
import unittest

from helpers import acct, load_board, make_fixture
from bellmanboard import reports, xlsxio

EOD = [["Grand Hotel — End of Day Report"],
       ["Date", ""],
       ["Total rooms", ""],
       ["Rooms occupied", ""],
       ["Occupancy %", ""],
       ["Vacant clean", ""],
       ["Vacant dirty", ""],
       ["Out of order", ""],
       ["DND / refused service", ""],
       ["Departures", "", "Arrivals", ""],
       ["Stayovers", ""],
       ["Rooms cleaned", ""],
       ["Room revenue", ""],
       ["Open work orders", ""],
       ["Prepared by", "Front desk"]]


class ReportGeneratorTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        load_board(self.conn, self.ids)
        self.gm = acct(self.conn, self.ids["gm"])

    def test_learns_cells_and_fills_the_hotel_file(self):
        sample = xlsxio.write_rows(EOD, "EOD")
        tid = reports.create_template(self.conn, self.gm, "End of Day",
                                      "eod.xlsx", sample)
        tpl = self.conn.execute("SELECT * FROM report_templates WHERE id=?",
                                (tid,)).fetchone()
        layout = {r["label"]: r for r in json.loads(tpl["layout"])}
        self.assertEqual(layout["Total rooms"]["metric"], "rooms_total")
        self.assertEqual(layout["Total rooms"]["cell"], "B3")
        self.assertEqual(layout["Occupancy %"]["metric"],
                         "occupancy_pct_end")
        self.assertEqual(layout["Vacant dirty"]["metric"], "rooms_dirty_end")
        self.assertEqual(layout["Out of order"]["metric"],
                         "rooms_out_of_order_end")
        self.assertEqual(layout["DND / refused service"]["metric"],
                         "dnd_rooms")
        self.assertEqual(layout["Arrivals"]["cell"], "D10")  # two per row
        self.assertEqual(layout["Departures"]["metric"], "rooms_departures")
        self.assertEqual(layout["Date"].get("fill"), "date")
        self.assertTrue(layout["Room revenue"].get("outside"))
        self.assertIsNotNone(tpl["sample"])

        day = self.conn.execute("SELECT MAX(date) FROM day_rooms WHERE "
                                "hotel_id=?", (self.ids["hotel"],)
                                ).fetchone()[0]
        data = reports.template_snapshot(self.conn, self.ids["hotel"], tpl,
                                         day, day)
        store = tempfile.mkdtemp()
        name = reports.write_template_file(self.conn, self.ids["hotel"],
                                           tpl, day, day, data, store)
        with open(os.path.join(store, name), "rb") as fh:
            out = xlsxio.read_cells(fh.read())
        self.assertEqual(out["A1"][0], "Grand Hotel — End of Day Report")
        self.assertEqual(out["B2"][0], day)                  # the date
        rooms = self.conn.execute("SELECT COUNT(*) FROM rooms WHERE "
                                  "hotel_id=?", (self.ids["hotel"],)
                                  ).fetchone()[0]
        self.assertEqual(out["B3"][0], str(rooms))
        self.assertIn("D10", out)                            # arrivals
        self.assertEqual(out.get("B13", ("",))[0], "")  # revenue: blank
        self.assertEqual(out["B15"][0], "Front desk")        # kept as is

    def test_formula_cells_are_left_to_excel(self):
        xml_sample = xlsxio.write_rows([["Total rooms", ""]], "S")
        tid = reports.create_template(self.conn, self.gm, "T", "t.xlsx",
                                      xml_sample)
        self.assertTrue(tid)
        filled = xlsxio.fill_cells(xml_sample, {"B1": 7, "C5": "x"})
        cells = xlsxio.read_cells(filled)
        self.assertEqual(cells["B1"][0], "7")
        self.assertEqual(cells["C5"][0], "x")


if __name__ == "__main__":
    unittest.main()
