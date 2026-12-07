"""Web panel (stdlib http.server).

The visual layer is the owner-approved prototype: the stylesheet is
the prototype's own CSS, shipped verbatim in assets/panel.css, and the
page frame uses the prototype's structure and classes (topbar, sidebar
nav, cards, KPI tiles, coloured room tiles).  There is NO role
switcher: the signed-in person's own role decides what exists.

Every request re-resolves the account from the session (auth module),
and every page/action re-checks capabilities and hotel isolation in
the service layer.
"""
import hashlib
import html
import json
import os
import secrets
import urllib.parse
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import auth, db, roles as roles_mod, services, stats as stats_mod
from .i18n import t

ASSETS_DIR = os.path.join(os.path.dirname(__file__), "assets")
_CSS = None


def _css():
    global _CSS
    if _CSS is None:
        with open(os.path.join(ASSETS_DIR, "panel.css"),
                  encoding="utf-8") as fh:
            _CSS = fh.read()
    return _CSS


def esc(value):
    return html.escape("" if value is None else str(value), quote=True)


def _now():
    return datetime.now(timezone.utc)


def _today():
    return _now().date().isoformat()


def _elapsed(started_at):
    if not started_at:
        return ""
    try:
        start = datetime.fromisoformat(started_at)
    except ValueError:
        return ""
    mins = int((_now() - start).total_seconds() // 60)
    return "%dh %02dm" % (mins // 60, mins % 60) if mins >= 60 \
        else "%d min" % mins


STATUS_TILE = {
    "pending": "st-toclean", "in_progress": "st-cleaning",
    "awaiting_check": "st-stayover", "done": "st-ready", "dnd": "st-dnd",
}
STATUS_LABEL = {
    "pending": "To clean", "in_progress": "Cleaning",
    "awaiting_check": "Awaiting check", "done": "Ready", "dnd": "DND",
}

NAV = [
    ("/rooms", "rooms", "rooms.view"),
    ("/day", "day", "day.manage"),
    ("/photos", "photos", "photos.view"),
    ("/history", "history", "stats.view"),
    ("/stats", "statistics", "stats.view"),
    ("/tickets", "tickets", "tickets.view"),
    ("/guest-requests", "guest_requests", "guest_requests.view"),
    ("/supplies", "supplies", "supplies.view"),
    ("/day-log", "day_log", "daylog.view"),
    ("/handover", "handover", "handover.view"),
    ("/room-inspections", "inspections", "inspections.view"),
    ("/reports", "reports", "reports.view"),
    ("/staff", "staff", "staff.view"),
    ("/announcements", "announcements", "announcements.view"),
    ("/lost-found", "lost_found", "lostfound.view"),
    ("/room-stock", "room_stock", "roomstock.manage"),
    ("/settings", "settings", "settings.view"),
    ("/admin/hotels", "hotels", "hotels.manage"),
    ("/admin/tech", "tech", "platform.tech"),
    ("/profile", "profile", "rooms.view"),
]


class Panel:
    def __init__(self, db_path, storage_dir, secret):
        self.db_path = db_path
        self.storage_dir = storage_dir
        self.secret = secret
        os.makedirs(storage_dir, exist_ok=True)

    def conn(self):
        return db.connect(self.db_path)

    def csrf(self, token):
        return hashlib.sha256(
            (token + "|" + self.secret).encode()).hexdigest()[:32]

    # ------------------------------------------------------------ frame
    def layout(self, account, title, body, active=""):
        lang = account["lang"] if account else "en"
        links = []
        if account is not None:
            for path, key, cap in NAV:
                if roles_mod.has_cap(account["role"], cap):
                    cls = "nav-item active" if path == active \
                        else "nav-item"
                    links.append('<a class="%s" href="%s">%s</a>'
                                 % (cls, path, esc(t(lang, key))))
        who = ""
        if account is not None:
            who = (
                '<div class="hotel-chip">%s</div>'
                '<div class="person"><span class="avatar">%s</span>'
                '<span><span class="p-role">%s</span><br>%s</span></div>'
                '<form method="post" action="/logout">'
                '<button class="btn small" type="submit">%s</button>'
                '</form>' % (
                    esc(account["hotel_name"] or "BellmanBoard"),
                    esc((account["full_name"] or "?")[:1]),
                    esc(roles_mod.title(account["role"])),
                    esc(account["full_name"]),
                    esc(t(lang, "sign_out"))))
        return (
            '<!doctype html><html lang="%s"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, '
            'initial-scale=1, viewport-fit=cover">'
            '<title>%s · BellmanBoard</title><style>%s</style></head>'
            '<body><div class="app">'
            '<header class="topbar"><div class="brand">'
            '<span class="monogram">BB</span>'
            '<span><span class="brand-name">BellmanBoard</span><br>'
            '<span class="brand-sub">Hotel operations panel</span></span>'
            '</div><div class="spacer"></div>%s</header>'
            '<div class="shell"><aside class="sidebar">%s</aside>'
            '<main class="main"><section class="view active">'
            '<div class="view-head"><div><h1>%s</h1></div></div>'
            '%s</section></main></div></div></body></html>'
            % (lang, esc(title), _css(), who, "".join(links),
               esc(title), body))

    def login_page(self, error=""):
        err = '<div class="flash err">%s</div>' % esc(error) if error \
            else ""
        body = (
            '<div class="card card-pad" style="max-width:380px;'
            'margin:8vh auto"><div class="brand">'
            '<span class="monogram">BB</span>'
            '<span class="brand-name">BellmanBoard</span></div>'
            '%s<form method="post" action="/login">'
            '<div class="field"><label>Email</label>'
            '<input name="email" type="email" required></div>'
            '<div class="field"><label>Password</label>'
            '<input name="password" type="password" required></div>'
            '<button class="btn gold wide" type="submit">Sign in</button>'
            '</form></div>' % err)
        return ('<!doctype html><html lang="en"><head>'
                '<meta charset="utf-8"><meta name="viewport" '
                'content="width=device-width, initial-scale=1">'
                '<title>Sign in · BellmanBoard</title>'
                '<style>%s</style></head><body>%s</body></html>'
                % (_css(), body))

    # ------------------------------------------------------------ rooms
    def page_rooms(self, conn, account, query):
        date = query.get("date", [_today()])[0]
        if roles_mod.has_cap(account["role"], "day.manage"):
            services.build_day(conn, account, date)
        rows = services.day_board(conn, account, date)
        sees_time = roles_mod.sees_timers(account["role"])
        b_filter = query.get("b", [""])[0]
        s_filter = query.get("s", [""])[0]
        counts = {}
        for r in rows:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        tone = {"done": "green", "awaiting_check": "violet",
                "in_progress": "blue", "pending": "amber",
                "dnd": "gray"}
        caption = {"done": "Ready for guests",
                   "awaiting_check": "Waiting for a manager check",
                   "in_progress": "In progress",
                   "pending": "Not started yet", "dnd": "Do not disturb"}
        tiles = [
            '<div class="card status-tile"><div class="l">Rooms on '
            'today’s list</div><div class="n">%d</div>'
            '<div class="d">All buildings</div></div>' % len(rows)]
        for status in ("done", "in_progress", "pending",
                       "awaiting_check", "dnd"):
            if counts.get(status):
                tiles.append(
                    '<div class="card status-tile %s"><div class="l">'
                    '%s</div><div class="n">%d</div><div class="d">%s'
                    '</div></div>'
                    % (tone[status], STATUS_LABEL[status].upper(),
                       counts[status], caption[status]))
        if roles_mod.has_cap(account["role"], "tickets.view"):
            open_t = len([x for x in services.list_tickets(
                conn, account) if x["status"] != "closed"])
            tiles.append(
                '<div class="card status-tile gray"><div class="l">'
                'Open tickets</div><div class="n">%d</div>'
                '<div class="d">Maintenance requests</div></div>'
                % open_t)
        buildings = sorted({(r["building"], r["floor"]) for r in rows})
        chips = ['<a class="pill%s" href="/rooms?date=%s">All rooms'
                 '</a>' % (" on" if not b_filter else "", date)]
        for b, f in buildings:
            label = "%s — Floor %s" % (b or "Main", f or "1")
            chips.append(
                '<a class="pill%s" href="/rooms?date=%s&b=%s">%s</a>'
                % (" on" if b_filter == b else "", date,
                   esc(urllib.parse.quote(b)), esc(label)))
        status_chips = ['<a class="pill%s" href="/rooms?date=%s%s">'
                        'All statuses</a>'
                        % (" on" if not s_filter else "", date,
                           ("&b=" + esc(urllib.parse.quote(b_filter)))
                           if b_filter else "")]
        for status in ("done", "in_progress", "pending",
                       "awaiting_check", "dnd"):
            status_chips.append(
                '<a class="pill%s" href="/rooms?date=%s&s=%s%s">%s</a>'
                % (" on" if s_filter == status else "", date, status,
                   ("&b=" + esc(urllib.parse.quote(b_filter)))
                   if b_filter else "", STATUS_LABEL[status]))
        groups = {}
        for r in rows:
            if b_filter and r["building"] != b_filter:
                continue
            if s_filter and r["status"] != s_filter:
                continue
            groups.setdefault((r["building"], r["floor"]),
                              []).append(r)
        sections = []
        for (b, f), group in sorted(groups.items()):
            tiles_html = []
            for r in group:
                timer = ""
                if sees_time and r["status"] == "in_progress":
                    timer = " · ⏱ " + esc(_elapsed(r["started_at"]))
                bottom = esc(r["assignee_name"] or "Unassigned")
                if r["status"] == "done" and r["checker_name"]:
                    bottom = "Checked by %s" % esc(r["checker_name"])
                tiles_html.append(
                    '<div class="card room %s"><div class="rn">%s'
                    '</div><div class="rs"><span class="dot"></span>'
                    '%s%s</div><div class="rb">%s</div></div>'
                    % (STATUS_TILE[r["status"]], esc(r["number"]),
                       STATUS_LABEL[r["status"]], timer, bottom))
            sections.append(
                '<div class="side-label mt">%s — Floor %s</div>'
                '<div class="room-grid">%s</div>'
                % (esc(b or "Main"), esc(f or "1"),
                   "".join(tiles_html)))
        # management table: assignments and clean actions
        staff = []
        if roles_mod.has_cap(account["role"], "day.manage"):
            staff = [a for a in services.hotel_staff(conn, account)
                     if a["role"] == "HOUSEKEEPER" and a["active"]]
        manage_rows = []
        for r in rows:
            actions = []
            if r["assignee_id"] == account["id"] or \
                    roles_mod.has_cap(account["role"], "day.manage"):
                if r["status"] == "pending":
                    actions.append(self._post_btn(
                        "/rooms/start", account,
                        {"day_room_id": r["id"]}, "Start"))
                if r["status"] == "in_progress":
                    actions.append(self._post_btn(
                        "/rooms/finish", account,
                        {"day_room_id": r["id"]}, "Finish"))
            if roles_mod.has_cap(account["role"],
                                 "inspections.perform") \
                    and r["status"] == "awaiting_check":
                actions.append(self._post_btn(
                    "/rooms/check", account, {"day_room_id": r["id"]},
                    "Check"))
            assign = ""
            if staff:
                opts = "".join(
                    '<option value="%d"%s>%s</option>'
                    % (a["id"],
                       " selected" if a["id"] == r["assignee_id"]
                       else "", esc(a["full_name"])) for a in staff)
                assign = (
                    '<form method="post" action="/rooms/assign">'
                    '%s<input type="hidden" name="day_room_id" '
                    'value="%d"><select name="assignee_id" '
                    'style="max-width:170px">%s</select>'
                    '<button class="btn small" type="submit">Assign'
                    '</button></form>'
                    % (self._csrf_field(account), r["id"], opts))
            if actions or assign:
                manage_rows.append(
                    '<tr><td class="num">%s</td><td>%s</td><td>%s'
                    '</td><td>%s</td><td>%s</td></tr>'
                    % (esc(r["number"]), esc(STATUS_LABEL[r["status"]]),
                       esc(r["assignee_name"] or "—"),
                       "".join(actions), assign))
        manage = ""
        if manage_rows:
            manage = (
                '<div class="card mt"><table><thead><tr><th>Room</th>'
                '<th>Status</th><th>Assigned to</th><th>Cleaning</th>'
                '<th>Assign</th></tr></thead><tbody>%s</tbody>'
                '</table></div>' % "".join(manage_rows))
        date_form = (
            '<form method="get" action="/rooms" class="card card-pad" '
            'style="max-width:340px"><div class="field"><label>Date'
            '</label><input type="date" name="date" value="%s"></div>'
            '<button class="btn navy" type="submit">Show</button>'
            '</form>' % esc(date))
        return (date_form
                + '<div class="grid grid-4 mt">%s</div>'
                '<div class="mt">%s</div><div class="mt">%s</div>'
                % ("".join(tiles), " ".join(chips),
                   " ".join(status_chips))
                + "".join(sections) + manage)

    def _csrf_field(self, account):
        return '<input type="hidden" name="csrf" value="%s">' % \
            esc(account["_csrf"])

    def _post_btn(self, action, account, fields, label, cls="btn small"):
        inputs = "".join(
            '<input type="hidden" name="%s" value="%s">'
            % (esc(k), esc(v)) for k, v in fields.items())
        return ('<form method="post" action="%s">%s%s'
                '<button class="%s" type="submit">%s</button></form>'
                % (action, self._csrf_field(account), inputs, cls,
                   esc(label)))

    # ------------------------------------------------------------ stats
    def page_stats(self, conn, account, query):
        today = _today()
        date_from = query.get("from", [(datetime.now(timezone.utc)
                                        - timedelta(days=29))
                                       .date().isoformat()])[0]
        date_to = query.get("to", [today])[0]
        if date_from > date_to:
            return '<div class="flash err">The start date is after the ' \
                   'end date — pick the range again.</div>'
        values = stats_mod.metric_values(
            conn, account["hotel_id"], date_from, date_to)
        people = stats_mod.per_person(
            conn, account["hotel_id"], date_from, date_to)
        team = stats_mod.team_productivity(
            conn, account["hotel_id"], date_from, date_to)
        kpis = [
            ("Cleans", values["cleans_total"], "in the period"),
            ("Average clean", "%s min" % values["avg_clean_minutes"],
             "per finished clean"),
            ("Within standard", "%s%%" % values["within_standard_pct"],
             "Cleans finished within the hotel time standard · "
             "Over standard: %s" % values["over_standard"]),
            ("Tickets closed", values["tickets_closed"],
             "of %s opened in the period"
             % (values["tickets_open"] + values["tickets_closed"])),
            ("Laundry", "%s h" % round(values["laundry_minutes"] / 60, 1),
             "%s loads" % values["laundry_loads"]),
            ("Public areas", "%s h"
             % round(values["public_area_minutes"] / 60, 1),
             "cleaning time"),
        ]
        kpi_html = "".join(
            '<div class="card kpi"><div class="k-label">%s</div>'
            '<div class="k-value">%s</div><div class="k-note">%s'
            '</div></div>' % (esc(a), esc(b), esc(c))
            for a, b, c in kpis)
        # team productivity: SVG line of rooms per hour
        chart = ""
        if team:
            w, h, pad = 720, 180, 28
            peak = max([d["rooms_per_hour"] for d in team] + [1])
            pts = []
            for i, d in enumerate(team):
                x = pad + (w - 2 * pad) * (i / max(1, len(team) - 1)
                                           if len(team) > 1 else 0.5)
                y = h - pad - (h - 2 * pad) * d["rooms_per_hour"] / peak
                pts.append("%.1f,%.1f" % (x, y))
            chart = (
                '<div class="card chart-wrap mt"><h3>Team productivity'
                '</h3><div class="sub">Rooms per hour · team</div>'
                '<svg viewBox="0 0 %d %d" class="chart-fig">'
                '<polyline fill="none" stroke="#2f5aa8" '
                'stroke-width="2" points="%s"/></svg></div>'
                % (w, h, " ".join(pts)))
        bars = []
        peak = max([p["cleans"] for p in people] + [1])
        for p in people:
            width = int(100 * p["cleans"] / peak)
            bars.append(
                '<div class="person"><span class="dot" '
                'style="background:%s"></span><span class="w-t">%s</span>'
                '<span class="bar" style="display:inline-block;'
                'height:12px;width:%d%%;background:%s"></span>'
                '<span class="num">%d cleans · %.1f h · laundry %.1f h · '
                'areas %.1f h</span></div>'
                % (esc(p["color"]), esc(p["name"]), width,
                   esc(p["color"]), p["cleans"], p["minutes"] / 60,
                   p["laundry_minutes"] / 60, p["area_minutes"] / 60))
        # Donut: cleans by kind (check-out vs stayover), prototype
        # composition — big cards, donut, line, bars.
        donut = ""
        total_kinds = values["cleans_checkout"] + \
            values["cleans_stayover"]
        if total_kinds:
            import math
            frac = values["cleans_checkout"] / total_kinds
            r, c = 52, 70
            circ = 2 * math.pi * r
            donut = (
                f'<div class="card chart-wrap mt"><h3>Cleans by type'
                f'</h3><svg viewBox="0 0 140 140" class="chart-fig">'
                f'<circle cx="{c}" cy="{c}" r="{r}" fill="none" '
                f'stroke="#e7ecf3" stroke-width="18"/>'
                f'<circle cx="{c}" cy="{c}" r="{r}" fill="none" '
                f'stroke="#2f5aa8" stroke-width="18" '
                f'stroke-dasharray="{frac * circ:.1f} {circ:.1f}" '
                f'transform="rotate(-90 {c} {c})"/>'
                f'<text x="{c}" y="{c + 5}" text-anchor="middle" '
                f'class="chart-total">{total_kinds}</text></svg>'
                f'<div class="sub">Check-out '
                f'{values["cleans_checkout"]} · Stayover '
                f'{values["cleans_stayover"]}</div></div>')
        form = (
            '<form method="get" action="/stats" class="card card-pad">'
            '<div class="field"><label>From</label>'
            '<input type="date" name="from" value="%s"></div>'
            '<div class="field"><label>To</label>'
            '<input type="date" name="to" value="%s"></div>'
            '<button class="btn navy" type="submit">Apply</button>'
            '</form>' % (esc(date_from), esc(date_to)))
        return (form + '<div class="sub mt">Period: %s — %s</div>'
                '<div class="grid grid-3 mt">%s</div>'
                '<div class="grid grid-2">%s%s</div>'
                '<div class="card card-pad mt"><h3>Per employee</h3>'
                '%s</div>'
                % (esc(date_from), esc(date_to), kpi_html, chart,
                   donut,
                   "".join(bars) or '<div class="empty-note">No '
                   'cleaning work in this period.</div>'))

    # ---------------------------------------------------------- tickets
    def page_tickets(self, conn, account):
        rows = services.list_tickets(conn, account)
        can_manage = roles_mod.has_cap(account["role"], "tickets.manage")
        staff = services.hotel_staff(conn, account) \
            if roles_mod.has_cap(account["role"], "staff.view") else []
        techs = [a for a in staff if a["role"] == "MAINTENANCE"]
        cards = []
        urg_cls = {"urgent": "red", "normal": "amber", "low": "gray"}
        for r in rows:
            actions = []
            if can_manage and techs:
                opts = "".join(
                    '<option value="%d">%s</option>'
                    % (a["id"], esc(a["full_name"])) for a in techs)
                actions.append(
                    '<form method="post" action="/tickets/assign">'
                    '%s<input type="hidden" name="ticket_id" value="%d">'
                    '<select name="assignee_id">%s</select>'
                    '<button class="btn small" type="submit">Assign'
                    '</button></form>'
                    % (self._csrf_field(account), r["id"], opts))
            if r["status"] == "open" and (
                    r["assignee_id"] == account["id"] or can_manage):
                actions.append(self._post_btn(
                    "/tickets/start", account, {"ticket_id": r["id"]},
                    "Start"))
            if r["status"] in ("open", "in_progress") and (
                    r["assignee_id"] == account["id"] or can_manage):
                actions.append(self._post_btn(
                    "/tickets/close", account, {"ticket_id": r["id"]},
                    "Close", "btn small navy"))
            if can_manage:
                actions.append(self._post_btn(
                    "/tickets/delete", account, {"ticket_id": r["id"]},
                    "Delete", "btn small danger"))
            cards.append(
                '<div class="card card-pad mt"><span class="pill %s">%s'
                '</span> <strong>%s</strong> <span class="sub">room %s · '
                'by %s · assigned to %s · %s</span>'
                '<div>%s</div><div class="q-actions">%s</div></div>'
                % (urg_cls.get(r["urgency"], "gray"), esc(r["urgency"]),
                   esc(r["title"]), esc(r["room_number"] or "—"),
                   esc(r["creator_name"]),
                   esc(r["assignee_name"] or "nobody"),
                   esc(r["status"]), esc(r["details"]),
                   "".join(actions)))
        create = ""
        if roles_mod.has_cap(account["role"], "tickets.create"):
            rooms = services.list_rooms(conn, account)
            opts = "".join('<option value="%d">%s</option>'
                           % (r["id"], esc(r["number"])) for r in rooms)
            create = (
                '<form method="post" action="/tickets/create" '
                'class="card card-pad mt">%s'
                '<div class="field"><label>Title</label>'
                '<input name="title" required></div>'
                '<div class="field"><label>Details</label>'
                '<input name="details"></div>'
                '<div class="field"><label>Room</label>'
                '<select name="room_id">%s</select></div>'
                '<div class="field"><label>Urgency</label>'
                '<select name="urgency"><option>low</option>'
                '<option selected>normal</option><option>urgent'
                '</option></select></div>'
                '<button class="btn gold" type="submit">Create ticket'
                '</button></form>'
                % (self._csrf_field(account), opts))
        return "".join(cards) + create or \
            '<div class="empty-note">No tickets.</div>'

    # ---------------------------------------------------- guest requests
    def page_guest_requests(self, conn, account):
        rows = services.list_guest_requests(conn, account)
        can_manage = roles_mod.has_cap(
            account["role"], "guest_requests.manage")
        cards = []
        for r in rows:
            actions = []
            if can_manage and r["status"] != "done":
                actions.append(self._post_btn(
                    "/guest-requests/done", account,
                    {"request_id": r["id"]}, "Done", "btn small navy"))
                actions.append(self._post_btn(
                    "/guest-requests/delete", account,
                    {"request_id": r["id"]}, "Delete",
                    "btn small danger"))
            cards.append(
                '<div class="card card-pad mt"><strong>%s</strong> '
                '<span class="sub">room %s · by %s · %s</span>'
                '<div class="q-actions">%s</div></div>'
                % (esc(r["text"]), esc(r["room_number"] or "—"),
                   esc(r["creator_name"]), esc(r["status"]),
                   "".join(actions)))
        create = ""
        if roles_mod.has_cap(account["role"], "guest_requests.create"):
            create = (
                '<form method="post" action="/guest-requests/create" '
                'class="card card-pad mt">%s'
                '<div class="field"><label>Request</label>'
                '<input name="text" required></div>'
                '<button class="btn gold" type="submit">Add request'
                '</button></form>' % self._csrf_field(account))
        return "".join(cards) + create or \
            '<div class="empty-note">No guest requests.</div>'

    # --------------------------------------------------------- supplies
    def page_supplies(self, conn, account):
        can_manage = roles_mod.has_cap(account["role"], "supplies.manage")
        items = services.list_supplies(
            conn, account, include_inactive=can_manage)
        groups = {}
        for it in items:
            key = (it["category_name"] or "No category",
                   it["subcategory_name"] or "")
            groups.setdefault(key, []).append(it)
        out = []
        for (cat, sub), group in groups.items():
            out.append('<div class="side-label mt">%s%s</div>'
                       % (esc(cat), (" · " + esc(sub)) if sub else ""))
            for it in group:
                state = "" if it["active"] else \
                    ' <span class="pill gray">inactive</span>'
                actions = ""
                if can_manage:
                    toggle = "Deactivate" if it["active"] else "Activate"
                    actions = (
                        '<span class="q-actions">%s%s</span>' % (
                            self._post_btn(
                                "/supplies/toggle", account,
                                {"item_id": it["id"],
                                 "active": "0" if it["active"] else "1"},
                                toggle),
                            ""))
                out.append(
                    '<div class="card card-pad"><strong>%s</strong>%s '
                    '<span class="sub">unit: %s · par: %s</span>%s</div>'
                    % (esc(it["name"]), state, esc(it["unit"]),
                       it["par_level"], actions))
        forms = ""
        if can_manage:
            cats = conn.execute(
                "SELECT * FROM supply_categories WHERE hotel_id=? "
                "ORDER BY name", (account["hotel_id"],)).fetchall()
            subs = conn.execute(
                "SELECT * FROM supply_subcategories WHERE hotel_id=? "
                "ORDER BY name", (account["hotel_id"],)).fetchall()
            cat_opts = "".join('<option value="%d">%s</option>'
                               % (c["id"], esc(c["name"])) for c in cats)
            sub_opts = "".join('<option value="%d">%s</option>'
                               % (s["id"], esc(s["name"])) for s in subs)
            forms = (
                '<div class="grid grid-2 mt">'
                '<form method="post" action="/supplies/category" '
                'class="card card-pad">%s<div class="field"><label>'
                'New category</label><input name="name" required></div>'
                '<button class="btn navy" type="submit">Add category'
                '</button></form>'
                '<form method="post" action="/supplies/subcategory" '
                'class="card card-pad">%s<div class="field"><label>'
                'Category</label><select name="category_id">%s</select>'
                '</div><div class="field"><label>New subcategory</label>'
                '<input name="name" required></div>'
                '<button class="btn navy" type="submit">Add subcategory'
                '</button></form></div>'
                '<form method="post" action="/supplies/item" '
                'class="card card-pad mt">%s'
                '<div class="field"><label>Item name</label>'
                '<input name="name" required></div>'
                '<div class="field"><label>Unit</label>'
                '<input name="unit" value="pcs"></div>'
                '<div class="field"><label>Par level</label>'
                '<input name="par_level" type="number" value="0"></div>'
                '<div class="field"><label>Category</label>'
                '<select name="category_id"><option value="">—</option>'
                '%s</select></div>'
                '<div class="field"><label>Subcategory</label>'
                '<select name="subcategory_id"><option value="">—'
                '</option>%s</select></div>'
                '<button class="btn gold" type="submit">Add item</button>'
                '</form>'
                % (self._csrf_field(account), self._csrf_field(account),
                   cat_opts, self._csrf_field(account), cat_opts,
                   sub_opts))
        return "".join(out) + forms

    # ---------------------------------------------------------- day log
    def page_day_log(self, conn, account, query):
        date = query.get("date", [_today()])[0]
        person = query.get("person", [""])[0]
        t_from = query.get("from", [""])[0]
        t_to = query.get("to", [""])[0]
        rows = services.day_log(
            conn, account, date,
            person_id=int(person) if person else None,
            time_from=t_from or None, time_to=t_to or None)
        staff = services.hotel_staff(conn, account) \
            if roles_mod.has_cap(account["role"], "staff.view") else []
        opts = '<option value="">Everyone</option>' + "".join(
            '<option value="%d"%s>%s</option>'
            % (a["id"], " selected" if str(a["id"]) == person else "",
               esc(a["full_name"])) for a in staff)
        form = (
            '<form method="get" action="/day-log" class="card card-pad">'
            '<div class="field"><label>Date</label>'
            '<input type="date" name="date" value="%s"></div>'
            '<div class="field"><label>Person</label>'
            '<select name="person">%s</select></div>'
            '<div class="field"><label>Time from</label>'
            '<input type="time" name="from" value="%s"></div>'
            '<div class="field"><label>Time to</label>'
            '<input type="time" name="to" value="%s"></div>'
            '<button class="btn navy" type="submit">Filter</button> '
            '<a class="btn" href="/day-log">Reset</a></form>'
            % (esc(date), opts, esc(t_from), esc(t_to)))
        lines = "".join(
            '<div class="log-line"><span class="mono">%s</span> %s '
            '(<span class="sub">%s</span>) — %s %s <span class="sub">'
            '%s</span></div>'
            % (esc((r["started_at"] or "")[11:16]),
               esc(r["actor_name"]),
               esc(roles_mod.title(r["actor_role"])), esc(r["action"]),
               esc(r["room_number"]), esc(r["details"]))
            for r in rows)
        return form + ('<div class="card card-pad mt">%s</div>' % lines
                       if lines else
                       '<div class="empty-note mt">Nothing found.</div>')

    # ---------------------------------------------------------- handover
    def page_handover(self, conn, account, query):
        date = query.get("date", [_today()])[0]
        board = services.day_board(conn, account, date)
        counts = {}
        for r in board:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        summary = "".join(
            '<div class="card status-tile %s"><div class="n">%d'
            '</div><div class="l">%s</div></div>'
            % (STATUS_TILE[s], n, STATUS_LABEL[s])
            for s, n in sorted(counts.items()))
        missed = services.missed_spot_checks(conn, account, date)
        missed_html = "".join(
            '<div class="log-line">Missed inspection — room %s '
            '(task %s)</div>' % (esc(m["room_number"] or "—"),
                                 esc(m["trigger_at"][11:16]))
            for m in missed)
        open_tickets = [x for x in services.list_tickets(conn, account)
                        if x["status"] != "closed"] \
            if roles_mod.has_cap(account["role"], "tickets.view") else []
        comments = services.handover_comments(conn, account, date)
        comments_html = "".join(
            '<div class="log-line"><strong>%s</strong> '
            '<span class="sub">%s · %s</span><br>%s</div>'
            % (esc(c["author_name"]),
               esc(roles_mod.title(c["author_role"])),
               esc(c["created_at"][11:16]), esc(c["text"]))
            for c in comments)
        form = ""
        if roles_mod.has_cap(account["role"], "handover.comment"):
            form = (
                '<form method="post" action="/handover/comment" '
                'class="card card-pad mt">%s'
                '<input type="hidden" name="date" value="%s">'
                '<div class="field"><label>Add a comment for the next '
                'shift</label><input name="text" required></div>'
                '<button class="btn gold" type="submit">Add comment'
                '</button></form>'
                % (self._csrf_field(account), esc(date)))
        return ('<div class="grid grid-6">%s</div>'
                '<div class="card card-pad mt"><h3>Open tickets: %d</h3>'
                '%s</div>'
                '<div class="card card-pad mt"><h3>Shift comments</h3>'
                '%s</div>%s'
                % (summary, len(open_tickets),
                   missed_html or '<div class="sub">No missed '
                   'inspections.</div>',
                   comments_html or '<div class="sub">No comments '
                   'yet.</div>', form))

    # ------------------------------------------------------- inspections
    def page_inspections(self, conn, account, query):
        date = query.get("date", [_today()])[0]
        if date == _today():
            hotel = conn.execute("SELECT * FROM hotels WHERE id=?",
                                 (account["hotel_id"],)).fetchone()
            services.run_spot_check_triggers(conn, hotel["id"])
        tasks = services.list_spot_checks(conn, account, date)
        can_do = roles_mod.has_cap(account["role"], "inspections.perform")
        cards = []
        for task in tasks:
            photo = ""
            if task["photo_id"]:
                photo = '<span class="pill green">photo attached</span>'
            form = ""
            if can_do and task["status"] == "pending" \
                    and task["room_id"]:
                form = (
                    '<form method="post" enctype="multipart/form-data" '
                    'action="/room-inspections/complete">%s'
                    '<input type="hidden" name="task_id" value="%d">'
                    '<input type="file" name="photo" required>'
                    '<button class="btn small navy" type="submit">'
                    'Complete with photo</button></form>'
                    % (self._csrf_field(account), task["id"]))
            cards.append(
                '<div class="card card-pad mt"><strong>Room %s</strong> '
                '<span class="sub">task at %s · assigned to %s · %s</span>'
                ' %s%s</div>'
                % (esc(task["room_number"] or "—"),
                   esc(task["trigger_at"][11:16]),
                   esc(task["assignee_name"] or "nobody"),
                   esc(task["status"]), photo, form))
        checked = [r for r in services.day_board(conn, account, date)
                   if r["status"] == "done"]
        evidence = "".join(
            '<div class="log-line">Room %s — accepted by %s at %s</div>'
            % (esc(r["number"]), esc(r["checker_name"] or "—"),
               esc((r["checked_at"] or "")[11:16])) for r in checked)
        return ("".join(cards)
                or '<div class="empty-note">No inspection tasks for '
                   'this day yet.</div>') + \
            '<div class="card card-pad mt"><h3>Accepted rooms</h3>%s' \
            '</div>' % (evidence or '<div class="sub">None yet.</div>')

    # ----------------------------------------------------------- reports
    def page_reports(self, conn, account):
        templates = services.visible_templates(conn, account)
        can_manage = roles_mod.has_cap(
            account["role"], "reports.manage_templates")
        out = []
        for tpl in templates:
            out.append(
                '<div class="card card-pad mt"><strong>%s</strong> '
                '<span class="sub">fields: %s</span>'
                '<form method="post" action="/reports/generate">%s'
                '<input type="hidden" name="template_id" value="%d">'
                '<div class="field"><label>From</label>'
                '<input type="date" name="from" required></div>'
                '<div class="field"><label>To</label>'
                '<input type="date" name="to" required></div>'
                '<button class="btn small navy" type="submit">Generate'
                '</button></form></div>'
                % (esc(tpl["name"]),
                   esc(", ".join(json.loads(tpl["fields"]))),
                   self._csrf_field(account), tpl["id"]))
            if can_manage:
                enabled = services.hotel_enabled_roles(
                    conn, account["hotel_id"])
                opts = "".join('<option>%s</option>' % esc(r)
                               for r in enabled)
                out.append(
                    '<form method="post" action="/reports/assign">%s'
                    '<input type="hidden" name="template_id" value="%d">'
                    '<select name="role">%s</select>'
                    '<button class="btn small" type="submit">Assign to '
                    'role</button></form>'
                    % (self._csrf_field(account), tpl["id"], opts))
        if can_manage:
            out.append(
                '<form method="post" enctype="multipart/form-data" '
                'action="/reports/upload" class="card card-pad mt">%s'
                '<div class="field"><label>Template name</label>'
                '<input name="name" required></div>'
                '<div class="field"><label>Sample report file (the '
                'system learns its fields)</label>'
                '<input type="file" name="sample"></div>'
                '<div class="field"><label>…or paste the sample text'
                '</label><input name="sample_text"></div>'
                '<button class="btn gold" type="submit">Teach '
                'template</button></form>' % self._csrf_field(account))
        runs = conn.execute(
            "SELECT rr.*, t.name AS template_name, a.full_name AS "
            "author FROM report_runs rr JOIN report_templates t "
            "ON t.id = rr.template_id JOIN accounts a "
            "ON a.id = rr.generated_by WHERE rr.hotel_id=? "
            "ORDER BY rr.created_at DESC LIMIT 20",
            (account["hotel_id"],)).fetchall()
        files = "".join(
            '<div class="log-line"><strong>%s</strong> · %s to %s · by '
            '%s<pre>%s</pre></div>'
            % (esc(r["template_name"]), esc(r["period_from"]),
               esc(r["period_to"]), esc(r["author"]), esc(r["body"]))
            for r in runs)
        out.append('<div class="card card-pad mt"><h3>Generated files'
                   '</h3>%s</div>'
                   % (files or '<div class="sub">None yet.</div>'))
        return "".join(out)

    # ------------------------------------------------------------- staff
    def page_staff(self, conn, account):
        staff = services.hotel_staff(conn, account)
        can_manage = roles_mod.has_cap(account["role"], "staff.manage")
        rows = []
        for a in staff:
            actions = ""
            if can_manage and a["id"] != account["id"]:
                enabled = services.hotel_enabled_roles(
                    conn, account["hotel_id"])
                opts = "".join(
                    '<option value="%s"%s>%s</option>'
                    % (esc(r), " selected" if r == a["role"] else "",
                       esc(roles_mod.title(r))) for r in enabled)
                actions = (
                    '<form method="post" action="/staff/role">%s'
                    '<input type="hidden" name="account_id" value="%d">'
                    '<select name="role">%s</select>'
                    '<button class="btn small" type="submit">Set role'
                    '</button></form>%s'
                    % (self._csrf_field(account), a["id"], opts,
                       self._post_btn(
                           "/staff/toggle", account,
                           {"account_id": a["id"],
                            "active": "0" if a["active"] else "1"},
                           "Deactivate" if a["active"] else "Activate",
                           "btn small danger" if a["active"]
                           else "btn small")))
            rows.append(
                '<div class="card card-pad mt"><span class="dot" '
                'style="background:%s"></span><strong>%s</strong> '
                '<span class="sub">%s · %s%s</span>%s</div>'
                % (esc(a["color"]), esc(a["full_name"]),
                   esc(roles_mod.title(a["role"])), esc(a["email"]),
                   "" if a["active"] else " · inactive", actions))
        create = ""
        if can_manage:
            enabled = services.hotel_enabled_roles(
                conn, account["hotel_id"])
            opts = "".join('<option value="%s">%s</option>'
                           % (esc(r), esc(roles_mod.title(r)))
                           for r in enabled)
            create = (
                '<form method="post" action="/staff/create" '
                'class="card card-pad mt">%s'
                '<div class="field"><label>Full name</label>'
                '<input name="full_name" required></div>'
                '<div class="field"><label>Email (login)</label>'
                '<input name="email" type="email" required></div>'
                '<div class="field"><label>Password</label>'
                '<input name="password" type="password" required></div>'
                '<div class="field"><label>Role</label>'
                '<select name="role">%s</select></div>'
                '<button class="btn gold" type="submit">Create account'
                '</button></form>' % (self._csrf_field(account), opts))
        return "".join(rows) + create

    # ---------------------------------------------------------- settings
    def page_settings(self, conn, account):
        hotel = conn.execute("SELECT * FROM hotels WHERE id=?",
                             (account["hotel_id"],)).fetchone()
        standards = services.list_standards(conn, account)
        std_rows = "".join(
            '<div class="log-line">%s — %s min (%s)</div>'
            % (esc(s["name"]), s["minutes"], esc(s["kind"]))
            for s in standards)
        can_manage = roles_mod.has_cap(account["role"],
                                       "settings.manage")
        forms = ""
        if can_manage:
            forms = (
                '<form method="post" action="/settings/hotel" '
                'class="card card-pad mt">%s'
                '<div class="field"><label>Random inspections per day'
                '</label><input name="spot_checks_per_day" '
                'type="number" value="%d"></div>'
                '<div class="field"><label>Manual day upload</label>'
                '<select name="manual_day_upload">'
                '<option value="0"%s>Off</option>'
                '<option value="1"%s>On</option></select></div>'
                '<button class="btn navy" type="submit">Save</button>'
                '</form>'
                '<form method="post" action="/settings/standard" '
                'class="card card-pad mt">%s'
                '<div class="field"><label>Standard name</label>'
                '<input name="name" required></div>'
                '<div class="field"><label>Minutes</label>'
                '<input name="minutes" type="number" required></div>'
                '<div class="field"><label>Kind</label>'
                '<select name="kind"><option>checkout</option>'
                '<option>stayover</option></select></div>'
                '<button class="btn gold" type="submit">Add standard'
                '</button></form>'
                % (self._csrf_field(account),
                   hotel["spot_checks_per_day"],
                   " selected" if not hotel["manual_day_upload"] else "",
                   " selected" if hotel["manual_day_upload"] else "",
                   self._csrf_field(account)))
        return ('<div class="card card-pad"><h3>%s</h3>'
                '<div class="sub">Random inspections per day: %d · '
                'Manual day upload: %s</div></div>'
                '<div class="card card-pad mt"><h3>Hotel standards</h3>'
                '%s</div>%s'
                % (esc(hotel["name"]), hotel["spot_checks_per_day"],
                   "on" if hotel["manual_day_upload"] else "off",
                   std_rows or '<div class="sub">No standards yet.'
                   '</div>', forms))

    # -------------------------------------------------------- room stock
    def page_room_stock(self, conn, account):
        rooms = services.list_rooms(conn, account)
        rows = "".join(
            '<div class="log-line">%s · %s · floor %s %s %s</div>'
            % (esc(r["number"]), esc(r["building"]), esc(r["floor"]),
               '<span class="pill red">out of service</span>'
               if r["out_of_order"] else "",
               self._post_btn(
                   "/room-stock/toggle", account,
                   {"room_id": r["id"],
                    "flag": "0" if r["out_of_order"] else "1"},
                   "Return to service" if r["out_of_order"]
                   else "Take out of service", "btn small"))
            for r in rooms)
        forms = (
            '<div class="grid grid-2 mt">'
            '<form method="post" action="/room-stock/add" '
            'class="card card-pad">%s<div class="field"><label>Room '
            'number</label><input name="number" required></div>'
            '<div class="field"><label>Building</label>'
            '<input name="building"></div>'
            '<div class="field"><label>Floor</label>'
            '<input name="floor"></div>'
            '<button class="btn navy" type="submit">Add room</button>'
            '</form>'
            '<form method="post" action="/room-stock/range" '
            'class="card card-pad">%s<div class="field"><label>Prefix'
            '</label><input name="prefix"></div>'
            '<div class="field"><label>From</label>'
            '<input name="first" type="number" required></div>'
            '<div class="field"><label>To</label>'
            '<input name="last" type="number" required></div>'
            '<div class="field"><label>Building</label>'
            '<input name="building"></div>'
            '<div class="field"><label>Floor</label>'
            '<input name="floor"></div>'
            '<button class="btn navy" type="submit">Add range</button>'
            '</form></div>'
            % (self._csrf_field(account), self._csrf_field(account)))
        return '<div class="card card-pad">%s</div>%s' % (
            rows or '<div class="sub">No rooms yet.</div>', forms)

    # ------------------------------------------------------ announcements
    def page_announcements(self, conn, account):
        rows = services.list_announcements(conn, account)
        items = "".join(
            '<div class="card card-pad mt"><strong>%s</strong> '
            '<span class="sub">%s</span><div>%s</div></div>'
            % (esc(r["author_name"]), esc(r["created_at"][:16]),
               esc(r["text"])) for r in rows)
        form = ""
        if roles_mod.has_cap(account["role"], "announcements.create"):
            form = ('<form method="post" action="/announcements/create" '
                    'class="card card-pad mt">%s'
                    '<div class="field"><label>Announcement</label>'
                    '<input name="text" required></div>'
                    '<button class="btn gold" type="submit">Publish'
                    '</button></form>' % self._csrf_field(account))
        return items + form

    def page_lost_found(self, conn, account):
        rows = services.list_lost_found(conn, account)
        items = "".join(
            '<div class="log-line">%s — room %s · %s</div>'
            % (esc(r["description"]), esc(r["room_number"] or "—"),
               esc(r["status"])) for r in rows)
        form = ""
        if roles_mod.has_cap(account["role"], "lostfound.manage"):
            form = ('<form method="post" action="/lost-found/create" '
                    'class="card card-pad mt">%s'
                    '<div class="field"><label>Description</label>'
                    '<input name="description" required></div>'
                    '<button class="btn gold" type="submit">Add</button>'
                    '</form>' % self._csrf_field(account))
        return '<div class="card card-pad">%s</div>%s' % (
            items or '<div class="sub">Nothing stored.</div>', form)

    # ---------------------------------------------------- day / photos
    def page_day(self, conn, account, query):
        date = query.get("date", [_today()])[0]
        built = services.build_day(conn, account, date)
        board = services.day_board(conn, account, date)
        hotel = conn.execute("SELECT * FROM hotels WHERE id=?",
                             (account["hotel_id"],)).fetchone()
        unassigned = sum(1 for r in board if not r["assignee_id"])
        return (
            '<div class="card card-pad"><h3>Day %s</h3>'
            '<div class="sub">%d rooms on the board · %d unassigned · '
            'Manual day upload: %s (hotel setting, owner-controlled)'
            '</div>'
            '<form method="get" action="/day">'
            '<div class="field"><label>Date</label>'
            '<input type="date" name="date" value="%s"></div>'
            '<button class="btn navy" type="submit">Open day</button>'
            '</form></div>'
            '<div class="card card-pad mt"><div class="sub">The board '
            'for this day is on the Rooms page; building the day is '
            'idempotent — rooms already present are kept.</div></div>'
            % (esc(date), built, unassigned,
               "on" if hotel["manual_day_upload"] else "off",
               esc(date)))

    def page_photos(self, conn, account, query):
        date = query.get("date", [None])[0]
        rows = services.list_photos(conn, account, date)
        items = "".join(
            '<div class="card card-pad mt"><strong>Room %s</strong> '
            '<span class="sub">%s · %s · by %s · %s</span>'
            '<div class="photo-grid"><span class="photo">%s</span>'
            '</div></div>'
            % (esc(r["room_number"]), esc(r["date"]),
               esc(r["phase"]), esc(r["uploader_name"]),
               esc(r["uploaded_at"][:16]), esc(r["stored_name"]))
            for r in rows)
        return items or '<div class="empty-note">No photos yet.</div>'

    def page_history(self, conn, account, query):
        if account["role"] not in ("GM", "OM", "AGM"):
            raise PermissionError("history is a GM-contour page")
        date_from = query.get("from", ["2000-01-01"])[0]
        date_to = query.get("to", [_today()])[0]
        rows = services.history_cleans(conn, account, date_from,
                                       date_to)
        lines = "".join(
            '<div class="log-line"><span class="mono">%s</span> room '
            '%s (%s) — cleaned by %s, checked by %s</div>'
            % (esc(r["date"]), esc(r["room_number"]), esc(r["kind"]),
               esc(r["cleaner_name"] or "—"),
               esc(r["checker_name"] or "—")) for r in rows)
        form = (
            '<form method="get" action="/history" '
            'class="card card-pad"><div class="field"><label>From'
            '</label><input type="date" name="from" value="%s"></div>'
            '<div class="field"><label>To</label>'
            '<input type="date" name="to" value="%s"></div>'
            '<button class="btn navy" type="submit">Show</button>'
            '</form>' % (esc(date_from), esc(date_to)))
        return form + ('<div class="card card-pad mt">%s</div>' % lines
                       if lines else
                       '<div class="empty-note mt">No completed cleans '
                       'in this period.</div>')

    def page_profile(self, conn, account):
        return (
            '<div class="card card-pad"><h3>%s</h3>'
            '<div class="sub">%s · %s · %s</div></div>'
            '<form method="post" action="/profile/password" '
            'class="card card-pad mt">%s'
            '<div class="field"><label>New password</label>'
            '<input name="password" type="password" required></div>'
            '<button class="btn navy" type="submit">Change password '
            '(signs out everywhere)</button></form>'
            '<form method="post" action="/profile/lang" '
            'class="card card-pad mt">%s'
            '<div class="field"><label>Interface language</label>'
            '<select name="lang"><option value="en"%s>English</option>'
            '<option value="fr"%s>Français</option></select></div>'
            '<button class="btn navy" type="submit">Save</button>'
            '</form>'
            % (esc(account["full_name"]),
               esc(roles_mod.title(account["role"])),
               esc(account["email"]),
               esc(account["hotel_name"] or "Platform"),
               self._csrf_field(account), self._csrf_field(account),
               " selected" if account["lang"] == "en" else "",
               " selected" if account["lang"] == "fr" else ""))

    # ------------------------------------------------------------- admin
    def page_admin_hotels(self, conn, account):
        hotels = conn.execute(
            "SELECT h.*, (SELECT COUNT(*) FROM accounts a "
            "WHERE a.hotel_id=h.id) AS people FROM hotels h "
            "ORDER BY h.name").fetchall()
        cards = []
        for h in hotels:
            enabled = services.hotel_enabled_roles(conn, h["id"])
            toggles = ""
            for role in roles_mod.hotel_roles():
                on = role in enabled
                toggles += (
                    '<form method="post" action="/admin/hotels/roles" '
                    'style="display:inline">%s'
                    '<input type="hidden" name="hotel_id" value="%d">'
                    '<input type="hidden" name="role" value="%s">'
                    '<input type="hidden" name="enabled" value="%s">'
                    '<button class="btn small%s" type="submit">%s %s'
                    '</button></form> '
                    % (self._csrf_field(account), h["id"], role,
                       "0" if on else "1", " navy" if on else "",
                       "✓" if on else "＋", esc(roles_mod.title(role))))
            cards.append(
                '<div class="card card-pad mt"><strong>%s</strong> '
                '<span class="sub">%d people</span>'
                '<div class="mt">%s</div>'
                '<form method="post" action="/admin/hotels/gm" '
                'class="mt">%s<input type="hidden" name="hotel_id" '
                'value="%d"><div class="field"><label>General Manager '
                'full name</label><input name="full_name" required>'
                '</div><div class="field"><label>GM email (login)'
                '</label><input name="email" type="email" required>'
                '</div><div class="field"><label>GM password</label>'
                '<input name="password" type="password" required>'
                '</div><button class="btn gold" type="submit">Create '
                'General Manager</button></form></div>'
                % (esc(h["name"]), h["people"], toggles,
                   self._csrf_field(account), h["id"]))
        role_boxes = "".join(
            '<label class="pill"><input type="checkbox" name="roles" '
            'value="%s" checked> %s</label> '
            % (esc(r), esc(roles_mod.title(r)))
            for r in roles_mod.hotel_roles())
        create = (
            '<form method="post" action="/admin/hotels/create" '
            'class="card card-pad mt">%s'
            '<div class="field"><label>Hotel name</label>'
            '<input name="name" required></div>'
            '<div class="field"><label>Roles enabled for this hotel'
            '</label><div>%s</div></div>'
            '<button class="btn gold" type="submit">Create hotel'
            '</button></form>'
            % (self._csrf_field(account), role_boxes))
        return "".join(cards) + create

    def page_admin_tech(self, conn, account):
        info = conn.execute("PRAGMA integrity_check").fetchone()[0]
        size = os.path.getsize(self.db_path) \
            if os.path.exists(self.db_path) else 0
        return ('<div class="card card-pad"><h3>Service state</h3>'
                '<div class="sub">Database integrity: %s · size: %d '
                'bytes</div>'
                '<form method="post" action="/admin/tech/backup">%s'
                '<button class="btn navy" type="submit">Make backup'
                '</button></form></div>'
                % (esc(info), size, self._csrf_field(account)))


# ------------------------------------------------------------ HTTP layer

def _parse_multipart(body, content_type):
    """Minimal multipart/form-data parser (stdlib only): returns
    (fields, files) where files maps name -> (filename, bytes)."""
    fields, files = {}, {}
    m = "boundary="
    if m not in content_type:
        return fields, files
    boundary = content_type.split(m, 1)[1].strip().strip('"')
    delimiter = ("--" + boundary).encode()
    for part in body.split(delimiter):
        if not part or part in (b"--", b"--\r\n", b"\r\n"):
            continue
        if part.startswith(b"\r\n"):
            part = part[2:]
        if part.endswith(b"\r\n"):
            part = part[:-2]
        if part.endswith(b"--"):
            part = part[:-2]
        head, _, data = part.partition(b"\r\n\r\n")
        if not _:
            continue
        disp = ""
        for line in head.decode("utf-8", "replace").split("\r\n"):
            if line.lower().startswith("content-disposition:"):
                disp = line
        name = None
        filename = None
        for chunk in disp.split(";"):
            chunk = chunk.strip()
            if chunk.startswith("name="):
                name = chunk[5:].strip('"')
            elif chunk.startswith("filename="):
                filename = chunk[9:].strip('"')
        if name is None:
            continue
        if filename:
            files[name] = (filename, data)
        else:
            fields[name] = data.decode("utf-8", "replace")
    return fields, files


GET_ROUTES = {
    "/rooms": "page_rooms", "/day": "page_day",
    "/photos": "page_photos", "/history": "page_history",
    "/profile": "page_profile",
    "/stats": "page_stats",
    "/tickets": "page_tickets",
    "/guest-requests": "page_guest_requests",
    "/supplies": "page_supplies", "/day-log": "page_day_log",
    "/handover": "page_handover",
    "/room-inspections": "page_inspections",
    "/reports": "page_reports", "/staff": "page_staff",
    "/settings": "page_settings", "/room-stock": "page_room_stock",
    "/announcements": "page_announcements",
    "/lost-found": "page_lost_found",
    "/admin/hotels": "page_admin_hotels",
    "/admin/tech": "page_admin_tech",
}
GET_WITH_QUERY = {"/rooms", "/stats", "/day-log", "/handover",
                  "/room-inspections", "/day", "/photos", "/history"}

# Route-level capability gate (defence in depth: the service layer
# re-checks everything again, including record ownership).
ROUTE_CAPS = {
    "/rooms": "rooms.view", "/day": "day.manage",
    "/photos": "photos.view", "/history": "stats.view",
    "/stats": "stats.view",
    "/tickets": "tickets.view",
    "/guest-requests": "guest_requests.view",
    "/supplies": "supplies.view", "/day-log": "daylog.view",
    "/handover": "handover.view",
    "/room-inspections": "inspections.view",
    "/reports": "reports.view", "/staff": "staff.view",
    "/settings": "settings.view", "/room-stock": "roomstock.manage",
    "/announcements": "announcements.view",
    "/lost-found": "lostfound.view",
    "/admin/hotels": "hotels.manage",
    "/admin/tech": "platform.tech",
}


def make_handler(panel):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        # -- helpers -------------------------------------------------
        def _send(self, body, status=200, headers=None,
                  content_type="text/html; charset=utf-8"):
            data = body.encode("utf-8") if isinstance(body, str) \
                else body
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _redirect(self, location, cookie=None):
            headers = {"Location": location}
            if cookie:
                headers["Set-Cookie"] = cookie
            self._send("", 303, headers)

        def _account(self, conn):
            cookie = self.headers.get("Cookie") or ""
            token = None
            for chunk in cookie.split(";"):
                chunk = chunk.strip()
                if chunk.startswith("bb_session="):
                    token = chunk.split("=", 1)[1]
            if not token:
                return None, None
            account = auth.get_account_by_session(conn, token)
            if account is None:
                return None, token
            account = dict(account)
            hotel_name = ""
            if account["hotel_id"]:
                row = conn.execute(
                    "SELECT name FROM hotels WHERE id=?",
                    (account["hotel_id"],)).fetchone()
                hotel_name = row["name"] if row else ""
            account["hotel_name"] = hotel_name
            account["_csrf"] = panel.csrf(token)
            return account, token

        def _form(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            ctype = self.headers.get("Content-Type") or ""
            if ctype.startswith("multipart/form-data"):
                return _parse_multipart(body, ctype)
            parsed = urllib.parse.parse_qs(body.decode("utf-8"))
            # Repeated fields (checkbox groups) arrive comma-joined.
            return {k: ",".join(v) for k, v in parsed.items()}, {}

        def _check_csrf(self, account, form):
            return account is not None and form.get("csrf") == \
                account["_csrf"]

        # -- GET ------------------------------------------------------
        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)
            conn = panel.conn()
            try:
                if path == "/assets/logo.png":
                    with open(os.path.join(ASSETS_DIR, "logo.png"),
                              "rb") as fh:
                        return self._send(fh.read(), 200, None,
                                          "image/png")
                if path == "/login":
                    return self._send(panel.login_page())
                if path == "/":
                    account, _ = self._account(conn)
                    if account is None:
                        return self._redirect("/login")
                    home = "/admin/hotels" if roles_mod.has_cap(
                        account["role"], "hotels.manage") else \
                        "/admin/tech" if roles_mod.has_cap(
                            account["role"], "platform.tech") \
                        else "/rooms"
                    return self._redirect(home)
                account, _ = self._account(conn)
                if account is None:
                    return self._redirect("/login")
                method = GET_ROUTES.get(path)
                if method is None:
                    return self._send("Not found", 404)
                cap = ROUTE_CAPS.get(path)
                if cap and not roles_mod.has_cap(account["role"], cap):
                    return self._send("Forbidden", 403)
                fn = getattr(panel, method)
                if path in GET_WITH_QUERY:
                    body = fn(conn, account, query)
                else:
                    body = fn(conn, account)
                title = path.strip("/").replace("-", " ").title() \
                    or "Rooms"
                return self._send(panel.layout(
                    account, title, body, active=path))
            except PermissionError:
                return self._send("Forbidden", 403)
            except LookupError:
                return self._send("Not found", 404)
            finally:
                conn.close()

        # -- POST -----------------------------------------------------
        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            conn = panel.conn()
            try:
                form, files = self._form()
                if path == "/login":
                    account = auth.authenticate(
                        conn, form.get("email", ""),
                        form.get("password", ""))
                    if account is None:
                        return self._send(panel.login_page(
                            "Wrong email or password, or the account "
                            "is deactivated."))
                    token = auth.create_session(conn, account["id"])
                    auth.log_access(conn, account["id"], "login")
                    return self._redirect(
                        "/", "bb_session=%s; Path=/; HttpOnly; "
                        "SameSite=Lax" % token)
                account, token = self._account(conn)
                if account is None:
                    return self._redirect("/login")
                if path == "/logout":
                    auth.destroy_session(conn, token)
                    return self._redirect(
                        "/login", "bb_session=; Path=/; Max-Age=0")
                if not self._check_csrf(account, form):
                    return self._send("Forbidden (CSRF)", 403)
                return self._dispatch_post(conn, account, path, form,
                                           files)
            except PermissionError:
                return self._send("Forbidden", 403)
            except LookupError:
                return self._send("Not found", 404)
            except ValueError as exc:
                return self._send("Bad request: %s" % esc(exc), 400)
            finally:
                conn.close()

        def _save_upload(self, files, field):
            if field not in files:
                return None
            filename, data = files[field]
            if not data:
                return None
            name = "%s-%s" % (secrets.token_hex(8),
                              os.path.basename(filename))
            with open(os.path.join(panel.storage_dir, name), "wb") as fh:
                fh.write(data)
            return name

        def _dispatch_post(self, conn, account, path, form, files):
            hid = account["hotel_id"]
            if path == "/rooms/assign":
                services.assign_room(conn, account,
                                     int(form["day_room_id"]),
                                     int(form["assignee_id"]))
                return self._redirect("/rooms")
            if path == "/rooms/start":
                services.start_clean(conn, account,
                                     int(form["day_room_id"]))
                return self._redirect("/rooms")
            if path == "/rooms/finish":
                services.finish_clean(conn, account,
                                      int(form["day_room_id"]))
                return self._redirect("/rooms")
            if path == "/rooms/check":
                services.check_room(conn, account,
                                    int(form["day_room_id"]))
                return self._redirect("/rooms")
            if path == "/tickets/create":
                services.create_ticket(
                    conn, account, form["title"],
                    form.get("details", ""), form.get("urgency",
                                                     "normal"),
                    int(form["room_id"]) if form.get("room_id")
                    else None)
                return self._redirect("/tickets")
            if path == "/tickets/assign":
                services.assign_ticket(conn, account,
                                       int(form["ticket_id"]),
                                       int(form["assignee_id"]))
                return self._redirect("/tickets")
            if path == "/tickets/start":
                services.work_ticket(conn, account,
                                     int(form["ticket_id"]),
                                     "in_progress")
                return self._redirect("/tickets")
            if path == "/tickets/close":
                services.work_ticket(conn, account,
                                     int(form["ticket_id"]), "closed")
                return self._redirect("/tickets")
            if path == "/tickets/delete":
                services.delete_ticket(conn, account,
                                       int(form["ticket_id"]))
                return self._redirect("/tickets")
            if path == "/guest-requests/create":
                services.create_guest_request(conn, account,
                                              form["text"])
                return self._redirect("/guest-requests")
            if path == "/guest-requests/done":
                services.set_guest_request_status(
                    conn, account, int(form["request_id"]), "done")
                return self._redirect("/guest-requests")
            if path == "/guest-requests/delete":
                services.delete_guest_request(
                    conn, account, int(form["request_id"]))
                return self._redirect("/guest-requests")
            if path == "/supplies/category":
                services.add_supply_category(conn, account,
                                             form["name"])
                return self._redirect("/supplies")
            if path == "/supplies/subcategory":
                services.add_supply_subcategory(
                    conn, account, int(form["category_id"]),
                    form["name"])
                return self._redirect("/supplies")
            if path == "/supplies/item":
                services.add_supply_item(
                    conn, account, form["name"],
                    form.get("unit", "pcs"),
                    int(form.get("par_level") or 0),
                    int(form["category_id"])
                    if form.get("category_id") else None,
                    int(form["subcategory_id"])
                    if form.get("subcategory_id") else None)
                return self._redirect("/supplies")
            if path == "/supplies/toggle":
                services.set_supply_item_active(
                    conn, account, int(form["item_id"]),
                    form.get("active") == "1")
                return self._redirect("/supplies")
            if path == "/handover/comment":
                services.add_handover_comment(
                    conn, account, form["text"],
                    form.get("date") or None)
                return self._redirect("/handover")
            if path == "/room-inspections/complete":
                stored = self._save_upload(files, "photo")
                if not stored:
                    return self._send("A photo is required", 400)
                services.complete_spot_check(
                    conn, account, int(form["task_id"]), stored)
                return self._redirect("/room-inspections")
            if path == "/reports/upload":
                sample = form.get("sample_text", "")
                if "sample" in files:
                    sample = files["sample"][1].decode(
                        "utf-8", "replace")
                services.create_report_template(
                    conn, account, form["name"],
                    files.get("sample", ("", b""))[0], sample)
                return self._redirect("/reports")
            if path == "/reports/assign":
                services.assign_template(conn, account,
                                         int(form["template_id"]),
                                         form["role"])
                return self._redirect("/reports")
            if path == "/reports/generate":
                services.generate_report(
                    conn, account, int(form["template_id"]),
                    form["from"], form["to"])
                return self._redirect("/reports")
            if path == "/staff/create":
                auth.create_account(
                    conn, email=form["email"],
                    full_name=form["full_name"], role=form["role"],
                    password=form["password"], hotel_id=hid,
                    created_by=account["id"])
                return self._redirect("/staff")
            if path == "/staff/role":
                target = conn.execute(
                    "SELECT * FROM accounts WHERE id=?",
                    (int(form["account_id"]),)).fetchone()
                if target is None or target["hotel_id"] != hid:
                    raise LookupError("not found")
                if not roles_mod.has_cap(account["role"],
                                         "staff.manage"):
                    raise PermissionError("staff.manage required")
                auth.set_role(conn, target["id"], form["role"],
                              hotel_id=hid)
                return self._redirect("/staff")
            if path == "/staff/toggle":
                if not roles_mod.has_cap(account["role"],
                                         "staff.manage"):
                    raise PermissionError("staff.manage required")
                target = conn.execute(
                    "SELECT * FROM accounts WHERE id=?",
                    (int(form["account_id"]),)).fetchone()
                if target is None or target["hotel_id"] != hid:
                    raise LookupError("not found")
                auth.set_active(conn, target["id"],
                                form.get("active") == "1")
                return self._redirect("/staff")
            if path == "/settings/hotel":
                if not roles_mod.has_cap(account["role"],
                                         "settings.manage"):
                    raise PermissionError("settings.manage required")
                conn.execute(
                    "UPDATE hotels SET spot_checks_per_day=?, "
                    "manual_day_upload=? WHERE id=?",
                    (int(form.get("spot_checks_per_day") or 2),
                     1 if form.get("manual_day_upload") == "1" else 0,
                     hid))
                conn.commit()
                return self._redirect("/settings")
            if path == "/settings/standard":
                services.add_standard(
                    conn, account, form["name"],
                    int(form.get("minutes") or 0),
                    form.get("kind", "checkout"))
                return self._redirect("/settings")
            if path == "/room-stock/add":
                services.add_room(conn, account, form["number"],
                                  form.get("building", ""),
                                  form.get("floor", ""))
                return self._redirect("/room-stock")
            if path == "/room-stock/range":
                services.add_room_range(
                    conn, account, form.get("prefix", ""),
                    int(form["first"]), int(form["last"]),
                    form.get("building", ""), form.get("floor", ""))
                return self._redirect("/room-stock")
            if path == "/room-stock/toggle":
                services.set_room_out_of_order(
                    conn, account, int(form["room_id"]),
                    form.get("flag") == "1")
                return self._redirect("/room-stock")
            if path == "/announcements/create":
                services.add_announcement(conn, account, form["text"])
                return self._redirect("/announcements")
            if path == "/lost-found/create":
                services.add_lost_found(conn, account,
                                        form["description"])
                return self._redirect("/lost-found")
            if path == "/admin/hotels/create":
                wanted = [r for r in form.get("roles", "").split(",")
                          if r]
                services.create_hotel(conn, account, form["name"],
                                      wanted or roles_mod.hotel_roles())
                return self._redirect("/admin/hotels")
            if path == "/admin/hotels/roles":
                services.set_hotel_role_enabled(
                    conn, account, int(form["hotel_id"]), form["role"],
                    form.get("enabled") == "1")
                return self._redirect("/admin/hotels")
            if path == "/admin/hotels/gm":
                auth.create_account(
                    conn, email=form["email"],
                    full_name=form["full_name"], role="GM",
                    password=form["password"],
                    hotel_id=int(form["hotel_id"]),
                    created_by=account["id"])
                return self._redirect("/admin/hotels")
            if path == "/profile/password":
                auth.set_password(conn, account["id"],
                                  form["password"])
                return self._redirect("/login")
            if path == "/profile/lang":
                lang = form.get("lang", "en")
                if lang in ("en", "fr"):
                    conn.execute(
                        "UPDATE accounts SET lang=? WHERE id=?",
                        (lang, account["id"]))
                    conn.commit()
                return self._redirect("/profile")
            if path == "/admin/tech/backup":
                from . import backup as backup_mod
                backup_mod.make_backup(
                    panel.db_path,
                    os.path.join(os.path.dirname(panel.db_path),
                                 "backups"))
                return self._redirect("/admin/tech")
            return self._send("Not found", 404)

    return Handler


def serve(db_path, storage_dir, secret, host="127.0.0.1", port=8080):
    panel = Panel(db_path, storage_dir, secret)
    server = ThreadingHTTPServer((host, port), make_handler(panel))
    server.serve_forever()
