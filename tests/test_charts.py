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
        # a ceiling stays the top: one day at 89 %, a part glued to
        # 97-99 and a part at zero all keep the 100 % axis
        for values, floor in (([89], 60), ([97, 99], 0), ([0, 0], 0)):
            self.assertEqual(
                charts._scale(values, floor=floor, ceiling=100)[1], 100.0)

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


    def test_a_fold_card_is_closed_and_says_what_is_inside(self):
        html = charts.fold_card("By day", "a quiet note",
                                "30 days · 8 Nov — 7 Dec", "<p>table</p>")
        # closed by default: no open attribute, the table waits inside
        self.assertIn('<details class="bb-fold">', html)
        self.assertNotIn("open", html.split("<summary>")[0])
        self.assertIn("<summary>", html)
        self.assertIn("<h3>By day</h3>", html)
        self.assertIn("a quiet note", html)
        self.assertIn("30 days · 8 Nov — 7 Dec", html)
        self.assertIn('<div class="bb-fold-b"><p>table</p></div>', html)
        # a forged title or meta cannot break out of the summary
        evil = charts.fold_card(EVIL, "", EVIL, "")
        self.assertNotIn("<script>", evil)
        self.assertNotIn('onmouseover="x"', evil)


class TeamChartAndDeltasTest(unittest.TestCase):
    def tearDown(self):
        i18n.set_lang("en")

    def test_an_empty_previous_period_is_not_a_base(self):
        # 1,177 cleans after an empty month is not "▲ 1177", and not
        # six tiles repeating "nothing to compare with" either
        # (owner, 10.12 late): no base, no delta line at all, the
        # page says it once under the strip
        self.assertEqual(statspages._delta(1177, 0, compare=False), "")
        self.assertEqual(statspages._delta(158, 0, good_up=False,
                                           compare=False), "")
        i18n.set_lang("fr")
        self.assertEqual(statspages._delta(1177, 0, compare=False), "")
        self.assertIn("Pas encore de période", i18n._(
            "No earlier period with work in it to compare with yet."))
        i18n.set_lang("en")
        # a real base still compares, zero returns included
        self.assertIn("▲ 177", statspages._delta(1177, 1000))
        self.assertIn("c-bad", statspages._delta(158, 0, good_up=False))
        self.assertIn("— 0", statspages._delta(5, 5))

    def _team_days(self, scores=(84, 94, 85, 90, 86, 97, 84, 98, 85, 89),
                   repairs=True):
        days = []
        for i, score in enumerate(scores, 1):
            parts = {"completion": 97, "speed": 100, "quality": 87,
                     "on_time": 100, "in_service": 99, "service": 94,
                     "hours": 98}
            if repairs:
                parts["repairs"] = 100 if i % 2 else 0
            days.append({
                "date": "2026-12-%02d" % i, "score": score,
                "parts": parts, "rooms": 40, "cleaned": 38,
                "returned": 4, "dnd_left": 2, "stayovers": 20,
                "tickets_opened": 2 if repairs else 0,
                "tickets_closed": (i % 2 * 2) if repairs else 0,
                "minutes": 720, "standard": 800, "late": 0, "due": 21,
                "ooo": 1, "hours": 130.0, "overtime": 2.0})
        tot = {"score": round(sum(scores) / len(scores)) if scores
               else None,
               "parts": {"completion": 97, "speed": 100, "quality": 87,
                         "on_time": 100, "in_service": 99,
                         "service": 94, "hours": 98},
               "cleaned": 1177, "rooms": 1209, "minutes": 23370.0,
               "standard": 25278.0, "returned": 158, "late": 2,
               "due": 627, "tickets_opened": 74 if repairs else 0,
               "tickets_closed": 29 if repairs else 0,
               "ooo_room_days": 20, "dnd_left": 32, "stayovers": 582,
               "overtime": 3912.0, "worked": 238776.0}
        if repairs:
            tot["parts"]["repairs"] = 39
        return days, tot

    def test_the_team_chart_is_one_line_and_eight_tiles(self):
        # owner, 10.12 late, on the first redesign: "not the clearest
        # and hard to read".  No parts laid over the score at all --
        # not four lines, not nine behind a click
        import re
        days, tot = self._team_days()
        html = statspages._team_chart(days, tot)
        self.assertNotIn("All eight parts on one chart", html)
        self.assertNotIn("bb-more", html)
        self.assertEqual(html.count("bb-tall"), 1)
        self.assertNotIn("bb-s-1", html)         # one series, full stop
        self.assertEqual(html.count('type="checkbox"'), 0)  # no legend
        self.assertIn("average 89%", html)       # the dashed average
        self.assertIn(">100%<", html)            # the axis says percent
        self.assertIn(">60<", html)              # 84-98 on a calm scale,
        # eight tiles, weakest first, the weak one found by scanning
        self.assertEqual(re.findall(r'bb-tile [^"]*" data-part="(\w+)"',
                                    html),
                         ["repairs", "quality", "service", "completion",
                          "hours", "in_service", "speed", "on_time"])
        self.assertIn("bb-t-bad", html)          # state colours
        self.assertIn("bb-t-warn", html)
        # a percent of a few tickets says so, for the period and a day
        self.assertIn("29 of 74 tickets closed the same day", html)
        self.assertIn("2 of 2 tickets", html)
        self.assertIn("0 of 2 tickets", html)
        self.assertIn("1,177 of 1,209 rooms cleaned", html)
        self.assertIn("What makes the score", html)
        # the main chart alone on the team page, tiles off
        alone = statspages._team_chart(days, tot, parts=False)
        self.assertNotIn("bb-tile", alone)
        self.assertIn("average 89%", alone)
        # a bad month gets the room below it that it earned
        bad_days, bad_tot = self._team_days(scores=(32, 45, 38, 60))
        self.assertIn(">20<", statspages._team_chart(bad_days, bad_tot))

    def test_sparklines_share_one_scale_and_survive_gaps(self):
        top = charts.sparkline([("2026-12-01", 100),
                                ("2026-12-02", 100)], "Speed")
        low = charts.sparkline([("2026-12-01", 0),
                                ("2026-12-02", 0)], "Repairs")
        self.assertIn("top:7.00%", top)          # 100 is the top line
        self.assertIn("top:93.00%", low)         # 0 the bottom, always
        gapped = charts.sparkline(
            [("2026-12-01", 0), ("2026-12-02", None),
             ("2026-12-03", 100)], "Repairs",
            {"2026-12-03": "1 of 1 tickets"})
        self.assertEqual(gapped.count("bb-scol"), 2)   # no invented day
        self.assertIn("1 of 1 tickets", gapped)
        self.assertEqual(gapped.count('class="bb-pt"'), 2)  # lone days seen
        self.assertIn("bb-spark-0", charts.sparkline(
            [("2026-12-01", None)], "Repairs"))
        self.assertNotIn("<script>alert", charts.sparkline(
            [("2026-12-01", 5)], EVIL))

    def test_the_team_page_parts_are_small_multiples(self):
        import re
        days, tot = self._team_days()
        html = statspages._team_multiples(days, tot)
        self.assertEqual(html.count('class="card card-pad mt bb-part"'), 8)
        self.assertEqual(
            re.findall(r'bb-part" data-part="(\w+)"', html),
            ["completion", "speed", "quality", "on_time", "repairs",
             "in_service", "service", "hours"])   # the score's own order
        # one scale to the figure for every percent part, Repairs too
        for tick in ("0", "50", "100%"):
            self.assertEqual(html.count("<span>%s</span>" % tick), 8)
        self.assertNotIn("bb-s-1", html)         # never two parts together
        self.assertIn("29 of 74 tickets closed the same day", html)
        self.assertIn("0 of 2 tickets", html)    # the day's n, in the tip
        self.assertIn('b class="c-bad">39%', html)

    def test_an_empty_one_day_and_repairless_period(self):
        days, tot = self._team_days()
        empty_days = [dict(d, score=None, parts={}) for d in days]
        empty_tot = dict(tot, score=None, parts={})
        html = statspages._team_chart(empty_days, empty_tot)
        self.assertIn("bb-empty", html)
        self.assertNotIn("bb-tile", html)        # no fake tiles
        self.assertEqual(statspages._team_multiples(
            empty_days, empty_tot).count("bb-part\""), 8)
        one_days, one_tot = self._team_days(scores=(89,))
        html = statspages._team_chart(one_days, one_tot)
        self.assertIn("1 December 2026", html)   # one honest point
        self.assertIn("average 89%", html)
        self.assertEqual(html.count('data-part='), 8)
        self.assertIn(">100%<", html)            # axis still ends at 100
        quiet_days, quiet_tot = self._team_days(repairs=False)
        html = statspages._team_chart(quiet_days, quiet_tot)
        self.assertEqual(html.count('data-part='), 8)  # the tile stays
        self.assertIn("no tickets opened", html)
        self.assertIn("bb-t-none", html)
        self.assertTrue(html.rindex('data-part="repairs"') >
                        html.rindex('data-part="quality"'))  # no data last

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
        # no earlier work in the fixture: said once, never six times
        _st, body, _h, _d = c.request("GET", "/stats" + period)
        self.assertEqual(body.count("bb-kpi-note"), 1)
        self.assertNotIn("nothing to compare with", body)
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
                     "/stats/rooms", "/stats/ops", "/stats/maintenance"):
            self.assertIn(path, tabs)
        # 12.12: Reports and History are their own section now
        self.assertNotIn('"/reports"', tabs)
        st, body, _h, _d = c.request("GET", "/reports")
        rtabs = body.split('<nav class="subtabs"')[1].split("</nav>")[0]
        self.assertIn('href="/history"', rtabs)
        st, body, _h, _d = c.request(
            "GET", "/stats?from=2026-11-08&to=2026-12-08")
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

    def test_the_by_day_card_folds_away_on_the_team_page(self):
        # owner, 11.12: the thirty-day table is detail, not the
        # headline -- it starts folded, its header says what is inside
        c = self.client("gm@test.example")
        st, body, _h, _d = c.request(
            "GET", "/stats/team?from=2026-11-08&to=2026-12-08")
        self.assertEqual(st, 200)
        self.assertIn('<details class="bb-fold">', body)
        self.assertNotIn('<details class="bb-fold" open', body)
        fold = body.split('<details class="bb-fold">')[1]
        head = fold.split("</summary>")[0]
        self.assertIn("By day", head)
        self.assertIn("out of order and DND are in the charts above",
                      head)
        self.assertRegex(head, r"\d+ days · \d+ \w+ — \d+ \w+")
        # the whole table is still there, unchanged, inside the fold
        for col in ("Score", "Cleaned / ready / to clean", "Sent back",
                    "Repairs", "Hours", "Overtime, h"):
            self.assertIn(col, fold)
        # and in French the fold speaks French too
        self.conn.execute("UPDATE accounts SET lang='fr' WHERE id=?",
                          (self.ids["gm"],))
        self.conn.commit()
        c = self.client("gm@test.example")
        st, body, _h, _d = c.request(
            "GET", "/stats/team?from=2026-11-08&to=2026-12-08")
        self.assertEqual(st, 200)
        head = body.split('<details class="bb-fold">')[1].split(
            "</summary>")[0]
        self.assertIn("Par jour", head)
        self.assertRegex(head, r"\d+ jours · ")

    def test_french_statistics_speak_french(self):
        self.conn.execute("UPDATE accounts SET lang='fr' WHERE id=?",
                          (self.ids["gm"],))
        self.conn.commit()
        c = self.client("gm@test.example")
        st, body, _h, _d = c.request(
            "GET", "/stats/team?from=2026-11-08&to=2026-12-08")
        self.assertEqual(st, 200)
        self.assertIn("moyenne de la période", body)
        self.assertIn("chaque composante seule", body)
        self.assertNotIn("each part on its own", body)
        self.assertNotIn("All eight parts", body)
        st, body, _h, _d = c.request(
            "GET", "/stats?from=2026-11-08&to=2026-12-08")
        self.assertEqual(st, 200)
        self.assertNotIn("What makes the score", body)
        self.assertNotIn("weakest first", body)


if __name__ == "__main__":
    unittest.main()
