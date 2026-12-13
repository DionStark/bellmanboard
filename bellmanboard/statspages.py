"""Statistics pages (owner decisions 09.12 item 8, redesigned 10.12
evening): the team score, rooms, housekeepers, one person, history --
and the period picker the photos and payroll pages share.

One compact dashboard per page: a KPI strip, small chart cards side by
side, the detail in a compact table.  All drawing lives in charts.py,
all figures in stats.py / insights.py; this module only asks for the
numbers the account may see and lays them out.  Panel pages run no
script (CSP script-src 'none'), so every tooltip and legend switch is
server-rendered HTML/SVG with CSS hover and focus.
"""
from datetime import timedelta, date as date_cls

from . import clock, helptips, insights, services, stats
from . import roles as roles_mod
from .charts import (_MONTHS, bar_chart, day_bar, day_short, donut, fmt,
                     fold_card, kpi_strip, line_chart, multi_line_chart,
                     score_tiles, swatches)
from .i18n import _
from .web import (Redirect, card, csrf_field, esc, field, human_dates,
                  table)

G, P = "GET", "POST"


def dash_page(req, title, body, **kw):
    """A statistics page in the compact dashboard frame (the .bb-dash
    styles); insightpages uses the same frame, never a copy."""
    return req.page(title, '<div class="bb-dash">%s</div>' % body, **kw)


PRESET_KEYS = ("today", "yesterday", "this_week", "last_week",
               "this_month", "last_month", "last_30")


def _preset_ranges(today):
    """The calendar's quick choices, by key, as (from, to) dates."""
    monday = today - timedelta(days=today.weekday())
    first = today.replace(day=1)
    last_month_end = first - timedelta(days=1)
    return {
        "today": (today, today),
        "yesterday": (today - timedelta(days=1), today - timedelta(days=1)),
        "this_week": (monday, today),
        "last_week": (monday - timedelta(days=7), monday - timedelta(days=1)),
        "this_month": (first, today),
        "last_month": (last_month_end.replace(day=1), last_month_end),
        "last_30": (today - timedelta(days=29), today),
    }


VIEW_KEYS = ("from", "to", "kind", "who", "room", "order")


def _remember_view(req, path):
    """A manager's statistics/photos page opens the way they last left
    it.  A quick choice ("This week") is kept as that choice, so next
    Monday it shows the new week; picked dates are kept as dates."""
    from urllib.parse import urlencode
    acc, conn, q = req.account, req.conn, req.query
    today = date_cls.fromisoformat(req.today())
    shown = {k: q[k] for k in VIEW_KEYS if q.get(k)}
    if not shown:
        row = conn.execute("SELECT preset, query FROM saved_views WHERE "
                           "account_id=? AND path=?", (acc["id"], path)
                           ).fetchone()
        if row is None:
            return
        params = dict(urllib_parse_qsl(row["query"]))
        if row["preset"] in PRESET_KEYS:
            f, t = _preset_ranges(today)[row["preset"]]
            params["from"], params["to"] = f.isoformat(), t.isoformat()
        if params:
            raise Redirect("%s?%s" % (path, urlencode(params)))
        return
    preset = ""
    if shown.get("from") and shown.get("to"):
        for key, (f, t) in _preset_ranges(today).items():
            if (f.isoformat(), t.isoformat()) == (shown["from"], shown["to"]):
                preset = key
                break
    rest = {k: v for k, v in shown.items()
            if not (preset and k in ("from", "to"))}
    conn.execute(
        "INSERT INTO saved_views(account_id, path, preset, query, "
        "updated_at) VALUES (?,?,?,?,?) ON CONFLICT(account_id, path) DO "
        "UPDATE SET preset=excluded.preset, query=excluded.query, "
        "updated_at=excluded.updated_at",
        (acc["id"], path, preset, urlencode(rest), services._iso()))
    conn.commit()


def urllib_parse_qsl(text):
    from urllib.parse import parse_qsl
    return parse_qsl(text or "")


def _period(req):
    today = req.today()
    default_from = (date_cls.fromisoformat(today) - timedelta(days=29)) \
        .isoformat()
    d_from = services._date(req.query.get("from") or default_from)
    d_to = services._date(req.query.get("to") or today)
    if d_from > d_to:
        raise ValueError(_("The start date is after the end date."))
    return d_from, d_to


_WEEKDAYS = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")


def _period_form(action, d_from, d_to, req=None):
    """Period picker: quick choices, a calendar (tap the first day, then
    the last) and the two date fields.  Works without any script."""
    import calendar
    from urllib.parse import urlencode
    keep = {}
    q = req.query if req is not None else {}
    for key in ("room", "kind", "who", "order", "view"):
        if q.get(key):
            keep[key] = q[key]

    def href(**params):
        params.update(keep)
        return "%s?%s" % (action, urlencode(params))
    today = date_cls.fromisoformat(req.today()) if req is not None \
        else date_cls.fromisoformat(d_to)
    monday = today - timedelta(days=today.weekday())
    first = today.replace(day=1)
    last_month_end = first - timedelta(days=1)
    presets = [
        (_("Today"), today, today),
        (_("Yesterday"), today - timedelta(days=1),
         today - timedelta(days=1)),
        (_("This week"), monday, today),
        (_("Last week"), monday - timedelta(days=7),
         monday - timedelta(days=1)),
        (_("This month"), first, today),
        (_("Last month"), last_month_end.replace(day=1), last_month_end),
        (_("Last 30 days"), today - timedelta(days=29), today),
    ]
    chips = "".join(
        '<a class="btn small%s" href="%s">%s</a>'
        % (" navy" if (f.isoformat(), t.isoformat()) == (d_from, d_to)
           else "", esc(href(**{"from": f.isoformat(),
                                "to": t.isoformat()})), esc(label))
        for label, f, t in presets)
    # calendar month
    try:
        shown = date_cls.fromisoformat((q.get("cal") or d_to[:7]) + "-01")
    except ValueError:
        shown = date_cls.fromisoformat(d_to[:7] + "-01")
    picked = q.get("a", "")
    try:
        date_cls.fromisoformat(picked)
    except ValueError:
        picked = ""
    prev_m = (shown - timedelta(days=1)).replace(day=1)
    next_m = (shown + timedelta(days=32)).replace(day=1)

    def month_link(m, text):
        params = {"cal": m.isoformat()[:7], "from": d_from, "to": d_to}
        if picked:
            params["a"] = picked
        return '<a class="btn small" href="%s" aria-label="%s">%s</a>' % (
            esc(href(**params)), esc(_(_MONTHS[m.month - 1])), text)
    cells = []
    for week in calendar.Calendar(0).monthdatescalendar(shown.year,
                                                        shown.month):
        for d in week:
            iso = d.isoformat()
            if picked:
                lo, hi = sorted((picked, iso))
                link = href(**{"from": lo, "to": hi})
            else:
                link = href(cal=shown.isoformat()[:7], a=iso,
                            **{"from": d_from, "to": d_to})
            style = "display:flex;align-items:center;justify-content:center;" \
                "height:36px;border-radius:8px;text-decoration:none;" \
                "font-variant-numeric:tabular-nums;"
            if iso == picked:
                style += "background:#0d2149;color:#fff;font-weight:700;"
            elif d_from <= iso <= d_to:
                style += "background:#e6edf8;color:#173463;font-weight:600;"
            else:
                style += "color:%s;" % ("#1b2a47" if d.month == shown.month
                                        else "#b0bacb")
            if d == today:
                style += "box-shadow:inset 0 0 0 1.5px #b98c2e;"
            cells.append('<a href="%s" style="%s">%d</a>'
                         % (esc(link), style, d.day))
    cal = ('<div style="max-width:330px"><div style="display:flex;align-items:'
           'center;justify-content:space-between;margin-bottom:8px">%s<b>%s %d'
           '</b>%s</div><div style="display:grid;grid-template-columns:repeat('
           '7,minmax(0,1fr));gap:2px;text-align:center;font-size:12px;color:'
           '#66758e;margin-bottom:2px">%s</div><div style="display:grid;'
           'grid-template-columns:repeat(7,minmax(0,1fr));gap:2px">%s</div>'
           '<div class="sub" style="margin-top:8px">%s</div></div>'
           % (month_link(prev_m, "‹"), esc(_(_MONTHS[shown.month - 1])),
              shown.year, month_link(next_m, "›"),
              "".join("<span>%s</span>" % esc(_(w)) for w in _WEEKDAYS),
              "".join(cells),
              esc(_("Now tap the last day.") if picked else
                  _("Tap the first day, then the last day."))))
    fields = ('<form method="get" action="%s" class="bb-dates">%s%s%s'
              '<button class="btn navy" type="submit">%s</button></form>'
              % (action, "".join('<input type="hidden" name="%s" value="%s">'
                                 % (k, esc(v)) for k, v in keep.items()),
                 field(_("From"), '<input type="date" name="from" value="%s">'
                       % esc(d_from)),
                 field(_("To"), '<input type="date" name="to" value="%s">'
                       % esc(d_to)), esc(_("Show"))))
    open_cal = " open" if (q.get("cal") or picked) else ""
    # the calendar and the two date fields fold under one chip: the
    # quick choices stay in sight, the picker no longer fills a phone
    # screen before the first number (review 12.12)
    return ('<div class="card bb-period"><div class="bb-chips">%s'
            '<details%s><summary class="btn small"%s>%s · %s — %s</summary>'
            '<div style="margin-top:10px">%s%s</div></details></div></div>'
            % (chips, open_cal, helptips.attr(helptips.top("calendar")),
               esc(_("Calendar")), esc(human_dates(d_from)),
               esc(human_dates(d_to)),
               cal, fields))


def _useful_avg(eff):
    vals = [p["useful_pct"] for p in eff.values()
            if p.get("useful_pct") is not None]
    return round(sum(vals) / len(vals)) if vals else None


def page_stats(req):
    """Statistics, redesigned (owner, item 8): six key figures with
    colour and a delta against the previous period, a Needs attention
    strip, then one compact rating table -- the detail lives in the
    personal tabs.  Colours: green good, yellow attention, red action,
    blue in progress, violet checks, grey inactive."""
    _remember_view(req, "/stats")
    acc, conn = req.account, req.conn
    hid = acc["hotel_id"]
    d_from, d_to = _period(req)
    v = stats.metric_values(conn, hid, d_from, d_to)
    pf, pt = _prev_period(d_from, d_to)
    pv = stats.metric_values(conn, hid, pf, pt)
    people = stats.per_person(conn, hid, d_from, d_to)
    team = stats.team_productivity(conn, hid, d_from, d_to)
    pteam = stats.team_productivity(conn, hid, pf, pt)
    eff = insights.efficiency(conn, hid, d_from, d_to)
    peff = insights.efficiency(conn, hid, pf, pt)
    rph, prph = _rph(team), _rph(pteam)
    useful, puseful = _useful_avg(eff), _useful_avg(peff)
    avg, pavg = v["avg_clean_minutes"], pv["avg_clean_minutes"]
    # the previous period only counts as a base when work happened in it
    base = bool(pv["cleans_total"])
    within, pwithin = v["within_standard_pct"], pv["within_standard_pct"]
    kpis = [
        (_("Rooms cleaned"), esc(v["cleans_total"]),
         _delta(v["cleans_total"], pv["cleans_total"], compare=base)),
        (_("Average clean"),
         esc(("%s min" % _num(avg)) if avg is not None else _("no data")),
         _delta(avg, pavg, good_up=False, unit=" min", compare=base)),
        (_("Within standard"),
         ('<span class="%s">%s</span>' % (
             _pct_class(within),
             esc(("%s%%" % _num(within)) if within is not None
                 else _("no data")))),
         _delta(within, pwithin, unit="%", compare=base)),
        (_("Rooms per cleaning hour"),
         esc(("%s" % rph) if rph is not None else _("no data")),
         _delta(rph, prph, compare=base)),
        (_("Useful time"),
         ('<span class="%s">%s</span>' % (
             _pct_class(useful, good=70, warn=50),
             esc(("%s%%" % useful) if useful is not None
                 else _("no data")))),
         _delta(useful, puseful, unit="%", compare=base)),
        (_("Returned rooms"),
         ('<span class="%s">%s</span>' % (
             "c-bad" if v["rooms_returned"] else "c-good",
             esc(v["rooms_returned"]))),
         _delta(v["rooms_returned"], pv["rooms_returned"],
                good_up=False, compare=base)),
    ]
    t_days, t_tot = stats.team_scores(conn, hid, d_from, d_to)
    attn = []
    if v["rooms_returned"]:
        attn.append('<span class="c-bad">%s</span>' % esc(
            _("%d rooms were sent back by checks") % v["rooms_returned"]))
    if t_tot["late"]:
        attn.append('<span class="c-bad">%s</span>' % esc(
            _("%d rooms were late for check-in") % t_tot["late"]))
    if within is not None and within < 80:
        attn.append(esc(_("only %s%% of cleans within standard")
                        % _num(within)))
    if v["spot_checks_missed"]:
        attn.append('<span class="c-violet">%s</span>' % esc(
            _("%d spot checks missed") % v["spot_checks_missed"]))
    if v["tickets_opened"] > v["tickets_closed"]:
        attn.append(esc(_("repairs: %d opened, %d closed — the backlog "
                          "grows") % (v["tickets_opened"],
                                      v["tickets_closed"])))
    attn_html = ('<div class="attn"><b>%s</b> %s</div>' % (
        esc(_("Needs attention:")), " · ".join(attn)) if attn else "")
    person_link = roles_mod.has_cap(acc, "stats.person")
    rows = []
    for p in sorted(people, key=lambda p: -(p["cleans"] or 0)):
        name = esc(p["name"])
        if person_link:
            name = '<a href="/stats/person/%d?from=%s&to=%s">%s</a>' % (
                p["id"], esc(d_from), esc(d_to), name)
        prph = round(p["cleans"] / (p["minutes"] / 60.0), 1) \
            if p["minutes"] else None
        pu = eff.get(p["id"], {}).get("useful_pct")
        rows.append(['<span class="swatch" style="background:%s"></span>'
                     '%s' % (esc(p["color"]), name),
                     esc(p["cleans"]), esc(_hm(p["minutes"])),
                     _n(p["avg"], " min"),
                     ('<span class="%s">%s</span>'
                      % (_pct_class(p["within_pct"]),
                         _n(p["within_pct"], "%"))),
                     _n(prph), _n(pu, "%")])
    legend = ('<div class="legend">'
              '<span><i style="background:var(--green)"></i>%s</span>'
              '<span><i style="background:var(--amber)"></i>%s</span>'
              '<span><i style="background:var(--red)"></i>%s</span>'
              '<span><i style="background:var(--blue)"></i>%s</span>'
              '<span><i style="background:var(--violet)"></i>%s</span>'
              '<span><i style="background:var(--gray)"></i>%s</span>'
              '<span>%s</span></div>'
              % (esc(_("good")), esc(_("attention")),
                 esc(_("action needed")), esc(_("in progress")),
                 esc(_("checks and remarks")), esc(_("breaks, inactive")),
                 esc(_("Each employee keeps their own colour."))))
    body = (_period_form("/stats", d_from, d_to, req) + attn_html +
            _kpis_html(kpis) +
            ('<div class="bb-kpi-note">%s</div>' % esc(_(
                "No earlier period with work in it to compare with "
                "yet.")) if not base and v["cleans_total"] else "") +
            _team_chart(t_days, t_tot) +
            '<div class="bb-grid-21">%s%s</div>' % (
                card(line_chart(
                    [(d["date"], d["rooms_per_hour"]) for d in team],
                    _("Rooms per cleaning hour")), _("Team productivity"),
                    _("rooms per cleaning hour, by day")),
                card(donut([
                    (_("Check-out"), v["cleans_checkout"], "#c2622b"),
                    (_("Stayover"), v["cleans_stayover"], "#64449b"),
                    (_("Arrival"), v["cleans_arrival"], "#2f5aa8")],
                    _("cleans")),
                    _("Cleans by type"),
                    _("what the team cleaned, by room type"))) +
            card(table([_("Employee"), _("Cleans"), _("Cleaning time"),
                        _("Avg clean"), _("Within standard"),
                        _("Rooms per cleaning hour"), _("Useful")],
                       rows) + legend,
                 _("Rating"),
                 _("one line per employee; the full day-by-day picture "
                   "is in the personal tab")))
    return dash_page(req, _("Statistics"), body,
                     subtitle="%s — %s" % (d_from, d_to))


def _tone(pct):
    """The state of a percent, the product's colour system: green
    good, amber attention, red action, none when nothing was
    measured -- the same cut _pct_class paints figures by."""
    if pct is None:
        return "none"
    return "good" if pct >= 90 else ("warn" if pct >= 75 else "bad")


def _part_context(key, tot):
    """What a part's percent for the period is of, in one short line
    -- a percent of a few tickets must never read like a percent of
    a thousand rooms."""
    g = tot.get
    if key == "completion":
        return (_("%s of %s rooms cleaned") % (fmt(g("cleaned", 0)),
                                               fmt(g("rooms", 0)))
                if g("rooms") else _("no rooms to clean"))
    if key == "speed":
        return (_("actual %s h · standard %s h")
                % (round(g("minutes", 0) / 60.0, 1),
                   round(g("standard", 0) / 60.0, 1))
                if g("minutes") else _("no timed cleans"))
    if key == "quality":
        return _("%d sent back by checks") % g("returned", 0)
    if key == "on_time":
        return _("%d late of %d rooms due") % (g("late", 0), g("due", 0))
    if key == "repairs":
        return (_("%d of %d tickets closed the same day")
                % (g("tickets_closed", 0), g("tickets_opened", 0))
                if g("tickets_opened") else _("no tickets opened"))
    if key == "in_service":
        return _("%d room-days out of order") % g("ooo_room_days", 0)
    if key == "service":
        return _("%d DND left of %d stayovers") % (g("dnd_left", 0),
                                                   g("stayovers", 0))
    return _("%s h overtime · %s h worked") % (
        round(g("overtime", 0) / 60.0, 1),
        fmt(round(g("worked", 0) / 60.0, 1)))


def _part_notes(key, days):
    """What one day's percent is of, for its tooltip: "1 of 3
    tickets" is why Repairs jumps, and it says so where it jumps."""
    notes = {}
    for d in days:
        if key == "completion" and d.get("rooms"):
            note = _("%d of %d rooms") % (d["cleaned"], d["rooms"])
        elif key == "speed" and d.get("minutes"):
            note = _("%d min · standard %d min") % (d["minutes"],
                                                    d["standard"])
        elif key == "quality":
            note = _("%d sent back") % d.get("returned", 0)
        elif key == "on_time" and d.get("due"):
            note = _("%d late of %d rooms due") % (d["late"], d["due"])
        elif key == "repairs" and d.get("tickets_opened"):
            note = _("%d of %d tickets") % (d["tickets_closed"],
                                            d["tickets_opened"])
        elif key == "in_service":
            note = _("%d out of order") % d.get("ooo", 0)
        elif key == "service" and d.get("stayovers"):
            note = _("%d DND left") % d["dnd_left"]
        elif key == "hours" and d.get("hours"):
            note = _("%s h overtime") % d.get("overtime", 0)
        else:
            continue
        notes[d["date"]] = note
    return notes


def _team_parts(days, tot):
    """The eight parts of the score as chart items, in the score's
    own order, every part present even when the period gave it
    nothing to measure (a period without repairs says so in the
    Repairs tile, it does not lose the tile)."""
    return [{"key": key, "name": _(label),
             "value": tot["parts"].get(key),
             "tone": _tone(tot["parts"].get(key)),
             "context": _part_context(key, tot),
             "points": [(d["date"], d["parts"].get(key)) for d in days],
             "notes": _part_notes(key, days)}
            for key, label, _h in stats.SCORE_PARTS]


def _team_chart(days, tot, parts=True):
    """The team score (owner, 10.12 late, looking at the first
    redesign: "not the clearest and hard to read").  No lines are
    laid over lines here at all, not even behind a click: the chart
    is the one overall score by day, a confident dark line with a
    soft fill and the period average dashed, and the eight parts
    stand under it as tiles -- figure, state bar, dynamics, what
    the percent is of -- weakest first.  Two seconds for the trend,
    five for the weak part and its percent; there is no legend to
    untangle.

    The scale is calm and says so: 100 % always on top, at least
    forty points of it on the card (the floor never above 60), so a
    month living at 84-99 % is plainly visible without a zoom
    dressing its noise up as a catastrophe, and a bad month still
    gets the room below it that it earned.  On the
    team page `parts` is off -- there each part gets its own small
    chart instead of a tile."""
    points = [(d["date"], d["score"]) for d in days]
    measured = [v for _d, v in points if v is not None]
    items = _team_parts(days, tot)
    if not measured and not any(i["value"] is not None for i in items):
        return card(multi_line_chart([], _("Score")),
                    _("Team efficiency by day"),
                    _("the overall score by day, %"))
    average = tot["score"]
    floor = min(60, max(0, (int(min(measured)) - 10) // 10 * 10)) \
        if measured else 0
    main = multi_line_chart(
        [(_("Team efficiency"), "#1f2a44", points,
          {"width": 3.0, "area": True})],
        _("Team efficiency"), "%", reference=average,
        reference_label=_("average %s%%") % average
        if average is not None else "",
        floor=floor, ceiling=100, tall=True, band=(85, 100)) \
        if measured else multi_line_chart([], _("Score"))
    head = ('<div class="bb-team-h"><div><h3>%s</h3>'
            '<div class="sub">%s</div></div>%s</div>'
            % (esc(_("Team efficiency by day")),
               esc(_("the overall score by day, % · the dashed line is "
                     "the period average")),
               ('<div class="bb-team-v"><b class="%s">%s%%</b>'
                '<span>%s</span></div>'
                % (_pct_class(average), average,
                   esc(_("period average"))))
               if average is not None else ""))
    tiles = ""
    if parts:
        weakest = sorted(items, key=lambda i: (i["value"] is None,
                                               i["value"] or 0))
        tiles = ('<div class="bb-parts-h"><b>%s</b><span>%s</span></div>%s'
                 % (esc(_("What makes the score")),
                    esc(_("weakest first · each small line is 0-100%")),
                    score_tiles(weakest)))
    return ('<div class="card card-pad mt">%s%s%s</div>'
            % (head, main, tiles))


def _team_multiples(days, tot):
    """Small multiples for the team page (owner, 10.12 late): each
    part its own little chart, all eight on the same 0-100 % scale
    to the figure, the period's percent and what it is of in the
    head, the day's percent and its n in the tooltip.  Nothing is
    laid over anything; the only charts with two lines on the page
    are the two counts under these that really are a comparison,
    the context line grey and dashed."""
    smalls = []
    for item in _team_parts(days, tot):
        chart = multi_line_chart(
            [(item["name"], "#2f5aa8", item["points"],
              {"width": 2.0, "notes": item["notes"]})],
            item["name"], "%", small=True, ends=True,
            ticks=(0, 50, 100)) \
            if any(v is not None for _d, v in item["points"]) else \
            multi_line_chart([], item["name"])
        smalls.append(
            '<div class="card card-pad mt bb-part" data-part="%s">'
            '<div class="bb-tile-h"><span>%s</span>'
            '<b class="%s">%s</b></div>'
            '<div class="bb-part-n">%s</div>%s</div>'
            % (esc(item["key"]), esc(item["name"]),
               _pct_class(item["value"]),
               esc("%s%%" % item["value"]
                   if item["value"] is not None else "—"),
               esc(item["context"]), chart))
    return "".join(smalls)


def page_stats_team(req):
    """Overall team efficiency: everything of the period in one score --
    cleaning, speed, quality, ready by check-in, repairs, out-of-order
    rooms, Do Not Disturb service and overtime -- with the calendar."""
    _remember_view(req, "/stats/team")
    acc, conn = req.account, req.conn
    d_from, d_to = _period(req)
    days, tot = stats.team_scores(conn, acc["hotel_id"], d_from, d_to)
    span = (date_cls.fromisoformat(d_to) -
            date_cls.fromisoformat(d_from)).days + 1
    p_to = date_cls.fromisoformat(d_from) - timedelta(days=1)
    p_from = p_to - timedelta(days=span - 1)
    _pd, prev = stats.team_scores(conn, acc["hotel_id"], p_from.isoformat(),
                                  p_to.isoformat())
    score = tot["score"]
    if score is None:
        delta = _("no data yet")
    elif prev["score"] is None:
        delta = _("no earlier data to compare")
    else:
        d = score - prev["score"]
        delta = _("%s%s points vs previous %s days") % (
            "+" if d >= 0 else "", d, span)
    worked = round(tot["worked"] / 60.0, 1)
    kpis = [
        (_("Team efficiency"),
         ('<span class="%s">%s</span>' % (
             _pct_class(score),
             esc("%s%%" % score if score is not None else "—"))),
         esc(delta)),
        (_("Rooms cleaned"),
         esc("%s / %s" % (tot["cleaned"], tot["rooms"])),
         esc(_("ready for sale: %s · sent back: %s")
             % (tot["ready"], tot["returned"]))),
        (_("Repairs"), esc("%s / %s" % (tot["tickets_closed"],
                                        tot["tickets_opened"])),
         esc(_("closed the same day / opened"))),
        (_("Out of order"),
         ('<span class="%s">%s</span>' % (
             "c-bad" if tot["ooo_room_days"] else "c-good",
             esc(tot["ooo_room_days"]))), esc(_("room-days"))),
        (_("DND left"), esc(tot["dnd_left"]),
         esc(_("of %s stayovers") % tot["stayovers"])),
        (_("Late for check-in"),
         ('<span class="%s">%s</span>' % (
             "c-bad" if tot["late"] else "c-good", esc(tot["late"]))),
         esc(_("of %s departures and arrivals") % tot["due"])),
        (_("Hours worked"), esc("%s h" % worked),
         esc(_("overtime: %s h") % round(tot["overtime"] / 60.0, 1))),
        (_("Cleaning time"),
         esc("%s h" % round(tot["minutes"] / 60.0, 1)),
         esc(_("standard: %s h") % round(tot["standard"] / 60.0, 1))),
    ]
    kpi_html = _kpis_html(kpis)

    def line(key):
        return [(d["date"], d[key]) for d in days]

    counts = '<div class="grid grid-2">%s%s</div>' % (
        card(multi_line_chart(
            [(_("Standard, min"), "#9aa6bb", line("standard"),
              {"dash": "5 4", "width": 1.7}),
             (_("Actual, min"), "#a67c22", line("minutes"),
              {"width": 2.2})],
            _("Time against standard")) if tot["minutes"] else
            multi_line_chart([], _("Time against standard")),
            _("Time against standard"),
            _("minutes of cleaning a day, all rooms")),
        card(multi_line_chart(
            [(_("Opened"), "#9aa6bb", line("tickets_opened"),
              {"dash": "5 4", "width": 1.7}),
             (_("Closed the same day"), "#c2622b",
              line("tickets_closed"), {"width": 2.2})],
            _("Repair tickets")) if tot["tickets_opened"] else
            multi_line_chart([], _("Repair tickets")),
            _("Repair tickets"), _("opened and closed the same day")))
    legend = "".join("<li><b>%s</b> — %s</li>" % (esc(_(l)), esc(_(h)))
                     for _k, l, h in stats.SCORE_PARTS)
    rows = [[esc(day_short(d["date"])) + (' <span class="pill">%s</span>' % esc(
        _("in progress")) if d["open"] else ""),
             "<b>%s%%</b>" % d["score"] if d["score"] is not None else "—",
             "%s / %s / %s" % (d["cleaned"], d["ready"], d["rooms"]),
             esc(d["returned"]),
             "%s / %s" % (d["tickets_closed"], d["tickets_opened"]),
             esc(d["hours"]), esc(d["overtime"])] for d in reversed(days)]
    body = (_period_form("/stats/team", d_from, d_to, req) +
            kpi_html +
            _team_chart(days, tot, parts=False) +
            '<h2>%s</h2><div class="sub">%s</div>'
            % (esc(_("Parts of the score")),
               esc(_("each part on its own, all on the same 0-100% "
                     "scale"))) +
            '<div class="bb-grid-4">%s</div>' % _team_multiples(days, tot) +
            counts +
            card('<ul class="plain">%s</ul><p class="muted">%s</p>' % (
                legend, esc(_("The day's score is the average of the "
                              "parts that had something to measure. "
                              "Today counts only speed, quality, rooms "
                              "in service and hours until the day is "
                              "over."))),
                 _("How it is counted"), "", "bb-how") +
            fold_card(
                _("By day"),
                _("out of order and DND are in the charts above"),
                _("%d days · %s — %s") % (
                    len(days), day_short(days[0]["date"]),
                    day_short(days[-1]["date"])) if days else
                "%s — %s" % (day_short(d_from), day_short(d_to)),
                table([_("Day"), _("Score"),
                       _("Cleaned / ready / to clean"), _("Sent back"),
                       _("Repairs"), _("Hours"), _("Overtime, h")], rows)))
    return dash_page(req, _("Team efficiency"), body,
                    subtitle="%s — %s" % (d_from, d_to))


def page_stats_rooms(req):
    """Statistics by room (asked by the client): which rooms are cleaned
    most, which take longest, which come back from checks, DND, guests
    still in, repair tickets -- as charts, with a per-room drill-down."""
    _remember_view(req, "/stats/rooms")
    acc, conn = req.account, req.conn
    d_from, d_to = _period(req)
    rooms = stats.room_stats(conn, acc["hotel_id"], d_from, d_to)
    navy, gold, red, purple, teal = ("#2f5aa8", "#a67c22", "#a8322a",
                                     "#64449b", "#177a45")

    def top(key, colour, n=8, unit="", measure=""):
        # the eight that stand out; every room is in the table below
        rows = sorted((r for r in rooms if r[key]),
                      key=lambda r: (-r[key], r["number"]))[:n]
        return bar_chart([(_("Room %s") % r["number"], r[key], colour)
                          for r in rows], unit, measure=measure)
    floors = {}
    for r in rooms:
        f = ("%s · " % r["building"] if r["building"] else "") + (
            _("Floor %s") % r["floor"] if r["floor"] else _("No floor"))
        floors.setdefault(f, [0, 0.0])
        floors[f][0] += r["cleans"]
        floors[f][1] += r["minutes"]
    most = rooms[0] if rooms else None
    slow = max((r for r in rooms if r["avg"] is not None),
               key=lambda r: r["avg"], default=None)
    back = max(rooms, key=lambda r: r["returns"], default=None)
    kpis = [
        (_("Rooms with activity"), len(rooms), _("in the period")),
        (_("Cleaned most"), most["number"] if most and most["cleans"]
         else "—", _("%d cleans") % (most["cleans"] if most else 0)),
        (_("Slowest on average"), slow["number"] if slow else "—",
         _("%s min (standard %s)") % (slow["avg"], slow["avg_standard"])
         if slow else ""),
        (_("Sent back most"), back["number"] if back and back["returns"]
         else "—", _("%d failed checks") % (back["returns"] if back else 0)),
    ]
    kpi_html = _kpis(kpis)
    pick = req.query.get("room", "")
    detail = ""
    if pick:
        room = conn.execute("SELECT * FROM rooms WHERE hotel_id=? AND "
                            "number=?", (acc["hotel_id"], pick)).fetchone()
        if room:
            days, people = stats.room_history(conn, acc["hotel_id"],
                                              room["id"], d_from, d_to)
            detail = card(
                '<div class="grid grid-2" style="margin-top:0">'
                '<div><h3>%s</h3>%s</div><div><h3>%s</h3>%s</div></div>'
                '<h3 class="mt">%s</h3>%s'
                % (esc(_("Cleans per day")),
                   line_chart([(d, n) for d, n, _a in days],
                              _("Cleans per day")),
                   esc(_("Minutes per clean")),
                   line_chart([(d, a) for d, n, a in days if n],
                              _("Minutes per clean"), unit=_("min"),
                              dot="#a67c22"),
                   esc(_("Who cleaned it")),
                   bar_chart([(n, c, col) for n, c, col in people],
                             _("times"), share=True,
                             measure=_("Cleans"))),
                _("Room %s") % room["number"],
                _("cleans per day and minutes per clean"))
    choose = ('<form method="get" action="/stats/rooms" class="bb-dates">'
              '<input type="hidden" '
              'name="from" value="%s"><input type="hidden" name="to" value='
              '"%s">%s<button class="btn" type="submit">%s</button></form>'
              % (esc(d_from), esc(d_to), field(
                  _("One room"), '<input name="room" value="%s" size="8">'
                  % esc(pick)), esc(_("Show"))))
    table_rows = [['<a href="/stats/rooms?from=%s&to=%s&room=%s">%s</a>'
                   % (esc(d_from), esc(d_to), esc(r["number"]),
                      esc(r["number"])), esc(r["floor"] or "—"),
                   str(r["cleans"]), str(r["checkouts"]),
                   str(r["stayovers"]), str(r["arrivals"]),
                   "%s / %s" % (_n(r["avg"]), _n(r["avg_standard"])),
                   str(r["returns"]), str(r["dnd"]), str(r["guests_in"]),
                   str(r["tickets"])] for r in rooms]
    body = (_period_form("/stats/rooms", d_from, d_to, req) +
            kpi_html +
            card(choose) + detail +
            '<div class="bb-grid-3">%s%s%s%s%s%s</div>' % (
                card(top("cleans", navy, unit=_("cleans"),
                         measure=_("Cleans")),
                     _("Cleaned most often")),
                card(top("avg", gold, unit=_("min"),
                         measure=_("Average clean")),
                     _("Longest average clean"),
                     _("actual minutes per clean, pauses excluded")),
                card(top("returns", red, unit=_("times"),
                         measure=_("Sent back")),
                     _("Sent back by checks")),
                card(top("tickets", purple, unit=_("tickets"),
                         measure=_("Tickets")),
                     _("Repair tickets")),
                card(donut([(_("Do Not Disturb"),
                             sum(r["dnd"] for r in rooms), "#64449b"),
                            (_("Guests still in"),
                             sum(r["guests_in"] for r in rooms), gold)],
                           _("events")),
                     _("Door events"), _("all rooms")),
                card(bar_chart([(f, v[0], teal) for f, v in
                                sorted(floors.items())], _("cleans"),
                               share=True, measure=_("Cleans")),
                     _("Cleans by floor"))) +
            card(table([_("Room"), _("Floor"), _("Cleans"), _("Check-out"),
                        _("Stayover"), _("Arrival"),
                        _("Avg / standard, min"), _("Sent back"), _("DND"),
                        _("Guests in"), _("Tickets")], table_rows,
                       _("Nothing found.")), _("All rooms")))
    return dash_page(req, _("Statistics by room"), body,
                     active="/stats/rooms",
                    subtitle="%s — %s" % (d_from, d_to))


_KIND_NAMES = {"checkout": "Check-out", "stayover": "Stayover",
               "stayover_full": "Stayover, full service",
               "arrival": "Arrival"}


def _kpis(items):
    return kpi_strip(items)


def _kpis_html(items):
    """A KPI strip whose values and notes are already-built HTML (a
    coloured figure, a delta arrow); the label is plain text."""
    return kpi_strip(items, html=True)


def _prev_period(d_from, d_to):
    """The equal-length period right before this one."""
    span = (date_cls.fromisoformat(d_to) -
            date_cls.fromisoformat(d_from)).days + 1
    p_to = date_cls.fromisoformat(d_from) - timedelta(days=1)
    return (p_to - timedelta(days=span - 1)).isoformat(), p_to.isoformat()


def _num(x):
    return ("%d" % x) if float(x) == int(x) else ("%.1f" % x)


def _delta(cur, prev, good_up=True, unit="", compare=True):
    """▲/▼ against the previous period, coloured by whether the move
    is good; a grey dash when a figure itself is missing.  A previous
    period with no work in it is not a base (owner's check, 10.12
    evening): 1,177 cleans after an empty month is not "▲ 1177" --
    and it is not six tiles repeating "nothing to compare with"
    either (the same evening, later).  No base, no delta line; the
    page says it once, quietly, under the strip."""
    if not compare:
        return ""
    if cur is None or prev is None:
        return '<span class="delta c-grey">—</span>'
    d = cur - prev
    if not d:
        return '<span class="delta c-grey">— 0%s</span>' % unit
    good = (d > 0) == good_up
    return '<span class="delta %s">%s %s%s</span>' % (
        "c-good" if good else "c-bad", "▲" if d > 0 else "▼",
        _num(abs(d)), unit)


def _pct_class(pct, good=90, warn=75):
    if pct is None:
        return "c-grey"
    return "c-good" if pct >= good else ("c-warn" if pct >= warn
                                          else "c-bad")


def _rph(days):
    """Rooms per cleaning hour over a team_productivity day list."""
    cleans = sum(d["cleans"] for d in days)
    hours = sum(d.get("minutes", 0) for d in days) / 60.0
    return round(cleans / hours, 1) if hours else None


def _n(value, suffix=""):
    """A statistic that may have no data behind it: an em dash instead
    of a fake 0 (statistics return None when nothing was timed)."""
    return "—" if value is None else "%s%s" % (value, suffix)


def _hm(minutes):
    """Minutes as a human length: '5 h 17 min', '42 min', '—'."""
    if minutes is None:
        return "—"
    minutes = int(round(minutes))
    if minutes < 60:
        return "%d min" % minutes
    h, m = divmod(minutes, 60)
    return "%d h %02d min" % (h, m) if m else "%d h" % h


def _person_tabs(rows, current_id, d_from, d_to, view="summary"):
    """Name tabs (item 9): every housekeeper of the period, each in
    her own colour, the open one filled."""
    out = []
    for r in rows:
        cls = "btn small navy" if r["id"] == current_id else "btn small"
        out.append('<a class="%s" href="/stats/person/%d?from=%s&to=%s%s">'
                   '<span class="swatch" style="background:%s"></span>%s'
                   '</a>' % (cls, r["id"], esc(d_from), esc(d_to),
                             "" if view == "summary" else "&view=" + view,
                             esc(r["color"] or "#2f5aa8"),
                             esc(r["name"])))
    return '<div class="ptabs">%s</div>' % "".join(out)


def page_stats_housekeepers(req):
    """Every housekeeper side by side (item 9): name tabs on top, one
    compact table -- the day-by-day detail lives in the personal
    tabs."""
    _remember_view(req, "/stats/housekeepers")
    acc, conn = req.account, req.conn
    d_from, d_to = _period(req)
    rows = stats.housekeeper_stats(conn, acc["hotel_id"], d_from, d_to)
    eff = insights.efficiency(conn, acc["hotel_id"], d_from, d_to)
    avg = stats.team_average(rows)
    work = [r for r in rows if r["cleans"] or r["hours"]]
    link = lambda r: '<a href="/stats/person/%d?from=%s&to=%s">%s</a>' % (
        r["id"], esc(d_from), esc(d_to), esc(r["name"]))
    table_rows = [[
        '<span class="swatch" style="background:%s"></span>%s'
        % (esc(r["color"] or "#2f5aa8"), link(r)),
        str(r["cleans"]), "%s / %s" % (_n(r["avg"]),
                                       _n(r["avg_standard"])),
        ('<span class="%s">%s</span>' % (
            _pct_class(r["within_pct"]), _n(r["within_pct"], "%"))),
        "%s (%s%%)" % (r["returned"], r["returned_pct"]),
        str(r["rooms_per_hour"] or "—"),
        ("%s%%" % eff[r["id"]]["useful_pct"]) if eff.get(r["id"]) and
        eff[r["id"]]["useful_pct"] is not None else "—"]
        for r in rows]
    pauses = sorted(((g, e["name"]) for e in eff.values()
                     for g in e["gaps"]), key=lambda x: -x[0]["minutes"])
    pause_rows = [[esc(n), esc(day_short(g["date"])), "<b>%d</b>" % g["minutes"],
                   esc("%s → %s" % (clock.local_hm(conn, acc["hotel_id"],
                                                   g["from"]),
                                    clock.local_hm(conn, acc["hotel_id"],
                                                   g["to"]))),
                   esc(_("clean interrupted")) + " · " + esc(
                       _("room %s") % g["before"]) if g["interrupted"]
                   else esc("%s → %s" % (g["after"] or _("shift start"),
                                         g["before"]))]
                  for g, n in pauses[:20]]

    def people_bars(value, unit="", top=None, share=False, measure=""):
        ranked = sorted((r for r in rows if value(r) is not None),
                        key=lambda r: -value(r))
        return bar_chart([(r["name"], value(r), r["color"])
                          for r in ranked], unit, top=top, share=share,
                         measure=measure)
    charts = '<div class="bb-grid-3">%s%s%s</div>' % (
        card(people_bars(lambda r: r["cleans"], share=True,
                         measure=_("Rooms cleaned")),
             _("Rooms cleaned"), _("each housekeeper in her own colour")),
        card(people_bars(lambda r: r["within_pct"], "%", top=100,
                         measure=_("Within standard")),
             _("Within standard"), _("share of cleans inside the standard")),
        card(people_bars(
            lambda r: (eff.get(r["id"]) or {}).get("useful_pct"), "%",
            top=100, measure=_("Useful time")),
            _("Useful time"), _("cleaning and other work, of the shift")))
    body = (_period_form("/stats/housekeepers", d_from, d_to, req) +
            _person_tabs(rows, None, d_from, d_to) +
            _kpis([
                (_("Housekeepers working"), len(work), _("in the period")),
                (_("Rooms per person"), avg.get("cleans", 0),
                 _("team average")),
                (_("Speed against standard"),
                 "%s%%" % avg.get("efficiency", 0),
                 _("100% = exactly the standard")),
                (_("Sent back by checks"), "%s%%" % avg.get("returned_pct",
                                                              0),
                 _("team average"))]) + charts +
            card(table([_("Housekeeper"), _("Rooms"),
                        _("Avg / standard, min"), _("Within standard"),
                        _("Sent back"), _("Rooms per hour worked"),
                        _("Useful time")],
                       table_rows, _("Nothing found.")),
                 _("All housekeepers"),
                 _("the day-by-day picture is in the personal tabs"))
            + card(table([_("Housekeeper"), _("Day"), _("Minutes"),
                          _("From → to"), _("Rooms")], pause_rows,
                         _("No pauses of %d minutes or more.")
                         % insights.GAP_MIN), _("Longest pauses between "
                                                "rooms"))
            + (card('<form method="post" action="/stats/gap-alert" class="'
                    'inline">%s<input type="number" name="minutes" min="0" '
                    'max="240" value="%d" style="width:90px"> <button class='
                    '"btn small" type="submit">%s</button></form>' % (
                        csrf_field(acc), insights.gap_alert_minutes(
                            conn, acc["hotel_id"]), esc(_("Save"))),
                    _("Alert after a pause between rooms, minutes"),
                    _("The housekeeping supervisors get a notification when "
                      "a housekeeper has had no room for this long (0 = "
                      "off)."))
               if roles_mod.has_cap(acc, "settings.manage") else ""))
    return dash_page(req, _("Statistics by housekeeper"), body,
                    active="/stats/housekeepers",
                    subtitle="%s — %s" % (d_from, d_to))


_SEG_STYLE = {"clean": "#2e8b5e", "help": "#2f5aa8", "other": "#5b7fb8",
              "gap": "#d9b45c", "long": "#c4554c",
              "interrupted": "#7d5fb0", "break": "#c3cedf"}


def _table_folded(headers, rows, shown=7, empty=None):
    """A table with its first rows in sight and the rest under one
    'Show more' line -- on a phone every row is a card (review 12.12)."""
    if len(rows) <= shown + 2:
        return table(headers, rows, empty)
    return (table(headers, rows[:shown]) +
            '<details style="margin-top:10px"><summary class="btn small">'
            '%s (%d)</summary>%s</details>'
            % (esc(_("Show more")), len(rows) - shown,
               table(headers, rows[shown:])))


def _days_folded(bars, shown=7):
    """The newest week of day bars in sight, older days folded under one
    'Earlier days' line (review 12.12: a month of bars made the person
    tab some forty phone screens long)."""
    bars = sorted(bars, key=lambda d: d["date"], reverse=True)
    head = '<div class="bb-days">%s</div>' % "".join(
        _day_bar(d) for d in bars[:shown])
    rest = bars[shown:]
    if not rest:
        return head
    return head + ('<details style="margin-top:10px"><summary class="btn '
                   'small">%s (%d)</summary><div class="bb-days" style='
                   '"margin-top:10px">%s</div></details>'
                   % (esc(_("Earlier days")), len(rest),
                      "".join(_day_bar(d) for d in rest)))


def _day_bar(day):
    """One worked day as a coloured bar (item 9): the segments in
    order, the room or the pause on hover, and the day in one line of
    text under it."""
    parts = []
    for s in day["segments"]:
        if s["kind"] == "clean":
            label = _("room %s") % s["before"]
        elif s["kind"] == "help":
            label = _("help · room %s") % s["before"]
        elif s["kind"] == "other":
            label = _("laundry and public areas")
        elif s["kind"] == "break":
            label = _("break")
        elif s["kind"] == "interrupted":
            label = _("clean interrupted") + " · " + _("room %s") \
                % s["before"]
        else:
            label = _("between rooms") + " · %s → %s" % (
                s["after"] or _("shift start"),
                s["before"] or _("shift end"))
        parts.append((label, s["minutes"], _SEG_STYLE[s["kind"]],
                      _hm(s["minutes"])))
    text = _("of %s: cleaning %s, between rooms %s, break %s, useful %s") \
        % (_hm(day["worked"]), _hm(day["clean"]), _hm(day["between"]),
           _hm(day["breaks"]),
           ("%s%%" % day["useful"]) if day["useful"] is not None else "—")
    if day["other"]:
        text += ", " + _("other work %s") % _hm(day["other"])
    return ('<div class="bb-day"><div class="bb-day-h"><b>%s</b>'
            '<span>%s</span></div>%s</div>'
            % (esc(day_short(day["date"])), esc(text),
               day_bar(parts, day["worked"])))


def _housekeeper_page(req, person, d_from, d_to):
    acc, conn = req.account, req.conn
    rows = stats.housekeeper_stats(conn, acc["hotel_id"], d_from, d_to,
                                   person["id"])
    all_rows = stats.housekeeper_stats(conn, acc["hotel_id"], d_from, d_to)
    team = stats.team_average(all_rows)
    p = rows[0]

    def vs(key, unit=""):
        return _("team: %s%s") % (team.get(key, "—"), unit)
    kpi_items = [
        (_("Rooms cleaned"), p["cleans"], vs("cleans")),
        (_("Average clean"), _n(p["avg"], " min"),
         _("standard %s min") % p["avg_standard"]
         if p["avg_standard"] is not None else _("no data")),
        (_("Time against standard"), "%s%%" % p["efficiency"]
         if p["efficiency"] else "—", vs("efficiency", "%")),
        (_("Within standard"), _n(p["within_pct"], "%"),
         vs("within_pct", "%")),
        (_("Sent back by checks"), "%s (%s%%)" % (p["returned"],
                                                  p["returned_pct"]),
         vs("returned_pct", "%")),
        (_("Rooms per hour worked"), p["rooms_per_hour"] or "—",
         vs("rooms_per_hour")),
        (_("Hours worked"), p["hours"], _("%d shifts · %s h overtime")
         % (p["shifts"], p["overtime_hours"])),
        (_("Helped others"), p["help_sessions"],
         _("%s min of help") % p["help_minutes"]),
    ]
    e = insights.efficiency(conn, acc["hotel_id"], d_from, d_to,
                            person["id"]).get(person["id"])
    if e:
        kpi_items += [
            (_("Useful time"), "%s%%" % e["useful_pct"] if e["useful_pct"]
             else "—", _("of %s worked") % _hm(e["worked"])),
            (_("Between rooms"), _hm(e["between"]),
             _("%d pauses of %d+ min") % (len(e["gaps"]), insights.GAP_MIN)),
            (_("Breaks"), _hm(e["breaks"]), ""),
            (_("Longest pause"), _hm(e["gaps"][0]["minutes"])
             if e["gaps"] else "—", ("%s → %s" % (
                 e["gaps"][0]["after"] or _("shift start"),
                 e["gaps"][0]["before"])) if e["gaps"] else "")]
    kpi = _kpis(kpi_items)
    kinds = sorted(p["by_kind"].items())
    by_kind = card(table(
        [_("Type"), _("Rooms"), _("Avg, min"), _("Standard, min")],
        [[esc(_(_KIND_NAMES.get(k, k))), str(v[0]),
          _n(round(v[1] / v[3], 1) if v[3] else None),
          _n(round(v[4] / v[3], 1) if v[3] else None)]
         for k, v in kinds],
        _("Nothing found.")), _("By type of room"))
    days = p["days"]
    day_rows = [[esc(day_short(d["date"])), str(d["hours"]), str(d["cleans"]),
                 "%s / %s" % (_n(d["avg"]), _n(d["avg_standard"])),
                 str(d["returned"])] for d in days]
    mine = [c for c in stats.room_cleans(conn, acc["hotel_id"], d_from,
                                         d_to)
            if c["assignee_id"] == person["id"] and c["timed"]
            and c["minutes"] > 0]
    fast = min(mine, key=lambda c: c["minutes"]) if mine else None
    slow = max(mine, key=lambda c: c["minutes"]) if mine else None
    rem = conn.execute(
        "SELECT COUNT(*) AS n, SUM(CASE WHEN status='open' THEN 1 ELSE "
        "0 END) AS open_n FROM remarks WHERE hotel_id=? AND "
        "assignee_id=? AND substr(created_at, 1, 10)>=? AND "
        "substr(created_at, 1, 10)<=?",
        (acc["hotel_id"], person["id"], d_from, d_to)).fetchone()
    other = card(table([_("What"), _("Count")], [
        [esc(_("Fastest room")),
         esc("%s · %s (%s)" % (fast["number"], _hm(fast["minutes"]),
                               day_short(fast["date"]))) if fast else "—"],
        [esc(_("Slowest room")),
         esc("%s · %s (%s)" % (slow["number"], _hm(slow["minutes"]),
                               day_short(slow["date"]))) if slow else "—"],
        [esc(_("Remarks to fix")),
         esc("%d (%d open)" % (rem["n"], rem["open_n"] or 0))],
        [esc(_("Do Not Disturb marked")), str(p["dnd"])],
        [esc(_("Guests still in marked")), str(p["guests_in"])],
        [esc(_("Laundry, min")), str(p["laundry_minutes"])],
        [esc(_("Public areas, min")), str(p["area_minutes"])],
        [esc(_("Shifts closed by the system")), str(p["auto_closed"])],
        [esc(_("Rooms sent back")), esc(", ".join(
            "%s (%s)" % (n, day_short(d)) for d, n in p["returned_rooms"][:30])
            or "—")]]), _("Other"))
    gaps = ""
    if e and e["gaps"]:
        gaps = card(_table_folded([_("Day"), _("Minutes"), _("From → to"),
                                    _("Rooms")], [[
            esc(day_short(g["date"])), "<b>%d</b>" % g["minutes"],
            esc("%s → %s" % (clock.local_hm(conn, acc["hotel_id"], g["from"]),
                             clock.local_hm(conn, acc["hotel_id"], g["to"]))),
            esc(_("clean interrupted")) + " · " + esc(
                _("room %s") % g["before"]) if g["interrupted"]
            else esc("%s → %s" % (g["after"] or _("shift start"),
                                  g["before"]))]
            for g in e["gaps"][:20]], shown=5),
            _("Longest pauses between rooms"))
    bars = insights.person_day_bars(conn, acc["hotel_id"], person["id"],
                                    d_from, d_to)
    trend = [(d["date"], d["useful"]) for d in bars
             if d["useful"] is not None]
    bars_card = card(
        swatches([(_SEG_STYLE["clean"], _("Cleaning")),
                  (_SEG_STYLE["help"], _("help, laundry and areas")),
                  (_SEG_STYLE["gap"], _("between rooms")),
                  (_SEG_STYLE["long"], _("long pauses")),
                  (_SEG_STYLE["interrupted"], _("an interrupted clean")),
                  (_SEG_STYLE["break"], _("breaks"))])
        + _days_folded(bars),
        _("The shift, day by day"),
        _("every piece of a bar says what it was")) if bars else ""
    view = req.query.get("view") or "summary"
    if view not in ("summary", "days", "details"):
        view = "summary"
    charts = ('<div class="bb-grid-3">%s%s%s</div>' % (
        card(line_chart(
            [(d["date"], d["cleans"]) for d in days],
            _("Rooms per day")), _("Rooms per day")),
        card(line_chart(
            [(d["date"], d["avg"]) for d in days
             if d["avg"] is not None],
            _("Minutes per room"), unit=_("min"), dot="#a67c22"),
            _("Minutes per room by day")),
        card(line_chart(trend, _("Useful time"), unit="%",
                        dot="#177a45", band=(80, 92)),
             _("Useful time by day"),
             _("cleaning and other work, of the shift"))))
    day_table = card(_table_folded(
        [_("Date"), _("Hours"), _("Rooms"), _("Avg / standard, min"),
         _("Sent back")], day_rows[::-1], empty=_("Nothing found.")),
        _("Day by day"), _("newest first"))
    kinds_card = ('<div class="grid grid-2">%s%s</div>' % (
        card(donut([(_(_KIND_NAMES.get(k, k)), v[0], c)
                    for (k, v), c in zip(kinds, (
                        "#c2622b", "#64449b", "#2f5aa8", "#177a45",
                        "#a67c22"))], _("rooms")),
             _("Rooms by type")),
        by_kind))
    # one person, three views (review 12.12): the page was a single
    # roll some forty phone screens long; now the summary opens first
    # and the days and the details are one tap away -- plain links,
    # so the period and the person stay in the address
    sections = {
        "summary": kpi + charts,
        "days": bars_card + day_table,
        "details": kinds_card + (('<div class="grid grid-2">%s%s</div>'
                                  % (other, gaps)) if gaps else other),
    }
    base = "/stats/person/%d?from=%s&to=%s" % (person["id"], d_from, d_to)
    views = '<nav class="subtabs bb-views">%s</nav>' % "".join(
        '<a class="%s" href="%s">%s</a>'
        % ("on" if key == view else "",
           esc(base + ("" if key == "summary" else "&view=" + key)),
           esc(label))
        for key, label in (("summary", _("Summary")),
                           ("days", _("Days")),
                           ("details", _("Details"))))
    body = (_period_form("/stats/person/%d" % person["id"], d_from, d_to,
                         req) +
            _person_tabs(all_rows, person["id"], d_from, d_to, view) +
            views + sections[view])
    return dash_page(req, person["full_name"], body,
                     active="/stats/housekeepers",
                    subtitle=roles_mod.title(person["role"]))


def page_stats_person(req):
    acc, conn = req.account, req.conn
    person = services._row(conn, "accounts", req.int_param("id"),
                           acc["hotel_id"])
    d_from, d_to = _period(req)
    if person["role"] == "HOUSEKEEPER":
        return _housekeeper_page(req, person, d_from, d_to)
    days = stats.person_days(conn, acc["hotel_id"], person["id"], d_from,
                             d_to)
    rows = [[esc(day_short(d["date"])), esc(d["cleans"]), _n(d["avg"]),
             esc(d["within"])] for d in days]
    return dash_page(req, "%s" % person["full_name"], _period_form(
        "/stats/person/%d" % person["id"], d_from, d_to) + card(
        line_chart([(d["date"], d["avg"]) for d in days],
                   _("Average clean"), unit=_("min")),
             _("Average clean by day"))
        + card(table([_("Date"), _("Cleans"), _("Avg, min"),
                      _("Within standard")], rows), _("Days")),
        active="/stats/housekeepers",
        subtitle=roles_mod.title(person["role"]))


def page_history(req):
    acc, conn = req.account, req.conn
    d_from, d_to = _period(req)
    rows = services.history_cleans(conn, acc, d_from, d_to)
    return dash_page(req, _("History"), _period_form("/history", d_from, d_to, req) +
                    card(table([_("Date"), _("Room"), _("Type"),
                                _("Cleaned by"), _("Checked by"),
                                _("Returned")], [
                        [esc(r["date"]), esc(r["room_number"]),
                         esc(_(services.KIND_LABEL.get(r["kind"],
                                                       r["kind"]))),
                         esc(r["cleaner_name"] or "—"),
                         esc(r["checker_name"] or "—"),
                         esc(r["returned_count"])] for r in rows])))


def register(app):
    hp = "HOTEL:"
    app.add(G, "/stats", hp + "stats.view", page_stats)
    app.add(G, "/stats/rooms", hp + "stats.view", page_stats_rooms)
    app.add(G, "/stats/team", hp + "stats.view", page_stats_team)
    app.add(G, "/stats/housekeepers", hp + "stats.person",
            page_stats_housekeepers)
    app.add(G, r"/stats/person/(?P<id>\d+)", hp + "stats.person",
            page_stats_person)
    app.add(G, "/history", hp + "history.view", page_history)
