"""Room checks on a phone: for the Room Checker and, in hotels without
one, for the managers who must check the share of rooms the system
picks (25% by default).  A picked room is not ready for sale until
somebody checks it with at least one photo."""
from . import clock, services
from .hkpages import _page, _post, _slots, ic, KIND
from .i18n import _
from .web import Redirect, csrf_field, esc

G, P = "GET", "POST"
CAP = "HOTEL:inspections.perform"


def _top(req, title, back=None, status=None):
    acc = req.account
    left = ('<a class="back" href="%s" aria-label="%s">%s</a>'
            % (back, esc(_("Back")), ic("back", 24))) if back else \
        '<a class="mark" href="/" aria-label="Home" style="text-decoration:none">BB</a>'
    return ('<header class="top">%s<div class="ttl"><b>%s</b>%s</div>'
            '<a class="av" href="/me" aria-label="%s">%s</a></header>'
            % (left, esc(title), ('<span>%s</span>' % esc(status))
               if status else "", esc(acc["full_name"]),
               esc(acc["full_name"][:1].upper())))


def _waiting(conn, acc):
    return conn.execute(
        "SELECT dr.*, r.number, r.floor, r.building, a.full_name AS "
        "cleaner FROM day_rooms dr JOIN rooms r ON r.id=dr.room_id LEFT "
        "JOIN accounts a ON a.id=dr.assignee_id WHERE dr.hotel_id=? AND "
        "dr.date=? AND dr.status='awaiting_check' ORDER BY dr.finished_at",
        (acc["hotel_id"], services.today(conn, acc))).fetchall()


def _sig(rows):
    import hashlib
    return hashlib.sha256(",".join(str(r["id"]) for r in rows).encode()
                          ).hexdigest()[:16]


def page_state(req):
    import json
    from .web import Response
    rows = _waiting(req.conn, req.account)
    return Response(json.dumps({"sig": _sig(rows), "alert": _(
        "A room is waiting for a check") if rows else ""}), 200,
        "application/json")


def page_list(req):
    acc, conn = req.account, req.conn
    rows = _waiting(conn, acc)
    pct = services.inspect_percent(conn, acc["hotel_id"])
    items = "".join(
        '<a class="row" href="/inspect/%d"><span class="t"><span style="font-'
        'weight:600;font-size:20px;font-variant-numeric:tabular-nums">%s</span><span class="muted small" '
        'style="display:block;font-weight:400">%s · %s %s</span></span>'
        '<span class="c">%s</span></a>'
        % (r["id"], esc(r["number"]), esc(_(KIND.get(r["kind"], ""))),
           esc(_("cleaned by")), esc(r["cleaner"] or "—"), ic("chev", 20))
        for r in rows)
    body = ('<div style="display:flex;align-items:baseline;justify-content:'
            'space-between"><h1 style="font-size:24px">%s</h1><span class='
            '"muted">%d</span></div><div class="card list">%s</div><p class='
            '"muted small" style="margin:0 4px">%s</p>'
            % (esc(_("Rooms to check")), len(rows), items or
               '<div class="pad muted">%s</div>' % esc(
                   _("Nothing to check right now.")),
               esc(_("The system picks %d%% of cleaned rooms. A picked room "
                     "is not ready for sale until it is checked with a "
                     "photo.") % pct)))
    return _page(req, body, _("Room checks"),
                 _top(req, _("Room checks"), status=acc.get("hotel_name")),
                 '<a class="btn" href="/inspect">%s</a>' % esc(_("Refresh")),
                 sig=_sig(rows), poll="/inspect/state", tips=True)


def page_room(req):
    acc, conn = req.account, req.conn
    dr = services._row(conn, "day_rooms", req.int_param("id"),
                       acc["hotel_id"])
    room = conn.execute(
        "SELECT dr.*, r.number, r.floor, a.full_name AS cleaner FROM "
        "day_rooms dr JOIN rooms r ON r.id=dr.room_id LEFT JOIN accounts a "
        "ON a.id=dr.assignee_id WHERE dr.id=?", (dr["id"],)).fetchone()
    if room["status"] != "awaiting_check":
        raise Redirect("/inspect", ("ok", _("This room is already checked.")))
    shots = conn.execute(
        "SELECT id, phase FROM clean_photos WHERE day_room_id=? AND "
        "attempt=? AND phase IN ('before', 'after') ORDER BY id",
        (room["id"], room["returned_count"])).fetchall()
    gallery = "".join(
        '<a href="/photos/file/%d" target="_blank" rel="noopener" style="'
        'display:block"><img src="/photos/file/%d" alt="%s" loading="lazy" '
        'style="width:100%%;aspect-ratio:1;object-fit:cover;border-radius:'
        '10px;background:#c7d2e4"></a>' % (p["id"], p["id"], esc(_(
            "Photo before") if p["phase"] == "before" else _("Photo after")))
        for p in shots)
    taken = len(services.inspection_photos(conn, room["id"]))
    when = clock.local_hm(conn, acc["hotel_id"], room["finished_at"])
    body = (
        '<div class="card pad center"><div class="big" style="font-size:'
        '64px;margin:4px 0 8px">%s</div><div style="font-weight:500">%s</div>'
        '<div class="muted small" style="margin-top:6px">%s %s · %s</div>'
        '</div>%s<div class="card pad"><h1 style="font-size:20px">%s</h1><p '
        'class="muted" style="margin:6px 0 14px">%s</p>%s%s</div>'
        % (esc(room["number"]), esc(_(KIND.get(room["kind"], ""))),
           esc(_("cleaned by")), esc(room["cleaner"] or "—"), esc(when),
           ('<div class="card pad"><div class="muted small" style="margin-'
            'bottom:10px">%s</div><div class="slots">%s</div></div>'
            % (esc(_("Housekeeper's photos")), gallery)) if gallery else "",
           esc(_("Your check")), esc(_("%d photos taken") % taken),
           _slots(min(taken, 3), 3, ["/photos/file/%d" % p["id"] for p in
                                     services.inspection_photos(
                                         conn, room["id"])]),
           '<form method="post" action="/inspect/photo" enctype="multipart/'
           'form-data" data-photos="1" data-autosend="1" data-step="%s" '
           'data-label="%s" style="display:flex;flex-direction:'
           'column;gap:10px;margin-top:16px">%s<input type="hidden" name="id"'
           ' value="%d"><label class="btn navy file">%s%s<input type="file" '
           'name="photos" accept="image/*" capture="environment" multiple '
           'required aria-label="%s"></label><button class="btn" type="'
           'submit">%s</button></form>'
           % (esc(_("Room check")), esc(_("Room %s") % room["number"]),
              csrf_field(acc), room["id"], ic("cam"), esc(_("Take photo")),
              esc(_("Take photo")), esc(_("Send photos")))))
    ret = ('<form method="post" action="/inspect/decide" style="display:flex;'
           'flex-direction:column;gap:8px">%s<input type="hidden" name="id" '
           'value="%d"><input type="hidden" name="result" value="return">'
           '<input type="text" name="note" maxlength="200" placeholder="%s" '
           'aria-label="%s"><button class="btn red" type="submit">%s</button>'
           '</form>' % (csrf_field(acc), room["id"], esc(_("What to redo")),
                        esc(_("What to redo")), esc(_("Return to housekeeper"))))
    ok = _post(acc, "/inspect/decide", _("Ready for sale"), "btn green",
               {"id": room["id"], "result": "pass"}, "check") if taken else \
        '<div class="flash err">%s</div>' % esc(_("Take at least one photo "
                                                  "to finish the check."))
    return _page(req, body, _("Room check"),
                 _top(req, "%s %s" % (_("Room"), room["number"]),
                      back="/inspect"), ok + ret)


def act_photo(req):
    stored = req.save_uploads("photos")
    if not stored:
        raise ValueError("take a photo first")
    cid = (req.f("client_id") or "")[:64] or None
    for name, ctype in stored:
        services.add_inspection_photo(req.conn, req.account, req.f("id"),
                                      name, ctype,
                                      cid if len(stored) == 1 else None)
    raise Redirect("/inspect/%d" % int(req.f("id")))


def act_decide(req):
    passed = req.f("result") == "pass"
    services.check_room(req.conn, req.account, req.f("id"), passed=passed,
                        note=req.f("note"))
    raise Redirect("/inspect", ("ok", _("Checked: ready for sale.") if passed
                                else _("Sent back to the housekeeper.")))


def register(app):
    app.add(G, "/inspect", CAP, page_list)
    app.add(G, "/inspect/state", CAP, page_state)
    app.add(G, r"/inspect/(?P<id>\d+)", CAP, page_room)
    app.add(P, "/inspect/photo", CAP, act_photo)
    app.add(P, "/inspect/decide", CAP, act_decide)
