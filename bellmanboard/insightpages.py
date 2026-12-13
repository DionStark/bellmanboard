"""Statistics -> Operations (owner decisions 09.12, item 8): readiness of
rooms, quality, repairs, people and money, stock use, tomorrow."""
from . import insights, services
from . import roles as roles_mod
from .charts import bar_chart, day_bar, day_short, line_chart, swatches
from .i18n import _
from .statspages import (_hm, _kpis, _kpis_html, _n, _pct_class, _period,
                         _period_form, _person_tabs, _remember_view,
                         dash_page)
from .web import Redirect, card, csrf_field, esc, table

G, P = "GET", "POST"


def page_ops(req):
    _remember_view(req, "/stats/ops")
    acc, conn = req.account, req.conn
    hid = acc["hotel_id"]
    d_from, d_to = _period(req)
    rd = insights.readiness(conn, hid, d_from, d_to)
    q = insights.quality(conn, hid, d_from, d_to)
    rp = insights.repairs(conn, hid, d_from, d_to)
    pm = insights.people_money(conn, hid, d_from, d_to)
    st = insights.stock_use(conn, hid, d_from, d_to)
    tm = insights.tomorrow(conn, hid)
    team_names = {"maintenance": _("Maintenance"),
                  "housekeeping": _("Housekeeping"),
                  "public_areas": _("Public areas"), "laundry": _("Laundry"),
                  "stock": _("Stock and supplies"),
                  "frontdesk": _("Front desk"),
                  "guestservice": _("Guest service"),
                  "management": _("Management")}

    from .web import esc as _esc
    ready = (
        '<h2>%s</h2>' % esc(_("Readiness of rooms"))
        + _kpis_html([
            (_("Ready by check-in"),
             '<span class="%s">%s</span>' % (
                 _pct_class(rd["ready_pct"]),
                 _esc("%s%%" % rd["ready_pct"])),
             _esc(_("check-outs and arrivals ready by %s")
                  % rd["checkin"])),
            (_("Not ready at check-in"),
             '<span class="%s">%s</span>' % (
                 "c-bad" if rd["not_ready"] else "c-good",
                 _esc(rd["not_ready"])),
             _esc(_("guests may have waited"))),
            (_("Time to ready"), _esc("%d min" % rd["turn_avg"]),
             _esc(_("from the guest leaving (%d rooms) or the start of "
                    "cleaning") % rd["turn_from_guest"])),
            (_("Rooms counted"), _esc(rd["rooms"]),
             _esc(_("check-outs and arrivals")))])
        + (card(line_chart(rd["per_day"], _("Ready by check-in"),
                           unit="%", dot="#177a45", band=(95, 100)),
            _("Ready by check-in, by day"),
            _("share of rooms ready by check-in, by day"))
           if rd["per_day"] else ""))

    qual = (
        '<h2>%s</h2>' % esc(_("Quality")) + _kpis_html([
            (_("Passed the check first time"),
             '<span class="%s">%s</span>' % (
                 _pct_class(q["first_pass_pct"]),
                 _esc("%s%%" % q["first_pass_pct"])),
             _esc(_("%d rooms checked") % q["checked"])),
            (_("Photo remarks"),
             '<span class="c-violet">%s</span>' % _esc(q["remarks"]),
             _esc(_("in the period"))),
            (_("Time to fix a remark"), _esc("%s h" % q["fix_hours"]),
             _esc(_("average"))),
            (_("Rooms with repeat problems"),
             '<span class="%s">%s</span>' % (
                 "c-warn" if q["repeat_rooms"] else "c-good",
                 _esc(len(q["repeat_rooms"]))),
             _esc(_("2+ remarks or repairs")))])
        + '<div class="grid grid-2">%s%s</div>' % (
            card(bar_chart([(team_names.get(k) or (roles_mod.title(k)
                             if k in roles_mod.ROLES else k or _("Person")), n,
                             "#2f5aa8") for k, n in sorted(
                                 q["by_team"].items(), key=lambda x: -x[1])],
                           _("remarks"), share=True,
                           measure=_("Remarks")),
                 _("Remarks by department")),
            card(bar_chart([(_("Room %s") % n, c, "#a8322a")
                            for n, c in q["repeat_rooms"]],
                           measure=_("Remarks and repairs"))
                 if q["repeat_rooms"] else
                 '<div class="bb-empty">%s</div>'
                 % esc(_("No repeat problems.")),
                 _("Rooms with repeat problems"),
                 _("remarks and repairs together"))))

    rate_form = ""
    if roles_mod.has_cap(acc, "settings.manage"):
        rate_form = ('<form method="post" action="/stats/room-rate" class="'
                     'inline mt">%s<input type="number" step="0.01" min="0" '
                     'name="rate" value="%s" style="width:110px"> <button '
                     'class="btn small" type="submit">%s</button></form>' % (
                         csrf_field(acc), rp["rate"],
                         esc(_("Save the average room rate"))))
    rep = (
        '<h2>%s</h2>' % esc(_("Repairs")) + _kpis([
            (_("Room-nights out of order"), rp["ooo_nights"],
             _("rooms not for sale, by day")),
            (_("Lost revenue"), ("%s" % rp["lost"]) if rp["rate"] else "—",
             (_("at an average rate of %s") % rp["rate"]) if rp["rate"]
             else _("set the average room rate below")),
            (_("Planned maintenance on time"), "%s%%" % rp["pm_ok_pct"]
             if rp["pm"] else "—", _("closed within 3 days, %d tasks")
             % rp["pm"]),
            (_("Repairs closed"), sum(t[1] for t in rp["techs"]),
             _("in the period"))])
        + '<div class="grid grid-2">%s%s</div>' % (
            card(table([_("Technician"), _("Closed"), _("Average, hours")],
                       [[esc(n), str(c), str(h)] for n, c, h in rp["techs"]],
                       _("No repairs closed.")) + rate_form,
                 _("Time to close a repair")),
            card(bar_chart([(_("Room %s") % n, c, "#64449b")
                            for n, c in rp["top_rooms"]], _("tickets"),
                           measure=_("Repairs"))
                 if rp["top_rooms"] else
                 '<div class="bb-empty">%s</div>' % esc(_("No repairs.")),
                 _("Rooms that break most often"))))

    people = (
        '<h2>%s</h2>' % esc(_("People and money")) + _kpis([
            (_("Rooms per hour worked"), pm["rooms_per_hour"] or "—",
             _("%d rooms in %s hours") % (pm["cleans"], pm["hours"])),
            (_("Cleaning cost per occupied room"), pm["cost_per_room"] or "—",
             _("housekeepers' hours × hourly rate ÷ occupied rooms cleaned")),
            (_("Overtime"), "%s h" % pm["overtime"], _("housekeepers")),
            (_("DND rooms not serviced"), pm["dnd_unserved"],
             _("past days"))])
        )
    late = card(table([_("Person"), _("Day"), _("Late, min")],
                      [[esc(n), esc(day_short(d)), str(m)]
                       for n, d, m in pm["late"]],
                      _("Nobody came more than 10 minutes late to a "
                        "planned shift.")), _("Late to the planned shift"))

    stk = (
        '<h2>%s</h2>' % esc(_("Stock")) + _kpis([
            (_("Items below par"), st["low"], _("now")),
            (_("Occupied rooms cleaned"), st["occupied"], _("in the period")),
            (_("Tomorrow"), _("%d housekeepers") % tm["needed"],
             _("%d rooms, %d min of work (%s)") % (
                 tm["rooms"], tm["minutes"], _("from the PMS")
                 if tm["source"] == "pms" else _("estimate from last week"))),
            (_("Productive hours per person"), tm["per_person_hours"],
             _("hotel setting"))])
        )
    supplies = card(table([_("Item"), _("Used"), _("Per occupied room")],
                          [[esc(n), "%d %s" % (u, esc(un)), str(per)]
                           for n, un, u, per in st["items"]],
                          _("Nothing taken from stock in the period.")),
                    _("Use of supplies"))

    body = (_period_form("/stats/ops", d_from, d_to, req) + ready + qual +
            rep + people + stk +
            '<div class="grid grid-2">%s%s</div>' % (late, supplies))
    return dash_page(req, _("Operations"), body, active="/stats/ops",
                    subtitle="%s — %s" % (d_from, d_to))


def act_room_rate(req):
    insights.set_room_rate(req.conn, req.account, req.f("rate"))
    raise Redirect("/stats/ops", ("ok", _("Saved.")))


def act_gap_alert(req):
    insights.set_gap_alert(req.conn, req.account, req.f("minutes"))
    raise Redirect("/stats/housekeepers", ("ok", _("Saved.")))


def page_maintenance(req):
    """Maintenance statistics, the team page (item 10)."""
    _remember_view(req, "/stats/maintenance")
    acc, conn = req.account, req.conn
    hid = acc["hotel_id"]
    d_from, d_to = _period(req)
    data = insights.tech_stats(conn, hid, d_from, d_to)
    team, people = data["team"], data["people"]
    link = roles_mod.has_cap(acc, "stats.person")
    rows = []
    for p in people:
        name = esc(p["name"])
        if link:
            name = '<a href="/stats/tech/%d?from=%s&to=%s">%s</a>' % (
                p["id"], esc(d_from), esc(d_to), name)
        rows.append(['<span class="swatch" style="background:%s"></span>'
                     '%s' % (esc(p["color"] or "#2f5aa8"), name),
                     esc(p["closed"]), esc(p["in_progress"]),
                     _n(p["take_avg"], " min"), _n(p["close_avg"], " h"),
                     ('<span class="%s">%s</span>' % (
                         "c-bad" if p["no_photo"] else "c-good",
                         esc(p["no_photo"]))),
                     esc(p["remarks"]),
                     _n(p["pm_ok_pct"], "%")])
    charts = '<div class="grid grid-2">%s%s</div>' % (
        card(bar_chart([(p["name"], p["closed"], p["color"])
                        for p in sorted(people,
                                        key=lambda p: -p["closed"])],
                       share=True, measure=_("Repairs closed")),
             _("Repairs closed"), _("each technician in his own colour")),
        card(bar_chart([(p["name"], p["close_avg"], p["color"])
                        for p in sorted(
                            (p for p in people
                             if p["close_avg"] is not None),
                            key=lambda p: p["close_avg"])],
                       "h", measure=_("Time to close")),
             _("Time to close"), _("average, fastest first")))
    body = (_period_form("/stats/maintenance", d_from, d_to, req)
            + _person_tabs(people, None, d_from, d_to)
            + _kpis_html([
                (_("Repairs closed"), esc(team["closed"]),
                 esc(_("in the period"))),
                (_("In progress"), esc(sum(p["in_progress"]
                                            for p in people)),
                 esc(_("right now"))),
                (_("Not taken"), ('<span class="%s">%s</span>' % (
                    "c-bad" if team["not_taken"] else "c-good",
                    esc(team["not_taken"]))),
                 esc(_("waiting for a technician"))),
                (_("Repeat failures"), ('<span class="%s">%s</span>' % (
                    "c-warn" if team["repeats"] else "c-good",
                    esc(team["repeats"]))),
                 esc(_("same room again within 30 days")))]) + charts
            + card(table([_("Technician"), _("Closed"), _("In progress"),
                          _("Time to take"), _("Time to close"),
                          _("Closed without a photo"), _("Remarks"),
                          _("PM on time")], rows, _("No technicians.")),
                   _("Technicians"),
                   _("the shift bars and the detail are in the personal "
                     "tabs")))
    return dash_page(req, _("Maintenance statistics"), body,
                    active="/stats/maintenance",
                    subtitle="%s — %s" % (d_from, d_to))


def page_tech(req):
    """One technician's tab (item 10): his numbers, his shift bars,
    his repeat failures and remarks."""
    acc, conn = req.account, req.conn
    hid = acc["hotel_id"]
    person = services._row(conn, "accounts", req.int_param("id"), hid)
    d_from, d_to = _period(req)
    data = insights.tech_stats(conn, hid, d_from, d_to, person["id"])
    p = data["people"][0] if data["people"] else {
        "closed": 0, "take_avg": None, "close_avg": None,
        "urgent_close_avg": None, "ooo_close_avg": None, "no_photo": 0,
        "remarks": 0, "remarks_open": 0, "ooo_nights": 0,
        "pm_ok_pct": None, "in_progress": 0, "repeats": 0}
    all_people = insights.tech_stats(conn, hid, d_from, d_to)["people"]
    bars = insights.tech_day_bars(conn, hid, person["id"], d_from, d_to)
    bar_html = ""
    for d in bars:
        segs = [(label, minutes, colour, _hm(minutes))
                for label, minutes, colour in (
                    (_("repairs"), d["tickets"], "#2f5aa8"),
                    (_("planned maintenance"), d["pm"], "#7d5fb0"),
                    (_("idle"), d["idle"], "#c3cedf"))]
        bar_html += (
            '<div class="bb-day"><div class="bb-day-h"><b>%s</b>'
            '<span>%s</span></div>%s</div>'
            % (esc(day_short(d["date"])), esc(
                _("of %s: repairs %s, planned maintenance %s, rounds "
                  "%d, idle %s") % (_hm(d["worked"]), _hm(d["tickets"]),
                                    _hm(d["pm"]), d["rounds"],
                                    _hm(d["idle"]))),
               day_bar(segs, d["worked"])))
    kpis = _kpis_html([
        (_("Repairs closed"), esc(p["closed"]), esc(_("in the period"))),
        (_("Time to take"), esc(_n(p["take_avg"], " min")),
         esc(_("from the report to taking the ticket"))),
        (_("Time to close"), esc(_n(p["close_avg"], " h")),
         esc(_("urgent: %s · out of order: %s")
             % (_n(p["urgent_close_avg"], " h"),
                _n(p["ooo_close_avg"], " h")))),
        (_("Closed without a photo"),
         ('<span class="%s">%s</span>' % (
             "c-bad" if p["no_photo"] else "c-good", esc(p["no_photo"]))),
         esc(_("of the repair"))),
        (_("Remarks"), esc(p["remarks"]),
         esc(_("%d still open") % p["remarks_open"])),
        (_("Out-of-order room-nights"), esc(p["ooo_nights"]),
         esc(_("while the ticket was his"))),
        (_("PM on time"), esc(_n(p["pm_ok_pct"], "%")),
         esc(_("closed within 3 days"))),
        (_("Repeat failures"), esc(p["repeats"]),
         esc(_("same room again within 30 days"))),
    ])
    body = (_period_form("/stats/tech/%d" % person["id"], d_from, d_to,
                         req)
            + _person_tabs(all_people, person["id"], d_from, d_to)
            + kpis
            + (card(swatches([("#2f5aa8", _("repairs")),
                              ("#7d5fb0", _("planned maintenance")),
                              ("#c3cedf", _("idle"))])
                    + '<div class="bb-days">%s</div>' % bar_html,
                    _("The shift, day by day"),
                    _("rounds are counted in the line above each bar; "
                      "they have no time of their own"))
               if bars else ""))
    return dash_page(req, person["full_name"], body,
                     active="/stats/maintenance",
                    subtitle=roles_mod.title(person["role"]))


def register(app):
    app.add(G, "/stats/ops", "HOTEL:stats.view", page_ops)
    app.add(G, "/stats/maintenance", "HOTEL:stats.view", page_maintenance)
    app.add(G, r"/stats/tech/(?P<id>\d+)", "HOTEL:stats.person", page_tech)
    app.add(P, "/stats/room-rate", "HOTEL:settings.manage", act_room_rate)
    app.add(P, "/stats/gap-alert", "HOTEL:settings.manage", act_gap_alert)
