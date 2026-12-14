"""Phone screens for managers, the night auditor, the front desk / guest
service and the owner (owner decision 09.12, "mobile interfaces, first").

Everything lives under /m and uses the phone app's frame (big buttons,
the photo queue that keeps photos on the phone without a connection,
polling for new notifications).  Each screen shows only what the role
may do; the service layer re-checks every action.

- managers (GM ... FOM, Executive Housekeeper, supervisors): rooms,
  25 % room checks with photos (/inspect), photo remarks, repairs, guest
  requests, notifications;
- night auditor: the night-audit checklist and the night's work;
- front desk / guest service: guest requests and room status;
- owner: hotels, the hotel card in short, system state.

The panel pages for the night audit and the remark list are here too.
"""
import hashlib
import json
import os

from . import (clock, hotelinfo, nightaudit, opsconsole, pushpages,
               remarks, services)
from . import roles as roles_mod
from .hkpages import _page, _post, ic, phone_top
from .i18n import _
from .pages import TILE_ORDER, display_state
from .web import (Redirect, Response, card, csrf_field, esc, field, home_for,
                  options, pill, post_button, status_icon, table)

G, P = "GET", "POST"

_MORE = {
    "bell": '<path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4z"/><path d="M10 20a2 2 0 0 0 4 0"/>',
    "moon": '<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>',
    "chat": '<path d="M4 5h16v11H9l-5 4z"/>',
    "hotel": '<path d="M4 21V4h11v17"/><path d="M15 9h5v12"/><path d="M8 8h3M8 12h3M8 16h3"/>',
    "pulse": '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
    "send": '<path d="M4 12l16-8-6 16-2-7z"/>',
    "team": '<circle cx="9" cy="8" r="3.2"/><path d="M3 20c.6-3.6 3-5.5 6-5.5s5.4 1.9 6 5.5"/><path d="M16 5.2a3 3 0 0 1 0 5.6M18.5 14.8c1.4.8 2.2 2.6 2.5 5.2"/>',
    "qr": '<path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4z"/><path d="M14 14h3v3h-3zM20 14v6h-6M17 20v.01"/>',
    "grid": '<rect x="4" y="4" width="7" height="7" rx="1"/><rect x="13" y="4" width="7" height="7" rx="1"/><rect x="4" y="13" width="7" height="7" rx="1"/><rect x="13" y="13" width="7" height="7" rx="1"/>',
    "panel": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
}

CSS = (
    '<style>.tiles{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))'
    ';gap:10px}.tile{display:flex;flex-direction:column;gap:6px;padding:16px'
    ';min-height:104px;text-decoration:none;color:#0d2149;background:#fff;'
    'border:1px solid #dbe1ec;border-radius:14px}.tile b{font-size:17px}'
    '.tile .n{font-size:28px;font-weight:700;line-height:1;'
    'font-variant-numeric:tabular-nums}.tile .s{font-size:13px;color:'
    '#5d6d88}.tile.hot{border-color:#a8322a}.tile.hot .n{color:#a8322a}'
    '.tile.zero{background:#f7f9fc;border-color:#e6eaf1}.tile.zero .n{color:'
    '#97a3b6}.tile.zero b{color:#3d4b63}.updated{text-align:center;color:'
    '#6b7a93;font-size:12.5px;margin:8px 0 0}'
    '.tabs{display:flex;gap:6px;overflow-x:auto}.tabs a{white-space:nowrap;'
    'padding:8px 12px;border-radius:999px;background:#fff;border:1px solid '
    '#dbe1ec;color:#0d2149;text-decoration:none;font-size:14px;font-weight:'
    '600}.tabs a.on{background:#0d2149;color:#fff;border-color:#0d2149}'
    'select{width:100%;min-height:52px;border:1.5px solid #dbe1ec;'
    'border-radius:10px;padding:10px 12px;font:inherit;font-size:17px;'
    'background:#fff;color:#1b2a47}textarea{min-height:96px}'
    '.rn{font-weight:700;font-size:20px;font-variant-numeric:tabular-nums}'
    '.gal{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}'
    '.gal img{width:100%;aspect-ratio:1;object-fit:cover;border-radius:10px;'
    'background:#c7d2e4}.kv{display:grid;grid-template-columns:auto 1fr;'
    'gap:6px 14px;font-size:15px}.kv span:nth-child(odd){color:#5d6d88}'
    '.chip.red{background:#f9e9e7;color:#a8322a}.chip.violet{background:'
    '#efeafa;color:#64449b}.chip.blue{background:#e6edf8;color:#2f5aa8}'
    '.chip.amber{background:#f8efdb;color:#7a5406}'
    '.marks{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));'
    'gap:6px;margin-top:8px}.marks .btn{min-height:44px;font-size:14px;'
    'padding:0 6px}.item{padding:14px 16px;border-bottom:1px solid #e7ecf3}'
    '.item:last-child{border-bottom:0}</style>')


def mi(name, size=22):
    if name in _MORE:
        return ('<svg aria-hidden="true" width="%d" height="%d" viewBox="0 0 '
                '24 24" fill="none" stroke="currentColor" stroke-width="2" '
                'stroke-linecap="round" stroke-linejoin="round">%s</svg>'
                % (size, size, _MORE[name]))
    return ic(name, size)


def _top(req, title, back="/m", status=None):
    return phone_top(req, title, back, status)


def _screen(req, body, title, back="/m", status=None, foot="", sig=None,
            poll=None, tips=False):
    return _page(req, CSS + body, title,
                 _top(req, title, back, status or req.account.get(
                     "hotel_name")), foot, sig=sig, poll=poll, tips=tips)


def _can(acc, cap):
    return roles_mod.has_cap(acc, cap)


def _hm(conn, acc, iso_text):
    if not iso_text:
        return ""
    local = clock.to_local(conn, acc["hotel_id"], iso_text) \
        if acc.get("hotel_id") else None
    if local is None:
        return iso_text[:16].replace("T", " ")
    today = services.today(conn, acc)
    hm = local.strftime("%H:%M")
    return hm if local.date().isoformat() == today else \
        clock.human(conn, acc["hotel_id"], iso_text)


def _tile(href, icon, label, n=None, sub="", hot=False):
    # a tile with nothing in it steps back (grey), so the eye goes to
    # the ones with work (owner, 13.12)
    quiet = n is not None and str(n) in ("0", "0/0") and not hot
    return ('<a class="tile%s%s" href="%s"><span style="color:#2f5aa8">%s</span>'
            '<b>%s</b>%s%s</a>' % (" hot" if hot else "",
                                   " zero" if quiet else "", href, mi(icon),
                                   esc(label), ('<span class="n">%s</span>'
                                                % esc(n)) if n is not None
                                   else "", ('<span class="s">%s</span>'
                                             % esc(sub)) if sub else ""))


def _row(href, main, sub="", right=""):
    return ('<a class="row" href="%s"><span class="t"><span style="display:'
            'block">%s</span>%s</span>%s<span class="c">%s</span></a>'
            % (href, main, ('<span class="muted small" style="display:block;'
                            'font-weight:400">%s</span>' % sub) if sub
               else "", right, ic("chev", 20)))


def _empty(text):
    return '<div class="pad muted">%s</div>' % esc(text)


def _rooms_options(conn, acc, selected=""):
    rows = conn.execute("SELECT id, number FROM rooms WHERE hotel_id=? "
                        "ORDER BY building, floor, number",
                        (acc["hotel_id"],)).fetchall()
    return options([(str(r["id"]), r["number"]) for r in rows],
                   str(selected or ""), blank=_("No room"))


def _photo_label(name, label, required=True, multiple=False):
    return ('<label class="btn navy file">%s%s<input type="file" name="%s" '
            'accept="image/*" capture="environment"%s%s aria-label="%s">'
            '</label>' % (ic("cam"), esc(label), name,
                          " required" if required else "",
                          " multiple" if multiple else "", esc(label)))


# ------------------------------------------------------------------ home

def _signature(conn, acc):
    notes = services.unread_notifications(conn, acc) \
        if acc.get("hotel_id") else []
    parts = ["n%d" % (notes[0]["id"] if notes else 0)]
    if acc.get("hotel_id"):
        if _can(acc, "inspections.perform"):
            parts.append("c%d" % _awaiting(conn, acc))
        parts.append("r%d" % remarks.open_count(conn, acc))
    alert = notes[0]["text"] if notes else ""
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16], alert


def page_state(req):
    sig, alert = _signature(req.conn, req.account)
    return Response(json.dumps({"sig": sig, "alert": alert}), 200,
                    "application/json")


def _awaiting(conn, acc):
    return conn.execute(
        "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND date=? AND "
        "status='awaiting_check'", (acc["hotel_id"],
                                    services.today(conn, acc))).fetchone()[0]


def page_home(req):
    acc, conn = req.account, req.conn
    if acc["role"] in roles_mod.NO_PANEL:
        raise Redirect("/hk")
    tiles = []
    if not acc["hotel_id"]:
        if _can(acc, "hotels.manage") or _can(acc, "platform.view_hotels"):
            n = conn.execute("SELECT COUNT(*) FROM hotels").fetchone()[0]
            tiles.append(_tile("/m/hotels", "hotel", _("Hotels"), n))
        if _can(acc, "platform.tech"):
            checks = opsconsole.health(conn, req.h.server.app.db_path,
                                       req.h.server.app.backup_dir)
            bad = sum(1 for c in checks if c["level"] != "ok")
            tiles.append(_tile("/m/system", "pulse", _("System"),
                               _("OK") if not bad else bad,
                               _("all checks pass") if not bad else
                               _("need attention"), hot=bool(bad)))
    else:
        day = services.today(conn, acc)
        if _can(acc, "rooms.view"):
            counts = {}
            for r in services.day_board(conn, acc, day):
                key = display_state(r)[0]
                counts[key] = counts.get(key, 0) + 1
            tiles.append(_tile("/m/rooms", "grid", _("Rooms"),
                               counts.get("ready", 0), _("ready · %d to clean")
                               % counts.get("toclean", 0)))
        if _can(acc, "photos.view"):
            n = conn.execute(
                "SELECT COUNT(*) FROM clean_photos p JOIN day_rooms d ON "
                "d.id=p.day_room_id WHERE p.hotel_id=? AND d.date=?",
                (acc["hotel_id"], day)).fetchone()[0]
            tiles.append(_tile("/m/photos", "cam", _("Photos"), n,
                               _("today, by room and housekeeper")))
        if _can(acc, "inspections.perform"):
            n = _awaiting(conn, acc)
            tiles.append(_tile("/inspect", "check", _("Room checks"), n,
                               _("waiting for a check"), hot=bool(n)))
        if _can(acc, "nightaudit.view"):
            audit, rows, done = nightaudit.progress(conn, acc)
            tiles.append(_tile(
                "/m/audit", "moon", _("Night audit"),
                "%d/%d" % (done, len(rows)),
                _("closed") if audit and audit["closed_at"] else
                (_("in progress") if audit else _("not started"))))
        if _can(acc, "remarks.send"):
            tiles.append(_tile("/m/remark", "cam", _("Photo remark"),
                               sub=_("photo, comment, send")))
        n = remarks.open_count(conn, acc)
        tiles.append(_tile("/m/remarks", "send", _("Remarks"), n,
                           _("open for you"), hot=bool(n)))
        if _can(acc, "tickets.view"):
            rows = [t for t in services.list_tickets(conn, acc, False)
                    if t["status"] != "closed"]
            hot = [t for t in rows if t["triage"] in ("ooo", "urgent") or
                   t["urgency"] == "urgent"]
            # A technician's Repairs is his working app (shift, take a
            # ticket, done with a photo), never the managers' list.
            repairs = "/fix" if acc["role"] == "MAINTENANCE" else "/m/tickets"
            tiles.append(_tile(repairs, "wrench", _("Repairs"),
                               len(rows), _("%d urgent") % len(hot),
                               hot=bool(hot)))
        if _can(acc, "supplies.view"):
            from . import stock
            low = len(stock.purchase_list(conn, acc))
            reqs = len(stock.requests(conn, acc))
            tiles.append(_tile("/m/stock", "list", _("Stock"), low,
                               _("below par · %d requests") % reqs,
                               hot=bool(low or reqs)))
        if _can(acc, "guest_requests.view"):
            n = len(services.list_guest_requests(conn, acc))
            tiles.append(_tile("/m/requests", "chat", _("Guest requests"),
                               n, _("open")))
        if _can(acc, "reports.archive"):
            from . import reports as reports_mod
            fresh = reports_mod.inbox_count(conn, acc)
            tiles.append(_tile("/m/reports", "list", _("Reports"), fresh,
                               _("new for you"), hot=bool(fresh)))
        if _can(acc, "staff.manage"):
            tiles.append(_tile("/m/staff", "team", _("Team access"), None,
                               _("QR cards for new people")))
        notes = services.unread_notifications(conn, acc)
        tiles.append(_tile("/m/notes", "bell", _("Notifications"),
                           len(notes), _("new"), hot=bool(notes)))
    more = []
    if acc["hotel_id"]:
        more.append(_row("/m/stock/request", esc(_("Running low: ask for "
                                                   "supplies"))))
    for cap, href, label in (("handover.view", "/handover", _("Handover")),
                             ("incidents.view", "/incidents",
                              _("Incidents")),
                             ("lostfound.view", "/lost-found",
                              _("Lost & found")),
                             ("rounds.view", "/rounds", _("Rounds"))):
        if acc["hotel_id"] and _can(acc, cap):
            more.append(_row(href, esc(label), esc(_("full page"))))
    # what needs a manager now comes first, red before yellow (owner,
    # 13.12); the tiles stay below as the way into each section
    from . import attention
    attn = attention.html(conn, acc, phone=True) \
        if acc["hotel_id"] and acc["role"] not in ("MAINTENANCE",) else ""
    body = ('<style>%s</style>%s<div class="tiles">%s</div>%s<div class='
            '"updated">%s</div>' % (
                attention.CSS, attn, "".join(tiles),
                ('<div class="card list">%s</div>' % "".join(more))
                if more else "", esc(_("Updated %s") % clock.hotel_now(
                    conn, acc["hotel_id"]).strftime("%H:%M")
                    if acc["hotel_id"] else "")))
    body += ('<div class="two"><a class="btn sm" style="width:100%%" href='
             '"%s">%s%s</a>%s</div>'
             % (_desktop_home(acc), mi("panel", 20), esc(_("Full panel")),
                _post(acc, "/logout", _("Sign out"), "btn sm red")))
    sig, _alert = _signature(conn, acc)
    return _screen(req, body, _("Today"), back=None, sig=sig,
                   poll="/m/state", tips=True)


def _desktop_home(acc):
    home = home_for(acc)
    return "/rooms" if home in ("/m", "/fix") and \
        roles_mod.has_cap(acc, "rooms.view") else home


# --------------------------------------------------------------- account

def page_me(req):
    """The circle with the initial, top right of every phone screen:
    who is signed in, language, sign out (owner, 09.12: there was no
    visible way out on the phone)."""
    acc, conn = req.account, req.conn
    from . import hk, i18n
    hkapp = acc["role"] in roles_mod.NO_PANEL
    shift = hk.open_shift(conn, acc) if hkapp and acc["hotel_id"] else None
    lang = i18n.get_lang()
    home = home_for(acc, phone=True)
    body = ('<div class="card pad center"><div class="av" style="width:72px;'
            'height:72px;font-size:28px;margin:0 auto 10px">%s</div><h1 '
            'style="font-size:22px">%s</h1><p class="muted" style="margin:6px'
            ' 0 0">%s%s</p></div>'
            % (esc(acc["full_name"][:1].upper()), esc(acc["full_name"]),
               esc(_(roles_mod.title(acc["role"]))),
               (" · " + esc(acc.get("hotel_name") or ""))
               if acc.get("hotel_name") else ""))
    rows = []
    if acc["hotel_id"]:
        rows.append(_row("/notifications" if hkapp else "/m/notes",
                         esc(_("Notifications"))))
    rows.append(
        '<form method="post" action="/me/lang">%s<input type="hidden" name='
        '"lang" value="%s"><button class="row" type="submit"><span class="t"'
        '>%s<span class="muted small" style="display:block;font-weight:400">'
        '%s</span></span></button></form>'
        % (csrf_field(acc), "fr" if lang == "en" else "en",
           esc(_("Language")), "English → Français" if lang == "en"
           else "Français → English"))
    if not hkapp:
        rows.append(_row("/m", esc(_("Phone view"))))
        rows.append(_row(_desktop_home(acc), esc(_("Full panel"))))
        rows.append(_row("/profile", esc(_("Profile and password"))))
    body += '<div class="card list">%s</div>' % "".join(rows)
    if acc["hotel_id"]:
        body += ('<div class="card pad"><b style="display:block;'
                 'margin-bottom:8px">%s</b>%s</div>'
                 % (esc(_("Notifications on this device")),
                    pushpages.settings(acc)))
    foot = ""
    if shift:
        body += ('<div class="flash err">%s</div>' % esc(_(
            "Your shift is still running. End the shift first, or it keeps "
            "counting after you sign out.")))
        foot += _post(acc, "/hk/shift/end", _("End Shift"), "btn gold",
                      icon="power")
    foot += _post(acc, "/logout", _("Sign out"), "btn red", icon="out")
    return _screen(req, body, _("Account"), back=home, foot=foot)


def act_me_lang(req):
    lang = req.f("lang")
    if lang not in ("en", "fr"):
        raise ValueError("bad language")
    req.conn.execute("UPDATE accounts SET lang=? WHERE id=?",
                     (lang, req.account["id"]))
    req.conn.commit()
    raise Redirect("/me")


# ----------------------------------------------------------------- rooms

FILTERS = [("all", "All")] + [(k, label) for k, label, _s, _c in TILE_ORDER]


def page_rooms(req):
    acc, conn = req.account, req.conn
    f = req.query.get("f", "all")
    rows = services.day_board(conn, acc, services.today(conn, acc))
    counts = {}
    for r in rows:
        counts[display_state(r)[0]] = counts.get(display_state(r)[0], 0) + 1
    tabs = "".join(
        '<a class="%s" href="/m/rooms?f=%s">%s %s</a>'
        % ("on" if k == f else "", k, esc(_(label)),
           len(rows) if k == "all" else counts.get(k, 0))
        for k, label in FILTERS if k == "all" or counts.get(k))
    shown = [r for r in rows if f == "all" or display_state(r)[0] == f]
    items = []
    for r in shown:
        key, label, colour = display_state(r)
        flags = "".join('<span class="chip %s" style="margin-left:6px">%s'
                        '</span>' % (c, esc(t)) for c, t, on in (
                            ("red", _("Urgent"), r["urgent"]),
                            ("gray", _("Guests in"), r["occupied"]))
                        if on)
        sub = _(display_kind(r["kind"]))
        if r["assignee_name"]:
            sub += " · " + r["assignee_name"]
        items.append(_row(
            "/m/rooms/%d" % r["id"], '<span class="rn">%s</span> <span '
            'class="chip %s" style="margin-left:6px">%s %s</span>%s'
            % (esc(r["number"]), colour, status_icon(key), esc(label),
               flags), esc(sub)))
    body = ('<div class="tabs">%s</div><div class="card list">%s</div>'
            % (tabs, "".join(items) or _empty(_("No rooms on the board for "
                                                 "today."))))
    return _screen(req, body, _("Rooms"),
                   foot='<a class="btn" href="/m/rooms?f=%s">%s</a>'
                   % (esc(f), esc(_("Refresh"))))


def display_kind(kind):
    from .hkpages import KIND
    return KIND.get(kind, kind)


def _room_context(req, card=False):
    """(room, board row or None, day) for a room page.

    The board's old address names a day_room.  A floor-plan tile names
    the room in the stock plus the date being looked at, so a room with
    no task that day still has a useful card instead of no address.
    """
    acc, conn = req.account, req.conn
    services.require_cap(acc, "rooms.view")
    if card:
        room = services._row(conn, "rooms", req.int_param("id"),
                             acc["hotel_id"])
        day = services._date(req.query.get("date") or
                             services.today(conn, acc))
        row = next((r for r in services.day_board(conn, acc, day)
                    if r["room_id"] == room["id"]), None)
        return room, row, day
    dr = services._row(conn, "day_rooms", req.int_param("id"),
                       acc["hotel_id"])
    row = [r for r in services.day_board(conn, acc, dr["date"])
           if r["id"] == dr["id"]][0]
    room = services._row(conn, "rooms", row["room_id"], acc["hotel_id"])
    return room, row, dr["date"]


def _words(text):
    return esc(text or "").replace("\n", "<br>")


def _room_tickets(req, room, phone=False):
    """The room's repairs (owner, 10.12): description, priority,
    status, who has it, the real notes attached to it and its photos.

    ``services.room_tickets`` applies the ticket list's own record
    visibility.  Cleaning photos remain behind photos.view; a ticket's
    photos stay under tickets.view, exactly as in /fix -- Maintenance
    has no photos.view and must still see what is broken.
    """
    acc, conn = req.account, req.conn
    if not _can(acc, "tickets.view"):
        return ""
    tickets = services.room_tickets(conn, acc, room["id"])
    status = {"open": "Open", "in_progress": "In progress",
              "closed": "Closed"}
    triage = {"ooo": "Out of order", "urgent": "Urgent",
              "deferred": "Deferred"}
    note_kind = {"remark": "Photo remark", "guest": "Guest request",
                 "fixed": "When finished"}
    items = []
    for t in tickets:
        href = ("/fix/%d" if _can(acc, "tickets.work") or
                _can(acc, "tickets.manage") else "/m/tickets/%d") % t["id"]
        marks = [_(_ticket_status(t, status)),
                 "%s: %s" % (_("Priority"), _(t["urgency"].title()))]
        if t["triage"] in triage and triage[t["triage"]] not in marks:
            marks.append(_(triage[t["triage"]]))
        meta = ["%s %s · %s" % (_("Reported by"), t["creator_name"],
                                _hm(conn, acc, t["created_at"])),
                "%s %s" % (_("Assigned to"),
                           t["assignee_name"] or _("nobody assigned"))]
        if t["status"] == "closed" and t["closed_at"]:
            meta.append("%s %s · %s" % (
                _("Closed by"), t["closed_by_name"] or "—",
                _hm(conn, acc, t["closed_at"])))
        notes = services.ticket_notes(conn, acc, t)
        notes_html = ""
        if notes:
            notes_html = (
                '<div style="margin-top:10px"><b>%s</b>%s</div>' % (
                    esc(_("Notes")), "".join(
                        '<p style="margin:6px 0 0"><span class="muted">%s'
                        '%s%s:</span> %s</p>' % (
                            esc(_(note_kind.get(kind, "Note"))),
                            (" · " + esc(who)) if who else "",
                            (" · " + esc(_hm(conn, acc, at))) if at else "",
                            _words(text))
                        for kind, text, who, at in notes)))
        photos = conn.execute(
            "SELECT id, phase FROM ticket_photos WHERE hotel_id=? AND "
            "ticket_id=? ORDER BY id", (acc["hotel_id"], t["id"])).fetchall()
        gallery = "".join(
            '<figure style="margin:0;min-width:0"><a href="/tickets/photo/'
            '%d" target="_blank" rel="noopener"><img src="/tickets/photo/'
            '%d" alt="%s" loading="lazy" style="width:100%%;max-width:100%%;'
            'aspect-ratio:1;object-fit:cover;border-radius:10px;background:'
            '#c7d2e4"></a><figcaption class="muted small" style="margin-top:'
            '4px">%s</figcaption></figure>' % (
                ph["id"], ph["id"],
                esc(_("Photo of the problem") if ph["phase"] == "problem"
                    else _("Photo of the repair")),
                esc(_("Photo of the problem") if ph["phase"] == "problem"
                    else _("Photo of the repair")))
            for ph in photos)
        if gallery:
            gallery = ('<div class="%s" style="margin-top:10px">%s</div>'
                       % ("gal" if phone else "photo-grid grid grid-4",
                          gallery))
        items.append(
            '<article class="room-ticket" style="padding:14px 0;border-top:'
            '1px solid #e7ecf3;min-width:0;overflow-wrap:anywhere">'
            '<h4 style="margin:0 0 6px;font-size:17px"><a href="%s">%s</a>'
            '</h4><div class="muted small">%s</div>%s<div class="muted '
            'small" style="margin-top:8px">%s</div>%s%s</article>' % (
                href, esc(t["title"]), esc(" · ".join(marks)),
                ('<p style="margin:8px 0 0">%s</p>' % _words(t["details"]))
                if t["details"] else "",
                esc(" · ".join(meta)), notes_html, gallery))
    inner = "".join(items) or ('<div class="%s">%s</div>' % (
        "muted" if phone else "empty-note",
        esc(_("No repair tickets for this room."))))
    if phone:
        return ('<div class="card pad"><div style="font-weight:600">%s</div>'
                '<div class="muted small" style="margin:4px 0 2px">%s</div>'
                '%s</div>' % (esc(_("Repair tickets")),
                              esc(_("Open, and closed in the last 7 days.")),
                              inner))
    return card(inner, _("Repair tickets"),
                _("Open, and closed in the last 7 days."))


def _ticket_status(ticket, labels):
    return labels.get(ticket["status"], ticket["status"])


def page_room(req, card_route=False):
    acc, conn = req.account, req.conn
    room, r, day = _room_context(req, card_route)
    if r is not None:
        _key, label, colour = display_state(r)
        kv = [(_("Status"), '<span class="chip %s">%s</span>' % (
                  colour, esc(label))),
              (_("Type"), esc(_(display_kind(r["kind"])))),
              (_("Floor"), esc(r["floor"] or "—"))]
        if r["assignee_name"]:
            kv.append((_("Housekeeper"), esc(r["assignee_name"])))
        if r["checker_name"]:
            kv.append((_("Checked by"), esc(r["checker_name"])))
        if r["note"]:
            kv.append((_("Note"), esc(r["note"])))
        open_r = remarks.for_day_room(conn, r["id"])
        if open_r:
            kv.append((_("Remark"), esc(open_r[0]["text"])))
    else:
        label = _("Out of sale") if room["out_of_order"] else \
            _("No task today")
        kv = [(_("Status"), '<span class="chip %s">%s</span>' % (
                  "red" if room["out_of_order"] else "gray", esc(label))),
              (_("Room type"), esc(room["room_type"] or "—")),
              (_("Day"), esc(day))]
        if room["building"]:
            kv.append((_("Building"), esc(room["building"])))
        kv.append((_("Floor"), esc(room["floor"] or "—")))
    body = ('<div class="card pad center"><div class="big" style="font-size:'
            '56px;margin:4px 0 8px">%s</div></div><div class="card pad"><div '
            'class="kv">%s</div></div>'
            % (esc(room["number"]), "".join('<span>%s</span><span>%s</span>'
                                            % (esc(k), v) for k, v in kv)))
    body += _room_tickets(req, room, phone=True)
    acts = []
    if r is not None:
        for flag, cap, on_label, off_label in (
                ("dnd", "dnd.manage", _("Do Not Disturb: remove"),
                 _("Do Not Disturb")),
                ("occupied", "rooms.status", _("Guests left"),
                 _("Guests still in")),
                ("urgent", "rooms.status", _("Not urgent"), _("Urgent"))):
            if _can(acc, cap) and r["status"] != "done":
                acts.append(_post(acc, "/m/rooms/flag",
                                  on_label if r[flag] else off_label, "btn", {
                                      "id": r["id"], "flag": flag,
                                      "value": 0 if r[flag] else 1}))
        if _can(acc, "photos.view"):
            photos = room_photos(conn, acc, r["id"])
            body += ('<div class="card pad"><div style="font-weight:600;'
                     'margin-bottom:10px">%s</div>%s</div>' % (
                         esc(_("Photos")), _photo_grid(conn, acc, photos) or
                         '<div class="muted">%s</div>' % esc(_(
                             "No photos of this room today yet."))))
    links = []
    if _can(acc, "remarks.send"):
        links.append(_row("/m/remark?room=%d" % room["id"],
                          esc(_("Photo remark about this room"))))
    if _can(acc, "tickets.create"):
        links.append(_row("/m/tickets/new?room=%d" % room["id"],
                          esc(_("Repair ticket"))))
    if _can(acc, "guest_requests.create"):
        links.append(_row("/m/requests?room=%d" % room["id"],
                          esc(_("Guest request"))))
    if links:
        body += '<div class="card list">%s</div>' % "".join(links)
    return _screen(req, body, "%s %s" % (_("Room"), room["number"]),
                   back="/m/rooms", foot="".join(acts))


def page_room_card(req):
    return page_room(req, card_route=True)


_PHASE = {"before": "Before", "after": "After", "inspection": "Check"}


def room_photos(conn, acc, day_room_id):
    """[(phase, id, who, at, attempt)] -- every photo of this room on this
    day, the cleaning before / after and the manager's check, first
    attempt and redo alike.  Only for roles that may see photos."""
    if not _can(acc, "photos.view"):
        return []
    return conn.execute(
        "SELECT p.phase, p.id, a.full_name AS who, p.uploaded_at AS at, "
        "p.attempt FROM clean_photos p JOIN accounts a ON a.id=p.uploaded_by "
        "WHERE p.day_room_id=? AND p.hotel_id=? ORDER BY p.attempt, CASE "
        "p.phase WHEN 'before' THEN 0 WHEN 'after' THEN 1 ELSE 2 END, p.id",
        (day_room_id, acc["hotel_id"])).fetchall()


def _photo_grid(conn, acc, photos, cls="gal"):
    out = []
    for ph in photos:
        cap = "%s · %s · %s%s" % (_(_PHASE.get(ph["phase"], ph["phase"])),
                                  ph["who"], _hm(conn, acc, ph["at"]),
                                  (" · " + _("redo %d") % ph["attempt"])
                                  if ph["attempt"] else "")
        out.append('<figure style="margin:0"><a href="/photos/file/%d" '
                   'target="_blank" rel="noopener"><img src="/photos/file/'
                   '%d" alt="%s" loading="lazy"></a><figcaption class="muted '
                   'small" style="margin-top:4px">%s</figcaption></figure>'
                   % (ph["id"], ph["id"], esc(cap), esc(cap)))
    return '<div class="%s">%s</div>' % (cls, "".join(out)) if out else ""


def act_room_flag(req):
    services.set_room_flag(req.conn, req.account, req.f("id"), req.f("flag"),
                           req.f("value") == "1")
    raise Redirect("/m/rooms/%d" % int(req.f("id")),
                   ("ok", _("Saved.")))


def page_photos(req):
    """Today's photos (or another day) on the phone, newest first, with
    a filter by room and by housekeeper."""
    acc, conn = req.account, req.conn
    day = services._date(req.query.get("d") or services.today(conn, acc))
    room = (req.query.get("room") or "").strip()[:20]
    person = req.query.get("who") or ""
    # 120 a page, with Newer / Older (issue #2: photos past the first
    # 120 of a busy day could not be reached from the phone)
    page = max(0, int(req.query.get("p") or 0)) \
        if (req.query.get("p") or "0").isdigit() else 0
    rows, total = services.photo_feed(
        conn, acc, day, day, "", room, int(person) if person.isdigit()
        else None, True, PHOTO_PAGE, page * PHOTO_PAGE)
    people = conn.execute(
        "SELECT DISTINCT a.id, a.full_name FROM clean_photos p JOIN accounts "
        "a ON a.id=p.uploaded_by JOIN day_rooms d ON d.id=p.day_room_id "
        "WHERE p.hotel_id=? AND d.date=? ORDER BY a.full_name",
        (acc["hotel_id"], day)).fetchall()
    form = ('<form method="get" action="/m/photos" class="card pad" style="'
            'display:flex;flex-direction:column;gap:10px"><input type="date" '
            'name="d" value="%s" aria-label="%s" style="min-height:48px;border:'
            '1.5px solid #dbe1ec;border-radius:10px;padding:8px 12px;font:'
            'inherit"><div class="two"><input type="text" name="room" value='
            '"%s" placeholder="%s" aria-label="%s"><select name="who" '
            'aria-label="%s">%s</select></div><button class="btn" type="submit"'
            '>%s</button></form>'
            % (esc(day), esc(_("Date")), esc(room), esc(_("Room")),
               esc(_("Room")), esc(_("Who")), options(
                   [(str(p["id"]), p["full_name"]) for p in people], person,
                   blank=_("Everybody")), esc(_("Show"))))
    labels = {"before": _("Before"), "after": _("After"),
              "inspection": _("Check"), "repair": _("Repair"),
              "found": _("Lost & found")}
    items = []
    for r in rows:
        src = "" if r["source"] == "clean" else "?src=%s" % r["source"]
        cap = "%s%s · %s · %s" % (
            ("%s %s · " % (_("Room"), r["room"])) if r["room"] else "",
            labels.get(r["kind"], r["kind"]), r["who"],
            _hm(conn, acc, r["at"]))
        items.append('<figure style="margin:0"><a href="/photos/file/%d%s" '
                     'target="_blank" rel="noopener"><img src="/photos/file/'
                     '%d%s" alt="%s" loading="lazy"></a><figcaption class='
                     '"muted small" style="margin-top:4px">%s</figcaption>'
                     '</figure>' % (r["id"], src, r["id"], src, esc(cap),
                                    esc(cap)))
    body = form + ('<div class="muted small" style="margin:0 4px">%s</div>'
                   % esc(_("%d photos") % total)) + (
        '<div class="card pad"><div class="gal">%s</div></div>'
        % "".join(items) if items else
        '<div class="card">%s</div>' % _empty(_("No photos for this day.")))
    if total > PHOTO_PAGE:
        from urllib.parse import urlencode
        keep = {k: v for k, v in (("d", day), ("room", room),
                                  ("who", person)) if v}

        def link(n, label):
            return ('<a class="btn" href="/m/photos?%s">%s</a>'
                    % (esc(urlencode(dict(keep, p=n))), esc(label)))
        last = (total - 1) // PHOTO_PAGE
        body += ('<div style="display:flex;gap:10px;justify-content:'
                 'space-between;align-items:center;margin:0 4px">%s<span '
                 'class="muted small">%s</span>%s</div>'
                 % (link(page - 1, _("Newer")) if page > 0 else "<span></span>",
                    esc(_("%d–%d of %d") % (
                        page * PHOTO_PAGE + 1,
                        min(total, (page + 1) * PHOTO_PAGE), total)),
                    link(page + 1, _("Older")) if page < last
                    else "<span></span>"))
    return _screen(req, body, _("Photos"))


PHOTO_PAGE = 120


def panel_room(req, card_route=False):
    """A room in the panel: today's board state when it has one, its
    repair tickets with notes and photos, and the day's cleaning
    photos (owner, 09.12 and 10.12).  A floor-plan tile can name a
    room with no task that day and still lands here."""
    acc, conn = req.account, req.conn
    room, r, day = _room_context(req, card_route)
    if r is not None:
        _key, label, colour = display_state(r)
        rows = [
            [esc(_("Status")), pill(label, colour)],
            [esc(_("Type")), esc(_(display_kind(r["kind"])))],
            [esc(_("Day")), esc(day)],
            [esc(_("Housekeeper")),
             esc(r["assignee_name"] or _("Unassigned"))],
            [esc(_("Checked by")), esc(r["checker_name"] or "—")],
            [esc(_("Marks")), esc(", ".join(t for t, on in (
                (_("Urgent"), r["urgent"]),
                (_("Guests in"), r["occupied"]), (_("DND"), r["dnd"]),
                (_("Sent back %d times") % r["returned_count"],
                 r["returned_count"])) if on) or "—")]]
    else:
        label = _("Out of sale") if room["out_of_order"] else \
            _("No task today")
        rows = [
            [esc(_("Status")),
             pill(label, "red" if room["out_of_order"] else "gray")],
            [esc(_("Room type")), esc(room["room_type"] or "—")],
            [esc(_("Day")), esc(day)],
            [esc(_("Building")), esc(room["building"] or "—")],
            [esc(_("Floor")), esc(room["floor"] or "—")]]
    body = card(table([_("What"), _("Value")], rows), _("Room"))
    if r is not None:
        body = _room_controls(req, r, day) + body
    body += _room_tickets(req, room)
    if r is not None and _can(acc, "photos.view"):
        photos = room_photos(conn, acc, r["id"])
        gal = _photo_grid(conn, acc, photos, "photo-grid grid grid-4") \
            if photos else '<div class="empty-note">%s</div>' % esc(
                _("No photos of this room on this day."))
        body += card(gal, _("Photos"), _(
            "Before and after cleaning, and the manager's check."))
    action = ('<a class="btn" href="/floorplan?date=%s">%s</a>'
              % (esc(day), esc(_("Floor plan")))) if card_route else (
                  '<a class="btn" href="/rooms?date=%s">%s</a>'
                  % (esc(day), esc(_("Back to the board"))))
    return req.page("%s %s" % (_("Room"), room["number"]), body,
                    active="/floorplan" if card_route else "/rooms",
                    subtitle=day, head_actions=action)


def _ooo_why(req, r, back):
    """Why the room is out of sale and what to do (owner, 13.12)."""
    from .web import post_button
    acc, conn = req.account, req.conn
    since = conn.execute(
        "SELECT started_at FROM room_ooo_periods WHERE room_id=? AND "
        "ended_at IS NULL ORDER BY id DESC LIMIT 1",
        (r["room_id"],)).fetchone()
    when = clock.human(conn, acc["hotel_id"], since[0]) if since else ""
    tickets = conn.execute(
        "SELECT t.id, t.title, t.status, a.full_name AS who FROM tickets t "
        "LEFT JOIN accounts a ON a.id=t.assignee_id WHERE t.room_id=? AND "
        "t.triage='ooo' AND t.status<>'closed' AND t.deleted_at=''",
        (r["room_id"],)).fetchall()
    parts = []
    if tickets and _can(acc, "tickets.view"):
        for t in tickets:
            acts = ""
            if _can(acc, "tickets.manage"):
                acts = post_button(acc, "/tickets/close", {
                    "id": t["id"], "back": back},
                    _("Repair done: close it, room back on sale"),
                    "btn small navy")
            parts.append(
                '<div style="width:100%%"><b>%s</b> <span class="sub">%s · %s'
                '</span></div><div class="rc-b">%s<a class="btn small" href="'
                '/tickets">%s</a></div>' % (
                    esc(t["title"]), esc(_(t["status"].replace(
                        "_", " ").capitalize())),
                    esc(t["who"] or _("nobody assigned")), acts,
                    esc(_("Open the repair"))))
        reason = _("A repair keeps it out of sale")
    elif tickets:
        reason = _("A repair keeps it out of sale")
    else:
        reason = _("Put out of sale by hand in Room stock")
        parts.append('<span class="sub">%s</span>' % esc(_(
            "When the room can be sold again, the owner puts it back in "
            "Room stock. If something is broken, report it below so "
            "Maintenance gets it.")))
    return ('<div style="width:100%%"><span class="pill red"><span class='
            '"dot"></span>%s</span> <span class="sub">%s</span></div>%s' % (
                esc(reason), esc(_("since %s") % when) if when else "",
                "".join(parts)))


RC_CSS = (
    ".rc{background:var(--panel);border:1px solid var(--line);border-radius:"
    "14px;padding:16px 18px;margin-bottom:14px}.rc h3{margin:0 0 4px}.rc>"
    ".sub{margin-bottom:12px;display:block}.rc-g{display:grid;grid-template-"
    "columns:170px 1fr;gap:10px 16px;align-items:center;padding:10px 0;"
    "border-top:1px solid var(--line-soft)}.rc-g>b{font-size:13px;color:"
    "var(--muted)}.rc-b{display:flex;flex-wrap:wrap;gap:6px;align-items:"
    "center}.rc-b form{display:inline-flex;gap:6px;align-items:center}.rc-b "
    ".btn.on{background:#2f5aa8 !important;border-color:#2f5aa8 !important;"
    "color:#fff !important}.rc-b select,.rc-b input{padding:6px 9px;font-"
    "size:13px;max-width:100%}.rc-b{min-width:0}.rc-g>*{min-width:0}"
    ".rc-opt{display:inline-flex;gap:4px;align-items:center;font-size:13px;"
    "padding:4px 8px;border:1px solid var(--line);border-radius:8px;cursor:"
    "pointer}.rc-opt:has(input:checked){border-color:#2f5aa8;color:"
    "var(--ink)}.rc-rush{display:flex !important;flex-wrap:wrap;width:100%;"
    "min-width:0}.rc-rush input[name=title]{flex:1 1 200px;min-width:0}"
    "@media (max-width:640px){.rc-g{grid-template-columns:1fr;gap:6px}}")


def _room_controls(req, r, day, title=None, extra="", back=None):
    """Everything a manager changes on one room, in one place (owner,
    13.12: "how does a manager set DND or raise the priority?")."""
    from .web import post_button, options as opts
    acc, conn = req.account, req.conn
    back = back or "/rooms/%d?date=%s" % (r["id"], day)
    groups = []

    def toggle(url, data, label_on, label_off, on):
        return post_button(acc, url, data, label_on if on else label_off,
                           "btn small on" if on else "btn small")
    if r["out_of_order"]:
        groups.append((_("Out of sale"), _ooo_why(req, r, back)))
    work = []
    if _can(acc, "rooms.clean") and r["status"] == "pending" and \
            not r["dnd"]:
        work.append(post_button(acc, "/rooms/start", {"id": r["id"]},
                                _("Start cleaning")))
    if _can(acc, "rooms.clean") and r["status"] == "in_progress":
        work.append(post_button(acc, "/rooms/finish", {"id": r["id"]},
                                _("Finish cleaning"), "btn small navy"))
    if _can(acc, "inspections.perform") and r["status"] == "awaiting_check":
        work.append('<a class="btn small navy" href="/inspect/%d">%s</a>' % (
            r["id"], esc(_("Check with photo"))))
    if work:
        groups.append((_("Cleaning"), "".join(work)))
    if _can(acc, "rooms.status"):
        st = r["status"]
        groups.append((_("Status"), "".join((
            post_button(acc, "/rooms/status", {"id": r["id"],
                                                "status": "done"},
                        _("Ready"), "btn small on" if st == "done"
                        else "btn small"),
            post_button(acc, "/rooms/status", {"id": r["id"],
                                                "status": "pending"},
                        _("To clean"), "btn small on" if st == "pending"
                        else "btn small"),
            '<span class="sub">%s</span>' % esc(_(
                "Set by hand; the day log keeps who and when."))))))
    marks = []
    # always offered, ready rooms included: the sign can go up at any
    # time (owner, 13.12: "where is the DND button?" on a ready room)
    if _can(acc, "dnd.manage"):
        marks.append(toggle("/rooms/flag", {"id": r["id"], "flag": "dnd",
                                            "value": "0" if r["dnd"]
                                            else "1"},
                            _("DND on — switch off"), _("DND"), r["dnd"]))
    if _can(acc, "rooms.status"):
        marks.append(toggle("/rooms/flag", {
            "id": r["id"], "flag": "occupied",
            "value": "0" if r["occupied"] else "1"},
            _("Guests in — switch off"), _("Guests in"), r["occupied"]))
        marks.append(toggle("/rooms/flag", {
            "id": r["id"], "flag": "urgent",
            "value": "0" if r["urgent"] else "1"},
            _("Urgent — switch off"), _("Urgent"), r["urgent"]))
    if marks:
        groups.append((_("Marks"), "".join(marks)))
    if r["status"] != "pending" and (_can(acc, "rooms.status") or
                                     _can(acc, "rooms.assign")):
        groups.append((_("Cleaning order"), '<span class="sub">%s</span>' %
                       esc(_("The room is ready or being cleaned. Press "
                             "\"To clean\" above to send it back to "
                             "cleaning; then the order, the housekeeper "
                             "and priority can be set here."))))
    if _can(acc, "rooms.status") and r["status"] == "pending":
        order = [
            toggle("/rooms/priority", {"id": r["id"], "on": "0" if
                                       r["priority"] else "1", "back": back},
                   _("Priority on — back to normal"),
                   _("Clean first (priority)"), r["priority"]),
            toggle("/rooms/park", {"id": r["id"], "on": "0" if r["parked"]
                                   else "1", "back": back},
                   _("On hold — release"), _("Hold: guests still in"),
                   r["parked"]),
            '<form method="post" action="/rooms/after">%s<input type="hidden"'
            ' name="id" value="%d"><input type="hidden" name="back" value="'
            '%s"><input type="time" name="at" value="%s" aria-label="%s">'
            '<button class="btn small" type="submit">%s</button></form>' % (
                csrf_field(acc), r["id"], esc(back), esc(clock.local_hm(
                    conn, acc["hotel_id"], r["not_before"]) or ""),
                esc(_("Clean after")), esc(_("Clean after")))]
        groups.append((_("Cleaning order"), "".join(order)))
    if _can(acc, "rooms.assign") and r["status"] == "pending":
        keepers = services.people_for_assignment(conn, acc, ("HOUSEKEEPER",))
        if keepers:
            from . import hk as hk_mod
            on_ids = {p["id"] for p in hk_mod.on_shift(
                conn, acc["hotel_id"], "rooms")}
            people = sorted(keepers, key=lambda k: (k["id"] not in on_ids,
                                                    k["full_name"]))
            popts = opts([(k["id"], k["full_name"] + (
                "" if k["id"] in on_ids else " · " + _("not on shift")))
                for k in people], r["assignee_id"])
            groups.append((_("Give to a housekeeper"), (
                '<form method="post" action="/rooms/rush" class="rc-rush">%s'
                '<input type="hidden" name="id" value="%d"><select name="who"'
                ' aria-label="%s">%s</select><label class="rc-opt"><input '
                'type="radio" name="when" value="next" checked> %s</label>'
                '<label class="rc-opt"><input type="radio" name="when" value='
                '"now"> %s</label><button class="btn small gold" type="submit'
                '">%s</button></form><span class="sub">%s</span>' % (
                    csrf_field(acc), r["id"], esc(_("Housekeeper")), popts,
                    esc(_("as her next room")),
                    esc(_("right now: pause her current room")),
                    esc(_("Give, with priority")), esc(_(
                        "The room stays hers (the system will not move it); "
                        "she gets a notification."))))))
            groups.append((_("Housekeeper"), (
                '<form method="post" action="/rooms/assign">%s<input type='
                '"hidden" name="id" value="%d"><select name="person">%s'
                '</select><button class="btn small" type="submit">%s'
                '</button></form><span class="sub">%s</span>' % (
                    csrf_field(acc), r["id"], opts(
                        [(k["id"], k["full_name"]) for k in keepers],
                        r["assignee_id"], _("Back to the system")),
                    esc(_("Save")), esc(_(
                        "Without priority. \"Back to the system\" takes "
                        "the room away from her; the system plans it "
                        "again."))))))
    if _can(acc, "rooms.assign") and r["status"] in ("pending",
                                                     "in_progress"):
        from . import hk
        on = [p for p in hk.on_shift(conn, acc["hotel_id"], "rooms")
              if p["id"] != r["assignee_id"] and not p["on_break"]]
        helpers = hk.helpers_of(conn, r["id"])
        groups.append((_("Send help"), (
            ('<form method="post" action="/plans/help">%s<input type="hidden"'
             ' name="id" value="%d"><select name="who" aria-label="%s">%s'
             '</select><button class="btn small navy" type="submit">%s'
             '</button></form>' % (
                 csrf_field(acc), r["id"], esc(_("Send help")), opts(
                     [(p["id"], p["full_name"]) for p in on]),
                 esc(_("Send help"))) if on else
             '<span class="sub">%s</span>' % esc(
                 _("Nobody else is free on a Rooms shift now."))) +
            ('<span class="sub">%s</span>' % esc(_("helped by %s") % ", ".join(
                helpers)) if helpers else "") +
            '<span class="sub">%s</span>' % esc(_(
                "Her own room pauses and resumes after.")))))
    if _can(acc, "day.manage") and r["status"] == "pending":
        groups.append((_("Type"), (
            '<form method="post" action="/day/kind">%s<input type="hidden" '
            'name="id" value="%d"><select name="kind">%s</select><button '
            'class="btn small" type="submit">%s</button></form>' % (
                csrf_field(acc), r["id"], opts(
                    [(k, _(services.KIND_LABEL[k]))
                     for k in services.ROOM_KINDS], r["kind"]),
                esc(_("Save"))))))
    if _can(acc, "tickets.create"):
        open_t = [] if not _can(acc, "tickets.view") else conn.execute(
            "SELECT title, urgency FROM tickets WHERE hotel_id=? AND "
            "room_id=? AND status<>'closed' AND deleted_at='' ORDER BY id",
            (acc["hotel_id"], r["room_id"])).fetchall()
        groups.append((_("Repair"), (
            '<form method="post" action="/tickets/create" class="rc-rush">%s'
            '<input type="hidden" name="room" value="%d"><input type="hidden"'
            ' name="back" value="%s"><input name="title" required maxlength='
            '"200" placeholder="%s" aria-label="%s"><select name="urgency" aria-label="%s">%s</select>'
            '<button class="btn small navy" type="submit">%s</button></form>'
            '%s' % (
                csrf_field(acc), r["room_id"], esc(back),
                esc(_("What is broken, e.g. the tap leaks")),
                esc(_("What is broken")), esc(_("Urgency")), opts(
                    [("normal", _("Normal")), ("urgent", _("Urgent")),
                     ("low", _("Low"))], "normal"),
                esc(_("Send to Maintenance")),
                '<span class="sub">%s</span>' % esc(_("Open: %s") % "; ".join(
                    t["title"] for t in open_t)) if open_t else ""))))
    if not groups:
        return ""
    return ('<style>%s</style><section class="rc" id="rc"><h3>%s</h3>'
            '<span class="sub">%s</span>%s%s</section>' % (
                RC_CSS, esc(title or _("Change this room")), esc(_(
                    "Every change works at once and is written in the day "
                    "log.")), "".join(
                    '<div class="rc-g"><b>%s</b><div class="rc-b">%s</div>'
                    '</div>' % (esc(t), h) for t, h in groups), extra))


def panel_room_card(req):
    return panel_room(req, card_route=True)


# --------------------------------------------------------- photo remarks

def page_remark_new(req):
    acc, conn = req.account, req.conn
    teams, people = remarks.recipients(conn, acc)
    groups = '<option value="">%s</option>' % esc(_("Choose…"))
    if teams:
        groups += '<optgroup label="%s">%s</optgroup>' % (esc(_("Teams")), "".join(
            '<option value="%s">%s</option>' % (esc(v), esc(_(t)))
            for v, t in teams))
    if people:
        groups += '<optgroup label="%s">%s</optgroup>' % (
            esc(_("People")), "".join(
                '<option value="%s">%s · %s</option>' % (esc(v), esc(n),
                                                         esc(_(role)))
                for v, n, role in people))
    body = (
        '<form method="post" action="/m/remark" enctype="multipart/form-data"'
        ' data-photos="1" data-step="%s" data-label="%s" style="display:flex;'
        'flex-direction:column;gap:14px">%s%s'
        '<div class="card pad" style="display:flex;flex-direction:column;'
        'gap:12px">%s%s%s%s</div><button class="btn gold" type="submit">%s'
        '%s</button></form><p class="muted small">%s</p>'
        % (esc(_("Photo remark")), esc(_("Photo remark")), csrf_field(acc),
           _photo_label("photo", _("Take photo")),
           field(_("Comment"), '<textarea name="text" maxlength="500" '
                 'required placeholder="%s"></textarea>'
                 % esc(_("What is wrong, what to do"))),
           field(_("Where"), '<select name="where">%s</select>'
                 % _where_options(conn, acc, req.query.get("room"))),
           field(_("Where exactly (optional)"), '<input type="text" name='
                 '"where_text" maxlength="300" placeholder="%s">'
                 % esc(_("e.g. 2nd floor corridor, shelf of towels"))),
           field(_("Send to"), '<select name="target" required>%s</select>'
                 % groups),
           mi("send", 20), esc(_("Send")),
           esc(_("Any place, any department: a room, a public area, the "
                 "laundry, the stock room... Maintenance gets a repair "
                 "ticket with the photo. A housekeeper with a room gets the "
                 "room back first in her list. Everybody else marks it "
                 "fixed with a photo. The person or the department and "
                 "their manager are notified; you see when it is fixed."))))
    return _screen(req, body, _("Photo remark"))


def _where_options(conn, acc, room=None):
    rooms = conn.execute("SELECT id, number FROM rooms WHERE hotel_id=? "
                         "ORDER BY building, floor, number",
                         (acc["hotel_id"],)).fetchall()
    sel = ("room:%s" % room) if room else ""
    groups = {}
    for v, label, group in remarks.places(conn, acc["hotel_id"]):
        groups.setdefault(group, []).append((v, label))

    def opt(v, label):
        return '<option value="%s"%s>%s</option>' % (
            esc(v), " selected" if v == sel else "", esc(_(label)))
    out = '<option value="">%s</option>' % esc(_("Not set"))
    for group in ("Public areas", "Other places"):
        if groups.get(group):
            out += '<optgroup label="%s">%s</optgroup>' % (
                esc(_(group)), "".join(opt(v, l) for v, l in groups[group]))
    out += '<optgroup label="%s">%s</optgroup>' % (esc(_("Rooms")), "".join(
        opt("room:%d" % r["id"], r["number"]) for r in rooms))
    return out


def act_remark(req):
    stored = req.save_uploads("photo", limit=1)
    where = req.f("where") or (("room:%s" % req.f("room"))
                               if req.f("room") else "")
    room_id, place = remarks.resolve_where(
        req.conn, req.account["hotel_id"], where, req.f("where_text"))
    rid = remarks.create(req.conn, req.account, req.h.server.app.storage_dir,
                         req.f("text"), stored[0] if stored else None,
                         req.f("target"), room_id,
                         (req.f("client_id") or "")[:64] or None,
                         place=place)
    raise Redirect("/m/remarks/%d" % rid, ("ok", _("Remark sent.")))


def _remark_chip(r):
    if r["status"] == "fixed":
        return '<span class="chip green">%s</span>' % esc(_("Fixed"))
    return '<span class="chip amber">%s</span>' % esc(_("Not fixed"))


def _to_label(r):
    if r["team"]:
        return _(remarks.TEAMS[r["team"]][0])
    return r["assignee"] or "—"


def page_remarks(req):
    acc, conn = req.account, req.conn
    boxes = [("mine", _("For me"))]
    if _can(acc, "remarks.send"):
        boxes += [("sent", _("Sent")), ("all", _("All"))]
    box = req.query.get("box") or ("sent" if _can(acc, "remarks.send") and
                                   not remarks.open_count(conn, acc)
                                   else "mine")
    if box not in dict(boxes):
        box = "mine"
    rows = remarks.listing(conn, acc, box)
    tabs = "".join('<a class="%s" href="/m/remarks?box=%s">%s</a>'
                   % ("on" if k == box else "", k, esc(label))
                   for k, label in boxes)
    items = "".join(_row(
        "/m/remarks/%d" % r["id"], "%s %s" % (_remark_chip(r), esc(
            r["text"][:80])), esc("%s%s → %s · %s" % (
                ("%s %s · " % (_("Room"), r["room_number"]))
                if r["room_number"] else (("%s · " % r["place"])
                                          if r["place"] else ""),
                r["sender"], _to_label(r),
                _hm(conn, acc, r["created_at"])))) for r in rows)
    body = ('<div class="tabs">%s</div><div class="card list">%s</div>'
            % (tabs, items or _empty(_("No remarks here."))))
    foot = ('<a class="btn gold" href="/m/remark">%s%s</a>'
            % (ic("cam"), esc(_("Photo remark")))) \
        if _can(acc, "remarks.send") else ""
    return _screen(req, body, _("Remarks"), foot=foot)


def page_remark(req):
    acc, conn = req.account, req.conn
    r = remarks.get(conn, acc, req.int_param("id"))
    d = remarks.detail(conn, r)
    gal = "".join(
        '<a href="/m/remarks/%d/photo/%s/%d" target="_blank" rel="noopener">'
        '<img src="/m/remarks/%d/photo/%s/%d" alt="%s" loading="lazy"></a>'
        % (r["id"], src, pid, r["id"], src, pid, esc(
            _("Photo of the remark") if phase == "remark" else
            _("Photo of the fix"))) for src, pid, phase in
        remarks.photos(conn, r))
    kv = [(_("Status"), _remark_chip(r)), (_("From"), esc(d["sender"])),
          (_("To"), esc(_to_label(d))),
          (_("Sent"), esc(_hm(conn, acc, r["created_at"])))]
    if d["room_number"]:
        kv.append((_("Room"), esc(d["room_number"])))
    elif d["place"]:
        kv.append((_("Where"), esc(d["place"])))
    if r["ticket_id"]:
        kv.append((_("Repair ticket"), esc(_({
            "open": "Open", "in_progress": "In progress",
            "closed": "Closed"}.get(d["ticket_status"] or "", "—")))))
    if r["day_room_id"]:
        kv.append((_("Room list"), esc(_("sent back to the housekeeper"))))
    if r["status"] == "fixed":
        kv.append((_("Fixed"), esc("%s · %s" % (
            d["fixer"] or "—", _hm(conn, acc, r["fixed_at"])))))
        if r["fix_note"]:
            kv.append((_("Note"), esc(r["fix_note"])))
    body = ('<div class="card pad"><p style="margin:0 0 12px;font-size:18px;'
            'font-weight:600">%s</p><div class="kv">%s</div></div>%s'
            % (esc(r["text"]), "".join('<span>%s</span><span>%s</span>'
                                        % (esc(k), v) for k, v in kv),
               ('<div class="card pad"><div class="gal">%s</div></div>' % gal)
               if gal else ""))
    foot = ""
    if r["ticket_id"] and r["status"] == "open" and (
            _can(acc, "tickets.work") or _can(acc, "tickets.manage")):
        foot += '<a class="btn" href="/fix/%d">%s%s</a>' % (
            r["ticket_id"], ic("wrench", 20), esc(_("Open the repair")))
    if remarks.can_fix(acc, r, conn) and not (r["ticket_id"] and
                                        _can(acc, "tickets.work")):
        foot += (
            '<form method="post" action="/m/remarks/fix" enctype="multipart/'
            'form-data" data-photos="1" data-step="%s" data-label="%s" '
            'style="display:flex;flex-direction:column;gap:10px">%s<input '
            'type="hidden" name="id" value="%d"><input type="text" name="note"'
            ' maxlength="300" placeholder="%s" aria-label="%s">%s<button '
            'class="btn green" type="submit">%s%s</button></form>'
            % (esc(_("Fixed")), esc(r["text"][:40]), csrf_field(acc),
               r["id"], esc(_("Note (optional)")), esc(_("Note (optional)")),
               _photo_label("photo", _("Photo of the fix")), ic("check"),
               esc(_("Fixed"))))
    return _screen(req, body, _("Remark"), back="/m/remarks", foot=foot)


def act_remark_fix(req):
    stored = req.save_uploads("photo", limit=1)
    remarks.fix(req.conn, req.account, req.f("id"),
                stored[0] if stored else None, req.f("note"))
    back = "/hk" if req.account["role"] in roles_mod.NO_PANEL else \
        "/m/remarks/%d" % int(req.f("id"))
    raise Redirect(back, ("ok", _("Marked fixed. Thank you!")))


def remark_photo(req):
    acc, conn = req.account, req.conn
    r = remarks.get(conn, acc, req.int_param("id"))
    src, pid = req.params.get("src"), req.int_param("pid")
    if (src, pid) not in {(s, i) for s, i, _p in remarks.photos(conn, r)}:
        raise LookupError("not found")
    table_name = {"remark": "remark_photos", "ticket": "ticket_photos",
                  "clean": "clean_photos"}[src]
    row = conn.execute("SELECT stored_name, content_type FROM %s WHERE id=?"
                       % table_name, (pid,)).fetchone()
    path = os.path.join(req.h.server.app.storage_dir,
                        os.path.basename(row["stored_name"]))
    if not os.path.isfile(path):
        raise LookupError("missing")
    with open(path, "rb") as fh:
        data = fh.read()
    return Response(data, 200, row["content_type"],
                    {"Content-Disposition": "inline"})


# --------------------------------------------------------------- repairs

def _ticket_chip(t):
    if t["triage"] == "ooo":
        return '<span class="chip red">%s</span>' % esc(_("Out of order"))
    if t["triage"] == "urgent" or t["urgency"] == "urgent":
        return '<span class="chip red">%s</span>' % esc(_("Urgent"))
    if t["status"] == "in_progress":
        return '<span class="chip blue">%s</span>' % esc(_("In progress"))
    if t["status"] == "closed":
        return '<span class="chip green">%s</span>' % esc(_("Closed"))
    return '<span class="chip gray">%s</span>' % esc(_("Open"))


def page_tickets(req):
    acc, conn = req.account, req.conn
    rows = [t for t in services.list_tickets(conn, acc, False)
            if t["status"] != "closed"]
    items = "".join(_row(
        "/m/tickets/%d" % t["id"], "%s %s" % (_ticket_chip(t),
                                              esc(t["title"])),
        esc("%s%s · %s" % (("%s %s · " % (_("Room"), t["room_number"]))
                           if t["room_number"] else "",
                           t["assignee_name"] or _("not taken yet"),
                           _hm(conn, acc, t["created_at"]))))
        for t in rows)
    body = '<div class="card list">%s</div>' % (items or _empty(
        _("No open repairs.")))
    foot = ('<a class="btn gold" href="/m/tickets/new">%s%s</a>'
            % (ic("wrench"), esc(_("New repair ticket")))) \
        if _can(acc, "tickets.create") else ""
    return _screen(req, body, _("Repairs"), foot=foot)


def page_ticket(req):
    acc, conn = req.account, req.conn
    t = services.get_ticket(conn, acc, req.int_param("id"))
    room = services._room_number(conn, t["room_id"]) if t["room_id"] else ""
    who = conn.execute("SELECT full_name FROM accounts WHERE id=?",
                       (t["created_by"],)).fetchone()
    photos = conn.execute("SELECT id, phase FROM ticket_photos WHERE "
                          "ticket_id=? ORDER BY id", (t["id"],)).fetchall()
    gal = "".join('<a href="/tickets/photo/%d" target="_blank" rel="noopener">'
                  '<img src="/tickets/photo/%d" alt="%s" loading="lazy"></a>'
                  % (p["id"], p["id"], esc(_("Photo of the problem")
                                           if p["phase"] == "problem" else
                                           _("Photo of the repair")))
                  for p in photos)
    kv = [(_("Status"), _ticket_chip(t)),
          (_("Room"), esc(room or "—")),
          (_("Reported by"), esc(who["full_name"] if who else "—")),
          (_("When"), esc(_hm(conn, acc, t["created_at"])))]
    body = ('<div class="card pad"><p style="margin:0 0 6px;font-size:18px;'
            'font-weight:600">%s</p><p class="muted" style="margin:0 0 12px">'
            '%s</p><div class="kv">%s</div></div>%s'
            % (esc(t["title"]), esc(t["details"]), "".join(
                '<span>%s</span><span>%s</span>' % (esc(k), v)
                for k, v in kv), ('<div class="card pad"><div class="gal">%s'
                                  '</div></div>' % gal) if gal else ""))
    foot = ""
    if t["status"] != "closed" and (_can(acc, "tickets.work") or
                                    _can(acc, "tickets.manage")):
        foot = '<a class="btn gold" href="/fix/%d">%s%s</a>' % (
            t["id"], ic("wrench"), esc(_("Work on it")))
    return _screen(req, body, _("Repair"), back="/m/tickets", foot=foot)


def page_ticket_new(req):
    acc, conn = req.account, req.conn
    body = (
        '<form method="post" action="/m/tickets/new" enctype="multipart/form-'
        'data" data-photos="1" data-step="%s" data-label="%s" style="display:'
        'flex;flex-direction:column;gap:14px">%s%s<div class="card pad" '
        'style="display:flex;flex-direction:column;gap:12px">%s%s%s</div>'
        '<button class="btn gold" type="submit">%s</button></form>'
        % (esc(_("Repair")), esc(_("New repair ticket")), csrf_field(acc),
           _photo_label("photo", _("Photo of the problem (optional)"),
                        required=False),
           field(_("What is broken"), '<input type="text" name="title" '
                 'maxlength="200" required>'),
           field(_("Room"), '<select name="room">%s</select>'
                 % _rooms_options(conn, acc, req.query.get("room"))),
           field(_("Urgency"), '<select name="urgency">%s</select>' % options(
               [("normal", _("Normal")), ("urgent", _("Urgent")),
                ("low", _("Low"))], "normal")),
           esc(_("Create the ticket"))))
    return _screen(req, body, _("New repair ticket"), back="/m/tickets")


def act_ticket_new(req):
    acc, conn = req.account, req.conn
    stored = req.save_uploads("photo", limit=1)
    tid = services.create_ticket(conn, acc, req.f("title"), "",
                                 req.f("urgency"), req.f("room") or None)
    if stored:
        conn.execute(
            "INSERT INTO ticket_photos(hotel_id, ticket_id, phase, "
            "stored_name, content_type, uploaded_by, uploaded_at) VALUES "
            "(?,?,'problem',?,?,?,?)", (acc["hotel_id"], tid, stored[0][0],
                                        stored[0][1], acc["id"],
                                        services._iso()))
        conn.commit()
    raise Redirect("/m/tickets/%d" % tid, ("ok", _("Ticket created.")))


# -------------------------------------------------------- guest requests

def _send_to_select(conn, acc, name="target", blank=None):
    from . import guestreq
    teams, people = guestreq.recipients(conn, acc)
    out = '<option value="">%s</option>' % esc(blank or _("Choose…"))
    if teams:
        out += '<optgroup label="%s">%s</optgroup>' % (esc(_("Teams")), "".join(
            '<option value="%s">%s</option>' % (esc(v), esc(_(t)))
            for v, t in teams))
    if people:
        out += '<optgroup label="%s">%s</optgroup>' % (esc(_("People")), "".join(
            '<option value="%s">%s · %s</option>' % (esc(v), esc(n),
                                                     esc(_(r)))
            for v, n, r in people))
    return '<select name="%s">%s</select>' % (name, out)


def _request_line(conn, acc, g):
    from . import guestreq
    to = guestreq.to_label(g)
    to = _(to) if to else (g["assignee_name"] or _("nobody yet"))
    late = guestreq.is_overdue(g)
    chip = ('<span class="chip red">%s</span>' % esc(_("Late")) if late else
            '<span class="chip blue">%s</span>' % esc(_("In progress"))
            if g["status"] == "in_progress" else
            '<span class="chip amber">%s</span>' % esc(_("New")))
    due = (" · " + _("answer by %s") % _hm(conn, acc, g["due_at"])) \
        if g["due_at"] and g["status"] != "done" else ""
    return chip, "%s%s · %s → %s%s" % (
        ("%s %s · " % (_("Room"), g["room_number"])) if g["room_number"]
        else "", g["creator_name"], _hm(conn, acc, g["created_at"]), to, due)


def page_requests(req):
    from . import guestreq
    acc, conn = req.account, req.conn
    rows = services.list_guest_requests(conn, acc)
    manage = _can(acc, "guest_requests.manage")
    items = []
    for g in rows:
        chip, sub = _request_line(conn, acc, g)
        btns = ""
        if manage and g["status"] == "new" and not g["team"] and \
                not g["assignee_id"]:
            btns += _post(acc, "/m/requests/status", _("Take it"),
                          "btn sm", {"id": g["id"], "status": "in_progress"})
        if guestreq.can_finish(conn, acc, g):
            btns += _post(acc, "/m/requests/status", _("Done"),
                          "btn sm green", {"id": g["id"], "status": "done"})
        items.append(
            '<div class="item"><div>%s %s</div><div class="muted small">%s'
            '</div>%s</div>' % (chip, esc(g["text"]), esc(sub),
                                ('<div class="two" style="margin-top:8px">%s'
                                 '</div>' % btns) if btns else ""))
    new = ""
    if _can(acc, "guest_requests.create"):
        new = ('<form method="post" action="/m/requests" class="card pad" '
               'style="display:flex;flex-direction:column;gap:12px">%s%s%s%s'
               '<button class="btn gold" type="submit">%s</button></form>'
               % (csrf_field(acc), field(_("New request"), '<input type="'
                                         'text" name="text" maxlength="1000"'
                                         ' required placeholder="%s">'
                                         % esc(_("Extra towels, late "
                                                 "check-out…"))),
                  field(_("Room"), '<select name="room">%s</select>'
                        % _rooms_options(conn, acc, req.query.get("room"))),
                  field(_("Send to"), _send_to_select(
                      conn, acc, blank=_("Nobody yet (front desk decides)"))),
                  esc(_("Add"))))
    body = new + '<div class="card list">%s</div>' % (
        "".join(items) or _empty(_("No open guest requests.")))
    return _screen(req, body, _("Guest requests"),
                   foot='<a class="btn" href="/m/requests">%s</a>'
                   % esc(_("Refresh")))


def act_request_new(req):
    from . import guestreq
    guestreq.create(req.conn, req.account, req.f("text"),
                    req.f("room") or None, req.f("target"))
    raise Redirect("/m/requests", ("ok", _("Request added.")))


def act_request_status(req):
    from . import guestreq
    acc = req.account
    if req.f("status") == "in_progress":
        services.require_cap(acc, "guest_requests.manage")
        services.assign_guest_request(req.conn, acc, req.f("id"), acc["id"])
    elif req.f("status") == "done":
        guestreq.finish(req.conn, acc, req.f("id"), req.f("note"))
    else:
        raise ValueError("bad status")
    back = "/hk" if acc["role"] in roles_mod.NO_PANEL else "/m/requests"
    raise Redirect(back, ("ok", _("Saved.")))


# --------------------------------------------------------- notifications

def page_notes(req):
    acc, conn = req.account, req.conn
    services.require_hotel_account(acc)
    notes = services.my_notifications(conn, acc)
    services.mark_notifications_read(conn, acc)
    items = []
    for n in notes:
        main = ('<b>%s</b>' if n["read_at"] is None else '%s') % esc(n["text"])
        sub = esc(_hm(conn, acc, n["created_at"]))
        link = n["link"] if (n["link"] or "").startswith("/") else ""
        if link:
            items.append(_row(esc(link), main, sub))
        else:
            items.append('<div class="item">%s<div class="muted small">%s'
                         '</div></div>' % (main, sub))
    body = '<div class="card list">%s</div>' % ("".join(items) or _empty(
        _("No notifications yet.")))
    return _screen(req, body, _("Notifications"))


# ------------------------------------------------------------ night audit

_STATE = {"done": ("Done", "green"), "issue": ("Problem", "red"),
          "skipped": ("Not needed tonight", "gray")}


def _audit_box(m):
    """The checklist's own box (owner, 10.12): the audit reads as a
    required checklist before it is even started -- an empty, inactive
    box on every point, ticked once the point is marked.  It is never
    a control itself: Done / Problem / Not needed do the marking, so
    a problem still needs its note."""
    return ('<input type="checkbox" class="audit-box" disabled%s '
            'aria-label="%s" style="width:22px;height:22px;flex:none;'
            'margin:0">' % (" checked" if m else "",
                            esc(_("Marked") if m else _("Not marked"))))


def _audit_required():
    return _("Every point is required: the audit cannot be closed "
             "until each one is marked Done, Problem or Not needed.")


def _audit_mark_form(acc, it, m, action, panel=False):
    """One marking form for the phone and the panel, so the desktop
    checklist can never drift from the phone one."""
    return (
        '<form method="post" action="%s">%s<input type="hidden" '
        'name="item" value="%d"><input type="text" name="note" '
        'maxlength="300" placeholder="%s" aria-label="%s" value="%s" '
        'style="margin-top:8px;min-height:44px;%s"><div%s>'
        '<button class="btn %s" name="state" value="done" '
        'type="submit">%s</button><button class="btn %s" name="state" '
        'value="issue" type="submit">%s</button><button class="btn" '
        'name="state" value="skipped" type="submit">%s</button></div>'
        '</form>'
        % (action, csrf_field(acc), it["id"],
           esc(_("Note (for a problem)")), esc(_("Note (for a problem)")),
           esc(m["note"] if m else ""),
           "width:100%;box-sizing:border-box;padding:10px 12px;"
           "border:1.5px solid #dbe1ec;border-radius:10px" if panel else "",
           ' style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px"'
           if panel else ' class="marks"',
           "navy" if panel else "green", esc(_("Done")),
           "danger" if panel else "red", esc(_("Problem")),
           esc(_("Not needed"))))


def _audit_close_form(acc, action, left):
    return ('<form method="post" action="%s" style="display:flex;'
            'flex-direction:column;gap:10px">%s<textarea name="note" '
            'maxlength="1000" placeholder="%s" aria-label="%s" '
            'style="width:100%%;box-sizing:border-box;min-height:64px">'
            '</textarea>'
            '<button class="btn gold" type="submit">%s</button></form>%s'
            % (action, csrf_field(acc),
               esc(_("Notes for the morning shift")),
               esc(_("Notes for the morning shift")),
               esc(_("Close the audit and hand over")),
               ('<p class="muted small center" style="margin:0">%s</p>'
                % esc(_("%d points left to mark") % left)) if left else ""))


def page_audit(req):
    acc, conn = req.account, req.conn
    audit, rows, done = nightaudit.progress(conn, acc)
    perform = _can(acc, "nightaudit.perform")
    closed = bool(audit and audit["closed_at"])
    bdate = nightaudit.business_date(conn, acc["hotel_id"])
    head = ('<div class="card pad"><div class="muted small">%s</div><div '
            'style="font-size:22px;font-weight:700">%s</div><div class="muted"'
            '>%s</div>%s</div>'
            % (esc(_("Business date")), esc(bdate), esc(
                (_("Closed by %s at %s") % (audit["closer"], _hm(
                    conn, acc, audit["closed_at"]))) if closed else
                (_("%d of %d points marked") % (done, len(rows))) if audit
                else _("Not started yet")),
                "" if closed else
                '<div class="muted small" style="margin-top:8px">%s</div>'
                % esc(_audit_required())))
    items = []
    for it, m in rows:
        state = ""
        if m:
            label, colour = _STATE[m["state"]]
            state = ('<span class="chip %s">%s</span> <span class="muted '
                     'small">%s · %s%s</span>'
                     % (colour, esc(_(label)), esc(m["who"]),
                        esc(_hm(conn, acc, m["marked_at"])),
                        (" · " + esc(m["note"])) if m["note"] else ""))
        form = ""
        if perform and audit and not closed:
            form = _audit_mark_form(acc, it, m, "/m/audit/mark")
        items.append(
            '<div class="item"><div style="display:flex;gap:10px;'
            'align-items:flex-start;flex-wrap:wrap">%s<span style="'
            'font-weight:600;flex:1;min-width:0">%s</span>%s</div>'
            '<div>%s</div>%s</div>'
            % (_audit_box(m), esc(_(it["name"])),
               "" if m else '<span class="chip gold">%s</span>'
               % esc(_("Required")), state, form))
    body = head
    if acc["role"] == "NIGHT_AUDITOR":
        # The checklist is his home (owner, 10.12), not a trap: the
        # grid with every other section is one tap away.
        body += ('<div class="card list">%s</div>'
                 % _row("/m", esc(_("All sections"))))
    body += '<div class="card">%s</div>' % "".join(items)
    foot = ""
    if perform and not audit:
        foot = _post(acc, "/m/audit/start", _("Start the night audit"),
                     "btn gold", icon="play")
    elif perform and audit and not closed:
        left = len(rows) - done
        foot = _audit_close_form(acc, "/m/audit/close", left)
    # Home for the auditor (logo, no arrow back); everybody else who
    # opens the audit as a section keeps the chevron to the grid.
    return _screen(req, body, _("Night audit"), foot=foot,
                   back=None if acc["role"] == "NIGHT_AUDITOR" else "/m")


def _audit_home(req):
    """Back to the checklist the form came from: the panel's or the
    phone's.  Decided by the route, never by anything in the form."""
    return "/night-audit" if req.path.startswith("/night-audit") \
        else "/m/audit"


def act_audit_start(req):
    nightaudit.start(req.conn, req.account)
    raise Redirect(_audit_home(req))


def act_audit_mark(req):
    nightaudit.mark(req.conn, req.account, req.f("item"), req.f("state"),
                    req.f("note"))
    raise Redirect(_audit_home(req))


def act_audit_close(req):
    morning = nightaudit.close(req.conn, req.account, req.f("note"))
    raise Redirect(_audit_home(req),
                   ("ok", _("Audit closed. The notes are in the "
                            "handover for %s.") % morning))


# ------------------------------------------------------------------ owner

_STATUS_COL = hotelinfo.STATUS_COLOR
_LEVEL = {"ok": ("OK", "green"), "warn": ("Warnings", "amber"),
          "bad": ("Problems", "red")}


def page_hotels(req):
    conn, acc = req.conn, req.account
    services.list_hotels(conn, acc)            # permission check
    owner = _can(acc, "hotels.manage")
    items = []
    for h in hotelinfo.overview(conn):
        marks = []
        if owner and h["days_left"] is not None and \
                h["days_left"] <= hotelinfo.REMIND_DAYS:
            marks.append('<span class="chip amber">%s</span>' % esc(
                _("contract: %d days") % h["days_left"]))
        if owner and h["payment"] == "overdue":
            marks.append('<span class="chip red">%s</span>'
                         % esc(_("payment overdue")))
        if h["check"]:
            label, colour = _LEVEL.get(h["check"], ("", "gray"))
            marks.append('<span class="chip %s">%s</span>' % (colour,
                                                               esc(_(label))))
        st = dict(hotelinfo.STATUSES).get(h["status"], h["status"])
        main = '%s <span class="chip %s">%s</span>' % (
            esc(h["name"]), _STATUS_COL.get(h["status"], "gray"), esc(_(st)))
        sub = esc(" · ".join(x for x in (h["city"], h["chain"],
                                         _("%d rooms") % h["rooms"]) if x))
        href = ("/m/hotels/%d" % h["id"]) if owner else \
            ("/operator/hotels/%d" % h["id"])
        items.append(_row(href, main, sub + (
            '<span style="display:flex;gap:6px;flex-wrap:wrap;margin-top:4px">'
            '%s</span>' % "".join(marks) if marks else "")))
    body = '<div class="card list">%s</div>' % ("".join(items) or _empty(
        _("No hotels yet.")))
    return _screen(req, body, _("Hotels"), status=_("Platform"))


def page_hotel(req):
    conn, acc = req.conn, req.account
    services.require_cap(acc, "hotels.manage")
    hid = req.int_param("id")
    h = conn.execute("SELECT h.*, c.name AS chain FROM hotels h LEFT JOIN "
                     "chains c ON c.id=h.chain_id WHERE h.id=?",
                     (hid,)).fetchone()
    if h is None:
        raise LookupError("not found")
    prof = hotelinfo.profile(conn, hid)
    live = hotelinfo.live_numbers(conn, hid)
    left = hotelinfo.days_left(prof)
    st = dict(hotelinfo.STATUSES).get(prof["status"], prof["status"])
    pay = dict(hotelinfo.PAYMENT).get(prof["payment_status"],
                                      prof["payment_status"] or "—")
    kv = [(_("Status"), '<span class="chip %s">%s</span>' % (
        _STATUS_COL.get(prof["status"], "gray"), esc(_(st)))),
        (_("Chain"), esc(h["chain"] or _("Independent"))),
        (_("City"), esc(prof["city"] or "—")),
        (_("Contract ends"), esc(("%s (%s)" % (prof["contract_end"], _(
            "%d days") % left)) if prof["contract_end"] and left is not None
            else "—")),
        (_("Payment"), esc(_(pay))),
        (_("People"), esc(live["people"])),
        (_("Active in 7 days"), esc(live["active_7d"])),
        (_("Open repairs"), esc(live["tickets_open"])),
        (_("Errors in 7 days"), esc(live["errors_7d"]))]
    if live["check"]:
        label, colour = _LEVEL.get(live["check"]["level"], ("", "gray"))
        kv.append((_("Last check"), '<span class="chip %s">%s</span> %s' % (
            colour, esc(_(label)), esc(live["check"]["finished_at"][:16]
                                       .replace("T", " ")))))
    contacts = hotelinfo.contacts(conn, hid)
    crow = "".join(
        _row(esc("tel:" + c["phone"]) if c["phone"] else
             esc("mailto:" + c["email"]) if c["email"] else "#",
             esc("%s · %s" % (_({"owner": "Owner", "accounting": "Accounting",
                                 "tech": "Technical"}.get(k, k)), c["name"])),
             esc(c["phone"] or c["email"] or ""))
        for k, c in sorted(contacts.items()) if c["name"])
    body = ('<div class="card pad"><div class="kv">%s</div></div>%s'
            % ("".join('<span>%s</span><span>%s</span>' % (esc(k), v)
                       for k, v in kv),
               ('<div class="card list">%s</div>' % crow) if crow else ""))
    foot = '<a class="btn" href="/admin/hotels/%d">%s%s</a>' % (
        hid, mi("panel", 20), esc(_("Full hotel card")))
    return _screen(req, body, h["name"], back="/m/hotels",
                   status=_("Hotel card"), foot=foot)


def page_system(req):
    conn = req.conn
    app = req.h.server.app
    checks = opsconsole.health(conn, app.db_path, app.backup_dir)
    errors = opsconsole.error_groups(conn, 7)
    open_err = sum(g["open_n"] or 0 for g in errors)
    levels = {}
    for h in hotelinfo.overview(conn):
        if h["check"]:
            levels[h["check"]] = levels.get(h["check"], 0) + 1
    items = "".join(
        '<div class="item"><div><span class="chip %s">%s</span> <b>%s</b></div>'
        '<div class="muted small">%s</div>%s</div>'
        % (_LEVEL.get(c["level"], ("", "gray"))[1],
           esc(_(_LEVEL.get(c["level"], (c["level"], ""))[0])),
           esc(_(c["title"])), esc(c["detail"]),
           ('<div class="small" style="margin-top:4px">%s</div>'
            % esc(c["action"])) if c["action"] else "")
        for c in checks)
    summary = ('<div class="tiles">%s%s</div>'
               % (_tile("/operator/errors", "alert", _("Errors"), open_err,
                        _("open, last 7 days"), hot=bool(open_err)),
                  _tile("/operator/hotel-checks", "hotel", _("Hotel checks"),
                        levels.get("bad", 0), _("hotels with problems"),
                        hot=bool(levels.get("bad")))))
    body = summary + '<div class="card">%s</div>' % items
    return _screen(req, body, _("System"), status=_("Platform"),
                   foot='<a class="btn" href="/operator">%s%s</a>'
                   % (mi("panel", 20), esc(_("Full system page"))))


# ------------------------------------------------- panel pages (desktop)

def panel_night_audit(req):
    """The desktop checklist itself, not a table pointing at the
    phone: it is the Night Auditor's main page after signing in
    (owner, 10.12), so it carries the same points, the same required
    boxes before the start and the same Done / Problem / Not needed
    and closing as /m/audit.  History and the hotel's own points
    stay below it."""
    acc, conn = req.account, req.conn
    audit, rows, done = nightaudit.progress(conn, acc)
    perform = _can(acc, "nightaudit.perform")
    closed = bool(audit and audit["closed_at"])
    bdate = nightaudit.business_date(conn, acc["hotel_id"])
    items = []
    for it, m in rows:
        if m:
            label, colour = _STATE[m["state"]]
            state = ('%s <span class="muted">%s · %s%s</span>'
                     % (pill(_(label), colour), esc(m["who"]),
                        esc(_hm(conn, acc, m["marked_at"])),
                        (" · " + esc(m["note"])) if m["note"] else ""))
        else:
            state = pill(_("Required"), "gold")
        form = _audit_mark_form(acc, it, m, "/night-audit/mark",
                                panel=True) \
            if perform and audit and not closed else ""
        items.append(
            '<div style="padding:12px 0;border-bottom:1px solid '
            '#e7ecf3"><div style="display:flex;gap:10px;align-items:'
            'flex-start;flex-wrap:wrap">%s<span style="font-weight:600;'
            'flex:1;min-width:0">%s</span>%s</div>%s</div>'
            % (_audit_box(m), esc(_(it["name"])), state, form))
    state = (_("Closed by %s") % audit["closer"]) if closed else \
        (_("%d of %d points marked") % (done, len(rows)) if audit
         else _("Not started yet"))
    tonight = "".join(items)
    if not closed:
        tonight = ('<p class="muted" style="margin:0 0 6px">%s</p>'
                   % esc(_audit_required())) + tonight
    if perform and not audit:
        tonight += ('<form method="post" action="/night-audit/start" '
                    'class="mt">%s<button class="btn gold" type="submit">'
                    '%s</button></form>'
                    % (csrf_field(acc), esc(_("Start the night audit"))))
    elif perform and audit and not closed:
        tonight += ('<div class="mt">%s</div>' % _audit_close_form(
            acc, "/night-audit/close", len(rows) - done))
    out = card(tonight, _("Business date %s") % bdate, state)
    hist = nightaudit.history(conn, acc)
    out += card(table([_("Business date"), _("Started"), _("Closed"),
                       _("Problems"), _("Note")], [[
                           esc(h["business_date"]),
                           esc(h["starter"]), esc(("%s · %s" % (
                               h["closer"], _hm(conn, acc, h["closed_at"])))
                               if h["closed_at"] else _("not closed")),
                           str(h["issues"]), esc(h["note"][:120])]
                           for h in hist], _("No audits yet.")),
                _("History"))
    if _can(acc, "settings.manage"):
        lines = [[esc(_(it["name"])), pill(_("On"), "green") if it["active"]
                  else pill(_("Off"), "gray"),
                  post_button(acc, "/night-audit/item", {
                      "id": it["id"], "active": 0 if it["active"] else 1},
                      _("Switch off") if it["active"] else _("Switch on"))]
                 for it in nightaudit.items(conn, acc["hotel_id"], False)]
        add = ('<form method="post" action="/night-audit/item" class="mt" '
               'style="display:flex;gap:8px;align-items:end;flex-wrap:wrap">'
               '%s%s<button class="btn navy" type="submit">%s</button></form>'
               % (csrf_field(acc), field(_("New point"), '<input name="name" '
                                         'maxlength="200" required>'),
                  esc(_("Add"))))
        out += card(table([_("Point"), _("State"), ""], lines) + add,
                    _("Checklist of this hotel"),
                    _("Points switched off stay in old audits."))
    return req.page(_("Night audit"), out, active="/night-audit")


def act_night_item(req):
    if req.f("name"):
        nightaudit.add_item(req.conn, req.account, req.f("name"))
    else:
        nightaudit.set_item_active(req.conn, req.account, req.f("id"),
                                   req.f("active") == "1")
    raise Redirect("/night-audit", ("ok", _("Saved.")))


def panel_remarks(req):
    acc, conn = req.account, req.conn
    rows = remarks.listing(conn, acc, "all", 300)
    trs = [[esc(_hm(conn, acc, r["created_at"])),
            pill(_("Fixed"), "green") if r["status"] == "fixed" else
            pill(_("Not fixed"), "gold"),
            '<a href="/m/remarks/%d">%s</a>' % (r["id"], esc(r["text"][:100])),
            esc(r["room_number"] or r["place"] or ""), esc(r["sender"]),
            esc(_to_label(r))] for r in rows]
    return req.page(_("Photo remarks"), card(table(
        [_("Sent"), _("Status"), _("Remark"), _("Where"), _("From"),
         _("To")],
        trs, _("No remarks yet.")), _("Photo remarks"), _(
            "Any place, any department. A remark to Maintenance is also a "
            "repair ticket; to a housekeeper with a room, the room goes back "
            "to her list; everybody else marks it fixed with a photo.")),
        active="/remarks", head_actions='<a class="btn gold" href='
        '"/m/remark">%s</a>' % esc(_("New photo remark")))


def panel_menu(req):
    """Every section and page the role may open (the phone's bottom bar
    shows four sections and "More" leads here)."""
    from .web import nav_groups
    acc = req.account
    out = []
    for label, _ico, _first, pages in nav_groups(acc):
        out.append(card('<div style="display:flex;flex-wrap:wrap;gap:8px">'
                        '%s</div>' % "".join(
                            '<a class="btn" href="%s">%s</a>' % (p, esc(_(l)))
                            for p, l in pages), _(label)))
    return req.page(_("All sections"), "".join(out), active="/menu")


# -------------------------------------------------------------- routes

# ------------------------------------------------------------ team access

def page_staff(req):
    """The GM's phone: the team and a QR access card for anybody, new or
    not (owner, 12.12: access is given from the mobile app)."""
    acc, conn = req.account, req.conn
    services.require_cap(acc, "staff.manage")
    people = services.hotel_staff(conn, acc)
    rows = "".join(_row("/m/staff/%d" % p["id"], esc(p["full_name"]),
                        esc("%s · %s" % (roles_mod.title(p["role"]),
                                         p["username"] or p["email"] or "")),
                        "" if p["active"] else pill(_("blocked"), "gray"))
                   for p in people if p["id"] != acc["id"])
    body = ('<a class="btn gold" href="/m/staff/new">%s%s</a>'
            '<div class="card">%s</div>'
            % (mi("qr", 20), esc(_("New person + QR card")),
               rows or _empty(_("Nobody yet."))))
    return _screen(req, body, _("Team access"))


def page_staff_new(req):
    acc, conn = req.account, req.conn
    services.require_cap(acc, "staff.manage")
    enabled = set(services.hotel_enabled_roles(conn, acc["hotel_id"]))
    roles = [(r, roles_mod.title(r))
             for r in roles_mod.assignable_roles(acc["role"]) if r in enabled]
    body = (
        '<form method="post" action="/m/staff/new" class="card pad" style='
        '"display:flex;flex-direction:column;gap:12px">%s%s%s%s%s%s'
        '<button class="btn gold" type="submit">%s%s</button></form>'
        '<p class="muted small">%s</p>'
        % (csrf_field(acc),
           field(_("Full name"), '<input type="text" name="name" required '
                 'autocomplete="off">'),
           field(_("Role"), '<select name="role" required>%s</select>'
                 % options(roles, "HOUSEKEEPER")),
           field(_("Login name"), '<input type="text" name="username" '
                 'required autocapitalize="none" spellcheck="false" placeholder='
                 '"maria.lopez">', _("Letters, digits, dots. Must be "
                                    "unique.")),
           field(_("E-mail (optional)"), '<input type="email" name='
                 '"email">'),
           field(_("Phone (optional)"), '<input type="tel" name="phone" '
                 'inputmode="tel">', _("To send the card by SMS or WhatsApp.")),
           mi("qr", 20), esc(_("Create and show the QR card")),
           esc(_("Nobody needs a password from you: the person scans the "
                 "card and chooses her own."))))
    return _screen(req, body, _("New person"), back="/m/staff")


def act_staff_new(req):
    import secrets
    pid = services.create_staff(
        req.conn, req.account, full_name=req.f("name"), role=req.f("role"),
        email=req.f("email"), phone=req.f("phone"),
        password=secrets.token_urlsafe(18), username=req.f("username"))
    req.audit("staff_created", target=req.f("username") or req.f("email"),
              detail=req.f("role"))
    return _staff_card(req, pid)


def page_staff_person(req):
    acc, conn = req.account, req.conn
    services.require_cap(acc, "staff.manage")
    p = services._person(conn, acc, req.int_param("id"))
    rows = [(_("Role"), roles_mod.title(p["role"])),
            (_("Login"), p["username"] or p["email"] or "—"),
            (_("Phone"), p["phone"] or "—"),
            (_("Status"), _("active") if p["active"] else _("blocked"))]
    info = "".join('<div class="row" style="cursor:default"><span class="t">'
                   '<span class="muted small" style="display:block">%s</span>'
                   '%s</span></div>' % (esc(k), esc(v)) for k, v in rows)
    act = ('<form method="post" action="/m/staff/card">%s<input type="hidden"'
           ' name="id" value="%d"><button class="btn gold" type="submit" '
           'style="width:100%%">%s%s</button></form><p class="muted small">'
           '%s</p>' % (csrf_field(acc), p["id"], mi("qr", 20),
                       esc(_("Show the QR access card")),
                       esc(_("For a new phone, a forgotten password or a "
                             "first sign-in. The old card stops working."))))\
        if p["active"] else ""
    return _screen(req, '<div class="card">%s</div>%s' % (info, act),
                   p["full_name"], back="/m/staff")


def act_staff_card(req):
    return _staff_card(req, int(req.f("id")))


def _staff_card(req, person_id):
    """The card on the GM's screen: the person scans it right there, or
    the GM sends the link by SMS, WhatsApp or e-mail."""
    from . import invites, qr
    d = invites.make(req, person_id)
    share = "".join(
        '<a class="btn" href="%s"%s>%s</a>' % (esc(href), extra, esc(label))
        for href, label, extra in (
            (d["sms"], _("SMS"), ""),
            (d["whatsapp"], "WhatsApp", ' target="_blank" rel="noopener"'),
            (d["mail"], _("E-mail"), "")) if href)
    body = (
        '<div class="card pad" style="text-align:center">'
        '<div style="font-size:20px;font-weight:700">%s</div>'
        '<div class="muted">%s · %s</div>'
        '<div style="background:#fff;margin:14px auto 8px;max-width:300px">'
        '%s</div><div class="muted small">%s</div>'
        '<div style="margin-top:10px">%s <b>%s</b></div></div>'
        '<div class="card pad"><div class="muted small" style="margin-bottom:'
        '8px">%s</div><div class="two">%s</div><input readonly value="%s" '
        'aria-label="%s" type="text" style="margin-top:10px;width:100%%;'
        'font-size:13px">'
        '</div><p class="muted small">%s</p>'
        % (esc(d["person"]["full_name"]), esc(d["role"]), esc(d["hotel"]),
           qr.svg(d["url"], 280),
           esc(_("Let her point the phone camera at this screen.")),
           esc(_("Login:")), esc(d["login"]),
           esc(_("Or send the link")), share, esc(d["url"]),
           esc(_("Link")),
           esc(_("One use only. Valid until %s. A new card cancels this "
                 "one.") % d["until"])))
    return Response(_screen(req, body, _("Access card"), back="/m/staff"),
                    headers={"Cache-Control": "no-store",
                             "Referrer-Policy": "no-referrer"})


def register(app):
    app.add(G, "/m", "AUTH", page_home)
    app.add(G, "/m/staff", "HOTEL:staff.manage", page_staff)
    app.add(G, "/m/staff/new", "HOTEL:staff.manage", page_staff_new)
    app.add(P, "/m/staff/new", "HOTEL:staff.manage", act_staff_new)
    app.add(G, r"/m/staff/(?P<id>\d+)", "HOTEL:staff.manage",
            page_staff_person)
    app.add(P, "/m/staff/card", "HOTEL:staff.manage", act_staff_card)
    app.add(G, "/me", "AUTH", page_me)
    app.add(G, "/menu", "AUTH", panel_menu)
    app.add(P, "/me/lang", "AUTH", act_me_lang)
    app.add(G, "/m/state", "AUTH", page_state)
    app.add(G, "/m/rooms", "HOTEL:rooms.view", page_rooms)
    app.add(G, "/m/photos", "HOTEL:photos.view", page_photos)
    app.add(G, r"/rooms/(?P<id>\d+)", "HOTEL:rooms.view", panel_room)
    app.add(G, r"/rooms/card/(?P<id>\d+)", "HOTEL:rooms.view",
            panel_room_card)
    app.add(G, r"/m/rooms/(?P<id>\d+)", "HOTEL:rooms.view", page_room)
    app.add(G, r"/m/rooms/card/(?P<id>\d+)", "HOTEL:rooms.view",
            page_room_card)
    app.add(P, "/m/rooms/flag", "HOTEL:rooms.view", act_room_flag)
    app.add(G, "/m/remark", "HOTEL:remarks.send", page_remark_new)
    app.add(P, "/m/remark", "HOTEL:remarks.send", act_remark)
    app.add(G, "/m/remarks", "AUTH", page_remarks)
    app.add(G, r"/m/remarks/(?P<id>\d+)", "AUTH", page_remark)
    app.add(G, r"/m/remarks/(?P<id>\d+)/photo/(?P<src>remark|ticket|clean)/"
            r"(?P<pid>\d+)", "AUTH", remark_photo)
    app.add(P, "/m/remarks/fix", "AUTH", act_remark_fix)
    app.add(G, "/m/tickets", "HOTEL:tickets.view", page_tickets)
    app.add(G, r"/m/tickets/(?P<id>\d+)", "HOTEL:tickets.view", page_ticket)
    app.add(G, "/m/tickets/new", "HOTEL:tickets.create", page_ticket_new)
    app.add(P, "/m/tickets/new", "HOTEL:tickets.create", act_ticket_new)
    app.add(G, "/m/requests", "HOTEL:guest_requests.view", page_requests)
    app.add(P, "/m/requests", "HOTEL:guest_requests.create", act_request_new)
    app.add(P, "/m/requests/status", "AUTH", act_request_status)
    app.add(G, "/m/notes", "AUTH", page_notes)
    app.add(G, "/m/audit", "HOTEL:nightaudit.view", page_audit)
    app.add(P, "/m/audit/start", "HOTEL:nightaudit.perform", act_audit_start)
    app.add(P, "/m/audit/mark", "HOTEL:nightaudit.perform", act_audit_mark)
    app.add(P, "/m/audit/close", "HOTEL:nightaudit.perform", act_audit_close)
    app.add(G, "/m/hotels", ("hotels.manage", "platform.view_hotels"),
            page_hotels)
    app.add(G, r"/m/hotels/(?P<id>\d+)", "hotels.manage", page_hotel)
    app.add(G, "/m/system", "platform.tech", page_system)
    app.add(G, "/night-audit", "HOTEL:nightaudit.view", panel_night_audit)
    app.add(P, "/night-audit/start", "HOTEL:nightaudit.perform",
            act_audit_start)
    app.add(P, "/night-audit/mark", "HOTEL:nightaudit.perform",
            act_audit_mark)
    app.add(P, "/night-audit/close", "HOTEL:nightaudit.perform",
            act_audit_close)
    app.add(P, "/night-audit/item", "HOTEL:settings.manage", act_night_item)
    app.add(G, "/remarks", "HOTEL:remarks.send", panel_remarks)
