"""Statistics -> Operations (owner decisions 09.12, item 8): readiness of
rooms, quality, repairs, people and money, stock use, tomorrow."""
from . import insights
from . import roles as roles_mod
from .i18n import _
from .web import Redirect, bar_chart, card, csrf_field, esc, line_chart, table

G, P = "GET", "POST"


def _kpis(items):
    from .pages import _kpis as k
    return '<div class="grid grid-4 mt">%s</div>' % k(items)


def page_ops(req):
    from .pages import _period, _period_form, _remember_view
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

    ready = (
        '<h2 class="mt">%s</h2>' % esc(_("Readiness of rooms")) + _kpis([
            (_("Ready by check-in"), "%s%%" % rd["ready_pct"],
             _("check-outs and arrivals ready by %s") % rd["checkin"]),
            (_("Not ready at check-in"), rd["not_ready"],
             _("guests may have waited")),
            (_("Time to ready"), "%d min" % rd["turn_avg"],
             _("from the guest leaving (%d rooms) or the start of cleaning")
             % rd["turn_from_guest"]),
            (_("Rooms counted"), rd["rooms"], _("check-outs and arrivals"))])
        + (card('<div class="chart-wrap">%s</div>' % line_chart(
            rd["per_day"], _("Ready by check-in, %")),
            _("Ready by check-in, by day")) if rd["per_day"] else ""))

    qual = (
        '<h2 class="mt">%s</h2>' % esc(_("Quality")) + _kpis([
            (_("Passed the check first time"), "%s%%" % q["first_pass_pct"],
             _("%d rooms checked") % q["checked"]),
            (_("Photo remarks"), q["remarks"], _("in the period")),
            (_("Time to fix a remark"), "%s h" % q["fix_hours"],
             _("average")),
            (_("Rooms with repeat problems"), len(q["repeat_rooms"]),
             _("2+ remarks or repairs"))])
        + '<div class="grid grid-2">%s%s</div>' % (
            card(bar_chart([(team_names.get(k, k or _("Person")), n,
                             "#2f5aa8") for k, n in sorted(
                                 q["by_team"].items(), key=lambda x: -x[1])],
                           _("remarks")), _("Remarks by department")),
            card(table([_("Room"), _("Remarks and repairs")],
                       [[esc(n), str(c)] for n, c in q["repeat_rooms"]],
                       _("No repeat problems.")),
                 _("Rooms with repeat problems"))))

    rate_form = ""
    if roles_mod.has_cap(acc, "settings.manage"):
        rate_form = ('<form method="post" action="/stats/room-rate" class="'
                     'inline mt">%s<input type="number" step="0.01" min="0" '
                     'name="rate" value="%s" style="width:110px"> <button '
                     'class="btn small" type="submit">%s</button></form>' % (
                         csrf_field(acc), rp["rate"],
                         esc(_("Save the average room rate"))))
    rep = (
        '<h2 class="mt">%s</h2>' % esc(_("Repairs")) + _kpis([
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
            card(table([_("Room"), _("Repairs")],
                       [[esc(n), str(c)] for n, c in rp["top_rooms"]],
                       _("No repairs.")), _("Rooms that break most often"))))

    people = (
        '<h2 class="mt">%s</h2>' % esc(_("People and money")) + _kpis([
            (_("Rooms per hour worked"), pm["rooms_per_hour"] or "—",
             _("%d rooms in %s hours") % (pm["cleans"], pm["hours"])),
            (_("Cleaning cost per occupied room"), pm["cost_per_room"] or "—",
             _("housekeepers' hours × hourly rate ÷ occupied rooms cleaned")),
            (_("Overtime"), "%s h" % pm["overtime"], _("housekeepers")),
            (_("DND rooms not serviced"), pm["dnd_unserved"],
             _("past days"))])
        + card(table([_("Person"), _("Day"), _("Late, min")],
                     [[esc(n), esc(d), str(m)] for n, d, m in pm["late"]],
                     _("Nobody came more than 10 minutes late to a "
                       "planned shift.")), _("Late to the planned shift")))

    stk = (
        '<h2 class="mt">%s</h2>' % esc(_("Stock")) + _kpis([
            (_("Items below par"), st["low"], _("now")),
            (_("Occupied rooms cleaned"), st["occupied"], _("in the period")),
            (_("Tomorrow"), _("%d housekeepers") % tm["needed"],
             _("%d rooms, %d min of work (%s)") % (
                 tm["rooms"], tm["minutes"], _("from the PMS")
                 if tm["source"] == "pms" else _("estimate from last week"))),
            (_("Productive hours per person"), tm["per_person_hours"],
             _("hotel setting"))])
        + card(table([_("Item"), _("Used"), _("Per occupied room")],
                     [[esc(n), "%d %s" % (u, esc(un)), str(per)]
                      for n, un, u, per in st["items"]],
                     _("Nothing taken from stock in the period.")),
               _("Use of supplies")))

    body = (_period_form("/stats/ops", d_from, d_to, req) + ready + qual +
            rep + people + stk)
    return req.page(_("Operations"), body, active="/stats/ops",
                    subtitle="%s — %s" % (d_from, d_to))


def act_room_rate(req):
    insights.set_room_rate(req.conn, req.account, req.f("rate"))
    raise Redirect("/stats/ops", ("ok", _("Saved.")))


def act_gap_alert(req):
    insights.set_gap_alert(req.conn, req.account, req.f("minutes"))
    raise Redirect("/stats/housekeepers", ("ok", _("Saved.")))


def register(app):
    app.add(G, "/stats/ops", "HOTEL:stats.view", page_ops)
    app.add(P, "/stats/room-rate", "HOTEL:settings.manage", act_room_rate)
    app.add(P, "/stats/gap-alert", "HOTEL:settings.manage", act_gap_alert)
