"""GM pages: staffing for a coming day (recommend -> approve) and the
end-of-day summary in Reports (charts, list, xlsx)."""
import json
from datetime import date, timedelta

from . import clock, services, staffing, xlsxio
from . import roles as roles_mod
from .i18n import _
from .web import (Redirect, Response, bar_chart, card, csrf_field, donut,
                  post_button,
                  esc, field, pill, table)

G, P = "GET", "POST"


def page_staffing(req):
    acc, conn = req.account, req.conn
    today = date.fromisoformat(services.today(conn, acc))
    day = services._date(req.query.get("date") or
                         (today + timedelta(days=1)).isoformat())
    f = staffing.forecast(conn, acc["hotel_id"], day)
    hk, others = staffing.candidates(conn, acc, day)
    chosen = sum(1 for p in hk if p["planned"])
    kpis = [
        (_("Rooms to clean"), f["rooms"], _("from the PMS") if f["source"]
         == "pms" else _("estimate from the last 7 days")),
        (_("Work"), "%.1f h" % (f["minutes"] / 60.0), _("by the standards")),
        (_("Housekeepers needed"), f["needed"],
         _("%s h of cleaning each") % f["per_person_hours"]),
        (_("Approved"), chosen, _("housekeepers on the plan")),
    ]
    kpi_html = "".join('<div class="card kpi"><div class="k-label">%s</div>'
                       '<div class="k-value">%s</div><div class="k-note">%s'
                       '</div></div>' % (esc(a), esc(b), esc(c))
                       for a, b, c in kpis)

    def rows(people, suggest):
        out = []
        for i, p in enumerate(people):
            hint = pill(_("suggested"), "green") if i < suggest and \
                not any(q["planned"] for q in people[:0]) else ""
            out.append(
                '<label style="display:flex;gap:10px;align-items:center;'
                'padding:8px 0;border-bottom:1px solid #e7ecf3"><input type='
                '"checkbox" name="p" value="%d"%s><span style="flex:1">%s '
                '<span class="sub">%s</span></span><span class="mono">%.1f h'
                '</span> %s</label>'
                % (p["id"], " checked" if p["planned"] or
                   (not chosen and i < suggest and suggest) else "",
                   esc(p["name"]), esc(roles_mod.title(p["role"])),
                   p["hours"], hint))
        return "".join(out) or '<div class="empty-note">%s</div>' % esc(
            _("Nobody yet."))
    form = (
        '<form method="post" action="/staffing/approve">%s<input type='
        '"hidden" name="date" value="%s"><div class="grid grid-2">%s%s</div>'
        '<div style="display:flex;gap:10px;align-items:end;flex-wrap:wrap" '
        'class="mt">%s<button class="btn gold" type="submit">%s</button>'
        '</div></form>'
        % (csrf_field(acc), esc(day),
           card(rows(hk, f["needed"]), _("Housekeepers"),
                _("Fewest hours this week first; the system ticks the "
                  "number needed.")),
           card(rows(others, 0), _("Other staff (FOM and others)"),
                _("Add anyone to the shift; fewest hours first in each "
                  "role.")),
           field(_("Start time"), '<input type="time" name="start" value='
                 '"08:00">'), esc(_("Approve the plan"))))
    picker = ('<form method="get" action="/staffing" style="display:flex;'
              'gap:10px;align-items:end">%s<button class="btn" type="submit">'
              '%s</button></form>' % (field(_("Day"), '<input type="date" '
                                            'name="date" value="%s">'
                                            % esc(day)), esc(_("Show"))))
    return req.page(_("Staffing"), card(picker) + '<div class="grid grid-4 '
                    'mt">%s</div>' % kpi_html + form, subtitle=_(
                        "The system recommends, the General Manager "
                        "approves. Approved people see the shift in the "
                        "app."))


def act_approve(req):
    n = staffing.approve(req.conn, req.account, req.f("date"),
                         req.multi("p"), req.f("start"))
    req.audit("staffing_approved", target=req.f("date"), detail=str(n))
    raise Redirect("/staffing?date=%s" % services._date(req.f("date")),
                   ("ok", _("Plan approved: %d people.") % n))


def _summary(req):
    acc, conn = req.account, req.conn
    day = services._date(req.query.get("date") or services.today(conn, acc))
    return day, staffing.report_for_day(conn, acc, day)


def page_daily(req):
    day, s = _summary(req)
    kpis = [
        (_("Cleaned"), "%d / %d" % (s["done"], s["rooms"]),
         _("ready for sale")),
        (_("Not ready"), len(s["not_ready"]) + len(s["waiting_check"]),
         _("%d waiting for a check") % len(s["waiting_check"])),
        (_("DND / service refused"), len(s["refused"]), _("stayovers")),
        (_("Guests still in"), s["guests_in"], _("times today")),
        (_("Checks"), s["checked"], _("%d sent back") % s["returned"]),
        (_("Repairs"), s["tickets_closed"],
         _("closed · %d still open") % s["tickets_open"]),
        (_("Out of order"), len(s["ooo"]),
         _("%s%% of rooms in service") % s["in_service_pct"]
         if s["in_service_pct"] is not None else ""),
        (_("Overtime"), len(s["overtime"]), _("people")),
        (_("Shifts closed by the system"), len(s["auto_closed"]),
         _("forgot End Shift")),
    ]
    kpi_html = "".join('<div class="card kpi"><div class="k-label">%s</div>'
                       '<div class="k-value">%s</div><div class="k-note">%s'
                       '</div></div>' % (esc(a), esc(b), esc(c))
                       for a, b, c in kpis)
    lists = table([_("What"), _("Rooms / people")], [
        [esc(_("Not ready")), esc(", ".join(s["not_ready"]) or "—")],
        [esc(_("Waiting for a check")),
         esc(", ".join(s["waiting_check"]) or "—")],
        [esc(_("DND / service refused")), esc(", ".join(s["refused"]) or
                                              "—")],
        [esc(_("Out of order")), esc(", ".join(s["ooo"]) or "—")],
        [esc(_("Overtime")), esc(", ".join("%s (%s h)" % o
                                           for o in s["overtime"]) or "—")],
        [esc(_("Shifts closed by the system")),
         esc(", ".join(s["auto_closed"]) or "—")]])
    acc = req.account
    sent = staffing.day_report_row(req.conn, acc["hotel_id"], day)
    if sent:
        sent_line = _("Sent to the GM %s at %s%s.") % (
            sent["sender"] and _("by %s") % sent["sender"] or
            _("automatically"),
            clock.local_hm(req.conn, acc["hotel_id"], sent["sent_at"]) +
            " " + sent["sent_at"][:10],
            (" · " + _("%d times") % sent["times_sent"])
            if sent["times_sent"] > 1 else "")
    else:
        h = req.conn.execute("SELECT day_report_time FROM hotels WHERE id=?",
                             (acc["hotel_id"],)).fetchone()
        sent_line = _("Not sent yet. It goes to the GM automatically at "
                      "%s (hotel time).") % h["day_report_time"]
    send_btn = ""
    if acc["role"] != "GM":
        send_btn = post_button(acc, "/reports/daily/send", {"date": day},
                               _("Send to the GM now"), "btn gold")
    body = (
        '<form method="get" action="/reports/daily" style="display:flex;gap:'
        '10px;align-items:end">%s<button class="btn" type="submit">%s'
        '</button><a class="btn navy" href="/reports/daily.xlsx?date=%s">%s'
        '</a></form>' % (field(_("Day"), '<input type="date" name="date" '
                                         'value="%s">' % esc(day)),
                         esc(_("Show")), esc(day), esc(_("Download xlsx")))
        + '<div class="mt" style="display:flex;gap:12px;align-items:center;'
        'flex-wrap:wrap"><span class="sub">%s</span>%s</div>' % (
            esc(sent_line), send_btn)
        + '<div class="grid grid-4 mt">%s</div>' % kpi_html +
        '<div class="grid grid-2">%s%s</div>' % (
            card(donut([(_("Ready"), s["done"], "#177a45"),
                        (_("Waiting for a check"), len(s["waiting_check"]),
                         "#b98c2e"),
                        (_("Not ready"), len(s["not_ready"]), "#a8322a")]),
                 _("Rooms today")),
            card(bar_chart(s["per_person"], _("rooms")),
                 _("Rooms per housekeeper"))) + card(lists, _("Details")))
    return req.page(_("Daily summary"), body, active="/reports",
                    subtitle=day)


def act_daily_send(req):
    acc = req.account
    day = services._date(req.f("date") or services.today(req.conn, acc))
    staffing.deliver_day_report(req.conn, acc["hotel_id"], day, sender=acc)
    req.audit("day_report_sent", detail=day)
    raise Redirect("/reports/daily?date=%s" % day,
                   ("ok", _("Daily summary sent to the GM.")))


def daily_xlsx(req):
    day, s = _summary(req)
    rows = [[_("Daily summary"), day], [],
            [_("Rooms to clean"), s["rooms"]], [_("Cleaned"), s["done"]],
            [_("Not ready"), ", ".join(s["not_ready"])],
            [_("Waiting for a check"), ", ".join(s["waiting_check"])],
            [_("DND / service refused"), ", ".join(s["refused"])],
            [_("Guests still in"), s["guests_in"]],
            [_("Checks"), s["checked"]], [_("Sent back"), s["returned"]],
            [_("Repairs closed"), s["tickets_closed"]],
            [_("Repairs open"), s["tickets_open"]],
            [_("Out of order"), ", ".join(s["ooo"])],
            [_("Rooms in service, %"), s["in_service_pct"]],
            [_("Overtime"), ", ".join("%s (%s h)" % o for o in s["overtime"])],
            [_("Shifts closed by the system"), ", ".join(s["auto_closed"])],
            [], [_("Housekeeper"), _("Rooms")]] + \
        [[n, c] for n, c, _col in s["per_person"]]
    return Response(xlsxio.write_rows(rows, "Summary"), 200,
                    "application/vnd.openxmlformats-officedocument."
                    "spreadsheetml.sheet",
                    {"Content-Disposition":
                     'attachment; filename="daily-summary-%s.xlsx"' % day})


def register(app):
    app.add(G, "/staffing", "HOTEL:staffing.approve", page_staffing)
    app.add(P, "/staffing/approve", "HOTEL:staffing.approve", act_approve)
    app.add(G, "/reports/daily", "HOTEL:reports.view", page_daily)
    app.add(P, "/reports/daily/send", "HOTEL:reports.view", act_daily_send)
    app.add(G, "/reports/daily.xlsx", "HOTEL:reports.view", daily_xlsx)
