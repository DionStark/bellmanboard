"""The statistics dashboard redesigned (owner, 10.12 evening):
compact blocks, real tooltips, neat bars and lines -- and Claude's
architecture kept: charts.py draws and nothing else, statspages.py
holds the statistics pages, panel pages still run no script at all
(CSP script-src 'none'), so every tooltip and legend switch is
server-rendered HTML/SVG with CSS hover and focus.

Small targeted tests: the components (scales, gaps, one day, zeroes,
a forged name and colour), the pages answering with the same rights
as before, and the French words.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import Client, load_board, make_fixture, start_server

from bellmanboard import charts, i18n, statspages

EVIL = '<script>alert(1)</script>" onmouseover="x'


class ComponentsTest(unittest.TestCase):
    def tearDown(self):
        i18n.set_lang("en")

    def test_bars_carry_a_tooltip_and_an_honest_scale(self):
        html = charts.bar_chart(
            [("Maria", 60, "#2f5aa8"), ("Anna", 40, "#177a45")], "%",
            top=100, measure="Within standard")
        # 60 % of a percent scale is 60 % of the track, not full
        self.assertIn("width:60.0%", html)
        self.assertIn('class="bb-tip"', html)
        self.assertIn("Within standard", html)
        self.assertIn('tabindex="0"', html)          # tap and keyboard
        shared = charts.bar_chart([("A", 3, "#2f5aa8"), ("B", 1, "#177a45")],
                                  share=True)
        self.assertIn("75% of the total", shared)
        self.assertIn("bb-empty", charts.bar_chart([]))
        # no data is a dash, never a fake zero bar
        self.assertIn("—", charts.bar_chart([("A", None, "#2f5aa8")]))

    def test_a_forged_name_or_colour_cannot_break_out(self):
        html = (charts.bar_chart([(EVIL, 5, 'red;}</style><script>x')])
                + charts.donut([(EVIL, 5, "url(javascript:x)")])
                + charts.multi_line_chart(
                    [(EVIL, "#2f5aa8", [("2026-12-01", 1),
                                        ("2026-12-02", 2)]),
                     ("B", "#177a45", [("2026-12-01", 2),
                                       ("2026-12-02", 1)])], EVIL)
                + charts.day_bar([(EVIL, 30, "x", "30 min")], 60))
        self.assertNotIn("<script>alert", html)
        self.assertNotIn("onmouseover=\"x", html)
        self.assertNotIn("javascript:", html)
        self.assertNotIn("</style>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_line_scales_are_round_and_counts_stay_whole(self):
        self.assertEqual(charts._scale([0, 2, 1])[2], [0.0, 1.0, 2.0])
        low, high, ticks = charts._scale([71, 99], floor=60, reference=100)
        self.assertEqual((low, high), (60.0, 100.0))
        self.assertEqual(ticks[-1], 100.0)
        low, high, _t = charts._scale([62, 78])     # zoomed, and says so
        self.assertGreater(low, 0)
        self.assertEqual(charts._scale([0, 0])[:2], (0.0, 1.0))
        low, high, ticks = charts._scale([0, 30])
        self.assertEqual((low, high), (0.0, 30.0))  # no empty headroom

    def test_one_day_is_one_honest_point_and_gaps_break_the_line(self):
        one = charts.line_chart([("2026-12-08", 42)], "Rooms")
        self.assertIn("bb-col", one)
        self.assertIn("8 December 2026", one)
        self.assertIn("42", one)
        self.assertIn("bb-empty", charts.line_chart([], "Rooms"))
        gapped = charts.multi_line_chart(
            [("A", "#2f5aa8", [("2026-12-01", 1), ("2026-12-02", 2),
                               ("2026-12-04", 3), ("2026-12-05", 4)]),
             ("B", "#177a45", [("2026-12-03", 9)])], "X")
        # two runs of A, nothing invented across the missing day
        self.assertEqual(gapped.count("M"), 2)

    def test_a_day_column_says_every_series_and_the_legend_switches(self):
        days = ["2026-12-%02d" % d for d in range(1, 10)]
        html = charts.multi_line_chart(
            [("Team", "#1f2a44", [(d, 80 + i) for i, d in enumerate(days)],
              {"width": 3.2, "note": "84%"}),
             ("Repairs", "#a8322a", [(d, 40) for d in days],
              {"dash": "6 4"})],
            "Score", "%", reference=100, floor=0, tall=True)
        self.assertEqual(html.count('class="bb-col"'), 9)
        self.assertIn("3 December 2026", html)
        self.assertIn("82%", html)                   # the exact figure
        self.assertIn("bb-guide", html)
        self.assertIn("bb-ref", html)
        self.assertIn("100%", html)
        # real checkboxes, checked, one per series: mouse, tap, keyboard
        self.assertEqual(html.count('type="checkbox"'), 2)
        self.assertIn("bb-tgl-1", html)
        self.assertIn("Show or hide: Repairs", html)
        # tooltip rows carry their series class, so switching a line
        # off takes its row with it
        self.assertIn("bb-tip-row bb-s-1", html)

    def test_donut_centre_shares_and_zeroes(self):
        html = charts.donut([("Check-out", 75, "#c2622b"),
                             ("Stayover", 25, "#64449b"),
                             ("Arrival", 0, "#2f5aa8")], "cleans")
        self.assertIn("<b>100</b>", html)
        self.assertIn("75%", html)
        self.assertIn("75 of 100", html)
        self.assertIn("Arrival", html)              # a zero still listed
        self.assertEqual(html.count("bb-seg-"), 2)   # but draws no arc
        self.assertIn("bb-empty", charts.donut([("A", 0, "#2f5aa8")]))

    def test_shift_bar_kpi_strip_and_french_figures(self):
        html = charts.day_bar([("room 101", 30, "#2e8b5e", "30 min"),
                               ("break", 30, "#c3cedf", "30 min")], 60)
        self.assertIn("50% of the shift", html)
        self.assertIn('tabindex="-1"', html)         # tap, not 600 tabs
        self.assertIn('data-n="6"', charts.kpi_strip(
            [("L%d" % i, i, "n") for i in range(6)]))
        self.assertEqual(charts.fmt(1177), "1,177")
        self.assertEqual(charts.fmt(42.0), "42")
        i18n.set_lang("fr")
        self.assertEqual(charts.day_short("2026-12-08"), "8 déc.")
        self.assertEqual(charts.day_long("2026-12-08"), "8 décembre 2026")
        self.assertIn("du total", charts.bar_chart(
            [("A", 1, "#2f5aa8")], share=True))


class TeamChartAndDeltasTest(unittest.TestCase):
    def tearDown(self):
        i18n.set_lang("en")

    def test_an_empty_previous_period_is_not_a_base(self):
        # 1,177 cleans after an empty month is not "▲ 1177"
        empty = statspages._delta(1177, 0, compare=False)
        self.assertIn("nothing to compare with", empty)
        self.assertNotIn("▲", empty)
        self.assertNotIn("1177", empty)
        i18n.set_lang("fr")
        self.assertIn("rien à comparer",
                      statspages._delta(158, 0, good_up=False,
                                        compare=False))
        i18n.set_lang("en")
        # a real base still compares, zero returns included
        self.assertIn("▲ 177", statspages._delta(1177, 1000))
        self.assertIn("c-bad", statspages._delta(158, 0, good_up=False))
        self.assertIn("— 0", statspages._delta(5, 5))

    def test_the_team_chart_reads_by_default_and_hides_nothing(self):
        days = []
        for i in range(1, 11):
            days.append({
                "date": "2026-12-%02d" % i, "score": 85 + i % 5,
                "parts": {"completion": 95, "speed": 100, "quality": 88,
                          "on_time": 100, "repairs": 100 if i % 2 else 0,
                          "in_service": 99, "service": 92, "hours": 98},
                "rooms": 40, "cleaned": 38, "returned": 4,
                "dnd_left": 2, "stayovers": 20,
                "tickets_opened": 2, "tickets_closed": i % 2 * 2})
        tot = {"score": 87, "parts": {k: 90 for k in days[0]["parts"]}}
        html = statspages._team_chart(days, tot)
        main, _sep, every = html.partition('<details class="bb-more">')
        # by default: the score and the three parts that move, no
        # binary Repairs shouting over the card, no flat 100 % lines
        for name in ("Team efficiency", "Rooms cleaned", "Quality",
                     "Service given"):
            self.assertIn(name, main)
        for name in ("Repairs", "Speed", "Rooms in service",
                     "Hours without overtime"):
            self.assertNotIn(name, main)
        self.assertEqual(main.count('type="checkbox"'), 4)
        self.assertIn("38/40", main)             # what a percent is of
        # one click away: all eight, Repairs with its ticket count
        self.assertIn("All eight parts on one chart", html)
        self.assertEqual(every.count('type="checkbox"'), 9)
        self.assertIn("2 of 2 tickets", every)
        self.assertIn("0 of 2 tickets", every)


class StatisticsPagesTest(unittest.TestCase):
    def setUp(self):
        self.conn, self.ids = make_fixture()
        load_board(self.conn, self.ids)
        self.server, self.port = start_server(self.ids["_db"])

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()

    def client(self, who):
        c = Client(self.port)
        self.assertEqual(c.login(who)[0], 303, who)
        return c

    def test_every_statistics_page_is_a_dashboard_without_script(self):
        c = self.client("gm@test.example")
        period = "?from=2026-11-08&to=2026-12-08"
        for path in ("/stats", "/stats/team", "/stats/rooms",
                     "/stats/housekeepers", "/stats/ops",
                     "/stats/maintenance",
                     "/stats/person/%d" % self.ids["maria"],
                     "/stats/tech/%d" % self.ids["ivanov"],
                     "/history"):
            st, body, headers, _d = c.request("GET", path + period)
            self.assertEqual(st, 200, path)
            self.assertIn('class="bb-dash"', body, path)
            # Claude's rule, unbroken: no script on a panel page
            self.assertIn("script-src 'none'",
                          headers["Content-Security-Policy"], path)
            self.assertNotIn("<script", body, path)
        st, body, headers, _d = c.request("GET", "/reports/daily")
        self.assertEqual(st, 200)
        self.assertIn("script-src 'none'",
                      headers["Content-Security-Policy"])

    def test_the_rights_did_not_move_with_the_pages(self):
        # FOM and the Housekeeping Supervisor have no statistics at
        # all; the Rooms Division Manager sees the team, never a
        # person; a housekeeper never reaches the panel's numbers
        for who, path, want in (
                ("fom@test.example", "/stats", 403),
                ("fom@test.example", "/stats/ops", 403),
                ("hks@test.example", "/stats", 403),
                ("hks@test.example", "/stats/housekeepers", 403),
                ("rdm@test.example", "/stats", 200),
                ("rdm@test.example",
                 "/stats/person/%d" % self.ids["maria"], 403),
                ("rdm@test.example",
                 "/stats/tech/%d" % self.ids["ivanov"], 403),
                ("maria", "/stats", 403),
                ("maria", "/stats/person/%d" % self.ids["anna"], 403)):
            c = self.client(who)
            st, _b, _h, _d = c.request("GET", path)
            self.assertEqual(st, want, (who, path))

    def test_one_tab_row_for_the_whole_section(self):
        # owner, 10.12 evening: no floating white buttons in the page
        # head -- the statistics walk the site's own section tabs
        c = self.client("gm@test.example")
        st, body, _h, _d = c.request(
            "GET", "/stats?from=2026-11-08&to=2026-12-08")
        self.assertEqual(st, 200)
        tabs = body.split('<nav class="subtabs"')[1].split("</nav>")[0]
        for path in ("/stats", "/stats/team", "/stats/housekeepers",
                     "/stats/rooms", "/stats/ops", "/stats/maintenance",
                     "/reports", "/history"):
            self.assertIn(path, tabs)
        # the dates walk with the statistics tabs, Reports keeps its own
        self.assertIn("/stats/team?from=2026-11-08&amp;to=2026-12-08",
                      tabs)
        self.assertIn('class="on" href="/stats?from=', tabs)
        self.assertNotIn("btn primary", body)
        self.assertNotIn("Team efficiency: all charts", body)
        # a person lights her parent tab, a technician his
        for path, parent in (
                ("/stats/person/%d" % self.ids["maria"],
                 "/stats/housekeepers"),
                ("/stats/tech/%d" % self.ids["ivanov"],
                 "/stats/maintenance"),
                ("/stats/rooms?room=101", "/stats/rooms")):
            st, body, _h, _d = c.request("GET", path)
            self.assertEqual(st, 200, path)
            tabs = body.split('<nav class="subtabs"')[1].split("</nav>")[0]
            self.assertIn('class="on" href="%s' % parent, tabs, path)
        # what a role may not open is not a tab: the Rooms Division
        # Manager has no Housekeepers, the front office no statistics
        c = self.client("rdm@test.example")
        _st, body, _h, _d = c.request("GET", "/stats")
        tabs = body.split('<nav class="subtabs"')[1].split("</nav>")[0]
        self.assertNotIn("/stats/housekeepers", tabs)
        self.assertIn("/stats/maintenance", tabs)

    def test_french_statistics_speak_french(self):
        self.conn.execute("UPDATE accounts SET lang='fr' WHERE id=?",
                          (self.ids["gm"],))
        self.conn.commit()
        c = self.client("gm@test.example")
        st, body, _h, _d = c.request(
            "GET", "/stats/team?from=2026-11-08&to=2026-12-08")
        self.assertEqual(st, 200)
        self.assertIn("légende", body)
        self.assertNotIn("a legend name switches", body)


if __name__ == "__main__":
    unittest.main()
