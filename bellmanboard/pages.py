"""Hotel workspace pages and actions.  Each route declares the capability
it needs; the service layer re-checks capability, hotel and record
rules."""
import json
import os
from datetime import timedelta, date as date_cls

from . import clock, modules, payroll, pms, reports, services, stats
from . import roles as roles_mod
from .i18n import _
from .web import (Redirect, Response, bar_chart, card, csrf_field, donut,
                  esc, field, line_chart, options, pill, post_button, seg,
                  table, bare_page, multi_line_chart)

# Board display (etalon status classes)
def display_state(r):
    if r["out_of_order"]:
        return "oos", _("Out of sale"), "red"
    if r["dnd"] and r["status"] != "done":
        return "dnd", _("DND"), "gray"
    if r["status"] == "done":
        return "ready", _("Ready"), "green"
    if r["status"] == "in_progress":
        return "cleaning", _("Cleaning"), "blue"
    if r["status"] == "awaiting_check":
        return "stayover", _("Awaiting check"), "violet"
    if r["kind"] in ("stayover", "stayover_full"):
        return "stayover", _("Stayover"), "violet"
    return "toclean", _("To clean"), "amber"


TILE_ORDER = [("ready", "Ready", "available for check-in", "green"),
              ("toclean", "To clean", "check-outs waiting", "amber"),
              ("cleaning", "Cleaning", "in progress now", "blue"),
              ("stayover", "Stayover", "stayovers and checks", "violet"),
              ("dnd", "DND", "do not disturb", "gray"),
              ("oos", "Out of sale", "blocked rooms", "red")]


def _day(req):
    value = req.query.get("date") or req.today()
    return services._date(value)


def _date_form(action, day, extra=""):
    return ('<form method="get" action="%s" style="display:flex;gap:8px;'
            'align-items:end;flex-wrap:wrap">%s%s<button class="btn navy" '
            'type="submit">%s</button></form>'
            % (action, field(_("Date"), '<input type="date" name="date" '
                             'value="%s">' % esc(day)), extra,
               esc(_("Show"))))


def _elapsed(started):
    mins = clock.minutes_between(started, clock.iso())
    if mins is None:
        return ""
    mins = int(mins)
    return "%dh %02dm" % (mins // 60, mins % 60) if mins >= 60 \
        else "%d min" % mins


# ------------------------------------------------------------------ rooms

def page_rooms(req):
    acc, conn = req.account, req.conn
    day = _day(req)
    rows = services.day_board(conn, acc, day)
    b_filter = req.query.get("b", "all")
    s_filter = req.query.get("s", "all")
    counts = {k: 0 for k, *_r in TILE_ORDER}
    for r in rows:
        counts[display_state(r)[0]] += 1
    tiles = "".join(
        '<div class="card status-tile %s"><div class="n">%d</div>'
        '<div class="l">%s</div><div class="d">%s</div></div>'
        % (cls, counts[k], esc(_(label)), esc(_(desc)))
        for k, label, desc, cls in TILE_ORDER)
    buildings = sorted({r["building"] or "" for r in rows})
    bseg = seg("/rooms", "b", [("all", _("All buildings"))] + [
        (b, "%s · %d" % (b or _("No building"),
                         sum(1 for r in rows if (r["building"] or "") == b)))
        for b in buildings], b_filter, {"date": day, "s": s_filter}) \
        if len(buildings) > 1 else ""
    sseg = seg("/rooms", "s", [("all", _("All statuses"))] + [
        (k, _(label)) for k, label, _d, _c in TILE_ORDER], s_filter,
        {"date": day, "b": b_filter})
    shown = [r for r in rows
             if (b_filter == "all" or (r["building"] or "") == b_filter)
             and (s_filter == "all" or display_state(r)[0] == s_filter)]
    sees_time = roles_mod.sees_timers(acc)
    grid = []
    for r in shown:
        state, label, _c = display_state(r)
        timer = ""
        if sees_time and r["status"] == "in_progress" and \
                r["session_started"]:
            timer = '<div class="rt">⏱ %s</div>' % esc(
                _elapsed(r["session_started"]))
        bottom = r["assignee_name"] or _("Unassigned")
        if r["status"] == "done" and r["checker_name"]:
            bottom = r["checker_name"]
        flags = []
        if r["urgent"]:
            flags.append("⚑")
        if r["occupied"]:
            flags.append("OCC")
        grid.append(
            '<a class="room st-%s" href="/rooms/%d"><div class="rn">%s %s'
            '</div><div class="rs"><span class="dot"></span>%s</div><div '
            'class="rb">%s</div>%s</a>'
            % (state, r["id"], esc(r["number"]), esc(" ".join(flags)),
               esc(label), esc(bottom), timer))
    count_label = _("Showing %d of %d rooms") % (len(shown), len(rows))
    board = ('<div style="display:flex;gap:14px;flex-wrap:wrap;align-items:'
             'center;margin:14px 0">%s%s<span class="sub">%s</span></div>'
             '<div class="card card-pad"><div class="room-grid">%s</div>'
             '</div>' % (bseg, sseg, esc(count_label), "".join(grid) or
                         '<div class="empty-note">%s</div>' % esc(
                             _("No rooms on this day yet. Load the day on "
                               "the Day page."))))
    manage = _rooms_actions(req, shown, day)
    actions = ""
    if roles_mod.has_cap(acc, "tv.view"):
        actions = ('<a class="btn" href="/rooms/tv" target="bellman-tv" '
                   'rel="noopener">%s</a>' % esc(_("Open on a second "
                                                    "screen")))
    attention = _attention(req) if day == req.today() else ""
    return req.page(_("Rooms"), attention + _date_form("/rooms", day) +
                    '<div class="grid grid-6 mt">%s</div>' % tiles + board
                    + manage, subtitle="%s · %s" % (acc["hotel_name"], day),
                    head_actions=actions)


def _rooms_actions(req, rows, day):
    acc, conn = req.account, req.conn
    can_assign = roles_mod.has_cap(acc, "rooms.assign")
    can_clean = roles_mod.has_cap(acc, "rooms.clean")
    can_check = roles_mod.has_cap(acc, "inspections.perform")
    can_status = roles_mod.has_cap(acc, "rooms.status")
    can_dnd = roles_mod.has_cap(acc, "dnd.manage")
    can_photo = roles_mod.has_cap(acc, "photos.upload")
    if not any((can_assign, can_clean, can_check, can_status, can_dnd)):
        return ""
    keepers = services.people_for_assignment(conn, acc, ("HOUSEKEEPER",)) \
        if can_assign else []
    out = []
    for r in rows:
        acts = []          # main buttons; the rest go under "More"
        more = []
        if can_clean and r["status"] == "pending" and not r["dnd"]:
            acts.append(post_button(acc, "/rooms/start",
                                    {"id": r["id"]}, _("Start")))
        if can_clean and r["status"] == "in_progress":
            acts.append(post_button(acc, "/rooms/finish",
                                    {"id": r["id"]}, _("Finish"),
                                    "btn small navy"))
        if can_check and r["status"] == "awaiting_check":
            acts.append('<a class="btn small navy" href="/inspect/%d">%s</a>'
                        % (r["id"], esc(_("Check with photo"))))
        if can_dnd and r["status"] != "done":
            more.append(post_button(acc, "/rooms/flag", {
                "id": r["id"], "flag": "dnd", "value": "0" if r["dnd"]
                else "1"}, _("DND off") if r["dnd"] else _("DND")))
        if can_status:
            more.append(post_button(acc, "/rooms/flag", {
                "id": r["id"], "flag": "urgent",
                "value": "0" if r["urgent"] else "1"},
                _("Not urgent") if r["urgent"] else _("Urgent")))
            if r["status"] == "pending":
                more.append(post_button(acc, "/rooms/priority", {
                    "id": r["id"], "on": "0" if r["priority"] else "1",
                    "back": "/rooms?date=%s" % day},
                    _("Normal order") if r["priority"] else _("Priority")))
                more.append(post_button(acc, "/rooms/park", {
                    "id": r["id"], "on": "0" if r["parked"] else "1",
                    "back": "/rooms?date=%s" % day},
                    _("Release") if r["parked"] else _("Guests in: hold")))
                more.append(
                    '<form method="post" action="/rooms/after" style="display:'
                    'inline-flex;gap:4px;align-items:center">%s<input type='
                    '"hidden" name="id" value="%d"><input type="hidden" name='
                    '"back" value="/rooms?date=%s"><input type="time" name='
                    '"at" value="%s" aria-label="%s" style="width:110px">'
                    '<button class="btn small" type="submit">%s</button>'
                    '</form>' % (csrf_field(acc), r["id"], esc(day),
                                 esc(clock.local_hm(conn, acc["hotel_id"],
                                                    r["not_before"]) or ""),
                                 esc(_("Clean after")), esc(_("Clean after"))))
            more.append(post_button(acc, "/rooms/flag", {
                "id": r["id"], "flag": "occupied",
                "value": "0" if r["occupied"] else "1"},
                _("Vacant") if r["occupied"] else _("Occupied")))
        assign = ""
        if can_assign and keepers:
            assign = ('<form method="post" action="/rooms/assign" '
                      'class="inline">%s<input type="hidden" name="id" '
                      'value="%d"><select name="person">%s</select> '
                      '<button class="btn small" type="submit">%s</button>'
                      '</form>' % (csrf_field(acc), r["id"], options(
                          [(k["id"], k["full_name"]) for k in keepers],
                          r["assignee_id"], _("Unassigned")),
                          esc(_("Assign"))))
        photo = ""
        if can_photo and r["status"] in ("in_progress", "awaiting_check",
                                          "done"):
            photo = ('<form method="post" action="/photos/upload" '
                     'enctype="multipart/form-data" class="inline">%s'
                     '<input type="hidden" name="id" value="%d">'
                     '<select name="phase"><option value="before">%s</option>'
                     '<option value="after" selected>%s</option></select> '
                     '<input type="file" name="photo" accept="image/*" '
                     'capture="environment" required> <button class="btn '
                     'small" type="submit">%s</button></form>'
                     % (csrf_field(acc), r["id"], esc(_("Before")),
                        esc(_("After")), esc(_("Upload"))))
        _st, label, colour = display_state(r)
        marks = "".join(pill(t, c) for t, c, on in (
            (_("Priority"), "gold", r["priority"]),
            (_("On hold") + ((" " + _("until") + " " + clock.local_hm(
                conn, acc["hotel_id"], r["hold_until"]))
                if r["hold_until"] else ""), "gray", r["parked"]),
            (_("Paused"), "gray", r["paused_at"]),
            (_("Pinned"), "blue", r["pinned"]),
            (_("after %s") % clock.local_hm(conn, acc["hotel_id"],
                                             r["not_before"]), "amber",
             r["not_before"] and r["status"] == "pending")) if on)
        if photo:
            more.append(photo)
        if more:
            acts.append('<details class="more"><summary class="btn small">'
                        '%s</summary><div class="more-body">%s</div>'
                        '</details>' % (esc(_("More")), "".join(more)))
        out.append(['<span style="white-space:nowrap">%s</span>'
                    % esc(r["number"]), pill(label, colour) + " " + marks,
                    esc(_(services.KIND_LABEL.get(r["kind"], r["kind"]))),
                    "".join(acts), assign])
    from . import hk
    crew = hk.on_shift(conn, acc["hotel_id"], None)
    crew_html = ('<div class="sub" style="margin-bottom:10px">%s: %s</div>'
                 % (esc(_("On shift")), esc(", ".join(
                     "%s (%s%s)" % (p["full_name"], _({"rooms": "Rooms",
                                    "laundry": "Laundry", "areas":
                                    "Public Areas"}.get(p["activity"], "")),
                                    ", " + _("break") if p["on_break"]
                                    else "") for p in crew)
                     or _("nobody yet")))) if can_assign else ""
    return card(crew_html + table(
        [_("Room"), _("Status"), _("Type"), _("Actions"),
         _("Assigned to")], out).replace("<table>", '<table class="compact">',
                                         1), _("Work on the board"),
        _("The system plans housekeepers' rooms by itself. Assigning a "
          "room by hand pins it to that person."))


def act_room_start(req):
    services.start_clean(req.conn, req.account, req.f("id"))
    raise Redirect(req.h._back_target(req.path))


def act_room_finish(req):
    services.finish_clean(req.conn, req.account, req.f("id"))
    raise Redirect(req.h._back_target(req.path))


def act_room_check(req):
    services.check_room(req.conn, req.account, req.f("id"),
                        passed=req.f("result") == "pass",
                        note=req.f("note"))
    raise Redirect(req.h._back_target(req.path))


def act_room_assign(req):
    services.assign_room(req.conn, req.account, req.f("id"),
                         req.f("person") or None)
    raise Redirect(req.h._back_target(req.path))


def act_room_flag(req):
    services.set_room_flag(req.conn, req.account, req.f("id"),
                           req.f("flag"), req.f("value") == "1")
    raise Redirect(req.h._back_target(req.path))


def _tv_floor_key(group):
    (building, floor), _rooms = group
    digits = "".join(ch for ch in floor if ch.isdigit())
    return (building, int(digits) if digits else 0, floor)


def tv_board_html(req):
    """The live part of the TV board: counts and rooms by floor. Statuses
    only, never cleaning times or names of who is slow."""
    acc, conn = req.account, req.conn
    day = req.today()
    rows = services.day_board(conn, acc, day)
    where = {r["id"]: (r["building"] or "", r["floor"] or "")
             for r in conn.execute("SELECT id, building, floor FROM rooms "
                                   "WHERE hotel_id=?", (acc["hotel_id"],))}
    counts = {k: 0 for k, *_r in TILE_ORDER}
    floors = {}
    for r in rows:
        state, label, _c = display_state(r)
        counts[state] += 1
        marks = ""
        if r["kind"] == "arrival" and r["status"] != "done":
            marks += '<span class="mk arr">%s</span>' % esc(_("Arrival"))
        if (r["urgent"] or r["priority"]) and r["status"] != "done":
            marks += '<span class="mk urg">%s</span>' % esc(_("Urgent"))
        floors.setdefault(where.get(r["room_id"], ("", "")), []).append(
            '<div class="room st-%s"><div class="rn">%s</div><div class="rs">'
            '<span class="dot"></span>%s</div>%s</div>' % (
                state, esc(r["number"]), esc(label),
                '<div class="mks">%s</div>' % marks if marks else ""))
    head = "".join('<div class="tv-count st-%s"><div class="n">%d</div>'
                   '<div class="l">%s</div></div>' % (k, counts[k],
                                                      esc(_(label)))
                   for k, label, _d, _c in TILE_ORDER)
    blocks = []
    for (building, floor), tiles in sorted(floors.items(),
                                           key=_tv_floor_key):
        title = " · ".join(x for x in (building, floor and _("Floor %s")
                                       % floor) if x)
        blocks.append('<section class="tv-floor">%s<div class="room-grid">'
                      '%s</div></section>' % (
                          '<h2>%s</h2>' % esc(title) if title else "",
                          "".join(tiles)))
    if not blocks:
        blocks.append('<div class="tv-empty">%s</div>' % esc(
            _("No rooms on the board today yet.")))
    return ('<div class="tv-counts">%s</div>%s' % (head, "".join(blocks)))


def page_tv(req):
    """Board for a TV or a second monitor: open it in its own window, drag
    the window to that screen, press Full screen.  It refreshes itself;
    without a connection it says so and keeps the last picture."""
    acc = req.account
    if req.query.get("part") == "1":
        return Response(tv_board_html(req), 200, "text/html; charset=utf-8",
                        {"Cache-Control": "no-store"})
    body = (
        '<div class="tv-body" data-hotel-tz="%s"><header class="tv-head">'
        '<h1>%s</h1><div class="tv-clock" id="tv-clock"></div>'
        '<div class="tv-state" id="tv-state" data-ok="%s" data-off="%s" '
        'data-login="%s"></div><div class="tv-tools"><button class="btn" '
        'type="button" id="tv-full">%s</button><button class="btn" '
        'type="button" id="tv-night">%s</button><a class="btn" href="/rooms"'
        ' id="tv-exit">%s</a></div></header><main id="tv-live">%s</main>'
        '</div><script src="/assets/tv.js" defer></script>' % (
            esc(str(clock.hotel_tz(req.conn, acc["hotel_id"]))),
            esc(acc["hotel_name"]), esc(_("Updated %s")),
            esc(_("No connection since %s — showing the last picture")),
            esc(_("Signed out — open the board again from Rooms")),
            esc(_("Full screen")), esc(_("Night mode")), esc(_("Exit")),
            tv_board_html(req)))
    return bare_page(_("TV board"), body, body_class="tv-screen")


def page_floorplan(req):
    acc, conn = req.account, req.conn
    day = _day(req)
    rows = services.day_board(conn, acc, day)
    on_board = {r["room_id"]: r for r in rows}
    rooms = services.list_rooms(conn, acc)
    floors = {}
    for room in rooms:
        floors.setdefault((room["building"] or "", room["floor"] or ""),
                          []).append(room)
    out = []
    for (b, f), group in sorted(floors.items()):
        cells = []
        for room in sorted(group, key=lambda x: (x["grid_x"] or 0,
                                                 x["number"])):
            r = on_board.get(room["id"])
            if r:
                state, label, _c = display_state(r)
            elif room["out_of_order"]:
                state, label = "oos", _("Out of sale")
            else:
                state, label = "ready", _("No task today")
            # Every tile opens the room card (owner, 10.12), including
            # a room with no task on the date being looked at.
            cells.append('<a class="room st-%s" href="/rooms/card/%d?date='
                         '%s"><div class="rn">%s</div><div class="rs"><span '
                         'class="dot"></span>%s</div><div class="rb">%s</div>'
                         '</a>' % (state, room["id"], esc(day),
                                   esc(room["number"]), esc(label),
                                   esc(room["room_type"])))
        out.append(card('<div class="fp-grid">%s</div>' % "".join(cells),
                        ("%s — " % b if b else "") + (
                            "%s %s" % (_("Floor"), f) if f else _("Rooms"))))
    return req.page(_("Floor plan"), _date_form("/floorplan", day)
                    + ("".join(out) or card(_("Add rooms in Room stock."))))


# --------------------------------------------------------------------- day

def page_day(req):
    acc, conn = req.account, req.conn
    day = _day(req)
    board = services.day_board(conn, acc, day)
    hotel = conn.execute("SELECT * FROM hotels WHERE id=?",
                         (acc["hotel_id"],)).fetchone()
    connection = pms.get_connection(conn, acc["hotel_id"])
    status = _("not connected")
    if connection:
        status = "%s · %s · %s" % (connection["system"],
                                   connection["last_sync_at"][:16]
                                   .replace("T", " ") or _("never"),
                                   connection["last_detail"] or "")
    summary = card(
        '<div class="sub">%s</div><div class="sub">%s: %s</div>'
        % (esc(_("%d rooms on the board · %d unassigned") % (
            len(board), sum(1 for r in board if not r["assignee_id"]))),
           esc(_("PMS")), esc(status)), _("Day %s") % day)
    manual = _day_rooms_table(req, day, board)
    upload = card(
        '<form method="post" action="/day/upload" enctype="multipart/'
        'form-data">%s%s<button class="btn navy" type="submit">%s</button>'
        '</form>' % (csrf_field(acc), field(
            _("PMS export file (.csv or .json)"),
            '<input type="file" name="file" accept=".csv,.json,.txt" '
            'required>', _("Read with the hotel's PMS profile (Settings → "
                           "PMS). Rooms already in work are not changed.")),
            esc(_("Upload"))), _("PMS file"))
    laundry = ""
    if roles_mod.has_cap(acc, "laundry.view"):
        laundry = _laundry_block(req, day)
    return req.page(_("Day"), _date_form("/day", day) + summary + manual
                    + upload + laundry, subtitle=hotel["timezone"])


def _laundry_block(req, day):
    acc, conn = req.account, req.conn
    l_rows = [[esc(r["full_name"]), esc(r["item"]), esc(r["loads"]),
               esc(r["minutes"])] for r in services.day_laundry(
                   conn, acc, day)]
    a_rows = [[esc(r["full_name"]), esc(r["zone"]), esc(r["minutes"])]
              for r in services.day_areas(conn, acc, day)]
    forms = ""
    if roles_mod.has_cap(acc, "laundry.manage"):
        people = services.people_for_assignment(
            conn, acc, ("HOUSEKEEPER", "HKS", "EHK"))
        popts = options([(p["id"], p["full_name"]) for p in people])
        forms = (
            '<div class="grid grid-2 mt"><form method="post" action='
            '"/day/laundry">%s<input type="hidden" name="date" value="%s">'
            '%s%s%s%s<button class="btn navy" type="submit">%s</button>'
            '</form><form method="post" action="/day/area">%s<input '
            'type="hidden" name="date" value="%s">%s%s%s<button class="btn '
            'navy" type="submit">%s</button></form></div>'
            % (csrf_field(acc), esc(day),
               field(_("Who"), '<select name="person">%s</select>' % popts),
               field(_("Item"), '<input name="item" placeholder="Towels">'),
               field(_("Loads"), '<input type="number" name="loads" '
                     'min="0" value="1">'),
               field(_("Minutes"), '<input type="number" name="minutes" '
                     'min="0" value="60">'), esc(_("Add laundry")),
               csrf_field(acc), esc(day),
               field(_("Who"), '<select name="person">%s</select>' % popts),
               field(_("Zone"), '<input name="zone" placeholder="Lobby" '
                     'required>'),
               field(_("Minutes"), '<input type="number" name="minutes" '
                     'min="0" value="30">'), esc(_("Add zone"))))
    return card(table([_("Who"), _("Item"), _("Loads"), _("Minutes")],
                      l_rows) + '<div class="mt"></div>' +
                table([_("Who"), _("Zone"), _("Minutes")], a_rows) + forms,
                _("Laundry and public areas"))


DAY_FLAGS = (("dnd", "DND"), ("occupied", "Guests in"), ("urgent", "Urgent"))


def _room_order(r):
    num = r["number"]
    digits = "".join(ch for ch in num if ch.isdigit())
    return (r["building"] or "", r["floor"] or "",
            int(digits) if digits else 0, num)


def _day_rooms_table(req, day, board):
    """The day's rooms as a table: a type per room (buttons) and the
    DND / guests in / urgent marks. Replaces the old typed list
    ('101 checkout'), owner decision 08.12."""
    acc, conn = req.account, req.conn
    on_board = {r["number"]: r for r in board}
    rooms = sorted(conn.execute(
        "SELECT id, number, building, floor FROM rooms WHERE hotel_id=? "
        "AND out_of_order=0", (acc["hotel_id"],)).fetchall(),
        key=_room_order)
    if not rooms:
        return card('<div class="empty-note">%s</div>' % esc(
            _("Add rooms in Room stock first.")), _("Rooms for the day"))
    rows, group = [], None
    for room in rooms:
        where = " · ".join(x for x in (room["building"],
                                       room["floor"] and _("Floor %s")
                                       % room["floor"]) if x)
        if where != group:
            group = where
            if where:
                rows.append('<tr class="group"><td colspan="3">%s</td></tr>'
                            % esc(where))
        cur = on_board.get(room["number"])
        locked = cur is not None and cur["status"] != "pending"
        choices = [] if cur is not None else [("", _("Not today"))]
        choices += [(k, _(services.KIND_LABEL[k]))
                    for k in services.ROOM_KINDS]
        chosen = cur["kind"] if cur is not None else ""
        if locked:
            kind_html = '<span class="sub">%s · %s</span>' % (
                esc(_(services.KIND_LABEL.get(cur["kind"], ""))),
                esc(_("in work, not changed")))
        else:
            kind_html = '<div class="seg">%s</div>' % "".join(
                '<label><input type="radio" name="k%d" value="%s"%s>'
                '<span>%s</span></label>' % (
                    room["id"], k, " checked" if k == chosen else "",
                    esc(label)) for k, label in choices)
        flags = "".join(
            '<label class="chk"><input type="checkbox" name="%s%d" '
            'value="1"%s%s> %s</label>' % (
                f, room["id"],
                " checked" if cur is not None and cur[f] else "",
                " disabled" if locked else "", esc(_(label)))
            for f, label in DAY_FLAGS)
        rows.append('<tr><td><b>%s</b></td><td>%s</td><td class="flags">%s'
                    '</td></tr>' % (esc(room["number"]), kind_html, flags))
    return card(
        '<form method="post" action="/day/manual">%s<input type="hidden" '
        'name="date" value="%s"><div class="table-wrap"><table '
        'class="day-rooms"><thead><tr><th>%s</th><th>%s</th><th>%s</th>'
        '</tr></thead><tbody>%s</tbody></table></div><div class="mt" '
        'style="display:flex;gap:10px;flex-wrap:wrap"><button class="btn '
        'gold" type="submit">%s</button></div></form><div class="mt">%s'
        '</div>' % (csrf_field(acc), esc(day), esc(_("Room")),
                    esc(_("Type")), esc(_("Marks")), "".join(rows),
                    esc(_("Save the day")),
                    post_button(acc, "/day/all", {"date": day,
                                                  "kind": "stayover"},
                                _("Put every room on the board as "
                                  "stayover"))),
        _("Rooms for the day"))


def act_day_manual(req):
    entries = []
    for room in req.conn.execute("SELECT id, number FROM rooms WHERE "
                                 "hotel_id=?", (req.account["hotel_id"],)):
        kind = req.f("k%d" % room["id"])
        if kind not in services.ROOM_KINDS:
            continue
        entries.append((room["number"], kind, {
            f: req.f("%s%d" % (f, room["id"])) == "1"
            for f, _label in DAY_FLAGS}))
    res = services.load_day(req.conn, req.account, req.f("date"), entries)
    _flash_load(res, "/day?date=" + req.f("date"))


def _flash_load(res, back):
    msg = _("%d rooms loaded.") % res["updated"]
    if res["unknown"]:
        msg += " " + _("Not in the room stock: %s") % ", ".join(
            res["unknown"][:20])
        raise Redirect(back, ("err", msg))
    raise Redirect(back, ("ok", msg))


def act_day_all(req):
    res = services.add_all_rooms_to_day(req.conn, req.account, req.f("date"),
                                        req.f("kind") or "stayover")
    _flash_load(res, "/day?date=" + req.f("date"))


def act_day_upload(req):
    if "file" not in req.files:
        raise ValueError(_("Choose a file."))
    status, detail = pms.upload(req.conn, req.account, req.files["file"][1])
    raise Redirect("/day", ("ok" if status == "ok" else "err", detail))


def act_day_kind(req):
    services.set_room_kind(req.conn, req.account, req.f("id"), req.f("kind"))
    raise Redirect(req.h._back_target(req.path))


def act_day_laundry(req):
    services.add_laundry(req.conn, req.account, req.f("person"),
                         req.f("loads") or 0, req.f("minutes") or 0,
                         req.f("date"), req.f("item"))
    raise Redirect("/day?date=" + req.f("date"), ("ok", _("Saved.")))


def act_day_area(req):
    services.add_public_area(req.conn, req.account, req.f("person"),
                             req.f("zone"), req.f("minutes") or 0,
                             req.f("date"))
    raise Redirect("/day?date=" + req.f("date"), ("ok", _("Saved.")))


# ---------------------------------------------------------------- tickets

TRIAGE_LABEL = {"": "", "ooo": "Out of order", "urgent": "Urgent",
                "deferred": "Deferred"}


def page_tickets(req):
    acc, conn = req.account, req.conn
    rows = services.list_tickets(conn, acc)
    can_manage = roles_mod.has_cap(acc, "tickets.manage")
    techs = services.people_for_assignment(conn, acc, ("MAINTENANCE",)) \
        if can_manage else []
    cards = []
    for t in rows:
        acts = []
        if can_manage:
            acts.append(
                '<form method="post" action="/tickets/assign" class="inline">'
                '%s<input type="hidden" name="id" value="%d"><select '
                'name="person">%s</select> <button class="btn small" '
                'type="submit">%s</button></form>'
                % (csrf_field(acc), t["id"], options(
                    [(p["id"], p["full_name"]) for p in techs],
                    t["assignee_id"], _("Nobody")), esc(_("Assign"))))
            acts.append(
                '<form method="post" action="/tickets/triage" class="inline">'
                '%s<input type="hidden" name="id" value="%d"><select '
                'name="triage">%s</select> <button class="btn small" '
                'type="submit">%s</button></form>'
                % (csrf_field(acc), t["id"], options(
                    [(k, _(v) or _("No triage"))
                     for k, v in TRIAGE_LABEL.items()], t["triage"]),
                    esc(_("Triage"))))
        mine = t["assignee_id"] == acc["id"] or can_manage
        if t["status"] == "open" and mine:
            acts.append(post_button(acc, "/tickets/start", {"id": t["id"]},
                                    _("Start")))
        if t["status"] in ("open", "in_progress") and mine:
            acts.append(post_button(acc, "/tickets/close", {"id": t["id"]},
                                    _("Close"), "btn small navy"))
        if can_manage:
            acts.append(post_button(acc, "/tickets/delete", {"id": t["id"]},
                                    _("Delete"), "btn small danger"))
        colour = {"urgent": "red", "normal": "amber", "low": "gray"}.get(
            t["urgency"], "gray")
        tri = pill(_(TRIAGE_LABEL[t["triage"]]), "red") if t["triage"] \
            else ""
        timer = ""
        if roles_mod.sees_timers(acc) and t["status"] == "in_progress" and \
                t["started_at"]:
            timer = " · ⏱ " + esc(_elapsed(t["started_at"]))
        cards.append(
            '<div class="q-row"><span class="pill %s">%s</span>%s<div '
            'class="q-main"><h4>%s</h4><p>%s %s · %s · %s · %s%s</p><p>%s</p>'
            '</div><div class="q-actions">%s</div></div>'
            % (colour, esc(_(t["urgency"].title())), tri, esc(t["title"]),
               esc(_("Room")), esc(t["room_number"] or "—"),
               esc(t["creator_name"]),
               esc(t["assignee_name"] or _("nobody assigned")),
               esc(_(t["status"].replace("_", " "))), timer,
               esc(t["details"]) + "".join(
                   ' <a href="/tickets/photo/%d" target="_blank" rel="noopener">'
                   '%s</a>' % (ph["id"], esc(_("Photo")))
                   for ph in conn.execute(
                       "SELECT id FROM ticket_photos WHERE ticket_id=?",
                       (t["id"],))), "".join(acts)))
    create = ""
    if roles_mod.has_cap(acc, "tickets.create"):
        rooms = services.list_rooms(conn, acc)
        create = card(
            '<form method="post" action="/tickets/create">%s%s%s%s%s'
            '<button class="btn gold" type="submit">%s</button></form>'
            % (csrf_field(acc),
               field(_("Title"), '<input name="title" required maxlength='
                     '"200">'),
               field(_("Details"), '<input name="details" maxlength="2000">'),
               field(_("Room"), '<select name="room">%s</select>' % options(
                   [(r["id"], r["number"]) for r in rooms], blank="—")),
               field(_("Urgency"), '<select name="urgency">%s</select>'
                     % options([("low", _("Low")), ("normal", _("Normal")),
                                ("urgent", _("Urgent"))], "normal")),
               esc(_("Create ticket"))), _("New repair ticket"))
    body = ('<div class="card card-pad">%s</div>' % "".join(cards)
            if cards else '<div class="empty-note">%s</div>'
            % esc(_("No open repair tickets.")))
    return req.page(_("Repair tickets"), body + create)


def act_ticket_create(req):
    services.create_ticket(req.conn, req.account, req.f("title"),
                           req.f("details"), req.f("urgency") or "normal",
                           req.f("room") or None)
    raise Redirect("/tickets", ("ok", _("Ticket created.")))


def act_ticket_assign(req):
    services.assign_ticket(req.conn, req.account, req.f("id"),
                           req.f("person"))
    raise Redirect("/tickets")


def act_ticket_triage(req):
    services.triage_ticket(req.conn, req.account, req.f("id"),
                           req.f("triage"))
    raise Redirect("/tickets")


def act_ticket_start(req):
    services.work_ticket(req.conn, req.account, req.f("id"), "in_progress")
    raise Redirect("/tickets")


def act_ticket_close(req):
    services.work_ticket(req.conn, req.account, req.f("id"), "closed")
    raise Redirect("/tickets", ("ok", _("Ticket closed.")))


def act_ticket_delete(req):
    services.delete_ticket(req.conn, req.account, req.f("id"))
    req.audit("ticket_deleted", target=req.f("id"))
    raise Redirect("/tickets")


# ---------------------------------------------------------- guest requests

def page_guest_requests(req):
    acc, conn = req.account, req.conn
    show_done = req.query.get("all") == "1"
    rows = services.list_guest_requests(conn, acc, show_done)
    can_manage = roles_mod.has_cap(acc, "guest_requests.manage")
    from . import guestreq
    from .mobilepages import _request_line, _send_to_select
    send_sel = _send_to_select(conn, acc, blank=_("Send to…")) \
        if can_manage else ""
    out = []
    for g in rows:
        acts = []
        if can_manage and g["status"] != "done":
            acts.append(
                '<form method="post" action="/guest-requests/send" '
                'class="inline">%s<input type="hidden" name="id" value="%d">'
                '%s <button class="btn small" type="submit">%s</button>'
                '</form>' % (csrf_field(acc), g["id"], send_sel,
                             esc(_("Send"))))
        if guestreq.can_finish(conn, acc, g):
            acts.append(post_button(acc, "/guest-requests/status",
                                    {"id": g["id"], "status": "done"},
                                    _("Done"), "btn small navy"))
        if can_manage and g["status"] != "done":
            acts.append(post_button(acc, "/guest-requests/delete",
                                    {"id": g["id"]}, _("Delete"),
                                    "btn small danger"))
        colour = {"new": "amber", "in_progress": "blue",
                  "done": "green"}[g["status"]]
        if guestreq.is_overdue(g):
            colour = "red"
        _chip, sub = _request_line(conn, acc, g)
        out.append('<div class="q-row">%s<div class="q-main"><h4>%s</h4>'
                   '<p>%s</p></div><div class="q-actions">%s</div></div>'
                   % (pill(_("Late") if colour == "red" else
                           _(g["status"].replace("_", " ")), colour),
                      esc(g["text"]), esc(sub), "".join(acts)))
    create = ""
    if roles_mod.has_cap(acc, "guest_requests.create"):
        rooms = services.list_rooms(conn, acc)
        create = card(
            '<form method="post" action="/guest-requests/create">%s%s%s%s'
            '<button class="btn gold" type="submit">%s</button></form>'
            % (csrf_field(acc), field(_("Request"), '<input name="text" '
                                      'required maxlength="1000">'),
               field(_("Room"), '<select name="room">%s</select>' % options(
                   [(r["id"], r["number"]) for r in rooms], blank="—")),
               field(_("Send to"), _send_to_select(
                   conn, acc, blank=_("Nobody yet (front desk decides)"))),
               esc(_("Add request"))), _("New guest request"))
    if roles_mod.has_cap(acc, "settings.manage"):
        create += card(
            '<form method="post" action="/guest-requests/minutes" class="'
            'inline">%s<input type="number" name="minutes" min="5" max="1440"'
            ' value="%d" style="width:90px"> <button class="btn small" type='
            '"submit">%s</button></form>' % (
                csrf_field(acc), guestreq.answer_minutes(conn,
                                                         acc["hotel_id"]),
                esc(_("Save"))), _("Time to answer, minutes"),
            _("After this time a request not done is Late and the managers "
              "get an alert."))
    toggle = '<a class="btn small" href="/guest-requests%s">%s</a>' % (
        "" if show_done else "?all=1",
        esc(_("Hide done") if show_done else _("Show done")))
    body = ('<div class="card card-pad">%s</div>' % "".join(out) if out
            else '<div class="empty-note">%s</div>' % esc(
                _("No open guest requests.")))
    return req.page(_("Guest requests"), body + create, head_actions=toggle)


def act_gr_create(req):
    from . import guestreq
    guestreq.create(req.conn, req.account, req.f("text"),
                    req.f("room") or None, req.f("target"))
    raise Redirect("/guest-requests", ("ok", _("Request added.")))


def act_gr_assign(req):
    services.assign_guest_request(req.conn, req.account, req.f("id"),
                                  req.f("person"))
    raise Redirect("/guest-requests")


def act_gr_status(req):
    from . import guestreq
    if req.f("status") == "done":
        guestreq.finish(req.conn, req.account, req.f("id"))
    else:
        services.set_guest_request_status(req.conn, req.account, req.f("id"),
                                          req.f("status"))
    raise Redirect("/guest-requests")


def act_gr_send(req):
    from . import guestreq
    guestreq.send_to(req.conn, req.account, req.f("id"), req.f("target"))
    raise Redirect("/guest-requests", ("ok", _("Sent.")))


def act_gr_minutes(req):
    from . import guestreq
    guestreq.set_answer_minutes(req.conn, req.account, req.f("minutes"))
    raise Redirect("/guest-requests", ("ok", _("Saved.")))


def act_gr_delete(req):
    services.delete_guest_request(req.conn, req.account, req.f("id"))
    req.audit("guest_request_deleted", target=req.f("id"))
    raise Redirect("/guest-requests")


# ---------------------------------------------------------------- supplies

def page_supplies(req):
    acc, conn = req.account, req.conn
    can_manage = roles_mod.has_cap(acc, "supplies.manage")
    can_stock = roles_mod.has_cap(acc, "supplies.stock")
    items = services.list_supplies(conn, acc, include_inactive=can_manage)
    low = [i for i in items if i["active"] and i["stock"] < i["par_level"]]
    rows = []
    for it in items:
        acts = []
        if can_stock and it["active"]:
            acts.append(
                '<form method="post" action="/supplies/move" class="inline">'
                '%s<input type="hidden" name="id" value="%d"><select '
                'name="reason">%s</select><input type="number" name="qty" '
                'value="1" min="1" style="width:70px"> <button class="btn '
                'small" type="submit">%s</button></form>'
                % (csrf_field(acc), it["id"], options(
                    [("restock", _("Restock +")), ("use", _("Use −")),
                     ("adjust", _("Correct −"))]), esc(_("Save"))))
        if can_manage:
            acts.append(post_button(acc, "/supplies/toggle", {
                "id": it["id"], "active": "0" if it["active"] else "1"},
                _("Deactivate") if it["active"] else _("Activate")))
        state = pill(_("below par"), "red") if it in low else ""
        if not it["active"]:
            state = pill(_("inactive"), "gray")
        rows.append([esc(it["category_name"] or "—"),
                     esc(it["subcategory_name"] or ""),
                     '<a href="/supplies/item/%d">%s</a>' % (it["id"],
                                                            esc(it["name"])),
                     "%s %s" % (esc(it["stock"]), esc(it["unit"])),
                     esc(it["par_level"]), state, "".join(acts)])
    body = card(table([_("Category"), _("Subcategory"), _("Item"),
                       _("In stock"), _("Par"), "", ""], rows),
                _("Stock"), _("%d items below par") % len(low))
    if can_manage:
        cats = conn.execute("SELECT * FROM supply_categories WHERE "
                            "hotel_id=? ORDER BY name",
                            (acc["hotel_id"],)).fetchall()
        subs = conn.execute(
            "SELECT s.*, c.name AS cat FROM supply_subcategories s JOIN "
            "supply_categories c ON c.id=s.category_id WHERE s.hotel_id=? "
            "ORDER BY c.name, s.name", (acc["hotel_id"],)).fetchall()
        copts = options([(c["id"], c["name"]) for c in cats], blank="—")
        sopts = options([(s["id"], "%s · %s" % (s["cat"], s["name"]))
                         for s in subs], blank="—")
        body += (
            '<div class="grid grid-3">%s%s%s</div>'
            % (card('<form method="post" action="/supplies/category">%s%s'
                    '<button class="btn navy" type="submit">%s</button>'
                    '</form>' % (csrf_field(acc), field(
                        _("Name"), '<input name="name" required>'),
                        esc(_("Add category"))), _("Category")),
               card('<form method="post" action="/supplies/subcategory">%s'
                    '%s%s<button class="btn navy" type="submit">%s</button>'
                    '</form>' % (csrf_field(acc), field(
                        _("Category"), '<select name="category" required>'
                        '%s</select>' % copts), field(
                        _("Name"), '<input name="name" required>'),
                        esc(_("Add subcategory"))), _("Subcategory")),
               card('<form method="post" action="/supplies/item">%s%s%s%s%s'
                    '%s%s<button class="btn gold" type="submit">%s</button>'
                    '</form>' % (
                        csrf_field(acc),
                        field(_("Item"), '<input name="name" required>'),
                        field(_("Unit"), '<input name="unit" value="pcs">'),
                        field(_("Par level"), '<input type="number" '
                              'name="par" value="0" min="0">'),
                        field(_("In stock"), '<input type="number" '
                              'name="stock" value="0" min="0">'),
                        field(_("Category"), '<select name="category">%s'
                              '</select>' % copts),
                        field(_("Subcategory"), '<select name="sub">%s'
                              '</select>' % sopts), esc(_("Add item"))),
                    _("Item"))))
        edit_rows = [[esc(it["name"]), (
            '<form method="post" action="/supplies/edit" class="inline">%s'
            '<input type="hidden" name="id" value="%d"><input name="name" '
            'value="%s" style="width:140px"> <input name="unit" value="%s" '
            'style="width:60px"> <input type="number" name="par" value="%d" '
            'min="0" style="width:70px"> <select name="sub">%s</select> '
            '<button class="btn small" type="submit">%s</button></form>'
            % (csrf_field(acc), it["id"], esc(it["name"]), esc(it["unit"]),
               it["par_level"], options(
                   [(s["id"], "%s · %s" % (s["cat"], s["name"]))
                    for s in subs], it["subcategory_id"], "—"),
               esc(_("Save"))))] for it in items]
        body += card(table([_("Item"), _("Edit")], edit_rows),
                     _("Edit items"))
    return req.page(_("Supplies"), body)


def act_sup_category(req):
    services.add_supply_category(req.conn, req.account, req.f("name"))
    raise Redirect("/supplies")


def act_sup_subcategory(req):
    services.add_supply_subcategory(req.conn, req.account,
                                    req.f("category"), req.f("name"))
    raise Redirect("/supplies")


def act_sup_item(req):
    sub = req.f("sub")
    cat = req.f("category")
    if sub and not cat:
        row = services._row(req.conn, "supply_subcategories", sub,
                            req.account["hotel_id"])
        cat = row["category_id"]
    services.add_supply_item(req.conn, req.account, req.f("name"),
                             req.f("unit") or "pcs", req.f("par") or 0,
                             cat or None, sub or None, req.f("stock") or 0)
    raise Redirect("/supplies", ("ok", _("Item added.")))


def act_sup_edit(req):
    sub = req.f("sub")
    cat = None
    if sub:
        cat = services._row(req.conn, "supply_subcategories", sub,
                            req.account["hotel_id"])["category_id"]
    services.update_supply_item(req.conn, req.account, req.f("id"),
                                name=req.f("name"), unit=req.f("unit"),
                                par_level=req.f("par"), category_id=cat,
                                subcategory_id=sub or None)
    raise Redirect("/supplies", ("ok", _("Saved.")))


def act_sup_toggle(req):
    services.set_supply_item_active(req.conn, req.account, req.f("id"),
                                    req.f("active") == "1")
    raise Redirect("/supplies")


def act_sup_move(req):
    qty = int(req.f("qty") or 0)
    if qty <= 0:
        raise ValueError("bad quantity")
    reason = req.f("reason")
    services.move_stock(req.conn, req.account, req.f("id"),
                        qty if reason == "restock" else -qty, reason)
    raise Redirect("/supplies", ("ok", _("Stock updated.")))


# ------------------------------------------------------- journal, handover

def page_day_log(req):
    acc, conn = req.account, req.conn
    day = _day(req)
    person = req.query.get("person", "")
    t_from, t_to = req.query.get("from", ""), req.query.get("to", "")
    rows = services.day_log(conn, acc, day,
                            int(person) if person.isdigit() else None,
                            t_from or None, t_to or None)
    people = conn.execute(
        "SELECT DISTINCT a.id, a.full_name FROM day_log d JOIN accounts a ON "
        "a.id=d.actor_id WHERE d.hotel_id=? AND d.date=? ORDER BY "
        "a.full_name", (acc["hotel_id"], day)).fetchall()
    form = ('<form method="get" action="/day-log" style="display:flex;gap:'
            '10px;flex-wrap:wrap;align-items:end">%s%s%s%s<button class="btn '
            'navy" type="submit">%s</button> <a class="btn" href="/day-log">'
            '%s</a></form>'
            % (field(_("Date"), '<input type="date" name="date" value="%s">'
                     % esc(day)),
               field(_("Person"), '<select name="person">%s</select>'
                     % options([(p["id"], p["full_name"]) for p in people],
                               person, _("Everyone"))),
               field(_("Time from"), '<input type="time" name="from" '
                     'value="%s">' % esc(t_from)),
               field(_("Time to"), '<input type="time" name="to" value="%s">'
                     % esc(t_to)), esc(_("Filter")), esc(_("Reset"))))
    lines = "".join(
        '<div class="log-line"><span class="lt mono">%s</span><span>%s '
        '<span class="sub">(%s)</span> — %s %s <span class="sub">%s</span>'
        '</span></div>' % (esc(hm), esc(r["actor_name"]),
                           esc(roles_mod.title(r["actor_role"])),
                           esc(_(r["action"].replace("_", " "))),
                           esc(r["room_number"]), esc(r["details"]))
        for hm, r in rows)
    return req.page(_("Day log"), card(form) + card(
        lines or '<div class="empty-note">%s</div>' % esc(_("Nothing found."))
    ))


def page_handover(req):
    acc, conn = req.account, req.conn
    day = _day(req)
    items = services.handover_open_items(conn, acc, day)
    comments = services.handover_comments(conn, acc, day)
    blocks = [
        card(table([_("Room"), _("Status"), _("Type")], [
            [esc(r["number"]), esc(_(r["status"].replace("_", " "))),
             esc(_(services.KIND_LABEL.get(r["kind"], r["kind"])))]
            for r in items["rooms_open"]], _("All rooms are done.")),
            _("Rooms not finished")),
        card(table([_("Ticket"), _("Room"), _("Status")], [
            [esc(t["title"]), esc(t["room_number"] or "—"),
             esc(_(t["status"].replace("_", " ")) + (
                 " · " + _(TRIAGE_LABEL[t["triage"]]) if t["triage"]
                 else ""))] for t in items["tickets_open"]],
            _("No open repair tickets.")), _("Open repair tickets")),
        card(table([_("Request"), _("Room"), _("Status")], [
            [esc(g["text"]), esc(g["room_number"] or "—"),
             esc(_(g["status"].replace("_", " ")))]
            for g in items["requests_open"]], _("No open guest requests.")),
            _("Open guest requests")),
        card(table([_("Spot check"), _("Room")], [
            [pill(_("Missed"), "red"), esc(m["room_number"] or "—")]
            for m in items["missed_checks"]], _("No missed spot checks.")),
            _("Missed spot checks")),
    ]
    clines = "".join(
        '<div class="log-line"><span class="lt mono">%s</span><span><b>%s'
        '</b> <span class="sub">(%s)</span> — %s</span></div>'
        % (esc(clock.local_hm(conn, acc["hotel_id"], c["created_at"])),
           esc(c["author_name"]), esc(roles_mod.title(c["author_role"])),
           esc(c["text"])) for c in comments)
    form = ""
    if roles_mod.has_cap(acc, "handover.comment"):
        form = ('<form method="post" action="/handover/comment" class="mt">'
                '%s<input type="hidden" name="date" value="%s">%s<button '
                'class="btn gold" type="submit">%s</button></form>'
                % (csrf_field(acc), esc(day), field(
                    _("Comment for the next shift"),
                    '<textarea name="text" rows="3" required maxlength="2000">'
                    '</textarea>'), esc(_("Add comment"))))
    return req.page(_("Handover"), _date_form("/handover", day) +
                    '<div class="grid grid-2">%s</div>' % "".join(blocks) +
                    card((clines or '<div class="empty-note">%s</div>'
                          % esc(_("No comments yet."))) + form,
                         _("Shift comments")))


def act_handover_comment(req):
    services.add_handover_comment(req.conn, req.account, req.f("text"),
                                  req.f("date") or None)
    raise Redirect("/handover?date=" + (req.f("date") or req.today()))


# ---------------------------------------------------- inspections, photos

def page_inspections(req):
    acc, conn = req.account, req.conn
    day = _day(req)
    if day == req.today():
        services.run_spot_check_triggers(conn, acc["hotel_id"])
    tasks = services.list_spot_checks(conn, acc, day)
    can = roles_mod.has_cap(acc, "inspections.perform")
    rows = []
    for t in tasks:
        colour = {"pending": "amber", "done": "green", "missed": "red"}[
            t["status"]]
        act = ""
        if can and t["status"] == "pending" and t["room_id"]:
            act = ('<form method="post" action="/room-inspections/complete" '
                   'enctype="multipart/form-data" class="inline">%s<input '
                   'type="hidden" name="id" value="%d"><input type="file" '
                   'name="photo" accept="image/*" capture="environment" '
                   'required> <button class="btn small navy" type="submit">'
                   '%s</button></form>' % (csrf_field(acc), t["id"],
                                           esc(_("Complete with photo"))))
        rows.append([esc(clock.local_hm(conn, acc["hotel_id"],
                                        t["trigger_at"])
                         if roles_mod.sees_timers(acc) else ""),
                     esc(t["room_number"] or _("waiting for a ready room")),
                     esc(t["assignee_name"] or "—"),
                     pill(_(t["status"].title()), colour), act])
    awaiting = [r for r in services.day_board(conn, acc, day)
                if r["status"] == "awaiting_check"]
    checks = ""
    if can and awaiting:
        checks = card(table([_("Room"), _("Cleaned by"), ""], [
            [esc(r["number"]), esc(r["assignee_name"] or "—"),
             '<a class="btn small navy" href="/inspect/%d">%s</a>'
             % (r["id"], esc(_("Check with photo")))]
            for r in awaiting]), _("Rooms waiting for a check"),
            _("Open on a phone: /inspect"))
    return req.page(_("Room Inspections"), _date_form(
        "/room-inspections", day) + checks + card(
        table([_("Time"), _("Room"), _("Checker"), _("Status"), ""], rows,
              _("No spot checks yet today.")),
        _("Random spot checks"),
        _("A spot check counts only with a photo. Unfinished checks become "
          "Missed at the end of the day and appear in the Handover.")))


def act_inspection_complete(req):
    stored, ctype = req.save_upload("photo")
    if not stored:
        raise ValueError(_("A photo is required."))
    services.complete_spot_check(req.conn, req.account, req.f("id"), stored,
                                 ctype)
    raise Redirect("/room-inspections", ("ok", _("Spot check completed.")))


def act_photo_upload(req):
    stored, ctype = req.save_upload("photo")
    if not stored:
        raise ValueError(_("Choose a photo."))
    services.add_clean_photo(req.conn, req.account, req.f("id"),
                             req.f("phase") or "after", stored, ctype)
    raise Redirect(req.h._back_target(req.path), ("ok", _("Photo saved.")))


PHOTO_KIND_LABELS = {"before": "Before cleaning", "after": "After cleaning",
                     "inspection": "Room check", "repair": "Repair",
                     "found": "Lost & found"}
PHOTO_KIND_COLOURS = {"before": "#9aa6bb", "after": "#177a45",
                      "inspection": "#2f5aa8", "repair": "#d97316",
                      "found": "#64449b"}
PHOTOS_PER_PAGE = 60


def page_photos(req):
    """All photos sorted by date and time (newest or oldest first), with
    the calendar for the period and filters by type, room and person."""
    from urllib.parse import urlencode
    _remember_view(req, "/photos")
    acc, conn, q = req.account, req.conn, req.query
    today = req.today()
    d_from = services._date(q.get("from") or q.get("date") or today)
    d_to = services._date(q.get("to") or q.get("date") or today)
    if d_from > d_to:
        raise ValueError(_("The start date is after the end date."))
    kind = q.get("kind", "")
    kind = kind if kind in services.PHOTO_KINDS else ""
    room = q.get("room", "").strip()[:20]
    who = q.get("who", "")
    who = int(who) if who.isdigit() else None
    newest = q.get("order", "") != "old"
    page = max(1, int(q["page"])) if q.get("page", "").isdigit() else 1
    rows, total = services.photo_feed(
        conn, acc, d_from, d_to, kind, room, who, newest,
        PHOTOS_PER_PAGE, (page - 1) * PHOTOS_PER_PAGE)
    base = {"from": d_from, "to": d_to}
    for k, v in (("kind", kind), ("room", room), ("who", who),
                 ("order", "" if newest else "old")):
        if v:
            base[k] = v

    def href(**over):
        params = dict(base)
        params.update(over)
        return "/photos?" + urlencode({k: v for k, v in params.items()
                                       if v not in ("", None)})
    people = conn.execute(
        "SELECT id, full_name FROM accounts WHERE hotel_id=? AND id IN ("
        "SELECT uploaded_by FROM clean_photos WHERE hotel_id=? UNION "
        "SELECT uploaded_by FROM ticket_photos WHERE hotel_id=? UNION "
        "SELECT uploaded_by FROM lostfound_photos WHERE hotel_id=?) "
        "ORDER BY full_name", (acc["hotel_id"],) * 4).fetchall()
    filters = (
        '<form method="get" action="/photos" style="display:flex;gap:10px;'
        'align-items:end;flex-wrap:wrap"><input type="hidden" name="from" '
        'value="%s"><input type="hidden" name="to" value="%s">%s%s%s%s'
        '<button class="btn navy" type="submit">%s</button></form>' % (
            esc(d_from), esc(d_to),
            field(_("Type"), '<select name="kind"><option value="">%s'
                  '</option>%s</select>' % (esc(_("All photos")), "".join(
                      '<option value="%s"%s>%s</option>' % (
                          k, " selected" if k == kind else "",
                          esc(_(PHOTO_KIND_LABELS[k])))
                      for k in services.PHOTO_KINDS))),
            field(_("Room"), '<input name="room" value="%s" style="width:'
                  '90px">' % esc(room)),
            field(_("Who took it"), '<select name="who"><option value="">%s'
                  '</option>%s</select>' % (esc(_("Everyone")), "".join(
                      '<option value="%d"%s>%s</option>' % (
                          p["id"], " selected" if p["id"] == who else "",
                          esc(p["full_name"])) for p in people))),
            field(_("Order"), '<select name="order"><option value="">%s'
                  '</option><option value="old"%s>%s</option></select>' % (
                      esc(_("Newest first")),
                      "" if newest else " selected",
                      esc(_("Oldest first")))),
            esc(_("Show"))))
    days, order = {}, []
    for r in rows:
        local = clock.to_local(conn, acc["hotel_id"], r["at"])
        day = local.date().isoformat() if local else ""
        if day not in days:
            days[day] = []
            order.append(day)
        days[day].append((local.strftime("%H:%M") if local else "", r))
    blocks = []
    for day in order:
        figs = []
        for hm, r in days[day]:
            label = _(PHOTO_KIND_LABELS.get(r["kind"], r["kind"]))
            colour = PHOTO_KIND_COLOURS.get(r["kind"], "#8494ad")
            url = "/photos/file/%d?src=%s" % (r["id"], r["source"])
            where = (_("Room %s") % r["room"]) if r["room"] else ""
            what = r["what"] or ""
            if r["source"] == "clean":
                what = _({"checkout": "Check-out", "stayover": "Stayover",
                          "stayover_full": "Stayover", "arrival": "Arrival"}
                         .get(what, what.replace("_", " ").title()))
            figs.append(
                '<figure style="margin:0"><a href="%s" target="_blank" rel="'
                'noopener"><img src="%s" alt="%s" loading="lazy" style="'
                'width:100%%;aspect-ratio:4/3;object-fit:cover;border-radius'
                ':8px;display:block;background:#eef1f6"></a><figcaption '
                'style="margin-top:6px;line-height:1.35"><b style="font-size'
                ':15px">%s</b> <span class="pill" style="background:%s;color'
                ':#fff">%s</span><div class="sub">%s%s</div><div class="sub">'
                '%s</div></figcaption></figure>' % (
                    url, url, esc(label), esc(hm), colour, esc(label),
                    esc(where), (" · " + esc(what[:60])) if what else "",
                    esc(r["who"])))
        blocks.append(card('<div style="display:grid;grid-template-columns:'
                           'repeat(auto-fill,minmax(170px,1fr));gap:14px">'
                           '%s</div>' % "".join(figs), _day_title(day),
                           _("%d photos") % len(figs)))
    pages = (total + PHOTOS_PER_PAGE - 1) // PHOTOS_PER_PAGE
    nav = ""
    if pages > 1:
        nav = '<div class="mt" style="display:flex;gap:8px;align-items:' \
              'center">%s<span class="sub">%s</span>%s</div>' % (
                  '<a class="btn" href="%s">← %s</a>' % (
                      esc(href(page=page - 1)), esc(_("Previous")))
                  if page > 1 else "",
                  esc(_("Page %d of %d") % (page, pages)),
                  '<a class="btn" href="%s">%s →</a>' % (
                      esc(href(page=page + 1)), esc(_("Next")))
                  if page < pages else "")
    note = '<div class="sub mt">%s</div>' % esc(
        _("%d photos in the period. Cleaning, check and repair photos are "
          "kept 7 days.") % total)
    body = (_period_form("/photos", d_from, d_to, req) +
            card(filters) + note +
            ("".join(blocks) or card('<div class="empty-note">%s</div>'
                                     % esc(_("No photos.")))) + nav)
    return req.page(_("Photos"), body, subtitle="%s — %s" % (d_from, d_to))


def _day_title(day):
    try:
        d = date_cls.fromisoformat(day)
    except ValueError:
        return day
    return "%s, %d %s %d" % (_(d.strftime("%A")), d.day,
                             _(_MONTHS[d.month - 1]), d.year)


def photo_file(req):
    src = req.query.get("src", "clean")
    if src == "clean":
        photo = services.get_photo(req.conn, req.account,
                                   req.int_param("id"))
    else:
        photo = services.photo_file_row(req.conn, req.account, src,
                                        req.int_param("id"))
    path = os.path.join(req.h.server.app.storage_dir,
                        os.path.basename(photo["stored_name"]))
    if not os.path.isfile(path):
        raise LookupError("missing")
    with open(path, "rb") as fh:
        data = fh.read()
    return Response(data, 200, photo["content_type"],
                    {"Content-Disposition": "inline"})


# ---------------------------------------------------------------- reports

def page_reports(req):
    acc, conn = req.account, req.conn
    manage = roles_mod.has_cap(acc, "reports.manage_templates")
    templates = reports.visible_templates(conn, acc)
    today = req.today()
    month_start = today[:8] + "01"
    runs = reports.runs_for(conn, acc)
    runs_by_tpl = {}
    for r in runs:
        runs_by_tpl.setdefault(r["template_id"], []).append(r)
    blocks = []
    for t in templates:
        layout_rows = json.loads(t["layout"])
        gen = ('<form method="post" action="/reports/generate" style="display:'
               'flex;gap:8px;align-items:end;flex-wrap:wrap">%s<input type='
               '"hidden" name="id" value="%d">%s%s%s<button class="btn gold" '
               'type="submit">%s</button></form>'
               % (csrf_field(acc), t["id"],
                  field(_("Period"), '<select name="period">%s</select>'
                        % options([("today", _("Today")),
                                   ("yesterday", _("Yesterday")),
                                   ("week", _("This week")),
                                   ("month", _("This month")),
                                   ("custom", _("Custom dates"))], "month")),
                  field(_("From"), '<input type="date" name="from" value="%s">'
                        % esc(month_start)),
                  field(_("To"), '<input type="date" name="to" value="%s">'
                        % esc(today)), esc(_("Generate"))))
        hist_rows = []
        for r in runs_by_tpl.get(t["id"], [])[:3]:
            nodata = sum(1 for row in json.loads(r["data"])
                         if row.get("value") == reports.NO_DATA)
            hist_rows.append([
                "%s — %s" % (esc(r["period_from"]), esc(r["period_to"])),
                esc(r["created_at"][:16].replace("T", " ")),
                pill(_("%d rows no data") % nodata, "amber") if nodata
                else pill(_("all rows filled"), "green"),
                '<a class="btn small" href="/reports/file/%d">%s</a>'
                % (r["id"], esc(_("Download")))])
        hist = ('<div class="mt"><div class="sub">%s</div>%s</div>'
                % (esc(_("Last reports")),
                   table([_("Period"), _("Created"), "", ""], hist_rows,
                         _("Not generated yet."))))
        extra = ""
        if manage:
            assigned = reports.template_roles(conn, t["id"])
            enabled = [r for r in services.hotel_enabled_roles(
                conn, acc["hotel_id"]) if r not in roles_mod.NO_PANEL
                and r != "GM"]
            role_btns = " ".join(
                post_button(acc, "/reports/assign", {
                    "id": t["id"], "role": r,
                    "on": "0" if r in assigned else "1"},
                    ("✓ " if r in assigned else "+ ") + roles_mod.title(r),
                    "btn small navy" if r in assigned else "btn small")
                for r in enabled)
            mapping = table([_("Row"), _("Filled with")], [
                [esc(row["label"]), (
                    '<form method="post" action="/reports/map" class="inline">'
                    '%s<input type="hidden" name="id" value="%d"><input '
                    'type="hidden" name="row" value="%d"><select name="metric">'
                    '%s</select> <button class="btn small" type="submit">%s'
                    '</button></form>' % (csrf_field(acc), t["id"], i, options(
                        sorted((k, _(v)) for k, v in
                               stats.METRIC_LABELS.items()),
                        row.get("metric"), _("Heading / no data")),
                        esc(_("Save"))))]
                for i, row in enumerate(layout_rows)])
            care = (
                '<form method="post" action="/reports/rename" '
                'style="display:flex;gap:8px;align-items:end;flex-wrap:wrap">'
                '%s<input type="hidden" name="id" value="%d">%s<button '
                'class="btn small" type="submit">%s</button></form>'
                % (csrf_field(acc), t["id"],
                   field(_("Name"), '<input name="name" value="%s" '
                         'required>' % esc(t["name"])), esc(_("Rename")))
                + '<form method="post" action="/reports/replace" '
                'enctype="multipart/form-data" class="mt" '
                'style="display:flex;gap:8px;align-items:end;flex-wrap:wrap">'
                '%s<input type="hidden" name="id" value="%d">%s<button '
                'class="btn small" type="submit">%s</button></form>'
                % (csrf_field(acc), t["id"],
                   field(_("New sample of a finished report"),
                         '<input type="file" name="sample" '
                         'accept=".xlsx,.csv,.txt,.md" required>'),
                   esc(_("Replace sample")))
                + '<form method="post" action="/reports/schedule" class="mt" '
                'style="display:flex;gap:8px;align-items:end;flex-wrap:wrap">'
                '%s<input type="hidden" name="id" value="%d">%s<button '
                'class="btn small" type="submit">%s</button></form>'
                % (csrf_field(acc), t["id"],
                   field(_("Generate on a schedule"),
                         '<select name="schedule">%s</select>' % options(
                             [("", _("Off")), ("daily", _("Daily")),
                              ("weekly", _("Weekly")),
                              ("monthly", _("Monthly"))], t["schedule"])),
                   esc(_("Save schedule")))
                + '<form method="post" action="/reports/delete" class="mt">'
                '%s<input type="hidden" name="id" value="%d"><label>'
                '<input type="checkbox" name="confirm" value="1"> %s'
                '</label> <button class="btn small danger" type="submit">'
                '%s</button></form>'
                % (csrf_field(acc), t["id"],
                   esc(_("Delete this template for good. Past reports "
                         "stay.")), esc(_("Delete template"))))
            extra = ('<div class="mt"><div class="sub">%s</div>%s</div>'
                     '<details class="mt"><summary>%s</summary>%s</details>'
                     '<details class="mt"><summary>%s</summary>%s</details>'
                     % (esc(_("Who can generate it")), role_btns,
                        esc(_("What fills each row")), mapping,
                        esc(_("Rename, new sample, schedule, delete")), care))
        blocks.append(card(gen + hist + extra, t["name"],
                           _("%d rows · from %s")
                           % (len(layout_rows), t["source_name"] or "—")))
    upload = ""
    if manage:
        upload = card(
            '<details><summary>%s</summary><form method="post" '
            'action="/reports/upload" enctype="multipart/form-data" '
            'class="mt">%s%s%s<button class="btn navy" type="submit">%s'
            '</button></form></details>' % (
                esc(_("Add a template")), csrf_field(acc), field(
                    _("Template name"), '<input name="name" required>'),
                field(_("Sample of a finished report (.xlsx, .csv or text)"),
                      '<input type="file" name="sample" accept=".xlsx,.csv,'
                      '.txt,.md" required>',
                      _("The system learns the rows and matches each to "
                        "the hotel's data. Rows it cannot fill say "
                        "\"no data\".")),
                esc(_("Upload template"))), _("New template"))
    run_rows = []
    for r in runs:
        acts = '<a class="btn small" href="/reports/file/%d">%s</a>' % (
            r["id"], esc(_("Download")))
        if r["generated_by"] == acc["id"] and reports.recipients(conn, acc):
            acts += post_button(acc, "/reports/send", {"id": r["id"]},
                                _("Send to %s") % ", ".join(
                                    roles_mod.title(x) for x in
                                    reports.recipients(conn, acc)))
        run_rows.append([esc(r["template_name"]),
                         "%s — %s" % (esc(r["period_from"]),
                                      esc(r["period_to"])),
                         "%s (%s)" % (esc(r["author"]),
                                      esc(roles_mod.title(r["author_role"]))),
                         esc(r["created_at"][:16].replace("T", " ")), acts])
    inbox = reports.inbox_count(conn, acc)
    head = '<h2 class="mt">%s</h2>' % esc(_("My templates"))
    body = "".join(blocks) or card('<div class="empty-note">%s</div>' % esc(
        _("No templates yet. Add one at the bottom of this page.")
        if manage else _("No report templates are assigned to your role.")))
    daily = card('<a class="btn gold" href="/reports/daily">%s</a> <span '
                 'class="sub">%s</span>' % (esc(_("Daily summary")), esc(_(
                     "Cleaned, not ready, DND and refused service, checks, "
                     "repairs, overtime, shifts closed by the system — with "
                     "charts and an xlsx file."))))
    return req.page(_("Reports"), head + body + daily + card(
        table([_("Report"), _("Period"), _("Author"), _("Created"), ""],
              run_rows), _("Generated reports"),
        _("%d new for you") % inbox if inbox else "") + upload)


def act_report_upload(req):
    if "sample" not in req.files:
        raise ValueError(_("Choose a file."))
    filename, data = req.files["sample"]
    reports.create_template(req.conn, req.account, req.f("name"), filename,
                            data)
    raise Redirect("/reports", ("ok", _("Template learned. Check the rows "
                                        "and assign it to roles.")))


def act_report_assign(req):
    reports.assign_template(req.conn, req.account, req.f("id"),
                            req.f("role"), req.f("on") == "1")
    raise Redirect("/reports")


def act_report_map(req):
    reports.set_row_metric(req.conn, req.account, req.f("id"), req.f("row"),
                           req.f("metric"))
    raise Redirect("/reports")


def act_report_generate(req):
    period = req.f("period") or "custom"
    key = {"today": "today", "yesterday": "yesterday", "week": "this_week",
           "month": "this_month"}.get(period)
    if key:
        d_from, d_to = _preset_ranges(date_cls.fromisoformat(
            req.today()))[key]
        frm, to = d_from.isoformat(), d_to.isoformat()
    else:
        frm, to = req.f("from"), req.f("to")
    reports.generate(req.conn, req.account, req.f("id"), frm, to,
                     req.h.server.app.storage_dir)
    raise Redirect("/reports", ("ok", _("Report generated.")))


def act_report_rename(req):
    reports.rename_template(req.conn, req.account, req.f("id"),
                            req.f("name"))
    raise Redirect("/reports", ("ok", _("Saved.")))


def act_report_replace(req):
    if "sample" not in req.files:
        raise ValueError(_("Choose a file."))
    filename, data = req.files["sample"]
    reports.replace_sample(req.conn, req.account, req.f("id"), filename,
                           data)
    raise Redirect("/reports", ("ok", _("Sample replaced. Check the "
                                        "rows and their metrics.")))


def act_report_schedule(req):
    reports.set_template_schedule(req.conn, req.account, req.f("id"),
                                  req.f("schedule"))
    raise Redirect("/reports", ("ok", _("Saved.")))


def act_report_delete(req):
    if req.f("confirm") != "1":
        raise ValueError(_("Tick the box to confirm the deletion."))
    reports.delete_template(req.conn, req.account, req.f("id"))
    req.audit("report_template_deleted", target=req.f("id"))
    raise Redirect("/reports", ("ok", _("Template deleted. Past reports "
                                        "stay.")))


def act_report_send(req):
    targets = reports.send(req.conn, req.account, req.f("id"))
    raise Redirect("/reports", ("ok", _("Sent to %s.") % ", ".join(
        roles_mod.title(t) for t in targets)))


def report_file(req):
    run = reports.get_run_for_download(req.conn, req.account,
                                       req.int_param("id"))
    path = os.path.join(req.h.server.app.storage_dir,
                        os.path.basename(run["stored_name"]))
    with open(path, "rb") as fh:
        data = fh.read()
    name = "report-%s-%s.xlsx" % (run["period_from"], run["period_to"])
    return Response(data, 200, "application/vnd.openxmlformats-"
                    "officedocument.spreadsheetml.sheet",
                    {"Content-Disposition": 'attachment; filename="%s"'
                     % name})


# ------------------------------------------------------------ statistics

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


_MONTHS = ("January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December")
_WEEKDAYS = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")


def _period_form(action, d_from, d_to, req=None):
    """Period picker: quick choices, a calendar (tap the first day, then
    the last) and the two date fields.  Works without any script."""
    import calendar
    from urllib.parse import urlencode
    keep = {}
    q = req.query if req is not None else {}
    for key in ("room", "kind", "who", "order"):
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
           '#8494ad;margin-bottom:2px">%s</div><div style="display:grid;'
           'grid-template-columns:repeat(7,minmax(0,1fr));gap:2px">%s</div>'
           '<div class="sub" style="margin-top:8px">%s</div></div>'
           % (month_link(prev_m, "‹"), esc(_(_MONTHS[shown.month - 1])),
              shown.year, month_link(next_m, "›"),
              "".join("<span>%s</span>" % esc(_(w)) for w in _WEEKDAYS),
              "".join(cells),
              esc(_("Now tap the last day.") if picked else
                  _("Tap the first day, then the last day."))))
    fields = ('<form method="get" action="%s" style="display:flex;gap:10px;'
              'align-items:end;flex-wrap:wrap">%s%s%s<button class="btn navy" '
              'type="submit">%s</button></form>'
              % (action, "".join('<input type="hidden" name="%s" value="%s">'
                                 % (k, esc(v)) for k, v in keep.items()),
                 field(_("From"), '<input type="date" name="from" value="%s">'
                       % esc(d_from)),
                 field(_("To"), '<input type="date" name="to" value="%s">'
                       % esc(d_to)), esc(_("Show"))))
    open_cal = " open" if (q.get("cal") or picked) else ""
    return ('<div class="card card-pad" style="display:flex;flex-direction:'
            'column;gap:12px"><div style="display:flex;gap:6px;flex-wrap:wrap">'
            '%s</div><details%s><summary class="btn small" style="display:'
            'inline-flex;list-style:none;cursor:pointer">%s · %s — %s</summary>'
            '<div style="margin-top:12px">%s</div></details>%s</div>'
            % (chips, open_cal, esc(_("Calendar")), esc(d_from), esc(d_to),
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
    from . import insights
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
    within, pwithin = v["within_standard_pct"], pv["within_standard_pct"]
    kpis = [
        (_("Rooms cleaned"), esc(v["cleans_total"]),
         _delta(v["cleans_total"], pv["cleans_total"])),
        (_("Average clean"),
         esc(("%s min" % _num(avg)) if avg is not None else _("no data")),
         _delta(avg, pavg, good_up=False, unit=" min")),
        (_("Within standard"),
         ('<span class="%s">%s</span>' % (
             _pct_class(within),
             esc(("%s%%" % _num(within)) if within is not None
                 else _("no data")))),
         _delta(within, pwithin, unit="%")),
        (_("Rooms per hour"),
         esc(("%s" % rph) if rph is not None else _("no data")),
         _delta(rph, prph)),
        (_("Useful time"),
         ('<span class="%s">%s</span>' % (
             _pct_class(useful, good=70, warn=50),
             esc(("%s%%" % useful) if useful is not None
                 else _("no data")))),
         _delta(useful, puseful, unit="%")),
        (_("Returned rooms"),
         ('<span class="%s">%s</span>' % (
             "c-bad" if v["rooms_returned"] else "c-good",
             esc(v["rooms_returned"]))),
         _delta(v["rooms_returned"], pv["rooms_returned"],
                good_up=False)),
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
            '<div class="grid grid-4 mt">%s</div>' % _kpis_html(kpis) +
            _team_chart(t_days, t_tot, "/stats/team?from=%s&to=%s"
                        % (d_from, d_to)) +
            '<div class="grid grid-2">%s%s</div>' % (
                card('<div class="chart-wrap">%s</div>' % line_chart(
                    [(d["date"][5:], d["rooms_per_hour"]) for d in team],
                    _("Rooms per hour")), _("Team productivity"),
                    _("rooms per cleaning hour, by day")),
                card(donut([
                    (_("Check-out"), v["cleans_checkout"], "#d97316"),
                    (_("Stayover"), v["cleans_stayover"], "#64449b"),
                    (_("Arrival"), v["cleans_arrival"], "#2f5aa8")]),
                    _("Cleans by type"),
                    _("what the team cleaned, by room type"))) +
            card(table([_("Employee"), _("Cleans"), _("Cleaning time"),
                        _("Avg clean"), _("Within standard"),
                        _("Rooms per hour"), _("Useful")], rows) + legend,
                 _("Rating"),
                 _("one line per employee; the full day-by-day picture "
                   "is in the personal tab")))
    return req.page(_("Statistics"), body,
                    subtitle="%s — %s" % (d_from, d_to),
                    head_actions=('<a class="btn primary" href="/stats/team?'
                                  'from=%s&to=%s">%s</a> ' % (
                                      esc(d_from), esc(d_to),
                                      esc(_("Team efficiency")))) + ('<a class="btn" href="/stats/housekeepers?'
                                  'from=%s&to=%s">%s</a> ' % (
                                      esc(d_from), esc(d_to),
                                      esc(_("By housekeeper")))
                                  if person_link else "") +
                    '<a class="btn" href="/stats/rooms?from=%s'
                    '&to=%s">%s</a>' % (esc(d_from), esc(d_to),
                                        esc(_("By room"))))


TEAM_COLOURS = ["#2f5aa8", "#b98c2e", "#177a45", "#64449b", "#a8322a",
                "#d97316", "#0e7c86", "#7a5b2e"]
TEAM_DASHES = ["", "6 4", "", "2 4", "6 4", "", "2 4", "6 4"]


def _team_chart(days, tot, link=None):
    """The overall team score (thick dark line) with every part of it on
    the same chart.  Parts that sit on the same value overlap, so the
    legend carries each part's average and the lines get dash patterns."""
    series = [(_("Team efficiency"), "#1f2a44",
               [(d["date"], d["score"]) for d in days
                if d["score"] is not None],
               {"width": 4.5, "note": "%s%%" % tot["score"]
                if tot["score"] is not None else ""})]
    values = [d["score"] for d in days if d["score"] is not None]
    for i, (key, label, _h) in enumerate(stats.SCORE_PARTS):
        pts = [(d["date"], d["parts"][key]) for d in days
               if key in d["parts"]]
        if pts:
            values += [v for _d, v in pts]
            avg = tot["parts"].get(key)
            series.append((_(label), TEAM_COLOURS[i], pts,
                           {"width": 2, "dash": TEAM_DASHES[i],
                            "note": "%s%%" % avg if avg is not None else ""}))
    low = min(values) if values else 0
    floor = max(0, (int(low) // 10) * 10 - 10) if low > 20 else 0
    sub = _("overall score (thick dark line) and each part, %; lines at "
            "the same value lie on top of each other")
    more = ('<div class="mt"><a class="btn" href="%s">%s</a></div>'
            % (esc(link), esc(_("Team efficiency: all charts")))
            if link else "")
    return card('<div class="chart-wrap">%s</div>%s' % (multi_line_chart(
        series, _("Score"), "%", reference=100, floor=floor), more),
        _("Team efficiency by day"), sub)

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
    colours = ["#2f5aa8", "#b98c2e", "#177a45", "#64449b", "#a8322a",
               "#d97316", "#0e7c86", "#7a5b2e"]
    names = {k: _(label) for k, label, _h in stats.SCORE_PARTS}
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
    navy, gold, green, purple, red, orange, teal, brown = colours

    def line(key):
        return [(d["date"], d[key]) for d in days]

    def part_line(key):
        return [(d["date"], d["parts"][key]) for d in days
                if key in d["parts"]]

    def small(key, title, note, series, unit=""):
        sc = tot["parts"].get(key)
        head = _("score %s%%") % sc if sc is not None else _("no data yet")
        return card('<div class="chart-wrap">%s</div>' % multi_line_chart(
            series, title, unit), title, "%s · %s" % (head, note))
    smalls = [
        small("completion", _("Cleaning"), _("rooms to clean, cleaned and "
                                            "ready for sale"),
              [(_("To clean"), "#9aa6bb", line("rooms")),
               (_("Cleaned"), navy, line("cleaned")),
               (_("Ready"), "#177a45", line("ready"))]),
        small("speed", _("Time against standard"),
              _("minutes of cleaning, all rooms"),
              [(_("Standard, min"), "#9aa6bb", line("standard")),
               (_("Actual, min"), gold, line("minutes"))]),
        small("quality", _("Quality"), _("rooms sent back by checks"),
              [(_("Sent back"), red, line("returned")),
               (_("Score"), green, part_line("quality"))]),
        small("on_time", _("Ready by check-in"),
              _("departures and arrivals late for check-in"),
              [(_("Departures and arrivals"), "#9aa6bb", line("due")),
               (_("Late"), purple, line("late"))]),
        small("repairs", _("Repairs"), _("repair tickets by day"),
              [(_("Opened"), "#9aa6bb", line("tickets_opened")),
               (_("Closed"), orange, line("tickets_closed"))]),
        small("in_service", _("Out of order"),
              _("rooms out of order each day"),
              [(_("Out of order"), red, line("ooo"))]),
        small("service", _("Do Not Disturb"),
              _("stayovers and those left behind DND"),
              [(_("Stayovers"), "#9aa6bb", line("stayovers")),
               (_("DND left"), teal, line("dnd_left"))]),
        small("hours", _("Time worked"), _("hours worked and overtime"),
              [(_("Hours"), brown, line("hours")),
               (_("Overtime, h"), red, line("overtime"))]),
    ]
    bars = [(names[k], tot["parts"][k], colours[i % len(colours)])
            for i, (k, _l, _h) in enumerate(stats.SCORE_PARTS)
            if k in tot["parts"]]
    legend = "".join("<li><b>%s</b> — %s</li>" % (esc(_(l)), esc(_(h)))
                     for _k, l, h in stats.SCORE_PARTS)
    rows = [[esc(d["date"]) + (' <span class="pill">%s</span>' % esc(
        _("in progress")) if d["open"] else ""),
             "<b>%s%%</b>" % d["score"] if d["score"] is not None else "—",
             "%s / %s / %s" % (d["cleaned"], d["ready"], d["rooms"]),
             esc(d["returned"]),
             "%s / %s" % (d["tickets_closed"], d["tickets_opened"]),
             esc(d["hours"]), esc(d["overtime"])] for d in reversed(days)]
    body = (_period_form("/stats/team", d_from, d_to, req) +
            '<div class="grid grid-4 mt">%s</div>' % kpi_html +
            _team_chart(days, tot) +
            '<div class="grid grid-2">%s</div>' % "".join(smalls) +
            '<div class="grid grid-2">%s%s</div>' % (
                card(bar_chart(bars, "%"), _("Parts of the score"),
                     _("average over the period")),
                card('<ul class="plain">%s</ul><p class="muted">%s</p>' % (
                    legend, esc(_("The day's score is the average of the "
                                  "parts that had something to measure. "
                                  "Today counts only speed, quality, rooms "
                                  "in service and hours until the day is "
                                  "over."))),
                     _("How it is counted"))) +
            card(table([_("Day"), _("Score"),
                        _("Cleaned / ready / to clean"), _("Sent back"),
                        _("Repairs"), _("Hours"), _("Overtime, h")], rows),
                 _("By day"),
                 _("out of order and DND are in the charts above")))
    return req.page(_("Team efficiency"), body,
                    subtitle="%s — %s" % (d_from, d_to),
                    head_actions='<a class="btn" href="/stats?from=%s&to=%s">'
                    '%s</a>' % (esc(d_from), esc(d_to), esc(_("Statistics"))))


def page_stats_rooms(req):
    """Statistics by room (asked by the client): which rooms are cleaned
    most, which take longest, which come back from checks, DND, guests
    still in, repair tickets -- as charts, with a per-room drill-down."""
    _remember_view(req, "/stats/rooms")
    acc, conn = req.account, req.conn
    d_from, d_to = _period(req)
    rooms = stats.room_stats(conn, acc["hotel_id"], d_from, d_to)
    navy, gold, red, purple, teal = ("#2f5aa8", "#b98c2e", "#a8322a",
                                     "#64449b", "#177a45")

    def top(key, colour, n=12, unit=""):
        rows = sorted((r for r in rooms if r[key]),
                      key=lambda r: (-r[key], r["number"]))[:n]
        return bar_chart([(r["number"], r[key], colour) for r in rows], unit)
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
    kpi_html = "".join('<div class="card kpi"><div class="k-label">%s</div>'
                       '<div class="k-value">%s</div><div class="k-note">%s'
                       '</div></div>' % (esc(a), esc(b), esc(c))
                       for a, b, c in kpis)
    pick = req.query.get("room", "")
    detail = ""
    if pick:
        room = conn.execute("SELECT * FROM rooms WHERE hotel_id=? AND "
                            "number=?", (acc["hotel_id"], pick)).fetchone()
        if room:
            days, people = stats.room_history(conn, acc["hotel_id"],
                                              room["id"], d_from, d_to)
            detail = card(
                '<div class="grid grid-2"><div class="chart-wrap">%s</div>'
                '<div class="chart-wrap">%s</div></div><h3 class="mt">%s</h3>'
                '%s' % (line_chart([(d[5:], n) for d, n, _a in days],
                                   _("Cleans per day")),
                        line_chart([(d[5:], a) for d, n, a in days if n],
                                   _("Minutes per clean")),
                        esc(_("Who cleaned it")),
                        bar_chart([(n, c, col) for n, c, col in people],
                                  _("times"))),
                _("Room %s") % room["number"],
                _("cleans per day and minutes per clean"))
    choose = ('<form method="get" action="/stats/rooms" style="display:flex;'
              'gap:10px;align-items:end;flex-wrap:wrap"><input type="hidden" '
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
            '<div class="grid grid-4 mt">%s</div>' % kpi_html +
            card(choose) + detail +
            '<div class="grid grid-2">%s%s</div>' % (
                card(top("cleans", navy, unit=_("cleans")),
                     _("Cleaned most often")),
                card(top("avg", gold, unit=_("min")),
                     _("Longest average clean"),
                     _("actual minutes per clean, pauses excluded"))) +
            '<div class="grid grid-2">%s%s</div>' % (
                card(top("returns", red, unit=_("times")),
                     _("Sent back by checks")),
                card(top("tickets", purple, unit=_("tickets")),
                     _("Repair tickets"))) +
            '<div class="grid grid-2">%s%s</div>' % (
                card(donut([(_("Do Not Disturb"),
                             sum(r["dnd"] for r in rooms), "#64449b"),
                            (_("Guests still in"),
                             sum(r["guests_in"] for r in rooms), gold)]),
                     _("Door events"), _("all rooms")),
                card(bar_chart([(f, v[0], teal) for f, v in
                                sorted(floors.items())], _("cleans")),
                     _("Cleans by floor"))) +
            card(table([_("Room"), _("Floor"), _("Cleans"), _("Check-out"),
                        _("Stayover"), _("Arrival"),
                        _("Avg / standard, min"), _("Sent back"), _("DND"),
                        _("Guests in"), _("Tickets")], table_rows,
                       _("Nothing found.")), _("All rooms")))
    return req.page(_("Statistics by room"), body, active="/stats",
                    subtitle="%s — %s" % (d_from, d_to),
                    head_actions='<a class="btn" href="/stats?from=%s&to=%s">'
                    '%s</a>' % (esc(d_from), esc(d_to), esc(_("By employee"))))


_KIND_NAMES = {"checkout": "Check-out", "stayover": "Stayover",
               "stayover_full": "Stayover, full service",
               "arrival": "Arrival"}


def _kpis(items):
    return "".join('<div class="card kpi"><div class="k-label">%s</div>'
                   '<div class="k-value">%s</div><div class="k-note">%s'
                   '</div></div>' % (esc(a), esc(b), esc(c))
                   for a, b, c in items)


def _kpis_html(items):
    """KPI cards whose value and note are already-built HTML (a
    coloured value, a delta arrow); the label is plain text."""
    return "".join('<div class="card kpi"><div class="k-label">%s</div>'
                   '<div class="k-value">%s</div><div class="k-note">%s'
                   '</div></div>' % (esc(a), b, c) for a, b, c in items)


def _prev_period(d_from, d_to):
    """The equal-length period right before this one."""
    span = (date_cls.fromisoformat(d_to) -
            date_cls.fromisoformat(d_from)).days + 1
    p_to = date_cls.fromisoformat(d_from) - timedelta(days=1)
    return (p_to - timedelta(days=span - 1)).isoformat(), p_to.isoformat()


def _num(x):
    return ("%d" % x) if float(x) == int(x) else ("%.1f" % x)


def _delta(cur, prev, good_up=True, unit=""):
    """▲/▼ against the previous period, coloured by whether the move
    is good; a grey dash when there is nothing to compare."""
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


def _person_tabs(rows, current_id, d_from, d_to):
    """Name tabs (item 9): every housekeeper of the period, each in
    her own colour, the open one filled."""
    out = []
    for r in rows:
        cls = "btn small navy" if r["id"] == current_id else "btn small"
        out.append('<a class="%s" href="/stats/person/%d?from=%s&to=%s">'
                   '<span class="swatch" style="background:%s"></span>%s'
                   '</a>' % (cls, r["id"], esc(d_from), esc(d_to),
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
    from . import insights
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
    pause_rows = [[esc(n), esc(g["date"]), "<b>%d</b>" % g["minutes"],
                   esc("%s → %s" % (clock.local_hm(conn, acc["hotel_id"],
                                                   g["from"]),
                                    clock.local_hm(conn, acc["hotel_id"],
                                                   g["to"]))),
                   esc(_("clean interrupted")) + " · " + esc(
                       _("room %s") % g["before"]) if g["interrupted"]
                   else esc("%s → %s" % (g["after"] or _("shift start"),
                                         g["before"]))]
                  for g, n in pauses[:20]]
    body = (_period_form("/stats/housekeepers", d_from, d_to, req) +
            _person_tabs(rows, None, d_from, d_to) +
            '<div class="grid grid-4 mt">%s</div>' % _kpis([
                (_("Housekeepers working"), len(work), _("in the period")),
                (_("Rooms per person"), avg.get("cleans", 0),
                 _("team average")),
                (_("Speed against standard"),
                 "%s%%" % avg.get("efficiency", 0),
                 _("100% = exactly the standard")),
                (_("Sent back by checks"), "%s%%" % avg.get("returned_pct",
                                                              0),
                 _("team average"))]) +
            card(table([_("Housekeeper"), _("Rooms"),
                        _("Avg / standard, min"), _("Within standard"),
                        _("Sent back"), _("Rooms / hour"), _("Useful time")],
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
    return req.page(_("Statistics by housekeeper"), body,
                    active="/stats/housekeepers",
                    subtitle="%s — %s" % (d_from, d_to),
                    head_actions='<a class="btn" href="/stats?from=%s&to=%s">'
                    '%s</a>' % (esc(d_from), esc(d_to), esc(_("Team"))))


_SEG_STYLE = {"clean": "var(--green)", "help": "var(--blue)",
              "other": "var(--blue)", "gap": "var(--amber)",
              "long": "var(--red)", "interrupted": "var(--violet)",
              "break": "var(--gray)"}


def _day_bar(day):
    """One worked day as a coloured bar (item 9): the segments in
    order, the room or the pause on hover, and the day in one line of
    text under it."""
    parts = []
    for s in day["segments"]:
        w = 100.0 * s["minutes"] / day["worked"] if day["worked"] else 0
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
        parts.append('<div style="width:%.1f%%;background:%s" '
                     'title="%s · %s"></div>'
                     % (w, _SEG_STYLE[s["kind"]], esc(label),
                        esc(_hm(s["minutes"]))))
    text = _("of %s: cleaning %s, between rooms %s, break %s, useful %s") \
        % (_hm(day["worked"]), _hm(day["clean"]), _hm(day["between"]),
           _hm(day["breaks"]),
           ("%s%%" % day["useful"]) if day["useful"] is not None else "—")
    if day["other"]:
        text += ", " + _("other work %s") % _hm(day["other"])
    return ('<div class="mt"><div class="sub"><b>%s</b></div>'
            '<div class="daybar">%s</div><div class="sub">%s</div></div>'
            % (esc(day["date"]), "".join(parts), esc(text)))


def _housekeeper_page(req, person, d_from, d_to):
    acc, conn = req.account, req.conn
    rows = stats.housekeeper_stats(conn, acc["hotel_id"], d_from, d_to,
                                   person["id"])
    all_rows = stats.housekeeper_stats(conn, acc["hotel_id"], d_from, d_to)
    team = stats.team_average(all_rows)
    p = rows[0]

    def vs(key, unit=""):
        return _("team: %s%s") % (team.get(key, "—"), unit)
    kpi = _kpis([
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
        (_("Rooms per hour"), p["rooms_per_hour"] or "—",
         vs("rooms_per_hour")),
        (_("Hours worked"), p["hours"], _("%d shifts · %s h overtime")
         % (p["shifts"], p["overtime_hours"])),
        (_("Helped others"), p["help_sessions"],
         _("%s min of help") % p["help_minutes"]),
    ])
    from . import insights
    e = insights.efficiency(conn, acc["hotel_id"], d_from, d_to,
                            person["id"]).get(person["id"])
    if e:
        kpi += _kpis([
            (_("Useful time"), "%s%%" % e["useful_pct"] if e["useful_pct"]
             else "—", _("of %d min worked") % e["worked"]),
            (_("Between rooms"), "%d min" % e["between"],
             _("%d pauses of %d+ min") % (len(e["gaps"]), insights.GAP_MIN)),
            (_("Breaks"), "%d min" % e["breaks"], ""),
            (_("Longest pause"), "%d min" % e["gaps"][0]["minutes"]
             if e["gaps"] else "—", ("%s → %s" % (
                 e["gaps"][0]["after"] or _("shift start"),
                 e["gaps"][0]["before"])) if e["gaps"] else "")])
    kinds = sorted(p["by_kind"].items())
    by_kind = card(table(
        [_("Type"), _("Rooms"), _("Avg, min"), _("Standard, min")],
        [[esc(_(_KIND_NAMES.get(k, k))), str(v[0]),
          _n(round(v[1] / v[3], 1) if v[3] else None),
          _n(round(v[4] / v[3], 1) if v[3] else None)]
         for k, v in kinds],
        _("Nothing found.")), _("By type of room"))
    days = p["days"]
    day_rows = [[esc(d["date"]), str(d["hours"]), str(d["cleans"]),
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
                               fast["date"][5:])) if fast else "—"],
        [esc(_("Slowest room")),
         esc("%s · %s (%s)" % (slow["number"], _hm(slow["minutes"]),
                               slow["date"][5:])) if slow else "—"],
        [esc(_("Remarks to fix")),
         esc("%d (%d open)" % (rem["n"], rem["open_n"] or 0))],
        [esc(_("Do Not Disturb marked")), str(p["dnd"])],
        [esc(_("Guests still in marked")), str(p["guests_in"])],
        [esc(_("Laundry, min")), str(p["laundry_minutes"])],
        [esc(_("Public areas, min")), str(p["area_minutes"])],
        [esc(_("Shifts closed by the system")), str(p["auto_closed"])],
        [esc(_("Rooms sent back")), esc(", ".join(
            "%s (%s)" % (n, d[5:]) for d, n in p["returned_rooms"][:30])
            or "—")]]), _("Other"))
    if e and e["gaps"]:
        other += card(table([_("Day"), _("Minutes"), _("From → to"),
                             _("Rooms")], [[
            esc(g["date"]), "<b>%d</b>" % g["minutes"],
            esc("%s → %s" % (clock.local_hm(conn, acc["hotel_id"], g["from"]),
                             clock.local_hm(conn, acc["hotel_id"], g["to"]))),
            esc(_("clean interrupted")) + " · " + esc(
                _("room %s") % g["before"]) if g["interrupted"]
            else esc("%s → %s" % (g["after"] or _("shift start"),
                                  g["before"]))]
            for g in e["gaps"][:20]]), _("Longest pauses between rooms"))
    bars = insights.person_day_bars(conn, acc["hotel_id"], person["id"],
                                    d_from, d_to)
    trend = [(d["date"][5:], d["useful"]) for d in bars
             if d["useful"] is not None]
    bars_card = card(
        (('<div class="chart-wrap">%s</div>' % line_chart(
            trend, _("Useful time, %"))) if len(trend) >= 2 else "")
        + "".join(_day_bar(d) for d in bars),
        _("The shift, day by day"),
        _("green cleaning · blue help, laundry and areas · yellow "
          "between rooms · red long pauses · violet an interrupted "
          "clean · grey breaks")) if bars else ""
    body = (_period_form("/stats/person/%d" % person["id"], d_from, d_to,
                         req) +
            _person_tabs(all_rows, person["id"], d_from, d_to) +
            '<div class="grid grid-4 mt">%s</div>' % kpi +
            '<div class="grid grid-2">%s%s</div>' % (
                card('<div class="chart-wrap">%s</div>' % line_chart(
                    [(d["date"][5:], d["cleans"]) for d in days],
                    _("Rooms per day")), _("Rooms per day")),
                card('<div class="chart-wrap">%s</div>' % line_chart(
                    [(d["date"][5:], d["avg"]) for d in days
                     if d["avg"] is not None],
                    _("Minutes per room")), _("Minutes per room by day")))
            + bars_card +
            '<div class="grid grid-2">%s%s</div>' % (
                card(donut([(_(_KIND_NAMES.get(k, k)), v[0], c)
                            for (k, v), c in zip(kinds, (
                                "#d97316", "#64449b", "#2f5aa8", "#177a45",
                                "#b98c2e"))]), _("Rooms by type")),
                by_kind) + other +
            card(table([_("Date"), _("Hours"), _("Rooms"),
                        _("Avg / standard, min"), _("Sent back")], day_rows,
                       _("Nothing found.")), _("Day by day")))
    return req.page(person["full_name"], body, active="/stats",
                    subtitle=roles_mod.title(person["role"]),
                    head_actions='<a class="btn" href="/stats/housekeepers?'
                    'from=%s&to=%s">%s</a>' % (esc(d_from), esc(d_to),
                                               esc(_("All housekeepers"))))


def page_stats_person(req):
    acc, conn = req.account, req.conn
    person = services._row(conn, "accounts", req.int_param("id"),
                           acc["hotel_id"])
    d_from, d_to = _period(req)
    if person["role"] == "HOUSEKEEPER":
        return _housekeeper_page(req, person, d_from, d_to)
    days = stats.person_days(conn, acc["hotel_id"], person["id"], d_from,
                             d_to)
    rows = [[esc(d["date"]), esc(d["cleans"]), _n(d["avg"]),
             esc(d["within"])] for d in days]
    return req.page("%s" % person["full_name"], _period_form(
        "/stats/person/%d" % person["id"], d_from, d_to) + card(
        line_chart([(d["date"][5:], d["avg"]) for d in days],
                   _("Average clean, minutes")), _("Average clean by day"))
        + card(table([_("Date"), _("Cleans"), _("Avg, min"),
                      _("Within standard")], rows), _("Days")),
        active="/stats", subtitle=roles_mod.title(person["role"]))


def page_history(req):
    acc, conn = req.account, req.conn
    d_from, d_to = _period(req)
    rows = services.history_cleans(conn, acc, d_from, d_to)
    return req.page(_("History"), _period_form("/history", d_from, d_to, req) +
                    card(table([_("Date"), _("Room"), _("Type"),
                                _("Cleaned by"), _("Checked by"),
                                _("Returned")], [
                        [esc(r["date"]), esc(r["room_number"]),
                         esc(_(services.KIND_LABEL.get(r["kind"],
                                                       r["kind"]))),
                         esc(r["cleaner_name"] or "—"),
                         esc(r["checker_name"] or "—"),
                         esc(r["returned_count"])] for r in rows])))


def _attention(req):
    """Live warnings for managers (housekeeping, check-in, overtime)."""
    from . import hk
    acc = req.account
    if not roles_mod.has_cap(acc, "timesheets.edit") and \
            not roles_mod.has_cap(acc, "inspections.perform"):
        return ""
    items = hk.manager_alerts(req.conn, acc["hotel_id"])
    if roles_mod.has_cap(acc, "payroll.view"):        # the GM
        items = hk.location_alerts(req.conn, acc["hotel_id"]) + items
    if not items:
        return ""
    return card("".join(
        '<div class="alert-line"><span>%s</span><span>%s <a class="btn '
        'small" href="%s"%s>%s</a></span></div>' % (
            pill(_("Now") if lvl == "red" else _("Check"),
                                "red" if lvl == "red" else "amber"),
                           esc(text), esc(href),
                           ' target="_blank" rel="noopener"'
                           if href.startswith("https://") else "",
                           esc(_("Map") if href.startswith("https://")
                               else _("Open")))
        for lvl, text, href in items), _("Needs attention"))


def page_alerts(req):
    day = req.today()
    items = services.day_alerts(req.conn, req.account, day)
    lines = "".join('<div class="log-line"><span class="lt mono">%s</span>'
                    '<span>%s</span></div>' % (esc(i["time"]), esc(i["text"]))
                    for i in items)
    return req.page(_("Alerts"), _attention(req) + card(
        lines or '<div class="empty-note">%s</div>'
        % esc(_("Nothing yet today."))), subtitle=day)


# -------------------------------------------------------- misc hotel pages

def page_announcements(req):
    acc, conn = req.account, req.conn
    rows = services.list_announcements(conn, acc)
    out = []
    for a in rows:
        ack = ""
        if not a["mine"] and a["author_id"] != acc["id"]:
            ack = post_button(acc, "/announcements/ack", {"id": a["id"]},
                              _("Confirm"))
        out.append('<div class="q-row"><div class="q-main"><h4>%s</h4><p>%s'
                   ' · %s · %s</p></div><div class="q-actions">%s %s</div>'
                   '</div>' % (esc(a["text"]), esc(a["author_name"]),
                               esc(a["created_at"][:10]),
                               esc(_("for everyone") if a["audience"] == "all"
                                   else roles_mod.title(a["audience"])),
                               pill(_("%d confirmed") % a["acks"], "green"),
                               ack))
    form = ""
    if roles_mod.has_cap(acc, "announcements.create"):
        roles = [r for r in services.hotel_enabled_roles(conn,
                                                          acc["hotel_id"])]
        form = card('<form method="post" action="/announcements/create">%s%s'
                    '%s<button class="btn gold" type="submit">%s</button>'
                    '</form>' % (csrf_field(acc), field(
                        _("Text"), '<textarea name="text" rows="3" required '
                        'maxlength="2000"></textarea>'), field(
                        _("For"), '<select name="audience">%s</select>'
                        % options([("all", _("Everyone"))] + [
                            (r, roles_mod.title(r)) for r in roles])),
                        esc(_("Publish"))), _("New announcement"))
    return req.page(_("Announcements"), form + card("".join(out) or
                    '<div class="empty-note">%s</div>' % esc(
                        _("No announcements."))))


def act_ann_create(req):
    services.add_announcement(req.conn, req.account, req.f("text"),
                              req.f("audience") or "all")
    raise Redirect("/announcements", ("ok", _("Published.")))


def act_ann_ack(req):
    services.ack_announcement(req.conn, req.account, req.f("id"))
    raise Redirect("/announcements")


def page_lost_found(req):
    acc, conn = req.account, req.conn
    q = req.query.get("q", "")[:60]
    rows = services.list_lost_found(conn, acc, q)
    can = roles_mod.has_cap(acc, "lostfound.manage")
    out = []
    for r in rows:
        act = ""
        if can:
            act = ('<form method="post" action="/lost-found/status" '
                   'class="inline">%s<input type="hidden" name="id" value="%d">'
                   '<select name="status">%s</select> <input name="note" '
                   'placeholder="%s" value="%s" style="width:140px"> <button '
                   'class="btn small" type="submit">%s</button></form>'
                   % (csrf_field(acc), r["id"], options(
                       [("stored", _("Stored")), ("returned", _("Returned")),
                        ("disposed", _("Disposed"))], r["status"]),
                      esc(_("note")), esc(r["note"]), esc(_("Save"))))
        out.append([esc(r["created_at"][:10]), esc(r["room_number"] or "—"),
                    esc(r["description"]), pill(_(r["status"].title()), {
                        "stored": "amber", "returned": "green",
                        "disposed": "gray"}[r["status"]]), act])
    form = ""
    if can:
        rooms = services.list_rooms(conn, acc)
        form = card('<form method="post" action="/lost-found/create">%s%s%s'
                    '<button class="btn gold" type="submit">%s</button>'
                    '</form>' % (csrf_field(acc), field(
                        _("What was found"), '<input name="description" '
                        'required maxlength="500">'), field(
                        _("Room"), '<select name="room">%s</select>'
                        % options([(r["id"], r["number"]) for r in rooms],
                                  blank="—")), esc(_("Add"))), _("New item"))
    search = ('<form method="get" action="/lost-found" style="display:flex;'
              'gap:8px;align-items:end">%s<button class="btn navy" '
              'type="submit">%s</button></form>' % (field(
                  _("Search"), '<input name="q" value="%s">' % esc(q)),
                  esc(_("Search"))))
    return req.page(_("Lost & found"), search + form + card(table(
        [_("Date"), _("Room"), _("Item"), _("Status"), ""], out)))


def act_lf_create(req):
    services.add_lost_found(req.conn, req.account, req.f("description"),
                            req.f("room") or None)
    raise Redirect("/lost-found", ("ok", _("Item added.")))


def act_lf_status(req):
    services.set_lost_found_status(req.conn, req.account, req.f("id"),
                                   req.f("status"), req.f("note"))
    raise Redirect("/lost-found")


# --------------------------------------------------------------- modules

def page_pm(req):
    acc, conn = req.account, req.conn
    schedules = modules.list_schedules(conn, acc)
    can = roles_mod.has_cap(acc, "pm.manage")
    today = req.today()
    rows = []
    for s in schedules:
        overdue = s["active"] and s["next_due"] < today
        state = pill(_("overdue"), "red") if overdue else (
            pill(_("ticket open"), "blue") if s["open_ticket_id"] else "")
        act = ""
        if can:
            act = post_button(acc, "/maintenance-plan/toggle", {
                "id": s["id"], "active": "0" if s["active"] else "1"},
                _("Pause") if s["active"] else _("Resume"))
        rows.append([esc(s["asset_name"]), esc(s["location"] or
                                               s["room_number"] or "—"),
                     esc(s["task"]), _("every %d days") % s["interval_days"],
                     esc(s["next_due"]), esc(s["last_done"] or "—"), state,
                     act])
    forms = ""
    if can:
        assets = modules.list_assets(conn, acc)
        rooms = services.list_rooms(conn, acc)
        forms = '<div class="grid grid-2">%s%s</div>' % (
            card('<form method="post" action="/maintenance-plan/asset">%s%s%s'
                 '%s<button class="btn navy" type="submit">%s</button></form>'
                 % (csrf_field(acc), field(_("Equipment"), '<input name="name"'
                                           ' required placeholder="Boiler 1">'),
                    field(_("Location"), '<input name="location">'),
                    field(_("Room"), '<select name="room">%s</select>'
                          % options([(r["id"], r["number"]) for r in rooms],
                                    blank="—")), esc(_("Add equipment"))),
                 _("Equipment")),
            card('<form method="post" action="/maintenance-plan/schedule">%s'
                 '%s%s%s%s<button class="btn gold" type="submit">%s</button>'
                 '</form>' % (csrf_field(acc), field(
                     _("Equipment"), '<select name="asset" required>%s'
                     '</select>' % options([(a["id"], a["name"])
                                            for a in assets])),
                     field(_("Task"), '<input name="task" required '
                           'placeholder="Replace filters">'),
                     field(_("Every (days)"), '<input type="number" '
                           'name="interval" value="90" min="1" max="3650">'),
                     field(_("First due"), '<input type="date" name="due" '
                           'value="%s">' % esc(today)),
                     esc(_("Add schedule"))), _("Schedule")))
    return req.page(_("Planned maintenance"), card(table(
        [_("Equipment"), _("Where"), _("Task"), _("Interval"), _("Next due"),
         _("Last done"), "", ""], rows), _("Schedules"), _(
        "A ticket is created automatically when a task falls due; closing "
        "the ticket moves the next date.")) + forms)


def act_pm_asset(req):
    modules.add_asset(req.conn, req.account, req.f("name"),
                      req.f("location"), req.f("room") or None)
    raise Redirect("/maintenance-plan", ("ok", _("Saved.")))


def act_pm_schedule(req):
    modules.add_schedule(req.conn, req.account, req.f("asset"),
                         req.f("task"), req.f("interval"), req.f("due"))
    modules.generate_due_tickets(req.conn, req.account["hotel_id"])
    raise Redirect("/maintenance-plan", ("ok", _("Saved.")))


def act_pm_toggle(req):
    modules.set_schedule_active(req.conn, req.account, req.f("id"),
                                req.f("active") == "1")
    raise Redirect("/maintenance-plan")


def page_incidents(req):
    acc, conn = req.account, req.conn
    rows = modules.list_incidents(conn, acc)
    can = roles_mod.has_cap(acc, "incidents.manage")
    out = []
    for i in rows:
        act = ""
        if can and i["status"] == "open":
            act = ('<form method="post" action="/incidents/resolve" '
                   'class="inline">%s<input type="hidden" name="id" value="%d">'
                   '<input name="action" placeholder="%s" style="width:160px">'
                   ' <button class="btn small navy" type="submit">%s</button>'
                   '</form>' % (csrf_field(acc), i["id"],
                                esc(_("action taken")), esc(_("Resolve"))))
        out.append([esc(clock.to_local(conn, acc["hotel_id"],
                                       i["occurred_at"]).strftime(
                                           "%Y-%m-%d %H:%M")),
                    pill(_(i["severity"].title()), {
                        "low": "gray", "medium": "amber",
                        "high": "red"}[i["severity"]]),
                    esc(_(i["category"].title())),
                    esc(i["room_number"] or i["location"] or "—"),
                    esc(i["description"]), esc(i["action_taken"]),
                    esc(i["reporter"]), pill(_(i["status"].title()),
                                             "green" if i["status"] ==
                                             "resolved" else "amber"), act])
    form = ""
    if can:
        rooms = services.list_rooms(conn, acc)
        form = card('<form method="post" action="/incidents/create">%s%s%s%s'
                    '%s%s<button class="btn gold" type="submit">%s</button>'
                    '</form>' % (
                        csrf_field(acc),
                        field(_("What happened"), '<textarea name="description"'
                              ' rows="3" required maxlength="2000"></textarea>'),
                        field(_("Category"), '<select name="category">%s'
                              '</select>' % options(
                                  [(c, _(c.title())) for c in
                                   modules.INCIDENT_CATEGORIES])),
                        field(_("Severity"), '<select name="severity">%s'
                              '</select>' % options(
                                  [("low", _("Low")), ("medium", _("Medium")),
                                   ("high", _("High"))])),
                        field(_("Room"), '<select name="room">%s</select>'
                              % options([(r["id"], r["number"])
                                         for r in rooms], blank="—")),
                        field(_("Location"), '<input name="location">'),
                        esc(_("Record incident"))), _("New incident"))
    return req.page(_("Incidents"), form + card(table(
        [_("When"), _("Severity"), _("Category"), _("Where"), _("What"),
         _("Action"), _("Reported by"), _("Status"), ""], out)))


def act_inc_create(req):
    modules.add_incident(req.conn, req.account, req.f("description"),
                         req.f("category"), req.f("severity"),
                         req.f("room") or None, req.f("location"))
    raise Redirect("/incidents", ("ok", _("Incident recorded.")))


def act_inc_resolve(req):
    modules.resolve_incident(req.conn, req.account, req.f("id"),
                             req.f("action"))
    raise Redirect("/incidents")


def page_rounds(req):
    acc, conn = req.account, req.conn
    routes = modules.list_routes(conn, acc)
    blocks = []
    if roles_mod.has_cap(acc, "rounds.perform"):
        for r in routes:
            points = json.loads(r["checkpoints"])
            inputs = "".join(
                '<div class="q-row"><div class="q-main"><h4>%s</h4></div>'
                '<label><input type="radio" name="cp_%d" value="ok" required>'
                ' %s</label> <label><input type="radio" name="cp_%d" '
                'value="issue"> %s</label></div>'
                % (esc(p), i, esc(_("OK")), i, esc(_("Issue")))
                for i, p in enumerate(points))
            blocks.append(card(
                '<form method="post" action="/rounds/record">%s<input '
                'type="hidden" name="id" value="%d">%s%s<button class="btn '
                'gold" type="submit">%s</button></form>'
                % (csrf_field(acc), r["id"], inputs, field(
                    _("Note"), '<input name="note" maxlength="1000">'),
                   esc(_("Record round"))), r["name"]))
    runs = modules.list_round_runs(conn, acc)
    run_rows = []
    for run in runs:
        res = json.loads(run["results"])
        issues = [k for k, v in res.items() if v == "issue"]
        run_rows.append([esc(clock.to_local(conn, acc["hotel_id"],
                                            run["performed_at"]).strftime(
                                                "%Y-%m-%d %H:%M")),
                         esc(run["route_name"]), esc(run["performer"]),
                         pill(_("%d issues") % len(issues), "red") if issues
                         else pill(_("all OK"), "green"),
                         esc(", ".join(issues)), esc(run["note"])])
    form = ""
    if roles_mod.has_cap(acc, "rounds.manage"):
        form = card('<form method="post" action="/rounds/route">%s%s%s'
                    '<button class="btn navy" type="submit">%s</button>'
                    '</form>' % (csrf_field(acc), field(
                        _("Route name"), '<input name="name" required>'),
                        field(_("Checkpoints"), "".join(
                            '<input name="cp%d" placeholder="%s" '
                            'maxlength="80" style="margin-bottom:6px"%s>' % (
                                i, esc(_("Checkpoint %d") % (i + 1)),
                                " required" if i == 0 else "")
                            for i in range(12)),
                              _("Fill as many as the route has.")),
                        esc(_("Add route"))),
                    _("New route"))
    return req.page(_("Rounds"), "".join(blocks) + card(table(
        [_("When"), _("Route"), _("By"), _("Result"), _("Issues"),
         _("Note")], run_rows), _("Completed rounds")) + form)


def act_round_route(req):
    points = [req.f("cp%d" % i).strip() for i in range(12)]
    modules.save_route(req.conn, req.account, req.f("name"),
                       "\n".join(p for p in points if p))
    raise Redirect("/rounds", ("ok", _("Saved.")))


def act_round_record(req):
    route = services._row(req.conn, "round_routes", req.f("id"),
                          req.account["hotel_id"])
    points = json.loads(route["checkpoints"])
    results = {p: req.f("cp_%d" % i) for i, p in enumerate(points)}
    modules.record_round(req.conn, req.account, route["id"], results,
                         req.f("note"))
    raise Redirect("/rounds", ("ok", _("Round recorded.")))


def page_minibar(req):
    acc, conn = req.account, req.conn
    day = _day(req)
    items = modules.list_minibar_items(conn, acc, active_only=False)
    records = modules.minibar_day(conn, acc, day)
    can_manage = roles_mod.has_cap(acc, "minibar.manage")
    can_record = can_manage or roles_mod.has_cap(acc, "inspections.perform")
    total = sum(r["quantity"] * r["price"] for r in records)
    body = _date_form("/minibar", day)
    if can_record:
        rooms = services.list_rooms(conn, acc)
        body += card('<form method="post" action="/minibar/record" style="'
                     'display:flex;gap:10px;align-items:end;flex-wrap:wrap">%s'
                     '<input type="hidden" name="date" value="%s">%s%s%s'
                     '<button class="btn gold" type="submit">%s</button>'
                     '</form>' % (csrf_field(acc), esc(day), field(
                         _("Room"), '<select name="room" required>%s</select>'
                         % options([(r["id"], r["number"]) for r in rooms])),
                         field(_("Item"), '<select name="item" required>%s'
                               '</select>' % options(
                                   [(i["id"], "%s · %.2f" % (i["name"],
                                                             i["price"]))
                                    for i in items if i["active"]])),
                         field(_("Quantity"), '<input type="number" name="qty"'
                               ' value="1" min="1" max="50">'),
                         esc(_("Record"))), _("Consumption"))
    body += card(table([_("Room"), _("Item"), _("Qty"), _("Amount"),
                        _("Recorded by")], [
        [esc(r["room_number"]), esc(r["item_name"]), esc(r["quantity"]),
         "%.2f" % (r["quantity"] * r["price"]), esc(r["recorder"])]
        for r in records]), _("Day %s") % day, _("Total: %.2f") % total)
    if can_manage:
        body += card(table([_("Item"), _("Price"), ""], [
            [esc(i["name"]), "%.2f" % i["price"], post_button(
                acc, "/minibar/item-toggle", {
                    "id": i["id"], "active": "0" if i["active"] else "1"},
                _("Deactivate") if i["active"] else _("Activate"))]
            for i in items]) + '<form method="post" action="/minibar/item" '
            'class="mt" style="display:flex;gap:10px;align-items:end">%s%s%s'
            '<button class="btn navy" type="submit">%s</button></form>'
            % (csrf_field(acc), field(_("Item"), '<input name="name" '
                                      'required>'),
               field(_("Price"), '<input name="price" type="number" '
                     'step="0.01" min="0" required>'), esc(_("Add"))),
            _("Minibar items"))
    return req.page(_("Minibar"), body)


def act_mb_item(req):
    modules.add_minibar_item(req.conn, req.account, req.f("name"),
                             req.f("price") or 0)
    raise Redirect("/minibar")


def act_mb_item_toggle(req):
    modules.set_minibar_item_active(req.conn, req.account, req.f("id"),
                                    req.f("active") == "1")
    raise Redirect("/minibar")


def act_mb_record(req):
    modules.record_minibar(req.conn, req.account, req.f("room"),
                           req.f("item"), req.f("qty") or 1, req.f("date"))
    raise Redirect("/minibar?date=" + req.f("date"), ("ok", _("Saved.")))


# -------------------------------------------------------------- payroll

def page_payroll(req):
    acc, conn = req.account, req.conn
    d_from, d_to = _period(req)
    lines, people = payroll.timesheet(conn, acc, d_from, d_to)
    staff = services.hotel_staff(conn, acc, include_inactive=False)
    summary = table([_("Employee"), _("Role"), _("Shifts"), _("Hours"),
                     _("Rate"), _("Pay")], [
        [esc(p["name"]), esc(roles_mod.title(p["role"])), esc(p["shifts"]),
         esc(p["hours"]), "%.2f" % (p["rate"] or 0), "%.2f" % p["pay"]]
        for p in people])
    detail = table([_("Date"), _("Employee"), _("Start"), _("End"),
                    _("Break"), _("Hours"), ""], [
        [esc(l["date"]), esc(l["name"]), esc(l["start"]),
         esc(l["end"] or _("open")), esc(l["break"]), esc(l["hours"]),
         post_button(acc, "/payroll/delete", {"id": l["id"]}, _("Delete"),
                     "btn small danger")] for l in lines])
    form = card('<form method="post" action="/payroll/shift" style="display:'
                'flex;gap:10px;align-items:end;flex-wrap:wrap">%s%s%s%s%s%s'
                '<button class="btn gold" type="submit">%s</button></form>'
                % (csrf_field(acc), field(_("Employee"), '<select '
                                          'name="person">%s</select>'
                                          % options([(s["id"], s["full_name"])
                                                     for s in staff])),
                   field(_("Date"), '<input type="date" name="date" value='
                         '"%s">' % esc(req.today())),
                   field(_("Start"), '<input type="time" name="start" '
                         'required value="07:00">'),
                   field(_("End"), '<input type="time" name="end" '
                         'value="15:00">'),
                   field(_("Break, min"), '<input type="number" '
                         'name="break" value="30" min="0" max="240">'),
                   esc(_("Add shift"))), _("Record a shift"))
    return req.page(_("Timesheet & payroll"), _period_form(
        "/payroll", d_from, d_to) + card(summary, _("Pay for the period"),
                                         _("hours × hourly rate (set in Staff)"))
        + form + card(detail, _("Shifts")))


def act_payroll_shift(req):
    payroll.add_shift(req.conn, req.account, req.f("person"), req.f("date"),
                      req.f("start"), req.f("end"), req.f("break") or 0)
    raise Redirect("/payroll", ("ok", _("Shift recorded.")))


def act_payroll_delete(req):
    payroll.delete_shift(req.conn, req.account, req.f("id"))
    req.audit("shift_deleted", target=req.f("id"))
    raise Redirect("/payroll")


# ------------------------------------------------------------- register

def register(app):
    G, P = "GET", "POST"
    hp = "HOTEL:"
    app.add(G, "/rooms", hp + "rooms.view", page_rooms)
    app.add(G, "/rooms/tv", hp + "tv.view", page_tv)
    app.add(P, "/rooms/start", hp + "rooms.clean", act_room_start)
    app.add(P, "/rooms/finish", hp + "rooms.clean", act_room_finish)
    app.add(P, "/rooms/check", hp + "inspections.perform", act_room_check)
    app.add(P, "/rooms/assign", hp + "rooms.assign", act_room_assign)
    app.add(P, "/rooms/flag", ("dnd.manage", "rooms.status"), act_room_flag)
    app.add(G, "/floorplan", hp + "floorplan.view", page_floorplan)
    app.add(G, "/day", hp + "day.manage", page_day)
    app.add(P, "/day/manual", hp + "day.manage", act_day_manual)
    app.add(P, "/day/all", hp + "day.manage", act_day_all)
    app.add(P, "/day/upload", hp + "day.manage", act_day_upload)
    app.add(P, "/day/kind", hp + "day.manage", act_day_kind)
    app.add(P, "/day/laundry", hp + "laundry.manage", act_day_laundry)
    app.add(P, "/day/area", hp + "laundry.manage", act_day_area)
    app.add(G, "/tickets", hp + "tickets.view", page_tickets)
    app.add(P, "/tickets/create", hp + "tickets.create", act_ticket_create)
    app.add(P, "/tickets/assign", hp + "tickets.manage", act_ticket_assign)
    app.add(P, "/tickets/triage", hp + "tickets.manage", act_ticket_triage)
    app.add(P, "/tickets/start", ("tickets.manage", "tickets.work"),
            act_ticket_start)
    app.add(P, "/tickets/close", ("tickets.manage", "tickets.work"),
            act_ticket_close)
    app.add(P, "/tickets/delete", hp + "tickets.manage", act_ticket_delete)
    app.add(G, "/guest-requests", hp + "guest_requests.view",
            page_guest_requests)
    app.add(P, "/guest-requests/create", hp + "guest_requests.create",
            act_gr_create)
    app.add(P, "/guest-requests/assign", hp + "guest_requests.manage",
            act_gr_assign)
    app.add(P, "/guest-requests/send", hp + "guest_requests.manage",
            act_gr_send)
    app.add(P, "/guest-requests/minutes", hp + "settings.manage",
            act_gr_minutes)
    app.add(P, "/guest-requests/status", hp + "guest_requests.view",
            act_gr_status)
    app.add(P, "/guest-requests/delete", hp + "guest_requests.manage",
            act_gr_delete)
    app.add(G, "/supplies", hp + "supplies.view", page_supplies)
    app.add(P, "/supplies/category", hp + "supplies.manage",
            act_sup_category)
    app.add(P, "/supplies/subcategory", hp + "supplies.manage",
            act_sup_subcategory)
    app.add(P, "/supplies/item", hp + "supplies.manage", act_sup_item)
    app.add(P, "/supplies/edit", hp + "supplies.manage", act_sup_edit)
    app.add(P, "/supplies/toggle", hp + "supplies.manage", act_sup_toggle)
    app.add(P, "/supplies/move", hp + "supplies.stock", act_sup_move)
    app.add(G, "/day-log", hp + "daylog.view", page_day_log)
    app.add(G, "/handover", hp + "handover.view", page_handover)
    app.add(P, "/handover/comment", hp + "handover.comment",
            act_handover_comment)
    app.add(G, "/room-inspections", hp + "inspections.view",
            page_inspections)
    app.add(P, "/room-inspections/complete", hp + "inspections.perform",
            act_inspection_complete)
    app.add(G, "/photos", hp + "photos.view", page_photos)
    app.add(G, r"/photos/file/(?P<id>\d+)", hp + "photos.view", photo_file)
    app.add(P, "/photos/upload", hp + "photos.upload", act_photo_upload)
    app.add(G, "/reports", hp + "reports.view", page_reports)
    app.add(P, "/reports/upload", hp + "reports.manage_templates",
            act_report_upload)
    app.add(P, "/reports/assign", hp + "reports.manage_templates",
            act_report_assign)
    app.add(P, "/reports/map", hp + "reports.manage_templates",
            act_report_map)
    app.add(P, "/reports/generate", hp + "reports.view", act_report_generate)
    app.add(P, "/reports/rename", hp + "reports.manage_templates",
            act_report_rename)
    app.add(P, "/reports/replace", hp + "reports.manage_templates",
            act_report_replace)
    app.add(P, "/reports/schedule", hp + "reports.manage_templates",
            act_report_schedule)
    app.add(P, "/reports/delete", hp + "reports.manage_templates",
            act_report_delete)
    app.add(P, "/reports/send", hp + "reports.view", act_report_send)
    app.add(G, r"/reports/file/(?P<id>\d+)", hp + "reports.view",
            report_file)
    app.add(G, "/stats", hp + "stats.view", page_stats)
    app.add(G, "/stats/rooms", hp + "stats.view", page_stats_rooms)
    app.add(G, "/stats/team", hp + "stats.view", page_stats_team)
    app.add(G, "/stats/housekeepers", hp + "stats.person",
            page_stats_housekeepers)
    app.add(G, r"/stats/person/(?P<id>\d+)", hp + "stats.person",
            page_stats_person)
    app.add(G, "/history", hp + "history.view", page_history)
    app.add(G, "/alerts", hp + "alerts.view", page_alerts)
    app.add(G, "/announcements", hp + "announcements.view",
            page_announcements)
    app.add(P, "/announcements/create", hp + "announcements.create",
            act_ann_create)
    app.add(P, "/announcements/ack", hp + "announcements.view", act_ann_ack)
    app.add(G, "/lost-found", hp + "lostfound.view", page_lost_found)
    app.add(P, "/lost-found/create", hp + "lostfound.manage", act_lf_create)
    app.add(P, "/lost-found/status", hp + "lostfound.manage", act_lf_status)
    app.add(G, "/maintenance-plan", hp + "pm.view", page_pm)
    app.add(P, "/maintenance-plan/asset", hp + "pm.manage", act_pm_asset)
    app.add(P, "/maintenance-plan/schedule", hp + "pm.manage",
            act_pm_schedule)
    app.add(P, "/maintenance-plan/toggle", hp + "pm.manage", act_pm_toggle)
    app.add(G, "/incidents", hp + "incidents.view", page_incidents)
    app.add(P, "/incidents/create", hp + "incidents.manage", act_inc_create)
    app.add(P, "/incidents/resolve", hp + "incidents.manage",
            act_inc_resolve)
    app.add(G, "/rounds", hp + "rounds.view", page_rounds)
    app.add(P, "/rounds/route", hp + "rounds.manage", act_round_route)
    app.add(P, "/rounds/record", hp + "rounds.perform", act_round_record)
    app.add(G, "/minibar", hp + "minibar.view", page_minibar)
    app.add(P, "/minibar/item", hp + "minibar.manage", act_mb_item)
    app.add(P, "/minibar/item-toggle", hp + "minibar.manage",
            act_mb_item_toggle)
    app.add(P, "/minibar/record", ("minibar.manage", "inspections.perform"),
            act_mb_record)
    app.add(G, "/payroll", hp + "payroll.view", page_payroll)
    app.add(P, "/payroll/shift", hp + "payroll.view", act_payroll_shift)
    app.add(P, "/payroll/delete", hp + "payroll.view", act_payroll_delete)
