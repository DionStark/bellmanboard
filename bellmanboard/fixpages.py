"""Repairs on a phone, for Maintenance and the managers who run repair
tickets: the list (urgent and out-of-order first), the ticket with the
housekeeper's photo, Take it / Start / Done (with a photo of the fix).
New urgent tickets make the phone buzz (assets/app.js)."""
import hashlib
import json

from . import clock, services
from . import roles as roles_mod
from .hkpages import _page, _post, back_link, ic
from .i18n import _
from .web import Redirect, Response, csrf_field, esc, home_for, is_phone

G, P = "GET", "POST"
CAP = ("HOTEL:tickets.work", "HOTEL:tickets.manage")  # = _require


def _require(acc):
    if not (roles_mod.has_cap(acc, "tickets.work") or
            roles_mod.has_cap(acc, "tickets.manage")):
        raise PermissionError("repairs only")


def _top(req, title, back=None, status=None):
    acc = req.account
    left = back_link(back) if back else \
        '<a class="mark" href="/" aria-label="Home" style="text-decoration:none">BB</a>'
    return ('<header class="top">%s<div class="ttl"><b>%s</b>%s</div>'
            '<a class="av" href="/me" aria-label="%s">%s</a></header>'
            % (left, esc(title), ('<span>%s</span>' % esc(status))
               if status else "", esc(acc["full_name"]),
               esc(acc["full_name"][:1].upper())))


def _open(conn, acc):
    return [t for t in services.list_tickets(conn, acc, False)
            if t["status"] != "closed"]


def _sig(rows):
    return hashlib.sha256(";".join("%d:%s:%s" % (t["id"], t["status"],
                                                 t["triage"])
                                   for t in rows).encode()).hexdigest()[:16]


def _tag(t):
    if t["triage"] == "ooo":
        return '<span class="chip" style="background:#f9e9e7;color:#a8322a">' \
               '%s</span>' % esc(_("Out of order"))
    if t["triage"] == "urgent" or t["urgency"] == "urgent":
        return '<span class="chip" style="background:#f9e9e7;color:#a8322a">' \
               '%s</span>' % esc(_("Urgent"))
    if t["status"] == "in_progress":
        return '<span class="chip">%s</span>' % esc(_("In progress"))
    return ""


def page_state(req):
    _require(req.account)
    rows = _open(req.conn, req.account)
    hot = [t for t in rows if t["status"] == "open" and
           (t["triage"] in ("ooo", "urgent") or t["urgency"] == "urgent")]
    return Response(json.dumps({"sig": _sig(rows), "alert": (
        _("Urgent repair: %s") % hot[0]["title"]) if hot else ""}), 200,
        "application/json")


def page_list(req):
    acc, conn = req.account, req.conn
    _require(acc)
    rows = _open(conn, acc)
    items = "".join(
        '<a class="row" href="/fix/%d"><span class="t"><span style="display:'
        'block">%s %s</span><span class="muted small" style="display:block;'
        'font-weight:400">%s%s · %s</span></span><span class="c">%s</span>'
        '</a>' % (t["id"], esc(t["title"]), _tag(t),
                  ("%s %s · " % (_("Room"), t["room_number"]))
                  if t["room_number"] else "",
                  esc(t["assignee_name"] or _("not taken yet")),
                  esc(clock.local_hm(conn, acc["hotel_id"],
                                     t["created_at"])), ic("chev", 20))
        for t in rows)
    body = ('<div style="display:flex;align-items:baseline;justify-content:'
            'space-between"><h1 style="font-size:24px">%s</h1><span class='
            '"muted">%d</span></div><div class="card list">%s</div>'
            % (esc(_("Repairs")), len(rows), items or
               '<div class="pad muted">%s</div>' % esc(_("No open repairs."))))
    shift = services.open_fix_shift(conn, acc)
    foot = ""
    if roles_mod.has_cap(acc, "tickets.work"):
        foot = _post(acc, "/fix/shift/end", _("End Shift"), "btn",
                     icon="power") if shift else \
            _post(acc, "/fix/shift/start", _("Start Shift"), "btn gold",
                  icon="play")
    foot += '<a class="btn" href="/fix">%s</a>' % esc(_("Refresh"))
    status = (_("On shift · Repairs") if shift
              else acc.get("hotel_name"))
    # The owner's logo rule (10.12): the page a worker lands on after
    # signing in carries the BB logo to /.  On a desktop that page is
    # this one for Maintenance, so it is a home screen -- logo, no
    # back chevron, and a quiet way to the rest of his sections so
    # the logo never locks him in.  On a phone his home is the /m
    # grid and for a manager Repairs is a section either way, so
    # both keep the existing chevron back to the grid.
    home = home_for(acc, is_phone(
        req.h.headers.get("User-Agent", ""))) == "/fix"
    if home:
        foot += '<a class="btn" href="/m">%s</a>' % esc(_("All sections"))
    return _page(req, body, _("Repairs"),
                 _top(req, _("Repairs"),
                      back=None if home else "/m",
                      status=status),
                 foot, sig=_sig(rows), poll="/fix/state", tips=True)


def act_shift_start(req):
    _require(req.account)
    services.start_fix_shift(req.conn, req.account)
    raise Redirect("/fix", ("ok", _("Shift started.")))


def act_shift_end(req):
    _require(req.account)
    services.end_fix_shift(req.conn, req.account)
    raise Redirect("/fix", ("ok", _("Shift ended.")))


def page_ticket(req):
    acc, conn = req.account, req.conn
    _require(acc)
    t = services.get_ticket(conn, acc, req.int_param("id"))
    room = services._room_number(conn, t["room_id"]) if t["room_id"] else ""
    who = conn.execute("SELECT full_name FROM accounts WHERE id=?",
                       (t["created_by"],)).fetchone()
    photos = conn.execute("SELECT id, phase FROM ticket_photos WHERE "
                          "ticket_id=? ORDER BY id", (t["id"],)).fetchall()
    gallery = "".join(
        '<a href="/tickets/photo/%d" target="_blank" rel="noopener"><img src='
        '"/tickets/photo/%d" alt="%s" style="width:100%%;border-radius:12px;'
        'background:#c7d2e4"></a>' % (p["id"], p["id"], esc(
            _("Photo of the problem") if p["phase"] == "problem"
            else _("Photo of the repair"))) for p in photos)
    body = ('<div class="card pad"><div>%s</div><h1 style="font-size:22px;'
            'margin-top:8px">%s</h1><p class="muted" style="margin:8px 0 0">'
            '%s</p><p class="muted small">%s %s · %s</p></div>%s'
            % (_tag(t), esc(t["title"]), esc(t["details"]),
               esc(_("Reported by")), esc(who["full_name"] if who else "—"),
               esc(clock.local_hm(conn, acc["hotel_id"], t["created_at"])),
               ('<div class="card pad" style="display:flex;flex-direction:'
                'column;gap:10px">%s</div>' % gallery) if gallery else ""))
    foot = ""
    mine = t["assignee_id"] == acc["id"]
    manager = roles_mod.has_cap(acc, "tickets.manage")
    if t["status"] != "closed":
        if not t["assignee_id"] and not manager:
            foot += _post(acc, "/fix/take", _("Take it"), "btn gold",
                          {"id": t["id"]}, "check")
        elif t["status"] == "open" and (mine or manager):
            foot += _post(acc, "/fix/start", _("Start work"), "btn gold",
                          {"id": t["id"]}, "play")
        if mine or manager:
            foot += ('<form method="post" action="/fix/done" enctype='
                     '"multipart/form-data" data-photos="1" data-step="%s" '
                     'data-label="%s" style="display:'
                     'flex;flex-direction:column;gap:10px">%s<input type='
                     '"hidden" name="id" value="%d"><label class="btn navy '
                     'file">%s%s<input type="file" name="photo" accept="image/'
                     '*" capture="environment" aria-label="%s"></label><button'
                     ' class="btn green" type="submit">%s%s</button></form>'
                     % (esc(_("Repair")), esc(t["title"]),
                        csrf_field(acc), t["id"], ic("cam"),
                        esc(_("Photo of the repair (optional)")),
                        esc(_("Photo of the repair (optional)")),
                        ic("check"), esc(_("Done"))))
    return _page(req, body, _("Repair"),
                 _top(req, ("%s %s" % (_("Room"), room)) if room
                      else _("Repair"), back="/fix"), foot)


def act_take(req):
    _require(req.account)
    services.claim_ticket(req.conn, req.account, req.f("id"))
    raise Redirect("/fix/%d" % int(req.f("id")))


def act_start(req):
    services.work_ticket(req.conn, req.account, req.f("id"), "in_progress")
    raise Redirect("/fix/%d" % int(req.f("id")))


def act_done(req):
    from . import remarks
    has_photo = bool(req.files.get("photo") and req.files["photo"][1])
    if not has_photo and remarks.needs_repair_photo(req.conn, int(req.f("id"))):
        raise ValueError(_("This repair came from a photo remark: take a "
                           "photo of the repair."))
    photo = req.save_upload("photo") if has_photo else (None, None)
    services.work_ticket(req.conn, req.account, req.f("id"), "closed")
    if photo and photo[0]:
        req.conn.execute(
            "INSERT INTO ticket_photos(hotel_id, ticket_id, phase, "
            "stored_name, content_type, uploaded_by, uploaded_at) VALUES "
            "(?,?,'done',?,?,?,?)", (req.account["hotel_id"],
                                     int(req.f("id")), photo[0], photo[1],
                                     req.account["id"], services._iso()))
        req.conn.commit()
    raise Redirect("/fix", ("ok", _("Repair closed. Thank you!")))


def register(app):
    app.add(G, "/fix", CAP, page_list)
    app.add(G, "/fix/state", CAP, page_state)
    app.add(G, r"/fix/(?P<id>\d+)", CAP, page_ticket)
    app.add(P, "/fix/take", CAP, act_take)
    app.add(P, "/fix/start", CAP, act_start)
    app.add(P, "/fix/done", CAP, act_done)
    app.add(P, "/fix/shift/start", CAP, act_shift_start)
    app.add(P, "/fix/shift/end", CAP, act_shift_end)
