"""Hotel workspace pages and actions.  Each route declares the capability
it needs; the service layer re-checks capability, hotel and record
rules."""
import json
import os
from datetime import date as date_cls
from urllib.parse import urlencode

from . import clock, modules, payroll, pms, reports, services, stats
from .charts import _MONTHS
from . import roles as roles_mod
from .i18n import _
from .statspages import (_period, _period_form, _preset_ranges,
                         _remember_view)
from .web import (Redirect, Response, card, csrf_field, esc, field,
                  human_dates, options, pill, post_button, row_edit, seg,
                  status_icon, table,
                  bare_page)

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
    # the counters are the filter too (owner, 13.12: one control, not two)
    tiles = "".join(
        '<a class="card status-tile %s%s" href="/rooms?date=%s&amp;b=%s&amp;'
        's=%s"><div class="n">%d</div><div class="l">%s</div><div class="d">'
        '%s</div></a>' % (cls, " on" if s_filter == k else "", esc(day),
                          esc(b_filter), "all" if s_filter == k else k,
                          counts[k], esc(_(label)), esc(_(desc)))
        for k, label, desc, cls in TILE_ORDER)
    buildings = sorted({r["building"] or "" for r in rows})
    bseg = seg("/rooms", "b", [("all", _("All buildings"))] + [
        (b, "%s · %d" % (b or _("No building"),
                         sum(1 for r in rows if (r["building"] or "") == b)))
        for b in buildings], b_filter, {"date": day, "s": s_filter}) \
        if len(buildings) > 1 else ""
    sseg = ('<a class="btn small" href="/rooms?date=%s&amp;b=%s">%s</a>' % (
        esc(day), esc(b_filter), esc(_("Show all"))) if s_filter != "all"
        else "")
    shown = [r for r in rows
             if (b_filter == "all" or (r["building"] or "") == b_filter)
             and (s_filter == "all" or display_state(r)[0] == s_filter)]
    sees_time = roles_mod.sees_timers(acc)
    can_change = any(roles_mod.has_cap(acc, c) for c in (
        "rooms.status", "dnd.manage", "rooms.assign", "day.manage"))
    try:
        picked = int(req.query.get("room", "0"))
    except ValueError:
        picked = 0
    drawer = ""
    sel = next((r for r in rows if r["id"] == picked), None)
    if sel is not None and can_change:
        from .mobilepages import _room_controls
        close = "/rooms?%s" % esc(urlencode({"date": day, "b": b_filter,
                                             "s": s_filter}))
        st_, lab_, col_ = display_state(sel)
        drawer = _room_controls(
            req, sel, day, back="/rooms?" + urlencode({
                "date": day, "b": b_filter, "s": s_filter,
                "room": sel["id"]}), title=_("Room %s") % sel["number"] + " · " + lab_
            + " · " + (sel["assignee_name"] or _("Unassigned")),
            extra='<div class="rc-g"><b></b><div class="rc-b"><a class="btn '
            'small" href="/rooms/%d?date=%s">%s</a><a class="btn small" '
            'href="%s">%s</a></div></div>' % (
                sel["id"], esc(day), esc(_("Photos, repairs, history")),
                close, esc(_("Close"))))
    grid, groups_html, group_key = [], [], None

    def flush():
        if grid:
            groups_html.append(
                '<section class="bd-floor"><h4>%s <span class="sub">%s</span>'
                '</h4><div class="room-grid">%s</div></section>' % (
                    esc(group_key or _("Rooms")),
                    esc(_("%d rooms") % len(grid)), "".join(grid)))
    for r in sorted(shown, key=lambda x: (
            x["building"] or "", int("".join(ch for ch in (x["floor"] or "")
                                             if ch.isdigit()) or 0),
            x["floor"] or "", _room_order(x))):
        # by building and floor, as on the TV board (owner, 13.12)
        key = " · ".join(x for x in (r["building"], r["floor"] and _(
            "Floor %s") % r["floor"]) if x)
        if key != group_key:
            flush()
            grid, group_key = [], key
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
        if r["priority"] and r["status"] == "pending":
            flags.append("↑")
        if r["dnd"]:
            flags.append("DND")
        # a manager's click opens the room's controls right here on the
        # board, not on another page (owner, 13.12: "no running between
        # tabs for what I do many times a day")
        href = ("/rooms?%s#rc" % esc(urlencode({
            "date": day, "b": b_filter, "s": s_filter, "room": r["id"]}))
            if can_change else "/rooms/%d" % r["id"])
        grid.append(
            '<a class="room st-%s%s" href="%s"><div class="rn">%s %s'
            '</div><div class="rs">%s%s</div><div '
            'class="rb">%s</div>%s</a>'
            % (state, " picked" if r["id"] == picked else "", href,
               esc(r["number"]), esc(" ".join(flags)),
               status_icon(state), esc(label), esc(bottom), timer))
    flush()
    count_label = _("Showing %d of %d rooms") % (len(shown), len(rows))
    if roles_mod.has_cap(acc, "rooms.status") or \
            roles_mod.has_cap(acc, "dnd.manage"):
        count_label += " · " + _("click a room to change its status, DND, "
                                 "priority or housekeeper")
    board = ('<div style="display:flex;gap:14px;flex-wrap:wrap;align-items:'
             'center;margin:14px 0">%s%s<span class="sub">%s</span></div>'
             '<div class="%s">%s<div class="card card-pad">%s</div></div>' % (
                 bseg, sseg, esc(count_label),
                 "board-split" if drawer else "", drawer,
                         "".join(groups_html) or
                         '<div class="empty-note" style="grid-column:1/-1">'
                         '%s <a href="/day">%s</a></div>' % (
                             esc(_("No rooms on this day yet.")),
                             esc(_("Load the day")))))
    manage = _rooms_actions(req, shown, day)
    # The manager's tools, named for what they do and always in sight
    # (owner, 13.12: "if I know it exists and can't find it, how will a
    # user?")
    tools = [(href, label, hint) for cap, href, label, hint in (
        ("day.manage", "/day?date=%s" % day, _("Plan the day"),
         _("types of rooms, DND, guests in, PMS file")),
        ("rooms.assign", "/plans", _("Housekeepers' plans"),
         _("order of rooms, hand a room over, send help")),
        ("training.manage", "/training", _("Assign a trainer"),
         _("a trainer and a new employee for a day")),
        ("rooms.status", "/alerts", _("Alerts"),
         _("everything that needs a decision"))) if
        roles_mod.has_cap(acc, cap)]
    toolbar = ('<nav class="mgr-tools">%s</nav>' % "".join(
        '<a href="%s"><b>%s</b><span>%s</span></a>' % (
            esc(h), esc(lab), esc(hint)) for h, lab, hint in tools)) \
        if tools else ""
    actions = ""
    if roles_mod.has_cap(acc, "tv.view"):
        actions = ('<a class="btn" href="/rooms/tv" target="bellman-tv" '
                   'rel="noopener">%s</a>' % esc(_("Open on a second "
                                                    "screen")))
    if day == req.today():
        actions = ('<span class="updated-stamp">%s · <a href="/rooms">%s'
                   '</a></span>' % (esc(_("Updated %s") % clock.hotel_now(
                       req.conn, acc["hotel_id"]).strftime("%H:%M")),
                       esc(_("refresh")))) + actions
    attention = _attention(req) if day == req.today() else ""
    return req.page(_("Rooms"), '<style>a.status-tile{text-decoration:none;'
                    'color:inherit;transition:transform .1s}a.status-tile:'
                    'hover{transform:translateY(-2px)}.bd-floor+.bd-floor{'
                    'margin-top:16px}.bd-floor h4{margin:0 0 8px;font-size:'
                    '12px;letter-spacing:.06em;text-transform:uppercase;'
                    'color:var(--muted)}.bd-floor h4 .sub{text-transform:'
                    'none;letter-spacing:0;font-weight:500}.board-split{display:'
                    'grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);'
                    'gap:14px;align-items:start}.board-split>.rc{order:2;'
                    'margin:0}.board-split .rc-g{grid-template-columns:1fr;'
                    'gap:6px}@media (max-width:1100px){.board-split{'
                    'grid-template-columns:1fr}.board-split>.rc{order:0}}'
                    '.room.picked{outline:'
                    '3px solid #2f5aa8;outline-offset:2px}a.status-tile.on{'
                    'outline:2px solid #2f5aa8;outline-offset:1px}.mgr-tools'
                    '{display:grid;grid-template-columns:repeat(auto-fit,'
                    'minmax(200px,1fr));gap:8px;margin:0 0 14px}.mgr-tools a'
                    '{display:flex;flex-direction:column;gap:2px;padding:10px'
                    ' 14px;border-radius:12px;border:1px solid var(--line);'
                    'background:var(--panel);text-decoration:none;color:'
                    'var(--muted);font-size:12px}.mgr-tools a b{color:'
                    'var(--ink);font-size:14px}.mgr-tools a:hover{outline:'
                    '2px solid #2f5aa8}</style>'
                    + toolbar + attention + _date_form("/rooms", day) +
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
    out, pending_assign = [], []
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
        # Only a room not started yet can change hands; the others show
        # the name.  One Save for the whole list (owner, 13.12: a select
        # and an Assign button on every row was too heavy).
        who = r["assignee_name"] or _("Unassigned")
        if can_assign and keepers and r["status"] == "pending":
            assign = ('<select name="p%d" form="assign-all" aria-label="%s">'
                      '%s</select>' % (r["id"], esc(_("Assigned to")),
                                       options([(k["id"], k["full_name"])
                                                for k in keepers],
                                               r["assignee_id"],
                                               _("Unassigned"))))
            pending_assign.append(r["id"])
        else:
            assign = '<span class="%s">%s</span>' % (
                "sub" if not r["assignee_name"] else "", esc(who))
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
        out.append('<tr><td class="wb-room"><b>%s</b></td><td>%s %s'
                   '<span class="wb-kind">%s</span></td><td>%s</td><td '
                   'class="wb-acts">%s</td></tr>' % (
                       esc(r["number"]), pill(label, colour), marks,
                       esc(_(services.KIND_LABEL.get(r["kind"], r["kind"]))),
                       assign, "".join(acts)))
    from . import hk
    crew = hk.on_shift(conn, acc["hotel_id"], None)
    crew_txt = ", ".join(
        "%s (%s%s)" % (p["full_name"], _({"rooms": "Rooms", "laundry":
                                          "Laundry", "areas": "Public Areas"}
                                         .get(p["activity"], "")),
                       ", " + _("break") if p["on_break"] else "")
        for p in crew) or _("nobody yet")
    unassigned = sum(1 for r in rows if not r["assignee_id"]
                     and r["status"] != "done")
    save = ""
    if pending_assign:
        save = ('<form id="assign-all" method="post" action="/rooms/assign-'
                'many" class="wb-save">%s<input type="hidden" name="back" '
                'value="/rooms?date=%s"><button class="btn gold" type="submit"'
                '>%s</button><span class="sub">%s</span></form>' % (
                    csrf_field(acc), esc(day), esc(_("Save assignments")),
                    esc(_("The system plans housekeepers' rooms by itself. "
                          "Assigning a room by hand pins it to that "
                          "person."))))
    body = ('<div class="table-wrap"><table class="wb-list"><thead><tr><th>'
            '%s</th><th>%s</th><th>%s</th><th></th></tr></thead><tbody>%s'
            '</tbody></table></div>%s' % (
                esc(_("Room")), esc(_("Status")), esc(_("Assigned to")),
                "".join(out), save)) if out else (
        '<div class="empty-note">%s</div>' % esc(_("No rooms on this day "
                                                     "yet.")))
    return ('<style>%s</style><details class="card wb"%s><summary><span '
            'class="wb-title">%s</span><span class="sub">%s</span><span '
            'class="sub wb-crew">%s: %s</span></summary>%s</details>' % (
                WB_CSS, " open" if req.query.get("work") == "1" else "",
                esc(_("Work on the board")),
                esc(_("%d rooms · %d unassigned") % (len(rows), unassigned)),
                esc(_("On shift")), esc(crew_txt), body))


WB_CSS = (
    ".wb{margin-top:14px;padding:14px 18px}.wb>summary{cursor:pointer;list-style:none;display:"
    "flex;flex-wrap:wrap;gap:6px 14px;align-items:baseline}.wb>summary::-"
    "webkit-details-marker{display:none}.wb>summary::before{content:'▸';"
    "color:var(--muted)}.wb[open]>summary::before{content:'▾'}.wb-title{"
    "font-weight:700;font-size:15px}.wb-crew{margin-left:auto}"
    ".wb-list{width:100%;border-collapse:collapse;margin-top:12px;font-size:"
    "13.5px}.wb-list th{text-align:left;font-size:11.5px;letter-spacing:.05em"
    ";text-transform:uppercase;color:var(--muted);padding:6px 8px;border-"
    "bottom:1px solid var(--line)}.wb-list td{padding:6px 8px;border-bottom:"
    "1px solid var(--line-soft);vertical-align:middle}.wb-list tr:hover td{"
    "background:var(--line-soft)}.wb-room b{font-size:15px}.wb-kind{color:"
    "var(--muted);font-size:12.5px;margin-left:6px}.wb-list select{padding:"
    "5px 8px;font-size:13px;max-width:220px;border:1px solid var(--line);"
    "border-radius:7px;background:var(--panel);color:var(--ink);font-family:"
    "inherit}.wb-acts{text-align:right;"
    "white-space:nowrap}.wb-acts>*{margin-left:4px}.wb-save{position:sticky;"
    "bottom:12px;display:flex;flex-wrap:wrap;gap:10px;align-items:center;"
    "background:var(--panel);padding:10px 12px;margin-top:10px;border:1px "
    "solid var(--line);border-radius:12px}"
    "@media (max-width:640px){.wb-list thead{display:none}.wb-list tr{"
    "display:grid;grid-template-columns:auto 1fr;gap:4px 10px;padding:8px 0;"
    "border-bottom:1px solid var(--line-soft)}.wb-list td{border:0;padding:"
    "0}.wb-list td:nth-child(3),.wb-acts{grid-column:1/-1;text-align:left}"
    ".wb-list select{max-width:100%;width:100%}.wb-crew{margin-left:0}}")


def act_room_assign_many(req):
    """One Save for the list: only the rooms whose person changed."""
    acc, conn = req.account, req.conn
    done = 0
    for key, value in list(req.form.items()):
        if not (isinstance(key, str) and key.startswith("p")
                and key[1:].isdigit()):
            continue
        row = conn.execute("SELECT assignee_id, status FROM day_rooms WHERE "
                           "id=? AND hotel_id=?", (int(key[1:]),
                                                   acc["hotel_id"])
                           ).fetchone()
        if row is None or row["status"] != "pending":
            continue
        if str(row["assignee_id"] or "") == (value or ""):
            continue
        services.assign_room(conn, acc, int(key[1:]), value or None)
        done += 1
    back = req.f("back") or "/rooms"
    if not back.startswith("/rooms"):
        back = "/rooms"
    raise Redirect(back, ("ok", _("%d rooms reassigned.") % done))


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


def act_room_status(req):
    services.set_room_status_manual(req.conn, req.account, req.f("id"),
                                    req.f("status"))
    raise Redirect(req.h._back_target(req.path), ("ok", _("Saved.")))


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
            '%s%s</div>%s</div>' % (
                state, esc(r["number"]), status_icon(state, 16), esc(label),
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
                         '%s"><div class="rn">%s</div><div class="rs">%s%s'
                         '</div><div class="rb">%s</div>'
                         '</a>' % (state, room["id"], esc(day),
                                   esc(room["number"]), status_icon(state),
                                   esc(label),
                                   esc(room["room_type"])))
        out.append(card('<div class="fp-grid">%s</div>' % "".join(cells),
                        ("%s — " % b if b else "") + (
                            "%s %s" % (_("Floor"), f) if f else _("Rooms"))))
    return req.page(_("Floor plan"), _date_form("/floorplan", day)
                    + ("".join(out) or card(_("Add rooms in Room stock."))))


# --------------------------------------------------------------------- day

def page_day(req):
    """Today: the day's rooms as compact tiles by floor (owner, 13.12: the
    long table with a row per room was a wall of text).  Counts on top,
    a filter, one sticky Save; the PMS file folds away."""
    acc, conn = req.account, req.conn
    day = _day(req)
    board = services.day_board(conn, acc, day)
    hotel = conn.execute("SELECT * FROM hotels WHERE id=?",
                         (acc["hotel_id"],)).fetchone()
    connection = pms.get_connection(conn, acc["hotel_id"])
    status = _("not connected")
    if connection:
        status = "%s · %s · %s" % (connection["system"],
                                   clock.human(conn, acc["hotel_id"],
                                               connection["last_sync_at"])
                                   or _("never"),
                                   connection["last_detail"] or "")
    kinds = {}
    for r in board:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    unassigned = sum(1 for r in board if not r["assignee_id"])
    chips = "".join(
        '<span class="dsum k-%s"><b>%d</b> %s</span>' % (
            k, kinds[k], esc(_(services.KIND_LABEL[k])))
        for k in services.ROOM_KINDS if kinds.get(k))
    summary = (
        '<div class="dsum-bar"><span class="dsum total"><b>%d</b> %s</span>'
        '%s<span class="dsum %s"><b>%d</b> %s</span><span class="dsum-pms">'
        '%s: %s</span></div>' % (
            len(board), esc(_("rooms on the board")), chips,
            "warn" if unassigned else "", unassigned,
            esc(_("unassigned")), esc(_("PMS")), esc(status)))
    manual = _day_rooms_table(req, day, board)
    upload = (
        '<details class="card dfold"><summary>%s <span class="sub">%s'
        '</span></summary><form method="post" action="/day/upload" '
        'enctype="multipart/form-data" class="mt">%s%s<button class="btn '
        'navy" type="submit">%s</button></form></details>' % (
            esc(_("PMS file")), esc(_("Load the day from the PMS export")),
            csrf_field(acc), field(
                _("PMS export file (.csv or .json)"),
                '<input type="file" name="file" accept=".csv,.json,.txt" '
                'required>', _("Read with the hotel's PMS profile (Settings → "
                               "PMS). Rooms already in work are not "
                               "changed.")), esc(_("Upload"))))
    laundry = ""
    if roles_mod.has_cap(acc, "laundry.view"):
        laundry = _laundry_block(req, day)
    return req.page(_("Plan the day"), '<style>%s</style>' % DAY_CSS
                    + _date_form("/day", day) + summary + manual
                    + upload + laundry, subtitle="%s · %s" % (
                        hotel["name"], human_dates(day)))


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


# Tile colour by the room's type; the board's status colours for rooms
# already in work.  CSS only (no script on panel pages): the filter and
# the colour of a tile follow the controls through :has().
DAY_CSS = (
    ".dsum-bar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;"
    "margin:0 0 14px}.dsum{display:inline-flex;gap:6px;align-items:baseline;"
    "padding:6px 12px;border-radius:999px;background:var(--panel);border:1px "
    "solid var(--line);font-size:13px;color:var(--muted)}.dsum b{font-size:"
    "15px;color:var(--ink)}.dsum.total{background:#2f5aa8;border-color:"
    "#2f5aa8;color:#fff}.dsum.total b{color:#fff}.dsum.warn b{color:"
    "var(--red)}.dsum-pms{font-size:12.5px;color:var(--muted);margin-left:"
    "auto}"
    ".dsum.k-checkout{border-left:4px solid var(--amber)}.dsum.k-arrival"
    "{border-left:4px solid var(--blue)}.dsum.k-stayover,.dsum.k-stayover_"
    "full{border-left:4px solid var(--violet)}.dsum.k-vacant_clean{border-"
    "left:4px solid var(--green)}"
    ".dbar{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:"
    "0 0 12px}.dbar input{position:absolute;opacity:0;pointer-events:none}"
    ".dbar label{padding:6px 12px;border-radius:999px;border:1px solid "
    "var(--line);font-size:13px;cursor:pointer;color:var(--muted)}"
    ".dbar label:has(input:checked){background:#2f5aa8;border-color:"
    "#2f5aa8;color:#fff}.dbar label:has(input:focus-visible){outline:"
    "2px solid var(--gold)}.dbar .sp{flex:1}"
    ".dfloor{margin-top:14px}.dfloor>summary{cursor:pointer;font-weight:700;"
    "font-size:13px;letter-spacing:.04em;text-transform:uppercase;color:"
    "var(--muted);padding:6px 0;list-style:none;display:flex;gap:10px;"
    "align-items:center}.dfloor>summary::-webkit-details-marker{display:none}"
    ".dfloor>summary::before{content:'▾';transition:transform .15s}"
    ".dfloor:not([open])>summary::before{transform:rotate(-90deg)}"
    ".dfloor>summary .sub{text-transform:none;letter-spacing:0;font-weight:"
    "500}"
    ".dgrid{display:grid;gap:8px;grid-template-columns:repeat(auto-fill,"
    "minmax(196px,1fr))}"
    ".dtile{position:relative;border:1px solid var(--line);border-left:4px "
    "solid var(--line);border-radius:10px;padding:8px 10px;background:"
    "var(--panel);display:flex;flex-direction:column;gap:6px;min-width:0}"
    ".dt-top{display:flex;align-items:center;gap:8px;justify-content:"
    "space-between}.dt-num{font-size:17px;font-weight:800;color:var(--ink)}"
    ".dt-st{font-size:11.5px;color:var(--muted);display:inline-flex;gap:4px;"
    "align-items:center;white-space:nowrap;overflow:hidden;text-overflow:"
    "ellipsis}"
    ".dtile select{width:100%;padding:5px 8px;font-size:13px;border-radius:"
    "7px;border:1px solid var(--line);background:var(--panel);color:"
    "var(--ink)}.dt-kind{font-size:13px;font-weight:600;color:var(--ink)}"
    ".dt-flags{display:flex;gap:4px;flex-wrap:nowrap}.dflag{position:relative;"
    "font-size:11px;padding:2px 7px;white-space:nowrap;border-radius:999px;border:1px solid "
    "var(--line);color:var(--muted);cursor:pointer;user-select:none}"
    ".dflag input{position:absolute;opacity:0;width:1px;height:1px}"
    ".dflag:has(input:focus-visible){outline:2px solid var(--gold)}"
    ".dflag:has(input:checked),.dflag.on{background:#2f5aa8;"
    "border-color:#2f5aa8;color:#fff}.dflag.f-urgent:has(input:"
    "checked),.dflag.f-urgent.on{background:var(--red);border-color:"
    "var(--red);color:#fff}.dflag.on{cursor:default}"
    ".dtile:has(option[value='']:checked){border-style:dashed;border-left-"
    "style:solid;opacity:.72}.dtile:has(option[value='']:checked) .dt-flags"
    "{display:none}"
    ".dtile:has(option[value=checkout]:checked),.dtile.k-checkout{border-"
    "left-color:var(--amber)}.dtile:has(option[value=arrival]:checked),"
    ".dtile.k-arrival{border-left-color:var(--blue)}.dtile:has(option"
    "[value=stayover]:checked),.dtile:has(option[value=stayover_full]:"
    "checked),.dtile.k-stayover,.dtile.k-stayover_full{border-left-color:"
    "var(--violet)}.dtile:has(option[value=vacant_clean]:checked),"
    ".dtile.k-vacant_clean{border-left-color:var(--green)}"
    ".dtile.work{background:var(--line-soft);text-decoration:none;color:"
    "inherit;cursor:pointer;transition:transform .1s,box-shadow .1s}"
    "a.dtile.work:hover{transform:translateY(-1px);box-shadow:0 4px 14px "
    "rgba(13,33,73,.15);outline:2px solid #2f5aa8}.dt-go{font-size:11.5px;"
    "font-weight:600;color:var(--blue);margin-top:auto;opacity:0}"
    "a.dtile.work:hover .dt-go,a.dtile.work:focus .dt-go{opacity:1}"
    ".dtile.work.st-ready{background:var(--green-bg)}.dtile.work.st-cleaning"
    "{background:var(--blue-bg)}.dtile.work.st-stayover{background:"
    "var(--violet-bg)}.dtile.work.st-dnd{background:var(--gray-bg)}"
    ".dtile.work.st-toclean{background:var(--amber-bg)}"
    ".day-rooms:has(#dv-board:checked) .dtile:has(option[value='']:checked),"
    ".day-rooms:has(#dv-board:checked) .dfloor:not(.has-board),"
    ".day-rooms:has(#dv-free:checked) .dtile:not(:has(option[value='']:"
    "checked)),.day-rooms:has(#dv-free:checked) .dfloor:not(.has-free),"
    ".day-rooms:has(#dv-work:checked) .dtile:not(.work),"
    ".day-rooms:has(#dv-work:checked) .dfloor:not(.has-work),"
    ".day-rooms:has(#dv-edit:checked) .dtile.work,"
    ".day-rooms:has(#dv-edit:checked) .dfloor:not(.has-edit){display:none}"
    ".dsave{margin:14px 0 0;padding:"
    "10px 12px;background:var(--panel);border:1px solid var(--line);"
    "border-radius:12px;display:flex;flex-wrap:wrap;gap:10px;align-items:"
    "center}.dsave .sub{flex:1;"
    "min-width:160px}"
    ".dfold{padding:14px 18px;margin-top:14px}.dfold>summary{cursor:pointer;"
    "font-weight:700;list-style:none}.dfold>summary .sub{font-weight:500;"
    "margin-left:8px}.dsum-bar{margin-top:14px}"
    ".dfold>summary::-webkit-details-marker{display:none}"
    ".dfold>summary::before{content:'▸ '}.dfold[open]>summary::before"
    "{content:'▾ '}"
    "@media (max-width:640px){.dgrid{grid-template-columns:repeat(2,minmax("
    "0,1fr))}.dsum-pms{margin-left:0;width:100%}.dt-flags{flex-wrap:wrap}"
    ".dfloor>summary{flex-wrap:wrap;gap:2px 10px}.dtile{padding:8px}}"
    "@media (min-width:1600px){.dgrid{grid-template-columns:repeat(auto-"
    "fill,minmax(190px,1fr))}}")


def _day_rooms_table(req, day, board):
    """The day's rooms as tiles by floor: number, state, type (a list) and
    the DND / guests in / urgent marks as small toggles.  Rooms already
    in work show their status and are not changed here.  Replaces the
    typed list (08.12) and the long table (13.12)."""
    acc, conn = req.account, req.conn
    on_board = {r["number"]: r for r in board}
    rooms = sorted(conn.execute(
        "SELECT id, number, building, floor FROM rooms WHERE hotel_id=? "
        "AND out_of_order=0", (acc["hotel_id"],)).fetchall(),
        key=_room_order)
    if not rooms:
        return card('<div class="empty-note">%s</div>' % esc(
            _("Add rooms in Room stock first.")), _("Rooms for the day"))
    floors, order = {}, []
    n = {"board": 0, "free": 0, "work": 0, "edit": 0}
    for room in rooms:
        where = " · ".join(x for x in (room["building"],
                                       room["floor"] and _("Floor %s")
                                       % room["floor"]) if x)
        if where not in floors:
            floors[where] = {"tiles": [], "board": 0, "free": 0, "work": 0,
                             "edit": 0}
            order.append(where)
        fl = floors[where]
        cur = on_board.get(room["number"])
        locked = cur is not None and cur["status"] != "pending"
        rid = room["id"]
        if locked:
            state, label, _c = display_state(cur)
            kind_html = '<div class="dt-kind">%s</div>' % esc(
                _(services.KIND_LABEL.get(cur["kind"], "")))
            flags = "".join(
                '<span class="dflag on f-%s">%s</span>' % (f, esc(_(lab)))
                for f, lab in DAY_FLAGS if cur[f])
            top = '<span class="dt-st" title="%s">%s%s</span>' % (
                esc(_("in work, not changed")), status_icon(state),
                esc(label))
            cls = "work k-%s st-%s" % (cur["kind"], state)
            for key in ("board", "work"):
                fl[key] += 1
                n[key] += 1
        else:
            choices = [] if cur is not None else [("", _("Not today"))]
            choices += [(k, _(services.KIND_LABEL[k]))
                        for k in services.ROOM_KINDS]
            chosen = cur["kind"] if cur is not None else ""
            kind_html = '<select name="k%d" aria-label="%s">%s</select>' % (
                rid, esc(_("Type for room %s") % room["number"]), "".join(
                    '<option value="%s"%s>%s</option>' % (
                        k, " selected" if k == chosen else "", esc(lab))
                    for k, lab in choices))
            flags = "".join(
                '<label class="dflag f-%s"><input type="checkbox" '
                'name="%s%d" value="1"%s>%s</label>' % (
                    f, f, rid, " checked" if cur is not None and cur[f]
                    else "", esc(_(lab))) for f, lab in DAY_FLAGS)
            top = '<span class="dt-st">%s</span>' % esc(
                _("Planned") if cur is not None else _("Not today"))
            cls = "edit"
            keys = ("board", "edit") if cur is not None else ("free", "edit")
            for key in keys:
                fl[key] += 1
                n[key] += 1
        # a room already in work opens its card, where its marks, person
        # and status are changed (owner, 13.12: "clicking does nothing")
        tag = ('a href="/rooms/%d?date=%s" title="%s"' % (
            cur["id"], esc(day), esc(_("Open the room card to change it")))
            if locked else "div")
        fl["tiles"].append(
            '<%s class="dtile %s"><div class="dt-top"><span class="dt-num">'
            '%s</span>%s</div>%s<div class="dt-flags">%s</div>%s</%s>' % (
                tag, cls, esc(room["number"]), top, kind_html, flags,
                '<span class="dt-go">%s ›</span>' % esc(_("Open"))
                if locked else "", "a" if locked else "div"))
    blocks = []
    for where in order:
        fl = floors[where]
        has = " ".join("has-" + k for k in ("board", "free", "work", "edit")
                       if fl[k])
        blocks.append(
            '<details class="dfloor %s" open><summary>%s <span class="sub">'
            '%s</span></summary><div class="dgrid">%s</div></details>' % (
                has, esc(where or _("Rooms")),
                esc(_("%d rooms · %d on the board · %d in work") % (
                    len(fl["tiles"]), fl["board"], fl["work"])),
                "".join(fl["tiles"])))
    views = (("all", _("All"), len(rooms)), ("board", _("On the board"),
                                             n["board"]),
             ("edit", _("Can change"), n["edit"]),
             ("work", _("In work"), n["work"]),
             ("free", _("Not today"), n["free"]))
    bar = ('<div class="dbar" role="group" aria-label="%s">%s<span class="sp">'
           '</span><button class="btn gold small" type="submit">%s</button>'
           '</div>') % (
        esc(_("Show")), "".join(
            '<label><input type="radio" name="view" id="dv-%s" value="%s"%s>'
            '%s · %d</label>' % (k, k, " checked" if k == "all" else "",
                                 esc(lab), cnt) for k, lab, cnt in views),
        esc(_("Save the day")))
    return card(
        '<form method="post" action="/day/manual" class="day-rooms">%s'
        '<input type="hidden" name="date" value="%s">%s%s<div class="dsave">'
        '<button class="btn gold" type="submit">%s</button><span class='
        '"sub">%s</span></div></form><div class="mt">%s</div>' % (
            csrf_field(acc), esc(day), bar, "".join(blocks),
            esc(_("Save the day")),
            esc(_("Changes are kept only after Save the day. Rooms in work "
                  "are not changed here.")),
            post_button(acc, "/day/all", {"date": day, "kind": "stayover"},
                        _("Put every room on the board as stayover"))),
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
        # One clean card per ticket (owner, 13.12): title and facts on
        # the left, the next step as one button on the right, the rest
        # (who, triage, delete) folded under Manage.
        main, manage = [], []
        mine = t["assignee_id"] == acc["id"] or can_manage
        if t["status"] == "open" and mine:
            main.append(post_button(acc, "/tickets/start", {"id": t["id"]},
                                    _("Start")))
        if t["status"] in ("open", "in_progress") and mine:
            main.append(post_button(acc, "/tickets/close", {"id": t["id"]},
                                    _("Close"), "btn small navy"))
        if can_manage:
            manage.append(
                '<form method="post" action="/tickets/assign" class="tk-f">'
                '%s<input type="hidden" name="id" value="%d"><label>%s'
                '<select name="person">%s</select></label><button class="btn '
                'small" type="submit">%s</button></form>'
                % (csrf_field(acc), t["id"], esc(_("Assigned to")), options(
                    [(p["id"], p["full_name"]) for p in techs],
                    t["assignee_id"], _("Nobody")), esc(_("Save"))))
            manage.append(
                '<form method="post" action="/tickets/triage" class="tk-f">'
                '%s<input type="hidden" name="id" value="%d"><label>%s'
                '<select name="triage">%s</select></label><button class="btn '
                'small" type="submit">%s</button></form>'
                % (csrf_field(acc), t["id"], esc(_("Triage")), options(
                    [(k, _(v) or _("No triage"))
                     for k, v in TRIAGE_LABEL.items()], t["triage"]),
                    esc(_("Save"))))
            manage.append('<div class="tk-del">%s</div>' % post_button(
                acc, "/tickets/delete", {"id": t["id"]}, _("Delete ticket"),
                "btn small danger"))
        if manage:
            main.append('<details class="more tk-more"><summary class="btn '
                        'small">%s</summary><div class="more-body">%s</div>'
                        '</details>' % (esc(_("Manage")), "".join(manage)))
        colour = {"urgent": "red", "normal": "amber", "low": "gray"}.get(
            t["urgency"], "gray")
        tri = pill(_(TRIAGE_LABEL[t["triage"]]), "red") if t["triage"] \
            else ""
        timer = ""
        if roles_mod.sees_timers(acc) and t["status"] == "in_progress" and \
                t["started_at"]:
            timer = '<span>⏱ %s</span>' % esc(_elapsed(t["started_at"]))
        st_colour = {"open": "amber", "in_progress": "blue"}.get(
            t["status"], "green")
        photos = "".join(
            '<a href="/tickets/photo/%d" target="_blank" rel="noopener">%s'
            '</a>' % (ph["id"], esc(_("Photo"))) for ph in conn.execute(
                "SELECT id FROM ticket_photos WHERE ticket_id=?",
                (t["id"],)))
        meta = "".join('<span>%s</span>' % esc(x) for x in (
            "%s %s" % (_("Room"), t["room_number"] or "—"),
            _("from %s") % t["creator_name"],
            t["assignee_name"] or _("nobody assigned"))) + timer + photos
        cards.append(
            '<article class="tk u-%s"><div class="tk-main"><div class='
            '"tk-head"><h4>%s</h4>%s%s</div><div class="tk-meta">%s</div>%s'
            '</div><div class="tk-side">%s<div class="tk-acts">%s</div></div>'
            '</article>' % (
                esc(t["urgency"]), esc(t["title"]),
                pill(_(t["urgency"].title()), colour), tri, meta,
                '<p class="tk-det">%s</p>' % esc(t["details"])
                if t["details"] else "",
                pill(_(t["status"].replace("_", " ").capitalize()),
                     st_colour), "".join(main)))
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
    body = ('<div class="tk-list">%s</div>' % "".join(cards)
            if cards else '<div class="empty-note">%s</div>'
            % esc(_("No open repair tickets.")))
    return req.page(_("Repair tickets"), '<style>%s</style>' % TK_CSS
                    + body + create)


TK_CSS = (
    ".tk-list{display:flex;flex-direction:column;gap:10px;margin-bottom:"
    "16px}.tk{display:flex;gap:16px;align-items:flex-start;background:"
    "var(--panel);border:1px solid var(--line);border-left:4px solid "
    "var(--line);border-radius:12px;padding:14px 16px}.tk.u-urgent{border-"
    "left-color:var(--red)}.tk.u-normal{border-left-color:var(--amber)}"
    ".tk-main{flex:1;min-width:0}.tk-head{display:flex;flex-wrap:wrap;gap:"
    "8px;align-items:center}.tk-head h4{margin:0;font-size:15.5px;color:"
    "var(--ink);margin-right:4px}.tk-meta{display:flex;flex-wrap:wrap;gap:"
    "4px 14px;margin-top:6px;font-size:13px;color:var(--muted)}.tk-meta a{"
    "font-weight:600}.tk-det{margin:8px 0 0;font-size:13.5px;color:var(--ink"
    ");line-height:1.45}.tk-side{display:flex;flex-direction:column;align-"
    "items:flex-end;gap:10px;flex:none}.tk-acts{display:flex;gap:6px;align-"
    "items:flex-start}.tk-more{position:relative}.tk-more .more-body{right:0;"
    "left:auto;min-width:280px}.tk-f{display:flex;gap:8px;align-items:flex-"
    "end;margin-bottom:10px}.tk-f label{display:flex;flex-direction:column;"
    "gap:4px;font-size:12px;color:var(--muted);flex:1}.tk-f select{width:"
    "100%}.tk-del{border-top:1px solid var(--line-soft);padding-top:10px}"
    "@media (max-width:640px){.tk{flex-direction:column;gap:10px}.tk-side{"
    "flex-direction:row;align-items:center;justify-content:space-between;"
    "width:100%}.tk-more .more-body{min-width:240px}}")


def act_ticket_create(req):
    services.create_ticket(req.conn, req.account, req.f("title"),
                           req.f("details"), req.f("urgency") or "normal",
                           req.f("room") or None)
    back = req.f("back")
    if not (back.startswith("/") and not back.startswith("//")):
        back = "/tickets"
    raise Redirect(back, ("ok", _("Ticket created.")))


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
    from . import stockui
    # Grouped by category, a level bar per item, the change folded away
    # (owner, 13.12: "one long list").
    groups, order = {}, []
    for it in items:
        key = it["category_name"] or _("No category")
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(it)
    secs = []
    for key in order:
        rows, n_low = [], 0
        for it in groups[key]:
            move = ""
            if can_stock and it["active"]:
                move = (
                    '<form method="post" action="/supplies/move" class='
                    '"inline">%s<input type="hidden" name="id" value="%d">'
                    '<select name="reason">%s</select><input type="number" '
                    'name="qty" value="1" min="1" style="width:70px"> '
                    '<button class="btn small navy" type="submit">%s</button>'
                    '</form>' % (csrf_field(acc), it["id"], options(
                        [("restock", _("Restock +")), ("use", _("Use −")),
                         ("adjust", _("Correct −"))]), esc(_("Save"))))
            toggle = post_button(acc, "/supplies/toggle", {
                "id": it["id"], "active": "0" if it["active"] else "1"},
                _("Deactivate") if it["active"] else _("Activate")) \
                if can_manage else ""
            is_low = it in low
            n_low += is_low
            state = pill(_("below par"), "red") if is_low else ""
            if not it["active"]:
                state = pill(_("inactive"), "gray")
            rows.append(
                '<div class="st-row%s"><div class="st-name"><a href="/'
                'supplies/item/%d">%s</a><span class="sub">%s</span></div>'
                '%s<div class="st-qty"><b>%s</b> / %s %s</div><div class='
                '"st-act">%s%s</div></div>' % (
                    " low" if is_low else "", it["id"], esc(it["name"]),
                    esc(it["subcategory_name"] or ""),
                    stockui.bar(it["stock"], it["par_level"]),
                    esc(it["stock"]), esc(it["par_level"]), esc(it["unit"]),
                    state, row_edit(_("Change"), (_("Stock movement"), move),
                                    ("", toggle))))
        secs.append(
            '<details class="st-sec%s" open><summary>%s <span class="sub">'
            '%s</span><span class="st-r">%s</span></summary>%s</details>' % (
                " has-low" if n_low else "", esc(key),
                esc(_("%d items") % len(groups[key])),
                pill(_("%d below par") % n_low, "red") if n_low else "",
                "".join(rows)))
    tools = (
        '<div class="st-tools"><label class="chip"><input type="radio" '
        'name="sf" id="sf-all" checked>%s · %d</label><label class="chip">'
        '<input type="radio" name="sf" id="sf-low">%s · %d</label><span '
        'class="sp"></span>%s</div>' % (
            esc(_("All items")), len(items), esc(_("Below par")), len(low),
            '<a class="btn" href="/supplies/purchase">%s</a>' % esc(
                _("Purchase list")) if low else ""))
    body = (stockui.strip(req, "/supplies") + '<div class="st-page">%s%s'
            '</div>' % (tools, "".join(secs) or card(
                '<div class="empty-note">%s</div>' % esc(
                    _("No items yet.")))))
    manage = ""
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
        manage += (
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
        manage += card(table([_("Item"), _("Edit")], edit_rows),
                       _("Edit items"))
        body += ('<details class="st-fold"><summary>%s</summary>%s'
                 '</details>' % (esc(_("Add and edit items, categories")),
                                 manage))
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


def _ho_list(items, more_href, total, empty):
    """A short list: at most 6 lines, the rest one click away."""
    if not items:
        return '<div class="ho-ok">✓ %s</div>' % esc(empty)
    rest = total - len(items)
    return '<ul class="ho-ul">%s</ul>%s' % ("".join(items), (
        '<a class="ho-all" href="%s">%s ›</a>' % (
            esc(more_href), esc(_("%d more") % rest))) if rest > 0 else "")


def page_handover(req):
    """Shift handover (owner, 13.12): the system fills in what is not
    finished and what is in progress; people add their notes, mark what
    the next shift must follow up, hand the shift over and confirm they
    took it."""
    acc, conn = req.account, req.conn
    day = _day(req)
    items = services.handover_open_items(conn, acc, day)
    notes = services.handover_comments(conn, acc, day)
    follow = services.handover_follow_ups(conn, acc, day)
    signs = services.handover_signoffs(conn, acc, day)
    can_note = roles_mod.has_cap(acc, "handover.comment")
    from . import hk
    crew = hk.on_shift(conn, acc["hotel_id"], None) \
        if day == req.today() else []
    hm = lambda iso: clock.local_hm(conn, acc["hotel_id"], iso)  # noqa
    rooms = items["rooms_open"]
    by_state = {}
    for r in rooms:
        by_state.setdefault(display_state(r)[0], []).append(r)
    tickets, reqs = items["tickets_open"], items["requests_open"]
    late = [g for g in reqs if g["due_at"] and g["due_at"] < items["now"]]
    urgent_t = [t for t in tickets if t["urgency"] == "urgent"
                or t["triage"] in ("ooo", "urgent")]
    # ---- the system's picture, in numbers
    kpis = (
        ("rooms", len(rooms), _("rooms not finished"),
         _("%d in progress") % len(by_state.get("cleaning", []))),
        ("tickets", len(tickets), _("repairs open"),
         _("%d urgent") % len(urgent_t)),
        ("requests", len(reqs), _("guest requests open"),
         _("%d late") % len(late)),
        ("checks", len(items["missed_checks"]), _("spot checks missed"), ""),
        ("follow", len(follow), _("to follow up"), ""))
    strip = '<div class="ho-kpis">%s</div>' % "".join(
        '<a class="ho-kpi %s" href="#ho-%s"><b>%d</b><span>%s</span>%s</a>' % (
            "bad" if n and k in ("checks", "follow") or (k == "tickets" and
                                                          urgent_t) or
            (k == "requests" and late) else ("warn" if n else "ok"), k, n,
            esc(label), '<small>%s</small>' % esc(sub) if sub and n else "")
        for k, n, label, sub in kpis)
    # ---- rooms by state
    order = (("cleaning", _("In progress")), ("stayover", _("Stayover or "
                                                           "waiting check")),
             ("toclean", _("Not started")), ("dnd", _("DND")),
             ("oos", _("Out of sale")))
    groups = []
    for st, title in order:
        lst = by_state.get(st, [])
        if not lst:
            continue
        chips = "".join(
            '<a class="ho-chip st-%s" href="/rooms/%d"><b>%s</b>%s</a>' % (
                st, r["id"], esc(r["number"]), '<span>%s</span>' % esc(
                    r["assignee_name"].split(" ")[0])
                if r["assignee_name"] else "") for r in lst[:24])
        if len(lst) > 24:
            chips += '<a class="ho-chip" href="/rooms?date=%s">+%d</a>' % (
                esc(day), len(lst) - 24)
        groups.append('<div class="ho-grp"><div class="ho-grp-t">%s%s · %d'
                      '</div><div class="ho-chips">%s</div></div>' % (
                          status_icon(st), esc(title), len(lst), chips))
    rooms_html = "".join(groups) or '<div class="ho-ok">✓ %s</div>' % esc(
        _("All rooms are done."))
    t_items = ['<li><span class="dot %s"></span><span class="ho-t">%s</span>'
               '<span class="ho-m">%s · %s · %s</span></li>' % (
                   "red" if t in urgent_t else "amber", esc(t["title"]),
                   esc("%s %s" % (_("Room"), t["room_number"] or "—")),
                   esc(_(t["status"].replace("_", " ").capitalize())),
                   esc(t["assignee_name"] or _("nobody assigned")))
               for t in tickets[:6]]
    g_items = ['<li><span class="dot %s"></span><span class="ho-t">%s</span>'
               '<span class="ho-m">%s · %s%s</span></li>' % (
                   "red" if g in late else "amber", esc(g["text"]),
                   esc("%s %s" % (_("Room"), g["room_number"] or "—")),
                   esc(g["assignee_name"] or _("nobody assigned")),
                   esc(" · " + _("late since %s") % hm(g["due_at"]))
                   if g in late else (esc(" · " + _("by %s") % hm(
                       g["due_at"])) if g["due_at"] else ""))
               for g in reqs[:6]]
    side = []
    if items["missed_checks"]:
        side.append('<div class="ho-grp-t">%s</div><div class="ho-chips">%s'
                    '</div>' % (esc(_("Missed spot checks")), "".join(
                        '<span class="ho-chip st-oos"><b>%s</b></span>' % esc(
                            m["room_number"] or "—")
                        for m in items["missed_checks"])))
    if day == req.today():
        side.append('<div class="ho-grp-t">%s · %d</div>%s' % (
            esc(_("Still on shift")), len(crew), '<div class="ho-chips">%s'
            '</div>' % "".join(
                '<span class="ho-chip"><b>%s</b><span>%s</span></span>' % (
                    esc(p["full_name"]), esc(_("break") if p["on_break"]
                                             else _({"rooms": "Rooms",
                                                     "laundry": "Laundry",
                                                     "areas": "Public Areas"}
                                                    .get(p["activity"], ""))))
                for p in crew) if crew else '<div class="ho-ok">%s</div>'
            % esc(_("Nobody is on shift now."))))
    system = (
        '<section class="card ho-sys"><div class="ho-h"><h3>%s</h3><span '
        'class="sub">%s</span></div>%s<div class="ho-cols"><div id="ho-rooms"'
        ' class="ho-box"><h4>%s</h4>%s</div><div class="ho-box" id="ho-tick'
        'ets"><h4>%s</h4>%s</div><div class="ho-box" id="ho-requests"><h4>%s'
        '</h4>%s</div><div class="ho-box" id="ho-checks"><h4>%s</h4>%s</div>'
        '</div></section>' % (
            esc(_("Status now")), esc(_("Filled in by the system, live")),
            strip, esc(_("Rooms not finished")), rooms_html,
            esc(_("Open repair tickets")),
            _ho_list(t_items, "/tickets", len(tickets),
                     _("No open repair tickets.")),
            esc(_("Open guest requests")),
            _ho_list(g_items, "/guest-requests", len(reqs),
                     _("No open guest requests.")),
            esc(_("Checks and people")), "".join(side) or
            '<div class="ho-ok">✓ %s</div>' % esc(_("No missed spot checks."))))
    # ---- follow-ups that the next shift must close
    f_rows = []
    for n in follow:
        done = ""
        if can_note:
            done = ('<form method="post" action="/handover/done" class="ho-'
                    'done">%s<input type="hidden" name="id" value="%d"><input'
                    ' type="hidden" name="date" value="%s"><input name="note"'
                    ' maxlength="500" placeholder="%s" aria-label="%s"><button'
                    ' class="btn small navy" type="submit">%s</button></form>'
                    % (csrf_field(acc), n["id"], esc(day),
                       esc(_("What was done (optional)")),
                       esc(_("What was done")), esc(_("Done"))))
        carried = n["date"] != day
        f_rows.append(
            '<div class="ho-fu%s"><div class="ho-fu-main"><div class="ho-'
            'note-h">%s%s%s<span class="sub">%s</span></div><div class="ho-'
            'text">%s</div></div>%s</div>' % (
                " imp" if n["important"] else "",
                pill(_(services.HANDOVER_TOPIC_LABEL.get(n["category"],
                                                         "General")), "blue"),
                pill(_("Important"), "red") if n["important"] else "",
                pill(_("Room %s") % n["room_number"], "gray")
                if n["room_number"] else "",
                esc("%s · %s%s" % (n["author_name"], hm(n["created_at"]),
                                   " · " + _("from %s") % human_dates(
                                       n["date"]) if carried else "")),
                esc(n["text"]), done))
    follow_html = (
        '<section class="card ho-follow" id="ho-follow"><div class="ho-h">'
        '<h3>%s</h3><span class="sub">%s</span></div>%s</section>' % (
            esc(_("To follow up")),
            esc(_("Stays here, day after day, until someone marks it done.")),
            "".join(f_rows) or '<div class="ho-ok">✓ %s</div>' % esc(
                _("Nothing waits for a follow-up."))))
    # ---- people's notes
    form = ""
    if can_note:
        room_opts = options([(r["id"], r["number"])
                             for r in services.list_rooms(conn, acc)],
                            blank="—")
        form = (
            '<form method="post" action="/handover/comment" class="ho-form">%s'
            '<input type="hidden" name="date" value="%s"><textarea name="text"'
            ' rows="3" required maxlength="2000" placeholder="%s" aria-label='
            '"%s"></textarea><div class="ho-form-row"><label>%s<select name='
            '"category">%s</select></label><label>%s<select name="room">%s'
            '</select></label><label class="ho-tg"><input type="checkbox" '
            'name="important" value="1"><span>%s</span></label><label class='
            '"ho-tg"><input type="checkbox" name="follow_up" value="1"><span>'
            '%s</span></label><button class="btn gold" type="submit">%s'
            '</button></div></form>' % (
                csrf_field(acc), esc(day),
                esc(_("What the next shift must know: guests, rooms, cash, "
                      "keys, staff, anything unusual")),
                esc(_("Comment for the next shift")), esc(_("Topic")),
                options([(k, _(services.HANDOVER_TOPIC_LABEL[k]))
                         for k in services.HANDOVER_TOPICS], "general"),
                esc(_("Room")), room_opts, esc(_("Important")),
                esc(_("Needs follow-up")), esc(_("Add note"))))
    n_rows = []
    for n in notes:
        state = ""
        if n["follow_up"]:
            state = pill(_("Done · %s") % (n["resolver_name"] or ""), "green") \
                if n["resolved_at"] else pill(_("Follow-up open"), "amber")
        n_rows.append(
            '<article class="ho-note%s"><div class="ho-note-h"><span class="'
            'ho-time mono">%s</span><b>%s</b><span class="sub">%s</span>%s%s'
            '%s%s</div><div class="ho-text">%s</div>%s</article>' % (
                " imp" if n["important"] else "", esc(hm(n["created_at"])),
                esc(n["author_name"]),
                esc(roles_mod.title(n["author_role"])),
                pill(_(services.HANDOVER_TOPIC_LABEL.get(n["category"],
                                                         "General")), "blue"),
                pill(_("Important"), "red") if n["important"] else "",
                pill(_("Room %s") % n["room_number"], "gray")
                if n["room_number"] else "", state, esc(n["text"]),
                '<div class="ho-res sub">✓ %s</div>' % esc(n["resolved_note"])
                if n["resolved_note"] else ""))
    notes_html = (
        '<section class="card ho-notes"><div class="ho-h"><h3>%s</h3><span '
        'class="sub">%s</span></div>%s<div class="ho-feed">%s</div></section>'
        % (esc(_("Shift notes")), esc(_("%d notes") % len(notes)), form,
           "".join(n_rows) or '<div class="empty-note">%s</div>' % esc(
               _("No comments yet."))))
    # ---- hand over / take over
    sign_lines = "".join(
        '<span class="ho-sign %s">%s <b>%s</b> · %s</span>' % (
            s_["kind"], esc(_("Handed over by") if s_["kind"] == "handed"
                            else _("Received by")),
            esc(s_["full_name"]), esc(hm(s_["created_at"]))) for s_ in signs)
    sign_btns = (
        '<form method="post" action="/handover/sign" class="inline">%s<input '
        'type="hidden" name="date" value="%s"><button class="btn" name="kind"'
        ' value="handed" type="submit">%s</button> <button class="btn navy" '
        'name="kind" value="received" type="submit">%s</button></form>' % (
            csrf_field(acc), esc(day), esc(_("Hand over my shift")),
            esc(_("I have read it and take the shift"))))
    signbar = ('<div class="ho-signbar"><div class="ho-signs">%s</div>%s'
               '</div>' % (sign_lines or '<span class="sub">%s</span>' % esc(
                   _("Nobody has handed over or taken the shift yet.")),
                   sign_btns))
    return req.page(_("Handover"), '<style>%s</style>' % HO_CSS
                    + _date_form("/handover", day) + signbar + system
                    + follow_html + notes_html)


HO_CSS = (
    ".ho-signbar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;"
    "justify-content:space-between;margin:14px 0}.ho-signs{display:flex;"
    "flex-wrap:wrap;gap:8px}.ho-sign{font-size:13px;padding:5px 11px;border-"
    "radius:999px;background:var(--panel);border:1px solid var(--line);"
    "color:var(--muted)}.ho-sign b{color:var(--ink)}.ho-sign.received{"
    "border-color:var(--green);color:var(--green)}"
    ".ho-h{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:baseline;"
    "margin-bottom:12px}.ho-h h3{margin:0}"
    ".ho-sys,.ho-follow,.ho-notes{padding:18px 20px;margin-bottom:14px}"
    ".ho-kpis{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));"
    "gap:8px;margin-bottom:14px}.ho-kpi{display:flex;flex-direction:column;"
    "gap:2px;padding:10px 12px;border-radius:10px;border:1px solid "
    "var(--line);text-decoration:none;color:var(--muted);font-size:12.5px}"
    ".ho-kpi b{font-size:22px;color:var(--ink);line-height:1.1}.ho-kpi small"
    "{font-size:11.5px}.ho-kpi.ok b{color:var(--green)}.ho-kpi.warn{"
    "background:var(--amber-bg);border-color:transparent}.ho-kpi.warn b{"
    "color:var(--amber)}.ho-kpi.bad{background:var(--red-bg);border-color:"
    "transparent}.ho-kpi.bad b{color:var(--red)}"
    ".ho-cols{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));"
    "gap:12px}.ho-box{border:1px solid var(--line-soft);border-radius:10px;"
    "padding:12px 14px;min-width:0}.ho-box h4{margin:0 0 8px;font-size:"
    "13px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}"
    ".ho-grp+.ho-grp{margin-top:10px}.ho-grp-t{font-size:12.5px;font-weight:"
    "600;color:var(--ink);display:flex;gap:6px;align-items:center;margin:"
    "8px 0 6px}.ho-chips{display:flex;flex-wrap:wrap;gap:5px}.ho-chip{"
    "display:inline-flex;gap:5px;align-items:baseline;padding:3px 9px;"
    "border-radius:7px;border:1px solid var(--line);font-size:12px;color:"
    "var(--muted);text-decoration:none}.ho-chip b{color:var(--ink);font-"
    "size:13px}.ho-chip.st-cleaning{background:var(--blue-bg);border-color:"
    "transparent}.ho-chip.st-toclean{background:var(--amber-bg);border-"
    "color:transparent}.ho-chip.st-stayover{background:var(--violet-bg);"
    "border-color:transparent}.ho-chip.st-dnd{background:var(--gray-bg);"
    "border-color:transparent}.ho-chip.st-oos{background:var(--red-bg);"
    "border-color:transparent}"
    ".ho-ul{list-style:none;margin:0;padding:0}.ho-ul li{display:grid;"
    "grid-template-columns:10px 1fr;gap:2px 8px;padding:6px 0;border-top:"
    "1px solid var(--line-soft)}.ho-ul li:first-child{border-top:0}.ho-ul "
    ".dot{width:8px;height:8px;border-radius:50%;margin-top:6px;grid-row:"
    "span 2}.dot.red{background:var(--red)}.dot.amber{background:"
    "var(--amber)}.ho-t{font-size:13.5px;color:var(--ink);font-weight:600}"
    ".ho-m{font-size:12px;color:var(--muted)}.ho-all{display:inline-block;"
    "margin-top:6px;font-size:12.5px;font-weight:600}.ho-ok{font-size:13px;"
    "color:var(--green);padding:4px 0}"
    ".ho-fu{display:flex;gap:12px;align-items:center;padding:10px 12px;"
    "border:1px solid var(--line);border-left:4px solid var(--amber);"
    "border-radius:10px;margin-bottom:8px}.ho-fu.imp{border-left-color:"
    "var(--red)}.ho-fu-main{flex:1;min-width:0}.ho-done{display:flex;gap:"
    "6px;align-items:center;flex:none}.ho-done input{width:210px;padding:"
    "6px 9px;font-size:13px}"
    ".ho-note-h{display:flex;flex-wrap:wrap;gap:6px;align-items:center;"
    "font-size:13px}.ho-text{white-space:pre-line;font-size:13.5px;line-"
    "height:1.5;color:var(--ink);margin-top:5px}.ho-time{color:var(--muted)"
    ";font-size:12.5px}"
    ".ho-form{border:1px solid var(--line);border-radius:12px;padding:12px;"
    "margin-bottom:14px}.ho-form textarea{width:100%;border:0;resize:"
    "vertical;font:inherit;font-size:14px;padding:4px;background:"
    "transparent;color:var(--ink);outline:none;box-sizing:border-box}"
    ".ho-form-row{display:flex;flex-wrap:wrap;gap:10px;align-items:flex-end;"
    "border-top:1px solid var(--line-soft);padding-top:10px;margin-top:6px}"
    ".ho-form-row label{display:flex;flex-direction:column;gap:3px;font-"
    "size:11.5px;color:var(--muted)}.ho-form-row select{padding:6px 9px;"
    "font-size:13px}.ho-form-row .btn{margin-left:auto}.ho-tg{flex-direction"
    ":row !important;align-items:center;gap:0 !important;cursor:pointer}"
    ".ho-tg input{position:absolute;opacity:0;width:1px;height:1px}.ho-tg "
    "span{padding:6px 11px;border-radius:999px;border:1px solid var(--line);"
    "font-size:12.5px;color:var(--muted)}.ho-tg:has(input:checked) span{"
    "background:#2f5aa8;border-color:#2f5aa8;color:#fff}.ho-tg:has(input:"
    "focus-visible) span{outline:2px solid var(--gold)}"
    ".ho-feed{display:flex;flex-direction:column}.ho-note{padding:10px 0 "
    "10px 12px;border-left:3px solid var(--line);margin-bottom:8px}.ho-note"
    ".imp{border-left-color:var(--red)}.ho-res{margin-top:4px}"
    "@media (max-width:900px){.ho-kpis{grid-template-columns:repeat(3,"
    "minmax(0,1fr))}.ho-cols{grid-template-columns:1fr}}"
    "@media (max-width:640px){.ho-kpis{grid-template-columns:repeat(2,"
    "minmax(0,1fr))}.ho-fu{flex-direction:column;align-items:stretch}"
    ".ho-done input{width:auto;flex:1;min-width:0}.ho-form-row .btn{"
    "margin-left:0;width:100%}.ho-sys,.ho-follow,.ho-notes{padding:14px}}")


def act_handover_comment(req):
    services.add_handover_comment(
        req.conn, req.account, req.f("text"), req.f("date") or None,
        category=req.f("category") or "general",
        important=req.f("important") == "1", room_id=req.f("room") or None,
        follow_up=req.f("follow_up") == "1")
    raise Redirect("/handover?date=" + (req.f("date") or req.today()))


def act_handover_done(req):
    services.resolve_handover_note(req.conn, req.account, req.f("id"),
                                   req.f("note"))
    raise Redirect("/handover?date=" + (req.f("date") or req.today()),
                   ("ok", _("Marked as done.")))


def act_handover_sign(req):
    acc, conn = req.account, req.conn
    day = req.f("date") or req.today()
    kind = req.f("kind")
    summary = ""
    if kind == "handed":
        it = services.handover_open_items(conn, acc, day)
        summary = _("%d rooms not finished, %d repairs, %d guest requests "
                    "open") % (len(it["rooms_open"]), len(it["tickets_open"]),
                               len(it["requests_open"]))
    services.handover_sign(conn, acc, day, kind, summary)
    raise Redirect("/handover?date=" + day, ("ok", _(
        "Shift handed over.") if kind == "handed" else _("Shift taken.")))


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
            colour = PHOTO_KIND_COLOURS.get(r["kind"], "#66758e")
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
    runs = reports.runs_for(conn, acc, kind="template", limit=200)
    runs_by_tpl = {}
    for r in runs:
        runs_by_tpl.setdefault(r["template_id"], []).append(r)
    blocks = []
    for t in templates:
        layout_rows = json.loads(t["layout"])
        gen = ('<form method="post" action="/reports/generate" class="gen">'
               '%s<input type="hidden" name="id" value="%d"><select name='
               '"period" aria-label="%s">%s</select><button class="btn gold '
               'small" type="submit">%s</button><details style="width:100%%">'
               '<summary>%s</summary><div style="display:flex;gap:8px;'
               'flex-wrap:wrap;margin-top:6px"><input type="date" name="from"'
               ' value="%s" aria-label="%s"><input type="date" name="to" '
               'value="%s" aria-label="%s"></div></details></form>'
               % (csrf_field(acc), t["id"], esc(_("Period")), options(
                   [("today", _("Today")), ("yesterday", _("Yesterday")),
                    ("week", _("This week")), ("month", _("This month")),
                    ("custom", _("Custom dates"))], "month"),
                  esc(_("Generate")), esc(_("Custom dates")),
                  esc(month_start), esc(_("From")), esc(today),
                  esc(_("To"))))
        last = runs_by_tpl.get(t["id"], [])[:3]
        hist = "".join(
            '<div class="sub">%s · <a href="/reports/file/%d">%s</a>%s</div>'
            % (esc("%s — %s" % (r["period_from"], r["period_to"])
                   if r["period_from"] != r["period_to"]
                   else r["period_to"]), r["id"], esc(_("Download")),
               " · " + esc(_("%d rows no data") % sum(
                   1 for row in json.loads(r["data"])
                   if row.get("value") == reports.NO_DATA))
               if any(row.get("value") == reports.NO_DATA
                      for row in json.loads(r["data"])) else "")
            for r in last) or '<div class="sub">%s</div>' % esc(
                _("Not generated yet."))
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
            extra = ('<details><summary>%s</summary><div class="mt"><div '
                     'class="sub">%s</div>%s</div><details class="mt"><summary'
                     '>%s</summary>%s</details><details class="mt"><summary>'
                     '%s</summary>%s</details></details>'
                     % (esc(_("Template settings")),
                        esc(_("Who can generate it")), role_btns,
                        esc(_("What fills each row")), mapping,
                        esc(_("Rename, new sample, schedule, delete")), care))
        blocks.append(
            '<article class="rp-tpl"><div><h4>%s</h4><span class="sub">%s'
            '</span></div>%s<div>%s</div>%s</article>' % (
                esc(t["name"]), esc(_("%d rows · from %s") % (
                    len(layout_rows), t["source_name"] or "—")), gen, hist,
                extra))
    upload = ""
    if manage:
        upload = (
            '<details class="rp-fold"><summary>%s</summary><form method="post"'
            ' action="/reports/upload" enctype="multipart/form-data">%s%s%s'
            '<button class="btn navy" type="submit">%s</button></form>'
            '</details>' % (
                esc(_("Add a template")), csrf_field(acc), field(
                    _("Template name"), '<input name="name" required>'),
                field(_("Sample of a finished report (.xlsx, .csv or text)"),
                      '<input type="file" name="sample" accept=".xlsx,.csv,'
                      '.txt,.md" required>',
                      _("The system learns the rows and matches each to "
                        "the hotel's data. Rows it cannot fill say "
                        "\"no data\".")),
                esc(_("Upload template"))))
    tpls = ""
    if blocks:
        tpls = ('<div class="st-h" style="display:flex;gap:10px;align-items:'
                'baseline;margin:6px 0 10px"><h3 style="margin:0;font-size:'
                '16px">%s</h3><span class="sub">%s</span></div><div class='
                '"rp-tpls">%s</div>' % (
                    esc(_("My templates")), esc(_(
                        "Your own report layouts, filled from the hotel's "
                        "data")), "".join(blocks)))
    elif manage:
        tpls = ""
    from . import reportpages
    # owner, 13.12: what people come for first (the summary, a period
    # report), then the archive, then templates; rare tools folded
    return req.page(_("Reports"), '<style>%s</style>' % reportpages.RP_CSS
                    + reportpages.quick_actions(req)
                    + reportpages.archive_card(req) + tpls + upload
                    + reportpages.tools_fold(req))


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
    from . import reportpages
    return reportpages.report_file(req)


def _attention(req):
    """What needs a manager now, red first (owner, 13.12) -- the same
    list as the phone's home, one source (attention.py)."""
    from . import attention
    if req.account["role"] in ("MAINTENANCE", "HOUSEKEEPER"):
        return ""
    return '<style>%s</style>%s' % (attention.CSS, attention.html(
        req.conn, req.account))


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
                    esc(r["description"]) + (
                        '<div class="sub">%s</div>' % esc(r["note"])
                        if r["note"] else ""),
                    pill(_(r["status"].title()), {
                        "stored": "amber", "returned": "green",
                        "disposed": "gray"}[r["status"]]),
                    row_edit(_("Update"), ("", act))])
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
        out.append([esc(clock.human(conn, acc["hotel_id"],
                                    i["occurred_at"])),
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
        run_rows.append([esc(clock.human(conn, acc["hotel_id"],
                                         run["performed_at"])),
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
         "%.1f" % p["hours"], "%.2f" % (p["rate"] or 0), "{:,.2f}".format(p["pay"])]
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
    app.add(P, "/rooms/assign-many", hp + "rooms.assign",
            act_room_assign_many)
    app.add(P, "/rooms/flag", ("dnd.manage", "rooms.status"), act_room_flag)
    app.add(P, "/rooms/status", hp + "rooms.status", act_room_status)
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
    app.add(P, "/handover/done", hp + "handover.comment", act_handover_done)
    app.add(P, "/handover/sign", hp + "handover.view", act_handover_sign)
    app.add(G, "/room-inspections", hp + "inspections.view",
            page_inspections)
    app.add(P, "/room-inspections/complete", hp + "inspections.perform",
            act_inspection_complete)
    app.add(G, "/photos", hp + "photos.view", page_photos)
    app.add(G, r"/photos/file/(?P<id>\d+)", hp + "photos.view", photo_file)
    app.add(P, "/photos/upload", hp + "photos.upload", act_photo_upload)
    app.add(G, "/reports", hp + "reports.archive", page_reports)
    app.add(P, "/reports/upload", hp + "reports.manage_templates",
            act_report_upload)
    app.add(P, "/reports/assign", hp + "reports.manage_templates",
            act_report_assign)
    app.add(P, "/reports/map", hp + "reports.manage_templates",
            act_report_map)
    app.add(P, "/reports/generate", hp + "reports.archive",
            act_report_generate)
    app.add(P, "/reports/rename", hp + "reports.manage_templates",
            act_report_rename)
    app.add(P, "/reports/replace", hp + "reports.manage_templates",
            act_report_replace)
    app.add(P, "/reports/schedule", hp + "reports.manage_templates",
            act_report_schedule)
    app.add(P, "/reports/delete", hp + "reports.manage_templates",
            act_report_delete)
    app.add(P, "/reports/send", hp + "reports.archive", act_report_send)
    app.add(G, r"/reports/file/(?P<id>\d+)", hp + "reports.archive",
            report_file)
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
