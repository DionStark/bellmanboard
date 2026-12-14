"""Housekeeping screens: the housekeeper's phone app.

Mobile-first, big buttons, no script (the site's CSP forbids it).  The
approved mock-ups ("BellmanBoard -- housekeeper screens") are the
reference.  The housekeeper never chooses a room and never sees a time
except her own weekly hours.  Manager-side pieces live here too: the
laundry/zone set-up page and the board controls (priority, park).
"""
from . import hk, i18n, pushpages, services
from . import roles as roles_mod
from .i18n import _
from .web import (Redirect, Response, card, csrf_field, esc, field,
                  notice_banner, pill, table)

G, P = "GET", "POST"
CAP = "HOTEL:hk.work"

_ICONS = {
    "cam": '<path d="M3 8h3l2-3h8l2 3h3v11H3z"/><circle cx="12" cy="13" r="3.5"/>',
    "wrench": '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.5-.5-.5-2.5z"/>',
    "dots": '<circle cx="5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="19" cy="12" r="1.6"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "play": '<path d="M7 5l12 7-12 7z"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    "bed": '<path d="M3 18V7"/><path d="M3 14h18v4"/><path d="M21 14v-3a3 3 0 0 0-3-3h-7v6"/><circle cx="7" cy="11" r="2"/>',
    "wash": '<rect x="4" y="3" width="16" height="18" rx="2"/><circle cx="12" cy="13" r="4.5"/><path d="M7 6.5h2"/>',
    "lobby": '<path d="M3 21h18"/><path d="M5 21V8l7-4 7 4v13"/><path d="M10 21v-6h4v6"/>',
    "list": '<path d="M9 6h11M9 12h11M9 18h11"/><path d="M4 6h.01M4 12h.01M4 18h.01"/>',
    "cup": '<path d="M4 9h13v5a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5z"/><path d="M17 11h1.5a2.5 2.5 0 0 1 0 5H17"/><path d="M8 3v3M12 3v3"/>',
    "clock": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a14 14 0 0 1 0 18a14 14 0 0 1 0-18"/>',
    "power": '<path d="M12 3v8"/><path d="M6.3 6.8a8 8 0 1 0 11.4 0"/>',
    "chev": '<path d="M9 6l6 6-6 6"/>',
    "back": '<path d="M15 6l-6 6 6 6"/>',
    "swap": '<path d="M4 8h14l-3-3"/><path d="M20 16H6l3 3"/>',
    "alert": '<path d="M12 3l9.5 17h-19z"/><path d="M12 10v4.5"/><path d="M12 17.5h.01"/>',
    "pause": '<path d="M9 5v14M15 5v14"/>',
    "out": '<path d="M15 4h4v16h-4"/><path d="M10 8l-4 4 4 4"/><path d="M6 12h10"/>',
    "dnd": '<circle cx="12" cy="12" r="9"/><path d="M7.5 12h9"/>',
    "found": '<path d="M20 7H4l1.5 13h13z"/><path d="M8 7a4 4 0 0 1 8 0"/>',
    "door": '<path d="M5 21V4a1 1 0 0 1 1-1h9l4 2v16"/><path d="M3 21h18"/><path d="M12 12h.01"/>',
}


def ic(name, size=22):
    return ('<svg aria-hidden="true" width="%d" height="%d" viewBox="0 0 24 '
            '24" fill="none" stroke="currentColor" stroke-width="2" '
            'stroke-linecap="round" stroke-linejoin="round">%s</svg>'
            % (size, size, _ICONS[name]))


CSS = """
.qrow{display:flex;gap:10px;align-items:center;margin-top:10px}
.qrow img{width:56px;height:42px;object-fit:cover;border-radius:6px;background:#eef1f6}
.qrow .qtxt{flex:1;font-size:14px}
.qrow[data-state=rejected] .qtxt{color:#a8322a}

*{box-sizing:border-box}html,body{margin:0;height:100%}
body{background:#eef1f6;color:#1b2a47;font:16px/1.45 "IBM Plex Sans",-apple-system,"Segoe UI",Roboto,sans-serif;-webkit-text-size-adjust:100%}
.app{max-width:520px;margin:0 auto;min-height:100%;display:flex;flex-direction:column}
.top{background:#0d2149;color:#fff;padding:14px 18px;display:flex;align-items:center;gap:12px;position:sticky;top:0;z-index:2}
.top .mark{width:34px;height:34px;border-radius:9px;background:#b98c2e;color:#0d2149;font:700 14px "IBM Plex Sans",-apple-system,"Segoe UI",Roboto,sans-serif;display:flex;align-items:center;justify-content:center}
.top .ttl{flex:1;min-width:0}.top .ttl b{display:block;font-size:16px}.top .ttl span{display:block;font-size:13px;color:#c9d3e6}
.top a.back{color:#fff;display:flex;width:44px;height:44px;align-items:center;margin-left:-10px}
.av{width:44px;height:44px;border-radius:50%;background:#2f5aa8;color:#fff;text-decoration:none;display:flex;align-items:center;justify-content:center;font-weight:600;flex:none}
.main{flex:1;padding:22px 18px;display:flex;flex-direction:column;gap:16px}
.foot{padding:12px 18px 22px;display:flex;flex-direction:column;gap:10px;position:sticky;bottom:0;background:#eef1f6}
.two{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.three{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.three .btn{flex-direction:column;gap:4px;font-size:14px;min-height:64px;padding:6px}
.door .btn{font-size:16px;padding:0 10px}
.btn{display:flex;align-items:center;justify-content:center;gap:10px;min-height:56px;width:100%;border-radius:12px;font:600 18px/1.2 inherit;font-family:inherit;text-decoration:none;padding:0 16px;border:1.5px solid #dbe1ec;background:#fff;color:#0d2149;cursor:pointer}
.btn.gold{background:#946a1a;border-color:#946a1a;color:#fff;font-size:20px;min-height:64px}
.btn.navy{background:#0d2149;border-color:#0d2149;color:#fff}
.btn.green{background:#177a45;border-color:#177a45;color:#fff}
.btn.red{color:#a8322a}
.btn.sm{min-height:44px;font-size:16px;width:auto}
form{margin:0}
.card{background:#fff;border:1px solid #dbe1ec;border-radius:14px;box-shadow:0 1px 2px rgba(13,33,73,.05),0 4px 14px rgba(13,33,73,.05)}
.pad{padding:20px}.center{text-align:center}
h1{margin:0;font-size:26px;line-height:1.25;color:#0d2149}
.muted{color:#5d6d88}.small{font-size:14px}
.big{font:600 84px/1 "IBM Plex Sans",-apple-system,"Segoe UI",Roboto,sans-serif;font-variant-numeric:tabular-nums;color:#0d2149;margin:10px 0 12px}
.mid{font:600 64px/1 "IBM Plex Sans",-apple-system,"Segoe UI",Roboto,sans-serif;font-variant-numeric:tabular-nums;color:#0d2149;margin:8px 0 10px}
.chip{display:inline-block;padding:4px 10px;border-radius:999px;background:#e6edf8;color:#2f5aa8;font-weight:600;font-size:13px}
.chip.gold{background:#f8efdb;color:#7a5406}.chip.green{background:#e5f3ea;color:#177a45}.chip.gray{background:#edf0f5;color:#5d6d88}
.row{display:flex;align-items:center;gap:14px;min-height:58px;padding:0 16px;border-bottom:1px solid #e7ecf3;text-decoration:none;color:#1b2a47;font-size:17px;font-weight:500;width:100%;background:none;border-left:0;border-right:0;border-top:0;font-family:inherit;text-align:left;cursor:pointer}
.row:last-child{border-bottom:0}.row .i{color:#2f5aa8;display:flex}.row .t{flex:1}.row .c{color:#66758e;display:flex}
.list{overflow:hidden}
.slots{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
.slot{aspect-ratio:1;border-radius:10px;border:2px dashed #b9c4d6;display:flex;align-items:center;justify-content:center;color:#66758e}
.slot.on{border:0;background:#c7d2e4;color:#177a45;align-items:flex-end;justify-content:flex-end;padding:6px}
.slot.on span{width:24px;height:24px;border-radius:50%;background:#177a45;color:#fff;display:flex;align-items:center;justify-content:center}
.circle{width:88px;height:88px;border-radius:50%;display:flex;align-items:center;justify-content:center;margin:24px auto 10px}
.flash{border-radius:12px;padding:12px 14px;font-weight:500}
.flash.err{background:#f9e9e7;color:#a8322a}.flash.ok{background:#e5f3ea;color:#177a45}
.urgent{background:#a8322a;color:#fff;border-radius:14px;padding:14px 18px;display:flex;gap:12px;align-items:center;font-weight:700;font-size:20px;letter-spacing:1px}
.file{position:relative;overflow:hidden}
.file input{position:absolute;inset:0;opacity:0;font-size:200px;cursor:pointer}
label{font-weight:600}
input[type=text],input[type=email],input[type=tel],input[type=password],textarea{width:100%;min-height:52px;border:1.5px solid #dbe1ec;border-radius:10px;padding:12px 14px;font:inherit;font-size:17px;color:#1b2a47}
.bb-notice{padding:10px 16px;font-size:15px;font-weight:600;text-align:center;line-height:1.35}
.bb-notice.down{background:#2f5aa8;color:#fff}.bb-notice.plan{background:#f8efdb;color:#6b4a06}
.lang{display:flex;gap:8px}.lang .btn{min-height:48px;font-size:16px}
.a2hs{font-size:14px}
@media (display-mode: standalone){.a2hs{display:none}}
/* Dark, by the phone's own setting (owner, 13.12): night audit, evening
   shifts, a dark corridor.  The same colours keep their meaning. */
@media (prefers-color-scheme: dark){
body,.foot{background:#0e1420 !important;color:#e4e9f2 !important}
.card,.tile,.attn-box{background:#172031 !important;border-color:#2a3549 !important;box-shadow:none !important}
.tile .n{color:#eef2f8 !important}
.tile.zero{background:#131b29 !important;border-color:#222c3e !important}
.tile.zero .n{color:#5f6d85 !important}.tile b,.tile.zero b{color:#dfe6f1 !important}
.tile .s,.muted,.updated,.attn-title{color:#9aa7bc !important}
.tile.hot{border-color:#d0544a !important}.tile.hot .n{color:#ff7a6e !important}
h1,.big,.mid,.row,.rn{color:#eef2f8 !important}
.row{border-color:#253045 !important}.row .i{color:#8fb0ec !important}
.btn{background:#1d2738;border-color:#2f3b52;color:#e4e9f2}
.btn.navy{background:#3557a0;border-color:#3557a0;color:#fff}
.btn.gold{background:#a37a25;border-color:#a37a25}
.btn.red{color:#ff8a7e}
input[type=text],input[type=email],input[type=tel],input[type=password],input[type=date],input[type=number],textarea,select{background:#0f1726 !important;color:#e4e9f2 !important;border-color:#33405a !important}
.chip{background:#22324f;color:#a9c3f5}.chip.gold{background:#3d3018;color:#f0c66e}
.chip.green{background:#163525;color:#7bd8a2}.chip.gray{background:#252e3d;color:#aab5c7}
.flash.err{background:#3a1d1b;color:#ff9b90}.flash.ok{background:#163525;color:#86e0ab}
.attn-row{border-color:#253045 !important}.attn-row.red{color:#ff8f84 !important}
.attn-box.calm{color:#8fdcae !important}
.slot{border-color:#3a475f}.qrow img{background:#1d2738}
svg rect[fill="#fff"]{fill:#fff}
}
"""


HEAD = ('<meta name="viewport" content="width=device-width,initial-'
        'scale=1,viewport-fit=cover"><meta name="theme-color" '
        'content="#0d2149"><meta name="apple-mobile-web-app-capable" '
        'content="yes"><meta name="mobile-web-app-capable" content="yes">'
        '<meta name="apple-mobile-web-app-title" content="BellmanBoard">'
        '<link rel="manifest" href="/hk/manifest.webmanifest"><link '
        'rel="apple-touch-icon" href="/assets/apple-touch-icon.png">')


def _notes_banner(req):
    acc = req.account
    if acc is None or acc.get("role") not in roles_mod.NO_PANEL:
        return ""
    out = []
    for n in services.unread_notifications(req.conn, acc)[:3]:
        out.append(
            '<div class="flash ok" style="display:flex;gap:10px;align-items:'
            'center;background:#efeafa;color:#3f2a6b"><span style="flex:1">'
            '<b>%s</b></span><form method="post" action="/hk/note/read">%s'
            '<input type="hidden" name="id" value="%d"><button class="btn sm"'
            ' type="submit">OK</button></form></div>'
            % (esc(n["text"]), csrf_field(acc), n["id"]))
    return "".join(out)


def _remark_cards(req):
    """Photo remarks for the housekeeper: a room sent back ("redo room
    105: ...") and remarks without a room, each closed with a photo."""
    acc = req.account
    if acc is None or acc.get("role") not in roles_mod.NO_PANEL or \
            req.path != "/hk":
        return ""
    from . import guestreq, remarks
    out = []
    for g in guestreq.for_housekeeper(req.conn, acc):
        out.append(
            '<div class="card pad" style="display:flex;flex-direction:column;'
            'gap:10px;border-color:#2f5aa8"><div><b>%s</b> %s</div>%s</div>'
            % (esc(_("Guest request%s:") % ((" · " + _("room %s")
                                              % g["room_number"])
                                             if g["room_number"] else "")),
               esc(g["text"]), _post(acc, "/m/requests/status", _("Done"),
                                     "btn green", {"id": g["id"],
                                                   "status": "done"},
                                     "check")))
    for r in req.conn.execute(
            "SELECT m.*, rm.number FROM remarks m JOIN day_rooms d ON "
            "d.id=m.day_room_id JOIN rooms rm ON rm.id=d.room_id WHERE "
            "m.assignee_id=? AND m.status='open' ORDER BY m.id",
            (acc["id"],)):
        out.append('<div class="flash err"><b>%s</b> %s</div>' % (
            esc(_("Redo room %s:") % r["number"]), esc(r["text"])))
    for r in remarks.open_for_housekeeper(req.conn, acc):
        photo = req.conn.execute(
            "SELECT id FROM remark_photos WHERE remark_id=? AND phase="
            "'remark' ORDER BY id LIMIT 1", (r["id"],)).fetchone()
        out.append(
            '<div class="card pad" style="display:flex;flex-direction:column;'
            'gap:10px"><div><b>%s</b> %s</div>%s<form method="post" action='
            '"/m/remarks/fix" enctype="multipart/form-data" data-photos="1" '
            'data-step="%s" data-label="%s">%s<input type="hidden" name="id" '
            'value="%d"><label class="btn green file">%s%s<input type="file" '
            'name="photo" accept="image/*" capture="environment" required '
            'aria-label="%s"></label><button class="btn sm" type="submit" '
            'style="margin-top:8px;width:100%%">%s</button></form></div>'
            % (esc(_("Remark from %s:") % r["sender"]), esc(
                r["text"] + ((" (%s)" % (r["room_number"] or r["place"]))
                             if (r["room_number"] or r["place"]) else "")),
               ('<a href="/m/remarks/%d/photo/remark/%d"><img src="/m/remarks'
                '/%d/photo/remark/%d" alt="%s" style="width:100%%;border-'
                'radius:10px"></a>' % (r["id"], photo["id"], r["id"],
                                        photo["id"], esc(_("Photo"))))
               if photo else "", esc(_("Fixed")), esc(r["text"][:40]),
               csrf_field(acc), r["id"], ic("cam"), esc(_("Fixed: take a "
                                                          "photo")),
               esc(_("Fixed: take a photo")), esc(_("Send"))))
    return "".join(out)


def _page(req, body, title, top="", foot="", sig=None, poll=None,
          tips=False):
    flash = req.flash()
    fl = ('<div class="flash %s" role="status">%s</div>'
          % ("err" if flash[0] == "err" else "ok", esc(_(flash[1])))
          if flash else "")
    words = {"unsent": _("%d photos not sent yet. They are kept on the "
                         "phone and will be sent automatically when there "
                         "is a connection. The room is ready only after "
                         "they arrive."),
             "signin": _("Your session ended. %d photos are kept on the "
                         "phone: sign in again and they will be sent."),
             "others": _("%d photos taken by another person wait on this "
                         "phone. They are sent when that person signs in."),
             "onphone": _("Photos on this phone"),
             "refusedNote": _("%d photos were not accepted (see below). "
                              "Take them again; remove the refused ones."),
             "waiting": _("waiting for connection"),
             "rejected": _("not accepted"),
             "remove": _("Remove"),
             "sent": _("Photos sent."),
             "toolarge": _("The file is too large."),
             "sending": _("Sending photos…"),
             "offline": _("No connection. Nothing was lost: try again in "
                          "a moment."),
             "locating": _("Checking your location…")}
    attrs = "".join(' data-t-%s="%s"' % (k, esc(v)) for k, v in words.items())
    if req.account is not None:
        attrs += ' data-account="%d" data-hotel="%s"' % (
            req.account["id"], esc(req.account["hotel_id"] or ""))
    if sig is None and getattr(req, "hk_sig", None):
        sig, poll = req.hk_sig, "/hk/state"
    if sig and poll:
        attrs += ' data-sig="%s" data-poll="%s"' % (esc(sig), esc(poll))
    a2hs = ('<div class="a2hs flash ok">%s</div>' % esc(_(
        "Tip: add BellmanBoard to your Home Screen (Share → Add to Home "
        "Screen) to get updates and notifications.")))
    html = ('<!doctype html><html lang="%s"><head><meta charset="utf-8">%s'
            '<title>%s · BellmanBoard</title><style>%s</style></head><body%s>'
            '<div class="app">%s<main class="main">%s%s%s%s</main>%s</div>'
            '<script src="/assets/app.js" defer></script><script src='
            '"/assets/push.js" defer></script></body></html>'
            % (i18n.get_lang(), HEAD, esc(title), CSS, attrs,
               notice_banner() + top, fl,
               pushpages.first_card(req.account) + (
                   (_notes_banner(req) + _remark_cards(req))
                   if req.path in ("/hk", "/inspect", "/fix") else ""),
               body, a2hs if tips else "",
               ('<div class="foot">%s</div>' % foot) if foot else ""))
    return html


def offline_page():
    return ('<!doctype html><html><head><meta charset="utf-8">%s<title>'
            'BellmanBoard</title><style>%s</style></head><body><div class='
            '"app"><main class="main"><div class="circle" style="background:'
            '#f8efdb;color:#9a6a08">!</div><h1 class="center">No connection'
            '</h1><p class="center muted">Pas de connexion</p><p class='
            '"center muted">Your photos are kept on the phone and will be '
            'sent when the connection is back.</p><a class="btn gold" href='
            '"/hk">Try again · Réessayer</a></main></div></body></html>'
            % (HEAD, CSS))


def back_link(href):
    """The phone shells' existing back chevron (owner, 10.12: the
    arrow itself is fine; it only had to reach every screen)."""
    return ('<a class="back back-button" href="%s" aria-label="%s">%s</a>'
            % (esc(href), esc(_("Back")), ic("back", 24)))


def phone_top(req, title=None, back=None, status=None):
    """The header of every phone screen (housekeeper app, room checks,
    repairs, /m): Back or the BB logo (home), the title, a status line,
    the initial that opens the account page."""
    acc = req.account
    left = back_link(back) if back else (
        '<a class="mark" href="/" aria-label="%s" style="text-decoration:'
        'none">BB</a>' % esc(_("Home")))
    return ('<header class="top">%s<div class="ttl"><b>%s</b>%s</div>'
            '<a class="av" href="/me" aria-label="%s">%s</a></header>'
            % (left, esc(title or acc.get("hotel_name") or ""),
               ('<span>%s</span>' % esc(status)) if status else "",
               esc(acc["full_name"]), esc(acc["full_name"][:1].upper())))


def _top(req, status=None, back=None, title=None):
    return phone_top(req, title, back, status)


def _post(acc, action, label, cls="btn", fields=None, icon=None):
    hidden = "".join('<input type="hidden" name="%s" value="%s">'
                     % (esc(k), esc(v)) for k, v in (fields or {}).items())
    return ('<form method="post" action="%s">%s%s<button class="%s" '
            'type="submit">%s%s</button></form>'
            % (action, csrf_field(acc), hidden, cls,
               ic(icon) if icon else "", esc(label)))


ACT_LABEL = {"rooms": "Rooms", "laundry": "Laundry", "areas": "Public Areas"}
KIND = services.KIND_LABEL


def _status(shift, on_break=False):
    if on_break:
        return _("On shift · Break")
    return _("On shift · %s") % _(ACT_LABEL.get(shift["activity"], ""))


def _kind_line(room):
    floor = (" · " + _("Floor %s") % room["floor"]) if room["floor"] else ""
    return _(KIND.get(room["kind"], room["kind"])) + floor


def _work_buttons(acc, primary, room_id=None, door_kind=None):
    """The big main button, then the door button that fits the room
    (stayover: Do Not Disturb; check-out: Guests still in), then
    Maintenance and More Actions."""
    problem = "/hk/problem" + ("?room=%d" % room_id if room_id else "")
    small = [
        '<a class="btn" href="%s">%s%s</a>' % (problem, ic("wrench", 20),
                                              esc(_("Maintenance"))),
        '<a class="btn" href="/hk/more">%s%s</a>' % (ic("dots", 20),
                                                    esc(_("More Actions")))]
    door = ""
    if door_kind == "dnd":
        door = _post(acc, "/hk/room/dnd", _("Do Not Disturb"), "btn",
                     {"id": room_id}, "dnd")
    elif door_kind == "guests":
        door = _post(acc, "/hk/room/guests-in", _("Guests still in"), "btn",
                     {"id": room_id}, "door")
    help_btn = ""
    if room_id:
        help_btn = _post(acc, "/hk/help", _("Ask for help"), "btn",
                         {"id": room_id}, "swap")
    return primary + door + help_btn + '<div class="two">%s</div>' \
        % "".join(small)


# ---------------------------------------------------------------- main

def _signature(conn, acc):
    """What the screen depends on; the phone polls it every 30 s."""
    import hashlib
    shift = hk.open_shift(conn, acc)
    notes = services.unread_notifications(conn, acc)
    open_remarks = conn.execute(
        "SELECT COUNT(*), COALESCE(MAX(id), 0) FROM remarks WHERE "
        "assignee_id=? AND status='open'", (acc["id"],)).fetchone()
    from . import guestreq
    reqs = guestreq.for_housekeeper(conn, acc)
    parts = ["n%d" % (notes[0]["id"] if notes else 0),
             "m%d.%d" % (open_remarks[0], open_remarks[1]),
             "g" + ",".join(str(g["id"]) for g in reqs),
             str(shift["id"]) if shift else "-",
             shift["activity"] if shift else "",
             "b" if shift and hk.open_break(conn, shift) else ""]
    alert = ""
    h = hk.open_help(conn, acc) if shift else None
    if h is not None:
        parts += ["help", str(h["id"]), str(bool(h["started_at"]))]
        if not h["started_at"]:
            alert = _("Help needed: room %s") % h["number"]
    elif shift and shift["activity"] == "rooms" and not hk.open_break(
            conn, shift):
        q = hk.my_queue(conn, acc)
        if q:
            r = q[0]
            parts += [str(r["id"]), r["status"], str(r["urgent"]),
                      str(bool(r["paused_at"]))]
            if r["urgent"] and r["offered"] and r["status"] == "pending":
                alert = _("URGENT: room %s") % r["number"]
        else:
            parts.append("waiting")
    if notes and not alert:
        alert = notes[0]["text"]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16], alert


def page_state(req):
    import json
    sig, alert = _signature(req.conn, req.account)
    return Response(json.dumps({"sig": sig, "alert": alert}), 200,
                    "application/json")


def page_main(req):
    req.hk_sig = _signature(req.conn, req.account)[0]
    return _page_main(req)


def _page_main(req):
    # Every state of /hk is the housekeeper's home -- it is the page
    # she lands on after signing in, on either device -- so every
    # one of them carries the BB logo to / (owner, 10.12), never a
    # back chevron.  The plan the chevron used to reach stays one
    # ordinary tap away: its own button where the screen has room
    # for it (no room right now, a break), More Actions elsewhere.
    # The sections under /hk (plan, more, hours, ...) keep the
    # existing chevron back here.
    acc, conn = req.account, req.conn
    shift = hk.open_shift(conn, acc)
    if shift is None:
        return _home(req)
    if hk.open_break(conn, shift):
        return _page(req, '<div class="circle" style="background:#f8efdb;'
                     'color:#9a6a08">%s</div><h1 class="center">%s</h1>'
                     '<p class="center muted" style="font-size:18px">%s</p>'
                     % (ic("cup", 44), esc(_("You are on a break")),
                        esc(_("Rest. No new rooms will come until you come "
                              "back."))), _("Break"),
                     _top(req, _status(shift, True)),
                     _post(acc, "/hk/break/end", _("End break"), "btn gold",
                           icon="play") +
                     '<a class="btn" href="/hk/plan">%s%s</a>'
                     % (ic("list", 20), esc(_("My Plan"))))
    if shift["activity"] == "laundry":
        return _laundry(req, shift)
    if shift["activity"] == "areas":
        return _areas(req, shift)
    return _rooms(req, shift)


def _home(req):
    acc = req.account
    first = acc["full_name"].split()[0] if acc["full_name"] else ""
    hour = int(req.account.get("_today_label", "00:00")[-5:-3] or 9) \
        if req.account.get("_today_label") else 9
    greet = _("Good morning, %s!") if hour < 12 else (
        _("Good afternoon, %s!") if hour < 18 else _("Good evening, %s!"))
    from . import staffing
    nxt = staffing.my_next_shift(req.conn, acc)
    plan = ""
    if nxt:
        today = services.today(req.conn, acc)
        plan = ('<div class="card pad" style="display:flex;gap:14px;align-'
                'items:center"><span style="color:#177a45">%s</span><div><b>'
                '%s</b></div></div>' % (ic("clock", 24), esc(
                    (_("Today you are on shift from %s") if nxt[0] == today
                     else _("Next shift: %s from %s") % (nxt[0], "%s"))
                    % nxt[1])))
    role, tr = hk.training_today(req.conn, acc)
    if role:
        plan += ('<div class="card pad" style="display:flex;gap:14px;align-'
                 'items:center"><span style="color:#64449b">%s</span><div><b>'
                 '%s</b></div></div>' % (ic("list", 24), esc(
                     (_("Today you are a trainer for %s") % tr["trainee"])
                     if role == "trainer" and tr["trainee"] else
                     _("Today you are a trainer") if role == "trainer" else
                     _("Training day with %s") % tr["trainer"])))
    body = ('<h1 style="font-size:30px;margin-top:10px">%s</h1><p class="muted"'
            ' style="font-size:18px;margin:0">%s</p>%s<div class="card pad" '
            'style="display:flex;gap:14px;align-items:flex-start"><span '
            'style="color:#2f5aa8">%s</span><div>%s</div></div>'
            % (esc(greet % first), esc(_("Ready to start your shift?")), plan,
               ic("bed", 24), esc(_("Your rooms appear after you press Start "
                                    "Shift. The app tells you where to "
                                    "begin."))))
    foot = ('<a class="btn gold" href="/hk/start">%s%s</a><div class="two">'
            '<a class="btn" href="/hk/plan">%s%s</a><a class="btn" '
            'href="/hk/more">%s%s</a></div>'
            % (ic("play"), esc(_("Start Shift")), ic("list", 20),
               esc(_("My Plan")), ic("dots", 20), esc(_("More Actions"))))
    return _page(req, body, _("Home"), _top(req), foot, tips=True)


def page_start(req):
    acc = req.account
    if hk.open_shift(req.conn, acc):
        raise Redirect("/hk")
    tiles = []
    for key, icon, sub in (("rooms", "bed", "Guest rooms"),
                           ("laundry", "wash", "Today's checklist"),
                           ("areas", "lobby",
                            "Lobby, washrooms, corridors")):
        tiles.append(
            '<form method="post" action="/hk/shift/start" data-geo="1">%s'
            '<input type="hidden" name="activity" value="%s"><button class="card row" '
            'type="submit" style="padding:18px;min-height:96px;gap:16px">'
            '<span style="width:56px;height:56px;border-radius:14px;'
            'background:#e6edf8;color:#2f5aa8;display:flex;align-items:'
            'center;justify-content:center">%s</span><span class="t"><b '
            'style="display:block;font-size:21px;color:#0d2149">%s</b><span '
            'class="muted small" style="font-weight:400">%s</span></span>'
            '<span class="c">%s</span></button></form>'
            % (csrf_field(acc), key, ic(icon, 28), esc(_(ACT_LABEL[key])),
               esc(_(sub)), ic("chev")))
    body = ('<h1>%s</h1>%s<p class="muted small" style="margin:0 4px">%s</p>'
            '<p class="muted small" style="margin:0 4px">%s</p>'
            % (esc(_("Where are you working today?")), "".join(tiles),
               esc(_("You can switch during the shift in More Actions. Your "
                     "shift keeps going.")),
               esc(_("When you start, the phone shares your location once, "
                     "with your permission, to confirm you are at the hotel. "
                     "It is not followed during the shift."))))
    return _page(req, body, _("Start Shift"),
                 _top(req, back="/hk", title=_("Start Shift")))


def act_shift_start(req):
    geo = {"status": req.f("geo")} if req.f("geo") in ("denied", "none") \
        else {"lat": req.f("lat"), "lng": req.f("lng"), "acc": req.f("acc")}
    hk.start_shift(req.conn, req.account, req.f("activity"), geo)
    raise Redirect("/hk")


# --------------------------------------------------------------- rooms

def _slots(n, total, urls=None):
    """Photo slots: the real pictures already taken (owner, 09.12: a
    green tick on a grey square showed nothing), then empty slots."""
    urls = list(urls or [])
    out = []
    for i in range(max(total, len(urls))):
        if i < len(urls):
            out.append('<a class="slot on" href="%s" target="_blank" rel='
                       '"noopener" style="background:#c7d2e4 url(%s) center/'
                       'cover no-repeat"><span>%s</span></a>'
                       % (esc(urls[i]), esc(urls[i]), ic("check", 15)))
        elif i < n:
            out.append('<div class="slot on"><span>%s</span></div>'
                       % ic("check", 15))
        else:
            out.append('<div class="slot">%s</div>' % ic("cam", 24))
    return '<div class="slots">%s</div>' % "".join(out)


def _room_photo_urls(conn, day_room_id, phase):
    return ["/hk/photo/%d" % r["id"] for r in conn.execute(
        "SELECT id FROM clean_photos WHERE day_room_id=? AND phase=? AND "
        "attempt=(SELECT returned_count FROM day_rooms WHERE id=?) ORDER BY "
        "id", (day_room_id, phase, day_room_id))]


def hk_photo(req):
    """A housekeeper sees the photos of her own room (no photos.view)."""
    acc, conn = req.account, req.conn
    row = conn.execute(
        "SELECT p.* FROM clean_photos p JOIN day_rooms d ON d.id="
        "p.day_room_id WHERE p.id=? AND p.hotel_id=? AND (p.uploaded_by=? "
        "OR d.assignee_id=?)", (req.int_param("id"), acc["hotel_id"],
                                acc["id"], acc["id"])).fetchone()
    if row is None:
        raise LookupError("photo")
    import os
    path = os.path.join(req.h.server.app.storage_dir,
                        os.path.basename(row["stored_name"]))
    if not os.path.isfile(path):
        raise LookupError("missing")
    with open(path, "rb") as fh:
        data = fh.read()
    return Response(data, 200, row["content_type"],
                    {"Content-Disposition": "inline",
                     "Cache-Control": "private, max-age=3600"})


def _photo_form(acc, room_id, label, room_label="", step=""):
    return ('<form method="post" action="/hk/room/photos" enctype="multipart/'
            'form-data" data-photos="1" data-autosend="1" data-label="%s" '
            'data-step="%s" style="display:flex;flex-direction:column;gap:'
            '10px;margin-top:16px">%s<input type="hidden" name="id" value="%d">'
            '<label class="btn navy file">%s%s<input type="file" '
            'name="photos" accept="image/*" capture="environment" multiple '
            'required aria-label="%s"></label><button class="btn" '
            'type="submit">%s</button></form>'
            % (esc(room_label), esc(step), csrf_field(acc), room_id,
               ic("cam"), esc(label), esc(label), esc(_("Send photos"))))


def _rooms(req, shift):
    acc, conn = req.account, req.conn
    role, tr = hk.training_today(conn, acc)
    if role == "trainee":
        trainer = {"id": tr["trainer_id"], "hotel_id": acc["hotel_id"]}
        rows = "".join(
            '<div class="row" style="cursor:default"><span class="t" style='
            '"font-weight:600;font-size:20px;font-variant-numeric:tabular-nums">%s</span><span class='
            '"muted small">%s</span></div>'
            % (esc(r["number"]), esc(_(KIND.get(r["kind"], ""))))
            for r in hk.my_queue(conn, trainer)[:12])
        body = ('<div class="card pad center"><div class="circle" style="'
                'background:#e6edf8;color:#2f5aa8;margin-top:0">%s</div><h1>'
                '%s</h1><p class="muted" style="font-size:17px">%s</p></div>'
                '<div class="card list">%s</div>'
                % (ic("list", 40), esc(_("Training day with %s")
                                       % tr["trainer"]),
                   esc(_("Work beside your trainer and learn. Your trainer's "
                         "rooms today:")),
                   rows or '<div class="pad muted">%s</div>'
                   % esc(_("No rooms yet."))))
        return _page(req, body, _("Training"),
                     _top(req, _status(shift)),
                     '<a class="btn" href="/hk">%s</a><a class="btn" href='
                     '"/hk/more">%s%s</a>' % (esc(_("Refresh")), ic("dots", 20),
                                              esc(_("More Actions"))))
    room, mode = hk.current(conn, acc)
    top = _top(req, _status(shift))
    if mode == "help":
        h = hk.open_help(conn, acc)
        body = ('<div class="urgent" style="background:#2f5aa8">%s%s</div>'
                '<div class="card pad center" style="padding:26px 22px"><div '
                'class="muted">%s</div><div class="big">%s</div><div style="'
                'font-size:18px;font-weight:500">%s</div></div><p class="muted"'
                ' style="margin:0 4px">%s</p>'
                % (ic("swap", 26), esc(_("HELP")),
                   esc(_("Help %s in room") % (h["owner_name"] or "")),
                   esc(room["number"]), esc(_kind_line(room)),
                   esc(_("Your own room waits; you will go back to it "
                         "after."))))
        primary = _post(acc, "/hk/help/done", _("Done helping"), "btn green",
                        {"id": h["id"]}, "check") if h["started_at"] else \
            _post(acc, "/hk/help/start", _("Start helping"), "btn gold",
                  {"id": h["id"]}, "play")
        return _page(req, body, _("Help"), top,
                     _work_buttons(acc, primary, None))
    if room is None:
        if not hk.hotel_has_rooms_left(conn, acc["hotel_id"]):
            body = ('<div class="circle" style="background:#e5f3ea;color:'
                    '#177a45">%s</div><h1 class="center">%s</h1><p class='
                    '"center muted" style="font-size:18px">%s</p>'
                    % (ic("check", 44), esc(_("All rooms are done")),
                       esc(_("There are no more rooms today. If your work "
                             "is finished, end your shift."))))
            foot = (_post(acc, "/hk/shift/end", _("End Shift"), "btn gold",
                          icon="power") +
                    '<a class="btn" href="/hk/more">%s%s</a>'
                    % (ic("dots", 20), esc(_("More Actions"))))
            return _page(req, body, _("Rooms"), top, foot)
        body = ('<div class="circle" style="background:#e6edf8;color:#2f5aa8">'
                '%s</div><h1 class="center">%s</h1><p class="center muted" '
                'style="font-size:18px">%s</p>'
                % (ic("bed", 44), esc(_("No room for you right now")),
                   esc(_("Your next room will appear here by itself as soon "
                         "as it is ready."))))
        foot = ('<a class="btn" href="/hk">%s</a><a class="btn" '
                'href="/hk/plan">%s%s</a><a class="btn" '
                'href="/hk/more">%s%s</a>'
                % (esc(_("Refresh")), ic("list", 20), esc(_("My Plan")),
                   ic("dots", 20), esc(_("More Actions"))))
        return _page(req, body, _("Rooms"), top, foot)
    if mode == "cleaning":
        counts = hk.photo_counts(conn, room["id"])
        need_b, need_a = hk.photos_needed(room["kind"])
        before = counts["before"] < need_b
        top = _top(req, "%s %s · %s" % (_("Room"), room["number"],
                                        _(KIND.get(room["kind"], ""))))
        if not need_b and not need_a:
            body = ('<div class="card pad center" style="padding:26px 22px">'
                    '<div class="muted">%s</div><div class="big">%s</div><div '
                    'style="font-size:18px;font-weight:500">%s</div></div><p '
                    'class="muted" style="margin:0 4px">%s</p>'
                    % (esc(_("Cleaning room")), esc(room["number"]),
                       esc(_kind_line(room)),
                       esc(_("No photos for a stayover. Press Stop when the "
                             "room is done."))))
            primary = _post(acc, "/hk/room/stop", _("Stop"), "btn gold",
                            {"id": room["id"]}, "stop")
            return _page(req, body, _("Rooms"), top,
                         _work_buttons(acc, primary, room["id"]))
        if before:
            chips = ('<span class="chip">1 · %s</span> <span class="chip gray">'
                     '2 · %s</span>' % (esc(_("Before")), esc(_("After"))))
            n, title, hint = counts["before"], _("Photos before"), _(
                "Then clean the room and take 3 photos after.")
        else:
            chips = ('<span class="chip green">✓ %s</span> <span class="chip">'
                     '2 · %s</span>' % (esc(_("Before")), esc(_("After"))))
            n, title, hint = counts["after"], _("Photos after"), _(
                "After the third photo the room becomes Ready by itself.")
        body = ('<div>%s</div><div class="card pad"><h1 style="font-size:22px">'
                '%s</h1><p class="muted" style="margin:6px 0 16px">%s</p>%s%s'
                '</div><p class="muted" style="margin:0 4px">%s</p>'
                % (chips, esc(title), esc(_("%d of 3 taken") % n),
                   _slots(n, 3, _room_photo_urls(
                       conn, room["id"], "before" if before else "after")),
                   _photo_form(
                       acc, room["id"], _("Take photo"),
                       _("Room %s") % room["number"],
                       _("Before") if before else _("After")), esc(hint)))
        primary = "" if before else _post(
            acc, "/hk/room/stop", _("Stop"), "btn gold", {"id": room["id"]},
            "stop")
        return _page(req, body, title, top,
                     _work_buttons(acc, primary, room["id"]))
    head = ""
    if mode == "urgent":
        head = '<div class="urgent">%s%s</div>' % (ic("alert", 26),
                                                  esc(_("URGENT")))
    label = {"urgent": _("Go to room"), "resume": _("Back to room"),
             "next": _("Your next room")}[mode]
    extra = ""
    if room["priority"]:
        extra = '<div style="margin-top:14px"><span class="chip gold">%s' \
                '</span></div>' % esc(_("Priority"))
    paused = conn.execute(
        "SELECT r.number FROM day_rooms dr JOIN rooms r ON r.id=dr.room_id "
        "WHERE dr.hotel_id=? AND dr.assignee_id=? AND dr.paused_at IS NOT "
        "NULL AND dr.id<>?", (acc["hotel_id"], acc["id"], room["id"])
    ).fetchone()
    note = ""
    if mode == "urgent" and paused:
        note = ('<div class="card pad" style="display:flex;gap:12px;'
                'align-items:center"><span style="color:#9a6a08">%s</span>'
                '<div>%s</div></div>' % (ic("pause"), esc(_(
                    "Room %s is paused. You will go back to it after this "
                    "one.") % paused["number"])))
    then = [r["number"] for r in hk.my_queue(conn, acc)
            if r["id"] != room["id"] and not r["paused_at"]][:4]
    then_html = ('<div class="card" style="padding:16px 18px"><div '
                 'class="muted small" style="margin-bottom:6px">%s</div><div '
                 'style="font-weight:600;font-size:20px;font-variant-numeric:tabular-nums">%s</div></div>'
                 % (esc(_("Then")), esc(" · ".join(then)))) if then and \
        mode == "next" else ""
    if hk.needs_break(conn, acc):
        head = ('<div class="flash ok" style="display:flex;gap:10px;align-'
                'items:center">%s<span>%s</span></div>'
                % (ic("cup"), esc(_("Time for a break. Take it after this "
                                    "room in More Actions.")))) + head
    body = ('%s<div class="card pad center" style="padding:26px 22px"><div '
            'class="muted">%s</div><div class="big"%s>%s</div><div '
            'style="font-size:18px;font-weight:500">%s</div>%s</div>%s%s'
            % (head, esc(label), ' style="color:#a8322a"' if mode == "urgent"
               else "", esc(room["number"]), esc(_kind_line(room)), extra,
               note, then_html))
    primary = _post(acc, "/hk/room/start", _("Start"), "btn gold",
                    {"id": room["id"]}, "play")
    return _page(req, body, _("Rooms"), top,
                 _work_buttons(acc, primary, room["id"],
                               door_kind=hk.door_button(room)
                               if mode in ("next", "urgent") else None))


def act_room_start(req):
    hk.start_room(req.conn, req.account, req.f("id"))
    raise Redirect("/hk")


def act_room_dnd(req):
    number = hk.mark_dnd(req.conn, req.account, req.f("id"))
    raise Redirect("/hk", ("ok", _("Room %s marked Do Not Disturb. Here is "
                                   "your next room.") % number))


def act_room_guests_in(req):
    number = hk.mark_guests_in(req.conn, req.account, req.f("id"))
    raise Redirect("/hk", ("ok", _("Room %s: guests still in. It will come "
                                   "back later. Here is your next room.")
                           % number))


def page_notifications(req):
    """Notifications for this person (shift plans and the like): in the app
    for housekeepers, in the panel for everybody else.  Opening the page
    marks them read."""
    acc, conn = req.account, req.conn
    services.require_hotel_account(acc)
    notes = services.my_notifications(conn, acc)
    services.mark_notifications_read(conn, acc)
    from . import clock
    if acc["role"] in roles_mod.NO_PANEL:
        rows = "".join(
            '<div class="row" style="cursor:default;%s"><span class="t" '
            'style="font-weight:%s">%s<span class="muted small" style="'
            'display:block;font-weight:400">%s</span></span></div>'
            % ("background:#f4f7fc" if n["read_at"] is None else "",
               600 if n["read_at"] is None else 400, esc(n["text"]),
               esc(clock.human(conn, acc["hotel_id"], n["created_at"],
                               today_word=True)))
            for n in notes)
        return _page(req, '<div class="card list">%s</div>' % (
            rows or '<div class="pad muted">%s</div>'
            % esc(_("No notifications yet."))), _("Notifications"),
            _top(req, back="/hk", title=_("Notifications")))
    rows = [[esc(clock.human(conn, acc["hotel_id"], n["created_at"],
                             today_word=True)),
        ("<b>%s</b>" if n["read_at"] is None else "%s") % esc(n["text"])]
        for n in notes]
    return req.page(_("Notifications"), card(table(
        [_("When"), _("Notification")], rows, _("No notifications yet."))))


def act_note_read(req):
    services.mark_notifications_read(req.conn, req.account, req.f("id"))
    raise Redirect("/hk")


def act_help_start(req):
    hk.start_help(req.conn, req.account, req.f("id"))
    raise Redirect("/hk")


def act_help_done(req):
    hk.finish_help(req.conn, req.account, req.f("id"))
    raise Redirect("/hk", ("ok", _("Thank you for helping!")))


def act_room_photos(req):
    stored = req.save_uploads("photos")
    if not stored:
        raise ValueError("take a photo first")
    room = hk._room(req.conn, int(req.f("id") or 0)) if req.f("id") else None
    done = hk.add_photos(req.conn, req.account, req.f("id"), stored,
                         (req.f("client_id") or "")[:64] or None)
    if done:
        raise Redirect("/hk", ("ok", _("Room %s is ready. Thank you!")
                               % (room["number"] if room else "")))
    raise Redirect("/hk")


def act_room_stop(req):
    room = hk._room(req.conn, int(req.f("id") or 0))
    hk.stop_room(req.conn, req.account, req.f("id"))
    raise Redirect("/hk", ("ok", _("Room %s is ready. Thank you!")
                           % (room["number"] if room else "")))


# ----------------------------------------------------------- problem

def page_problem(req):
    acc = req.account
    room = None
    try:
        rid = int(req.query.get("room") or 0)
    except ValueError:
        rid = 0
    if rid:
        dr = services._row(req.conn, "day_rooms", rid, acc["hotel_id"])
        if dr["assignee_id"] == acc["id"]:
            room = hk._room(req.conn, rid)
    status = ("%s %s" % (_("Room"), room["number"])) if room else ""
    body = ('<form method="post" action="/hk/problem" enctype="multipart/'
            'form-data" data-photos="1" data-step="%s" data-label="%s" '
            'class="card pad" style="display:flex;flex-direction:'
            'column;gap:14px">%s<input type="hidden" name="room" value="%s">'
            '<h1 style="font-size:22px">%s</h1><label class="btn navy file">'
            '%s%s<input type="file" name="photo" accept="image/*" capture='
            '"environment" aria-label="%s"></label><label for="what">'
            '%s <span class="muted" style="font-weight:400">(%s)</span>'
            '</label><input type="text" id="what" name="text" maxlength="500"'
            ' placeholder="%s"><button class="btn gold" type="submit">%s'
            '</button></form><p class="muted small" style="margin:0 4px">%s'
            '</p>'
            % (esc(_("Problem")), esc(status), csrf_field(acc),
               room["id"] if room else "", esc(_("Report a problem")), ic("cam"), esc(_("Take photo")),
               esc(_("Take photo")), esc(_("What is wrong?")),
               esc(_("optional")), esc(_("Leaking tap in the bathroom")),
               esc(_("Send")), esc(_("The front office decides what happens "
                                     "next. You can keep cleaning."))))
    return _page(req, body, _("Maintenance"),
                 _top(req, status, back="/hk", title=_("Maintenance")),
                 '<a class="btn" href="/hk">%s</a>' % esc(_("Cancel")))


def page_found(req):
    acc, conn = req.account, req.conn
    room, _mode = hk.current(conn, acc) if hk.open_shift(conn, acc) else \
        (None, None)
    body = ('<form method="post" action="/hk/found" enctype="multipart/form-'
            'data" data-photos="1" data-step="%s" data-label="%s" class="card '
            'pad" style="display:flex;'
            'flex-direction:column;gap:14px">%s<input type="hidden" name='
            '"room" value="%s"><h1 style="font-size:22px">%s</h1>%s<label '
            'class="btn navy file">%s%s<input type="file" name="photo" accept'
            '="image/*" capture="environment" required aria-label="%s">'
            '</label><label for="what">%s</label><input type="text" id="what"'
            ' name="text" maxlength="300" placeholder="%s"><button class="btn'
            ' gold" type="submit">%s</button></form><p class="muted small" '
            'style="margin:0 4px">%s</p>'
            % (esc(_("Lost & found")), esc(_("Room %s") % room["number"])
               if room else "", csrf_field(acc), room["id"] if room else "",
               esc(_("Found an item")),
               ('<div class="muted">%s %s</div>' % (esc(_("Room")),
                                                    esc(room["number"])))
               if room else "", ic("cam"), esc(_("Take photo")),
               esc(_("Take photo")), esc(_("What is it?")),
               esc(_("Black phone charger, on the desk")), esc(_("Send")),
               esc(_("Bring the item to the front desk. It is now in Lost "
                     "& Found."))))
    return _page(req, body, _("Lost & Found"),
                 _top(req, back="/hk/more", title=_("Lost & Found")),
                 '<a class="btn" href="/hk">%s</a>' % esc(_("Cancel")))


def act_found(req):
    photo = req.save_upload("photo")
    hk.report_found(req.conn, req.account, req.f("text"),
                    photo if photo[0] else None, req.f("room") or None)
    raise Redirect("/hk", ("ok", _("Saved in Lost & Found. Please bring the "
                                   "item to the front desk.")))


def act_problem(req):
    photo = req.save_upload("photo")
    hk.report_problem(req.conn, req.account, req.f("text"),
                      photo if photo[0] else None, req.f("room") or None)
    raise Redirect("/hk", ("ok", _("Sent to Maintenance. Thank you!")))


def page_note(req):
    acc = req.account
    room = None
    try:
        rid = int(req.query.get("room") or 0)
    except ValueError:
        rid = 0
    if rid:
        dr = services._row(req.conn, "day_rooms", rid, acc["hotel_id"])
        if dr["assignee_id"] == acc["id"]:
            room = hk._room(req.conn, rid)
    status = (("%s %s" % (_("Room"), room["number"])) if room else "")
    body = ('<form method="post" action="/hk/note" enctype="multipart/'
            'form-data" data-photos="1" data-step="%s" data-label="%s" '
            'class="card pad" style="display:flex;flex-direction:'
            'column;gap:14px">%s<input type="hidden" name="room" value="%s">'
            '<h1 style="font-size:22px">%s</h1><label for="what">%s</label>'
            '<input type="text" id="what" name="text" maxlength="500" '
            'placeholder="%s"><label class="btn navy file">%s%s<input '
            'type="file" name="photo" accept="image/*" capture='
            '"environment" aria-label="%s"></label><button class="btn gold" '
            'type="submit">%s</button></form><p class="muted small" '
            'style="margin:0 4px">%s</p>'
            % (esc(_("Note")), esc(status), csrf_field(acc),
               room["id"] if room else "", esc(_("Write a note")),
               esc(_("What should your supervisor know?")),
               esc(_("The guest asked for more towels")),
               ic("cam"), esc(_("Take a photo (if it helps)")),
               esc(_("Take a photo (if it helps)")), esc(_("Send")),
               esc(_("Your supervisors see the note. For something "
                     "broken, use Maintenance instead."))))
    return _page(req, body, _("Note"),
                 _top(req, status, back="/hk", title=_("Note")),
                 '<a class="btn" href="/hk">%s</a>' % esc(_("Cancel")))


def act_note(req):
    photo = req.save_upload("photo")
    hk.report_note(req.conn, req.account, req.f("text"),
                   photo if photo[0] else None, req.f("room") or None)
    raise Redirect("/hk", ("ok", _("Note sent. Thank you!")))


def act_help(req):
    asked = hk.request_help(req.conn, req.account, req.f("id"))
    raise Redirect("/hk", ("ok", _("Your supervisor knows — keep "
                                   "cleaning, help is on the way."))
                   if asked else
                   ("ok", _("You already asked. Your supervisor knows.")))


# -------------------------------------------------- laundry and areas

def _laundry(req, shift):
    acc, conn = req.account, req.conn
    items = hk.tasks(conn, acc["hotel_id"], "laundry")
    marks = hk.day_marks(conn, acc["hotel_id"], "laundry")
    rows = []
    for t in items:
        done = t["id"] in marks
        box = ('<span style="width:30px;height:30px;border-radius:8px;'
               'background:#177a45;color:#fff;display:flex;align-items:'
               'center;justify-content:center">%s</span>' % ic("check", 18)
               if done else '<span style="width:30px;height:30px;border-'
               'radius:8px;border:2px solid #b9c4d6"></span>')
        rows.append('<form method="post" action="/hk/laundry/toggle">%s'
                    '<input type="hidden" name="id" value="%d"><button '
                    'class="row" type="submit" style="%s">%s<span class="t">'
                    '%s</span></button></form>'
                    % (csrf_field(acc), t["id"], "color:#5d6d88;text-"
                       "decoration:line-through" if done else "", box,
                       esc(t["name"])))
    done_n = sum(1 for t in items if t["id"] in marks)
    body = ('<div style="display:flex;align-items:baseline;justify-content:'
            'space-between"><h1 style="font-size:24px">%s</h1><span class='
            '"muted">%s</span></div><div class="card list">%s</div><p class='
            '"muted small" style="margin:0 4px">%s</p>'
            % (esc(_("Laundry · today")), esc(_("%d of %d done")
                                              % (done_n, len(items))),
               "".join(rows) or '<div class="pad muted">%s</div>' % esc(
                   _("The checklist is empty. Ask your manager.")),
               esc(_("Tap a task when it is done."))))
    return _page(req, body, _("Laundry"),
                 _top(req, _status(shift)),
                 '<a class="btn" href="/hk/more">%s%s</a>'
                 % (ic("dots", 20), esc(_("More Actions"))))


def _areas(req, shift):
    acc, conn = req.account, req.conn
    zones = hk.tasks(conn, acc["hotel_id"], "area")
    marks = hk.day_marks(conn, acc["hotel_id"], "area")
    rows = []
    for z in zones:
        m = marks.get(z["id"])
        if m and m["done_at"]:
            right = '<span class="chip green">%s</span>' % esc(_("Done"))
            sub = ""
        elif m and m["account_id"] == acc["id"]:
            right = _post(acc, "/hk/area/done", _("Done"), "btn green sm",
                          {"id": z["id"]}, "check")
            sub = '<div class="small" style="color:#2f5aa8">%s</div>' % esc(
                _("In progress"))
        elif m:
            right = '<span class="chip gray">%s</span>' % esc(m["full_name"])
            sub = ""
        else:
            right = _post(acc, "/hk/area/start", _("Start"), "btn sm",
                          {"id": z["id"]}, "play")
            sub = ""
        rows.append('<div class="row" style="min-height:66px;cursor:default">'
                    '<div class="t">%s%s</div>%s</div>'
                    % (esc(z["name"]), sub, right))
    done_n = sum(1 for z in zones if marks.get(z["id"]) and
                 marks[z["id"]]["done_at"])
    body = ('<div style="display:flex;align-items:baseline;justify-content:'
            'space-between"><h1 style="font-size:24px">%s</h1><span class='
            '"muted">%s</span></div><div class="card list">%s</div>'
            % (esc(_("Public areas")), esc(_("%d of %d done")
                                           % (done_n, len(zones))),
               "".join(rows) or '<div class="pad muted">%s</div>' % esc(
                   _("No zones yet. Ask your manager."))))
    return _page(req, body, _("Public areas"),
                 _top(req, _status(shift)),
                 '<a class="btn" href="/hk/more">%s%s</a>'
                 % (ic("dots", 20), esc(_("More Actions"))))


def act_laundry_toggle(req):
    hk.toggle_laundry(req.conn, req.account, req.f("id"))
    raise Redirect("/hk")


def act_area_start(req):
    hk.start_area(req.conn, req.account, req.f("id"))
    raise Redirect("/hk")


def act_area_done(req):
    hk.finish_area(req.conn, req.account, req.f("id"))
    raise Redirect("/hk")


# ------------------------------------------------- more, plan, hours

def _row_link(href, icon, text, sub="", color=None):
    return ('<a class="row" href="%s"%s><span class="i"%s>%s</span><span '
            'class="t">%s%s</span><span class="c">%s</span></a>'
            % (href, ' style="color:%s"' % color if color else "",
               ' style="color:%s"' % color if color else "", ic(icon),
               esc(text), ('<span class="muted small" style="display:block;'
                           'font-weight:400">%s</span>' % esc(sub))
               if sub else "", ic("chev", 20)))


def _row_post(acc, action, icon, text, fields=None, color=None):
    hidden = "".join('<input type="hidden" name="%s" value="%s">'
                     % (k, esc(v)) for k, v in (fields or {}).items())
    return ('<form method="post" action="%s">%s%s<button class="row" type='
            '"submit"%s><span class="i"%s>%s</span><span class="t">%s</span>'
            '<span class="c">%s</span></button></form>'
            % (action, csrf_field(acc), hidden,
               ' style="color:%s"' % color if color else "",
               ' style="color:%s"' % color if color else "", ic(icon),
               esc(text), ic("chev", 20)))


def page_more(req):
    acc, conn = req.account, req.conn
    shift = hk.open_shift(conn, acc)
    lang = i18n.get_lang()
    groups = []
    work = [_row_link("/hk/plan", "list", _("My Plan"))]
    if shift:
        work.append(_row_post(acc, "/hk/break/start", "cup",
                              _("Take a break")))
        for key in hk.ACTIVITIES:
            if key != shift["activity"]:
                work.append(_row_post(acc, "/hk/switch", "swap",
                                      _("Switch to %s")
                                      % _(ACT_LABEL[key]),
                                      {"activity": key}))
    work.append(_row_link("/hk/found", "found", _("Found an item"),
                          _("Lost & Found")))
    work.append(_row_link("/hk/problem", "wrench", _("Report a problem"),
                          _("Maintenance")))
    work.append(_row_link("/hk/note", "list", _("Write a note"),
                          _("For your supervisor")))
    work.append(_row_link("/m/stock/request", "wash", _("Running low"),
                          _("Ask for supplies")))
    groups.append(work)
    groups.append([
        _row_link("/notifications", "list", _("Notifications")),
        _row_link("/hk/hours", "clock", _("My hours"), _("This week")),
        _row_post(acc, "/hk/lang", "globe", _("Language"),
                  {"lang": "fr" if lang == "en" else "en"}) .replace(
            '<span class="t">%s</span>' % esc(_("Language")),
            '<span class="t">%s<span class="muted small" style="display:'
            'block;font-weight:400">%s</span></span>'
            % (esc(_("Language")), "English → Français" if lang == "en"
               else "Français → English")),
    ])
    groups.append([_row_post(acc, "/hk/shift/end", "power", _("End Shift"),
                             color="#a8322a") if shift else
                   _row_post(acc, "/logout", "out", _("Sign out"))])
    body = "".join('<div class="card list">%s</div>' % "".join(g)
                   for g in groups)
    return _page(req, body, _("More Actions"),
                 _top(req, _status(shift) if shift else None, back="/hk",
                      title=_("More Actions")))


def page_plan(req):
    acc, conn = req.account, req.conn
    done = hk.my_finished(conn, acc)
    queue = hk.my_queue(conn, acc)
    rows = []

    def line(r, state):
        if state == "done":
            mark = ('<span style="width:30px;height:30px;border-radius:50%;'
                    'background:#e5f3ea;color:#177a45;display:flex;align-'
                    'items:center;justify-content:center">' + ic("check", 18)
                    + '</span>')
            tag = '<span class="chip green">%s</span>' % esc(_("Done"))
        elif state == "now":
            mark = ('<span style="width:30px;height:30px;border-radius:50%;'
                    'background:#2f5aa8;color:#fff;display:flex;align-items:'
                    'center;justify-content:center">' + ic("play", 15)
                    + '</span>')
            tag = '<span class="chip">%s</span>' % esc(_("Now"))
        else:
            mark = ('<span style="width:30px;height:30px;border-radius:50%;'
                    'border:2px solid #dbe1ec"></span>')
            tag = '<span class="muted small">%s</span>' % esc(_("Next"))
        return ('<div class="row" style="cursor:default;%s">%s<div class="t">'
                '<div style="font-weight:600;font-size:20px;font-variant-numeric:tabular-nums">%s</div>'
                '<div class="muted small" style="font-weight:400">%s</div>'
                '</div>%s</div>' % ("background:#f4f7fc" if state == "now"
                                    else "", mark, esc(r["number"]),
                                    esc(_(KIND.get(r["kind"], ""))), tag))
    for r in done:
        rows.append(line(r, "done"))
    for i, r in enumerate(queue):
        rows.append(line(r, "now" if i == 0 else "next"))
    body = ('<div class="two"><div class="card" style="padding:14px 16px">'
            '<div style="font-size:26px;font-weight:700;color:#177a45">%d'
            '</div><div class="muted small">%s</div></div><div class="card" '
            'style="padding:14px 16px"><div style="font-size:26px;font-weight'
            ':700;color:#0d2149">%d</div><div class="muted small">%s</div>'
            '</div></div><div class="card list">%s</div><p class="muted '
            'small" style="margin:0 4px">%s</p>'
            % (len(done), esc(_("done")), len(queue), esc(_("to go")),
               "".join(rows) or '<div class="pad muted">%s</div>'
               % esc(_("No rooms yet.")),
               esc(_("The order is set by the system and your manager."))))
    return _page(req, body, _("My Plan"),
                 _top(req, _("Today"), back="/hk", title=_("My Plan")))


def page_hours(req):
    acc, conn = req.account, req.conn
    rows, total, minus = hk.week_hours(conn, acc)
    today = services.today(conn, acc)
    lines = []
    for d, h in rows:
        is_today = d.isoformat() == today
        label = _(d.strftime("%a")) + d.strftime(", %d.%m")
        if is_today:
            label += " · " + _("today")
        lines.append('<div class="row" style="cursor:default;%s"><span '
                     'class="t" style="%s">%s</span><span style="font-weight:600;'
                     'font-size:18px;font-variant-numeric:tabular-nums;color:%s">%s</span></div>'
                     % ("background:#f4f7fc" if is_today else "",
                        "font-weight:600" if is_today else "font-weight:400",
                        esc(label), "#0d2149" if h else "#66758e",
                        ("%.1f h" % h) if h else "—"))
    fixed = conn.execute(
        "SELECT COUNT(*) FROM shift_edits e JOIN shifts s ON s.id=e.shift_id "
        "WHERE s.account_id=? AND s.date>=? AND s.date<=?",
        (acc["id"], rows[0][0].isoformat(),
         rows[-1][0].isoformat())).fetchone()[0]
    body = ('<div class="card pad"><div class="muted">%s</div><div style="'
            'font-size:44px;font-weight:700;color:#0d2149;line-height:1.1;'
            'margin-top:6px">%.1f h</div><div class="muted small" style="'
            'margin-top:6px">%s</div>%s</div><div class="card list">%s</div>'
            % (esc(_("Worked this week")), total,
               esc(_("Breaks are not counted") if minus
                   else _("Breaks are counted as work time")),
               ('<div class="small" style="color:#9a6a08;margin-top:6px">%s'
                '</div>' % esc(_("Your manager corrected a shift this week.")))
               if fixed else "", "".join(lines)))
    return _page(req, body, _("My hours"),
                 _top(req, _("Week of %s") % rows[0][0].strftime("%d.%m"),
                      back="/hk/more", title=_("My hours")))


def act_break_start(req):
    hk.start_break(req.conn, req.account)
    raise Redirect("/hk")


def act_break_end(req):
    hk.end_break(req.conn, req.account)
    raise Redirect("/hk")


def act_switch(req):
    hk.switch_activity(req.conn, req.account, req.f("activity"))
    raise Redirect("/hk")


def act_shift_end(req):
    try:
        hk.end_shift(req.conn, req.account)
    except ValueError as exc:
        raise Redirect("/hk/end", ("err", str(exc)))
    raise Redirect("/hk/ended")


def page_end_blocked(req):
    msg = req.query.get("err", "")
    body = ('<div class="card pad center" style="padding:26px 22px"><div '
            'class="circle" style="background:#f8efdb;color:#9a6a08;margin-'
            'top:0">%s</div><h1 style="font-size:24px">%s</h1><p class="muted"'
            ' style="font-size:17px">%s</p></div>'
            % (ic("alert", 32), esc(_("You cannot end the shift yet")),
               esc(_(msg))))
    req.query.pop("err", None)
    return _page(req, body, _("End Shift"),
                 _top(req, back="/hk/more", title=_("End Shift")),
                 '<a class="btn gold" href="/hk">%s</a>'
                 % esc(_("Back to work")))


def page_ended(req):
    acc = req.account
    first = acc["full_name"].split()[0] if acc["full_name"] else ""
    body = ('<div class="circle" style="background:#e5f3ea;color:#177a45">%s'
            '</div><h1 class="center" style="font-size:28px">%s</h1><p '
            'class="center muted" style="font-size:18px">%s</p>'
            % (ic("check", 44), esc(_("Thank you, %s!") % first),
               esc(_("Your shift has ended. Have a good evening."))))
    return _page(req, body, _("Shift ended"), _top(req, back="/hk"),
                 '<a class="btn" href="/hk/hours">%s%s</a><a class="btn navy"'
                 ' href="/hk">%s</a>' % (ic("clock", 20), esc(_("My hours")),
                                         esc(_("Done"))))


def act_lang(req):
    lang = req.f("lang")
    if lang not in ("en", "fr"):
        raise ValueError("bad language")
    req.conn.execute("UPDATE accounts SET lang=? WHERE id=?",
                     (lang, req.account["id"]))
    req.conn.commit()
    raise Redirect("/hk/more")


# ----------------------------------------------- manager: set-up page

def page_setup(req):
    acc, conn = req.account, req.conn
    blocks = []
    for kind, title, hint in (
            ("laundry", _("Laundry checklist"),
             _("Tasks the laundry ticks off every day.")),
            ("area", _("Public area zones"),
             _("Lobby, washrooms, corridors: each zone is started and "
               "finished by a housekeeper."))):
        rows = [[esc(t["name"]),
                 "" if t["active"] else '<span class="pill gray">%s</span>'
                 % esc(_("hidden")),
                 _post(acc, "/hk-setup/toggle", _("Hide") if t["active"]
                       else _("Show"), "btn small",
                       {"id": t["id"], "on": "0" if t["active"] else "1"})]
                for t in hk.tasks(conn, acc["hotel_id"], kind, False)]
        blocks.append(card(
            '<p class="sub">%s</p>%s<form method="post" action="/hk-setup/'
            'add" class="mt" style="display:flex;gap:10px;align-items:end">%s'
            '<input type="hidden" name="kind" value="%s">%s<button class="btn'
            ' navy" type="submit">%s</button></form>'
            % (esc(hint), table([_("Name"), "", ""], rows, _("Nothing yet.")),
               csrf_field(acc), kind, field(_("Add"), '<input name="name" '
                                                       'maxlength="80" '
                                                       'required>'),
               esc(_("Add"))), title))
    hotel = conn.execute("SELECT * FROM hotels WHERE id=?",
                         (acc["hotel_id"],)).fetchone()
    if roles_mod.has_cap(acc, "settings.manage"):
        pct = services.inspect_percent(conn, acc["hotel_id"])
        blocks.append(card(
            '<form method="post" action="/hk-setup/rules">%s<div class="grid '
            'grid-3">%s%s%s%s%s%s%s%s</div>%s<button class="btn navy" type='
            '"submit">%s</button></form>'
            % (csrf_field(acc),
               field(_("Rooms checked by a person, %"), '<input type="number"'
                     ' name="inspect" min="0" max="100" value="%d">' % pct,
                     _("100 with a Room Checker; 25 is the rule without "
                       "one.")),
               field(_("Check-in time"), '<input type="time" name="checkin" '
                     'value="%s">' % esc(hotel["checkin_time"])),
               field(_("DND alert after"), '<input type="time" name="dnd" '
                     'value="%s">' % esc(hotel["dnd_cutoff"])),
               field(_("Overtime after, hours a day"), '<input type="number" '
                     'step="0.5" min="0" max="24" name="otd" value="%g">'
                     % hotel["ot_daily_hours"]),
               field(_("Overtime after, hours a week"), '<input type="number"'
                     ' step="0.5" min="0" max="80" name="otw" value="%g">'
                     % hotel["ot_weekly_hours"]),
               field(_("Break reminder after, hours"), '<input type="number" '
                     'step="0.5" min="0" max="12" name="brk" value="%g">'
                     % hotel["break_after_hours"]),
               field(_("Warn managers after no action, min"), '<input type='
                     '"number" min="0" max="600" name="idle" value="%d">'
                     % hotel["idle_alert_minutes"]),
               field(_("Close a forgotten shift after, hours"), '<input type='
                     '"number" step="0.5" min="0" max="12" name="close" '
                     'value="%g">' % hotel["idle_close_hours"],
                     _("Closed at the last action; the manager checks it in "
                       "Timesheets. 0 = never.")),
               "", esc(_("Save"))), _("Rules")))
        blocks.append(card(
            '<form method="post" action="/hk-setup/location"><div class="grid'
            ' grid-3">%s%s%s%s</div><button class="btn navy" type="submit">%s'
            '</button></form>'
            % (csrf_field(acc),
               field(_("Hotel latitude"), '<input name="lat" value="%s" '
                     'placeholder="53.5461">' % ("" if hotel["lat"] is None
                                                 else hotel["lat"])),
               field(_("Hotel longitude"), '<input name="lng" value="%s" '
                     'placeholder="-113.4938">' % ("" if hotel["lng"] is None
                                                   else hotel["lng"])),
               field(_("Allowed distance, m"), '<input type="number" '
                     'name="radius" min="50" max="5000" value="%d">'
                     % hotel["geo_radius_m"],
                     _("Copy the coordinates from a map (long press on the "
                       "hotel).")), esc(_("Save"))),
            _("Location check at Start Shift"),
            _("The GM is alerted when someone starts away from the hotel or "
              "without sharing the location.")))
        blocks.append(card(
            '<p class="sub">%s</p>%s'
            % (esc(_("How housekeepers' hours are counted in their weekly "
                     "timesheet and in payroll.")),
               _post(acc, "/hk-setup/hours",
                     _("Breaks are deducted — change to: breaks are paid")
                     if hotel["hours_minus_breaks"] else
                     _("Breaks are paid — change to: breaks are deducted"),
                     "btn", {"minus": "0" if hotel["hours_minus_breaks"]
                             else "1"})), _("Hours and breaks")))
    people = hk.on_shift(conn, acc["hotel_id"], None)
    blocks.insert(0, card(table(
        [_("Housekeeper"), _("Doing"), _("Status")],
        [[esc(p["full_name"]), esc(_(ACT_LABEL.get(p["activity"], ""))),
          esc(_("On a break") if p["on_break"] else _("Working"))]
         for p in people], _("Nobody is on shift.")), _("On shift now")))
    return req.page(_("Housekeeping"), "".join(blocks))


def act_setup_add(req):
    hk.add_task(req.conn, req.account, req.f("kind"), req.f("name"))
    raise Redirect("/hk-setup", ("ok", _("Saved.")))


def act_setup_toggle(req):
    hk.set_task_active(req.conn, req.account, req.f("id"), req.f("on") == "1")
    raise Redirect("/hk-setup")


def act_setup_rules(req):
    hk.set_rules(req.conn, req.account, inspect=req.f("inspect"),
                 checkin=req.f("checkin"), dnd=req.f("dnd"),
                 otd=req.f("otd"), otw=req.f("otw"), brk=req.f("brk"),
                 idle=req.f("idle"), close=req.f("close"))
    req.audit("hk_rules_saved")
    raise Redirect("/hk-setup", ("ok", _("Saved.")))


def act_setup_location(req):
    hk.set_location(req.conn, req.account, req.f("lat"), req.f("lng"),
                    req.f("radius"))
    req.audit("hotel_location_saved")
    raise Redirect("/hk-setup", ("ok", _("Saved.")))


def act_setup_hours(req):
    hk.set_hours_rule(req.conn, req.account, req.f("minus") == "1")
    raise Redirect("/hk-setup", ("ok", _("Saved.")))


def act_board_priority(req):
    hk.set_priority(req.conn, req.account, req.f("id"), req.f("on") == "1")
    raise Redirect(req.f("back") if (req.f("back") or "").startswith("/")
                   and not req.f("back").startswith("//") else "/rooms")


def page_plans(req):
    """Managers: each housekeeper's list in order -- move up or down,
    hand to someone else, or give back to the system."""
    from . import clock
    acc, conn = req.account, req.conn
    crews, pool = hk.plans(conn, acc)
    today = services.today(conn, acc)
    trainers = {t["trainer_id"]: t["trainee"] or "" for t in
                hk.trainings(conn, acc["hotel_id"], today)}
    trainee_ids = {t["trainee_id"] for t in
                   hk.trainings(conn, acc["hotel_id"], today)}
    crews = [c for c in crews if c[0]["id"] not in trainee_ids]
    people = [(w["id"], w["full_name"]) for w, _q, _f in crews]

    def give(r):
        """Hand a room to someone. A room already in a queue can also go
        back to the system; with nobody on shift there is no one to give
        it to, so the form is replaced by a plain note."""
        opts = "".join('<option value="%d">%s</option>' % (pid, esc(n))
                       for pid, n in people if pid != r["assignee_id"])
        if r["assignee_id"]:
            opts += '<option value="system">%s</option>' % esc(
                _("Back to the system"))
        if not opts:
            return '<span class="sub">%s</span>' % esc(
                _("Nobody on a shift"))
        return ('<form method="post" action="/plans/give" style="display:'
                'inline-flex;gap:4px">%s<input type="hidden" name="id" value='
                '"%d"><select name="to" aria-label="%s" required><option '
                'value="" disabled selected>%s</option>%s</select><button '
                'class="btn small" type="submit">%s</button></form>'
                % (csrf_field(acc), r["id"], esc(_("Give to")),
                   esc(_("Choose a housekeeper")), opts, esc(_("Give"))))

    def help_form(r, owner):
        opts = "".join('<option value="%d">%s</option>' % (pid, esc(n))
                       for pid, n in people if pid != owner)
        if not opts:
            return ""
        return ('<form method="post" action="/plans/help" style="display:'
                'inline-flex;gap:4px">%s<input type="hidden" name="id" value='
                '"%d"><select name="who" aria-label="%s">%s</select><button '
                'class="btn small navy" type="submit">%s</button></form>'
                % (csrf_field(acc), r["id"], esc(_("Send help")), opts,
                   esc(_("Send help"))))

    def flags(r):
        out = []
        helpers = hk.helpers_of(conn, r["id"])
        if helpers:
            out.append(pill(_("helped by %s") % ", ".join(helpers), "blue"))
        if r["priority"]:
            out.append(pill(_("Priority"), "gold"))
        if r["urgent"]:
            out.append(pill(_("Urgent"), "red"))
        if r["not_before"]:
            out.append(pill(_("after %s") % clock.local_hm(
                conn, acc["hotel_id"], r["not_before"]), "amber"))
        if r["dnd"]:
            out.append(pill("DND", "gray"))
        if r["parked"]:
            out.append(pill(_("On hold"), "gray"))
        return " ".join(out)
    cols = []
    for w, queue, done in crews:
        rows = []
        for i, r in enumerate(queue):
            moving = r["status"] == "pending" and not r["paused_at"]
            state = _("cleaning") if r["status"] == "in_progress" and                 not r["paused_at"] else (_("paused") if r["paused_at"]
                                         else "")
            ctl = help_form(r, w["id"])
            if moving:
                ctl = (_post(acc, "/plans/move", "↑", "btn small",
                             {"id": r["id"], "step": "-1"}) +
                       _post(acc, "/plans/move", "↓", "btn small",
                             {"id": r["id"], "step": "1"}) + give(r) + ctl)
            rows.append(
                '<div style="display:flex;gap:8px;align-items:center;'
                'flex-wrap:wrap;padding:8px 0;border-bottom:1px solid '
                '#e7ecf3"><b class="mono" style="min-width:52px">%s</b><span '
                'class="sub" style="min-width:90px">%s %s</span>%s<span '
                'style="margin-left:auto;display:inline-flex;gap:4px;'
                'flex-wrap:wrap">%s</span></div>'
                % (esc(r["number"]), esc(_(KIND.get(r["kind"], ""))),
                   ("· " + esc(state)) if state else "", flags(r), ctl))
        tr = trainers.get(w["id"])
        helping = hk.open_help(conn, {"id": w["id"],
                                      "hotel_id": acc["hotel_id"]})
        cols.append(card(
            (('<div class="sub" style="margin-bottom:6px">%s</div>'
              % pill(_("Trainer · %s") % tr if tr else _("Trainer"),
                     "violet")) if w["id"] in trainers else "") +
            (('<div class="sub" style="margin-bottom:6px">%s</div>'
              % pill(_("helping in room %s") % helping["number"], "blue"))
             if helping else "") +
            ("".join(rows) or '<div class="empty-note">%s</div>'
             % esc(_("No rooms in the queue."))),
            w["full_name"], "%s · %s · %s" % (
                _(ACT_LABEL.get(w["activity"], "")),
                _("On a break") if w["on_break"] else _("Working"),
                _("%d done") % len(done))))
    pool_rows = [[esc(r["number"]), esc(_(KIND.get(r["kind"], ""))),
                  flags(r) or esc(_("waiting for a housekeeper")), give(r)]
                 for r in pool]
    body = ('<div class="grid grid-2">%s</div>' % "".join(cols) if cols else
            card('<div class="empty-note">%s</div>' % esc(
                _("Nobody is on a Rooms shift yet.")))) + card(
        table([_("Room"), _("Type"), _("Why it waits"), ""], pool_rows,
              _("Every room is in somebody's queue.")),
        _("Not in any queue"))
    tr_today = hk.trainings(conn, acc["hotel_id"], today)
    head = ('<div class="card" style="padding:12px 16px;margin-bottom:14px;'
            'display:flex;flex-wrap:wrap;gap:10px;align-items:center"><b>%s'
            '</b><span class="sub">%s</span><span style="flex:1"></span>%s'
            '</div>' % (
                esc(_("Trainers today")), esc(", ".join(
                    "%s → %s" % (t["trainer"], t["trainee"] or "—")
                    for t in tr_today) or _("nobody")),
                '<a class="btn small" href="/training">%s</a>' % esc(
                    _("Assign a trainer")) if roles_mod.has_cap(
                        acc, "training.manage") else ""))
    body = head + body
    return req.page(_("Housekeepers' plans"), body, subtitle=_(
        "The system makes the plan; you can change the order or hand a room "
        "to someone. Changed rooms keep your order."))


def act_rush(req):
    name, number = hk.rush_room(req.conn, req.account, req.f("id"),
                                req.f("who"), req.f("when") == "now")
    raise Redirect(req.h._back_target(req.path), ("ok", (
        _("%s goes to room %s now.") if req.f("when") == "now" else
        _("Room %s is %s's next room.")) % ((name, number)
                                             if req.f("when") == "now"
                                             else (number, name))))


def act_plans_help(req):
    hk.send_help(req.conn, req.account, req.f("id"), req.f("who"))
    raise Redirect(req.h._back_target(req.path),
                   ("ok", _("Help is on the way.")))


def page_training(req):
    from datetime import date, timedelta
    acc, conn = req.account, req.conn
    today = services.today(conn, acc)
    until = (date.fromisoformat(today) + timedelta(days=30)).isoformat()
    staff = conn.execute("SELECT id, full_name, role FROM accounts WHERE "
                         "hotel_id=? AND active=1 ORDER BY full_name",
                         (acc["hotel_id"],)).fetchall()

    def select(name, empty):
        return ('<select name="%s">%s%s</select>'
                % (name, '<option value="">%s</option>' % esc(empty)
                   if empty else "", "".join(
                       '<option value="%d">%s · %s</option>'
                       % (p["id"], esc(p["full_name"]),
                          esc(roles_mod.title(p["role"]))) for p in staff)))
    form = ('<form method="post" action="/training/add"><div class="grid '
            'grid-4">%s%s%s%s%s</div><button class="btn gold" type="submit">'
            '%s</button></form>'
            % (csrf_field(acc),
               field(_("Day"), '<input type="date" name="date" value="%s" '
                     'required>' % esc(today)),
               field(_("Trainer"), select("trainer", "")),
               field(_("New employee (optional)"), select("trainee",
                                                          _("— not set —"))),
               field(_("Note"), '<input name="note" maxlength="200" '
                     'placeholder="%s">' % esc(_("Check-out cleaning, "
                                                 "first week"))),
               esc(_("Assign trainer"))))
    rows = [[esc(t["date"]), esc("%s · %s" % (t["trainer"], roles_mod.title(
        t["trainer_role"]))), esc(t["trainee"] or "—"), esc(t["note"]),
        _post(acc, "/training/delete", _("Remove"), "btn small",
              {"id": t["id"]})]
        for t in hk.trainings(conn, acc["hotel_id"], today, until)]
    return req.page(_("Training"), card(form, _("Assign a trainer"), _(
        "A housekeeper who trains gets a quarter less work that day; the new "
        "person works beside the trainer and gets no rooms of her own.")) +
        card(table([_("Day"), _("Trainer"), _("New employee"), _("Note"), ""],
                   rows, _("No training days planned.")),
             _("Next 30 days")))


def act_training_add(req):
    hk.set_training(req.conn, req.account, req.f("date"), req.f("trainer"),
                    req.f("trainee") or None, req.f("note"))
    raise Redirect("/training", ("ok", _("Saved.")))


def act_training_delete(req):
    hk.delete_training(req.conn, req.account, req.f("id"))
    raise Redirect("/training", ("ok", _("Removed.")))


def act_plans_move(req):
    hk.move_in_queue(req.conn, req.account, req.f("id"), req.f("step"))
    raise Redirect("/plans")


def act_plans_give(req):
    to = req.f("to")
    hk.give_room(req.conn, req.account, req.f("id"),
                 None if to in ("", "system") else to)
    raise Redirect("/plans", ("ok", _("Saved.")))


def act_board_after(req):
    hk.set_clean_after(req.conn, req.account, req.f("id"),
                       (req.f("at") or "").strip())
    raise Redirect(req.f("back") if (req.f("back") or "").startswith("/")
                   and not req.f("back").startswith("//") else "/rooms")


def act_board_park(req):
    hk.set_parked(req.conn, req.account, req.f("id"), req.f("on") == "1")
    raise Redirect(req.f("back") if (req.f("back") or "").startswith("/")
                   and not req.f("back").startswith("//") else "/rooms")


def ticket_photo(req):
    acc, conn = req.account, req.conn
    row = conn.execute("SELECT * FROM ticket_photos WHERE id=? AND "
                       "hotel_id=?", (req.int_param("id"),
                                      acc["hotel_id"])).fetchone()
    if row is None:
        raise LookupError("photo")
    import os
    path = os.path.join(req.h.server.app.storage_dir,
                        os.path.basename(row["stored_name"]))
    if not os.path.isfile(path):
        raise LookupError("missing")
    with open(path, "rb") as fh:
        data = fh.read()
    return Response(data, 200, row["content_type"],
                    {"Content-Disposition": "inline"})


# ------------------------------------------ manager: timesheet fixes

def page_timesheets(req):
    """Correct shifts: close a forgotten End Shift, fix start/end/break.
    Every change needs a reason and is kept in the history."""
    from datetime import date, timedelta
    acc, conn = req.account, req.conn
    today = date.fromisoformat(services.today(conn, acc))
    d_from = req.query.get("from") or (today - timedelta(
        days=today.weekday())).isoformat()
    d_to = req.query.get("to") or today.isoformat()
    d_from, d_to = services._date(d_from), services._date(d_to)
    from . import clock
    rows = []
    long_open = 0
    for s in hk.shifts_for_review(conn, acc, d_from, d_to):
        start = clock.local_hm(conn, acc["hotel_id"], s["started_at"])
        end = clock.local_hm(conn, acc["hotel_id"], s["ended_at"])
        is_open = s["ended_at"] is None
        hours_open = (clock.minutes_between(s["started_at"], hk._now())
                      or 0) / 60.0 if is_open else 0
        if is_open and hours_open >= 10:
            long_open += 1
        state = ""
        if is_open:
            state = '<span class="pill %s">%s</span>' % (
                "red" if hours_open >= 10 else "blue",
                esc(_("open %.0f h") % hours_open))
        if s["auto_closed"] and not s["edits"]:
            state += ' <span class="pill red">%s</span>' % esc(
                _("closed by the system — check"))
        if s["edits"]:
            state += ' <span class="pill gold">%s</span>' % esc(_("corrected"))
        own = s["account_id"] == acc["id"]
        form = "" if own else (
            '<form method="post" action="/timesheets/edit" style="display:'
            'flex;gap:6px;flex-wrap:wrap;align-items:center">%s<input '
            'type="hidden" name="id" value="%d"><input type="time" '
            'name="start" value="%s" required aria-label="%s"><input '
            'type="time" name="end" value="%s" aria-label="%s"><input '
            'type="number" name="break" min="0" max="240" value="%d" '
            'style="width:70px" aria-label="%s"><input name="reason" '
            'required minlength="3" maxlength="200" placeholder="%s" '
            'style="width:170px"><button class="btn small navy" type="submit">'
            '%s</button></form>'
            % (csrf_field(acc), s["id"], esc(start), esc(_("Start")),
               esc(end), esc(_("End")), s["break_minutes"],
               esc(_("Break, min")), esc(_("Reason")),
               esc(_("End shift") if is_open else _("Save"))))
        rows.append([esc(s["date"]), esc(s["full_name"]),
                     esc(roles_mod.title(s["role"])),
                     esc(start), esc(end or "—"), str(s["break_minutes"]),
                     state, form])
    period = ('<form method="get" action="/timesheets" style="display:flex;'
              'gap:10px;align-items:end;flex-wrap:wrap">%s%s<button '
              'class="btn" type="submit">%s</button></form>'
              % (field(_("From"), '<input type="date" name="from" value="%s">'
                       % d_from), field(_("To"), '<input type="date" '
                                        'name="to" value="%s">' % d_to),
                 esc(_("Show"))))
    warn = ('<div class="card card-pad mt" style="border-color:#e2b5b0">'
            '<b>%s</b> %s</div>'
            % (esc(_("Open for more than 10 hours: %d.") % long_open),
               esc(_("Someone probably forgot End Shift. Enter the real end "
                     "time and a reason.")))) if long_open else ""
    hist = table([_("When"), _("Employee"), _("Before"), _("After"),
                  _("Reason"), _("By")],
                 [[esc(clock.local_hm(conn, acc["hotel_id"], e["edited_at"])
                       and e["edited_at"][:10] + " " + clock.local_hm(
                           conn, acc["hotel_id"], e["edited_at"])),
                   esc(e["person"]), esc(e["before"]), esc(e["after"]),
                   esc(e["reason"]), esc(e["editor"])]
                  for e in hk.shift_history(conn, acc)],
                 _("No corrections yet."))
    ot = table([_("Employee"), _("Worked, h"), _("Daily overtime, h"),
                _("Weekly overtime, h")],
               [[esc(n), "%.1f" % t, ('<b style="color:#a8322a">%.1f</b>' % d)
                 if d else "0", ('<b style="color:#a8322a">%.1f</b>' % w)
                 if w else "0"]
                for n, t, d, w in hk.overtime_summary(conn, acc, d_from,
                                                      d_to)],
               _("No shifts."))
    return req.page(_("Timesheets"), card(period) + warn + card(
        ot, _("Hours and overtime"), _("Limits are set in Housekeeping → "
                                       "Rules.")) + card(table(
        [_("Date"), _("Employee"), _("Role"), _("Start"), _("End"),
         _("Break, min"), "", _("Correct")], rows, _("No shifts.")),
        _("Shifts"), _("Open shifts come first. Times are hotel time.")) +
        card(hist, _("Correction history")))


def act_timesheet_edit(req):
    hk.edit_shift(req.conn, req.account, req.f("id"), req.f("start"),
                  req.f("end"), req.f("break") or 0, req.f("reason"))
    req.audit("shift_corrected", target=req.f("id"), detail=req.f("reason"))
    raise Redirect("/timesheets", ("ok", _("Shift corrected.")))


def _touching(fn):
    """Every action in the app counts as activity (idle rules)."""
    def wrapped(req):
        try:
            return fn(req)
        finally:
            try:
                hk.touch(req.conn, req.account)
            except Exception:       # never hide the action's own result
                pass
    wrapped.__name__ = fn.__name__
    return wrapped


def register(app):
    _add = app.add

    def add(method, path, cap, fn):
        if method == P and path.startswith("/hk/") and cap == CAP:
            fn = _touching(fn)
        _add(method, path, cap, fn)
    app.add = add
    try:
        _register(app)
    finally:
        app.add = _add


def _register(app):
    app.add(G, r"/hk/photo/(?P<id>\d+)", CAP, hk_photo)
    app.add(G, "/hk/state", CAP, page_state)
    app.add(G, "/hk/found", CAP, page_found)
    app.add(P, "/hk/found", CAP, act_found)
    app.add(G, "/hk", CAP, page_main)
    app.add(G, "/hk/start", CAP, page_start)
    app.add(P, "/hk/shift/start", CAP, act_shift_start)
    app.add(P, "/hk/shift/end", CAP, act_shift_end)
    app.add(G, "/hk/end", CAP, page_end_blocked)
    app.add(G, "/hk/ended", CAP, page_ended)
    app.add(P, "/hk/room/start", CAP, act_room_start)
    app.add(P, "/hk/room/photos", CAP, act_room_photos)
    app.add(P, "/hk/room/stop", CAP, act_room_stop)
    app.add(P, "/hk/room/dnd", CAP, act_room_dnd)
    app.add(P, "/hk/help/start", CAP, act_help_start)
    app.add(G, "/notifications", "AUTH", page_notifications)
    app.add(P, "/hk/note/read", CAP, act_note_read)
    app.add(P, "/hk/help/done", CAP, act_help_done)
    app.add(P, "/plans/help", "HOTEL:rooms.assign", act_plans_help)
    app.add(P, "/rooms/rush", "HOTEL:rooms.assign", act_rush)
    app.add(G, "/training", "HOTEL:training.manage", page_training)
    app.add(P, "/training/add", "HOTEL:training.manage", act_training_add)
    app.add(P, "/training/delete", "HOTEL:training.manage",
            act_training_delete)
    app.add(P, "/hk/room/guests-in", CAP, act_room_guests_in)
    app.add(G, "/timesheets", "HOTEL:timesheets.edit", page_timesheets)
    app.add(P, "/timesheets/edit", "HOTEL:timesheets.edit", act_timesheet_edit)
    app.add(G, "/hk/problem", CAP, page_problem)
    app.add(P, "/hk/problem", CAP, act_problem)
    app.add(G, "/hk/note", CAP, page_note)
    app.add(P, "/hk/note", CAP, act_note)
    app.add(P, "/hk/help", CAP, act_help)
    app.add(P, "/hk/laundry/toggle", CAP, act_laundry_toggle)
    app.add(P, "/hk/area/start", CAP, act_area_start)
    app.add(P, "/hk/area/done", CAP, act_area_done)
    app.add(G, "/hk/more", CAP, page_more)
    app.add(G, "/hk/plan", CAP, page_plan)
    app.add(G, "/hk/hours", CAP, page_hours)
    app.add(P, "/hk/break/start", CAP, act_break_start)
    app.add(P, "/hk/break/end", CAP, act_break_end)
    app.add(P, "/hk/switch", CAP, act_switch)
    app.add(P, "/hk/lang", CAP, act_lang)
    app.add(G, "/hk-setup", "HOTEL:laundry.manage", page_setup)
    app.add(P, "/hk-setup/add", "HOTEL:laundry.manage", act_setup_add)
    app.add(P, "/hk-setup/toggle", "HOTEL:laundry.manage", act_setup_toggle)
    app.add(P, "/hk-setup/hours", "HOTEL:settings.manage", act_setup_hours)
    app.add(P, "/hk-setup/rules", "HOTEL:settings.manage", act_setup_rules)
    app.add(P, "/hk-setup/location", "HOTEL:settings.manage",
            act_setup_location)
    app.add(P, "/rooms/priority", "HOTEL:rooms.status", act_board_priority)
    app.add(P, "/rooms/park", "HOTEL:rooms.status", act_board_park)
    app.add(P, "/rooms/after", "HOTEL:rooms.status", act_board_after)
    app.add(G, "/plans", "HOTEL:rooms.assign", page_plans)
    app.add(P, "/plans/move", "HOTEL:rooms.assign", act_plans_move)
    app.add(P, "/plans/give", "HOTEL:rooms.assign", act_plans_give)
    app.add(G, r"/tickets/photo/(?P<id>\d+)", "HOTEL:tickets.view",
            ticket_photo)
