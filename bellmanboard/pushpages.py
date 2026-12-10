"""Web Push endpoints and the small piece of interface around them.

The owner's rule (10.12): ask once, on the first entry on a device;
after that, only the person's own switch in Account/Profile.  The
browser side is ``assets/push.js``; this module only hands out the
VAPID public key, stores or removes this account's device, and tells
a woken service worker what the signed-in person's newest unread
notification says.
"""
import json

from . import services, webpush
from .i18n import _
from .web import Response, csrf_token, esc

G, P = "GET", "POST"


def _attrs(account):
    words = {
        "on": _("On for this device."),
        "off": _("Off for this device."),
        "blocked": _("Blocked in this browser. Allow notifications for "
                      "BellmanBoard in the browser settings first."),
        "unsupported": _("This browser cannot receive push "
                          "notifications."),
        "ios": _("On an iPhone, add BellmanBoard to the Home Screen "
                  "first (Share → Add to Home Screen), then open it "
                  "from there."),
        "turn-on": _("Turn on"),
        "turn-off": _("Turn off"),
        "working": _("One moment…"),
        "failed": _("It did not work. Check the connection and try "
                     "again."),
    }
    return (' data-account="%d" data-csrf="%s"%s'
            % (account["id"], esc(csrf_token(account)),
               "".join(' data-t-%s="%s"' % (k, esc(v))
                       for k, v in words.items())))


def first_card(account, desktop=False):
    """Hidden until push.js knows this device has never been asked.
    The phone shells and a hotel account's own desktop landing show
    the same card with the same asked flag per account; only the
    panel's own classes and the word for the device differ.  Where
    PushManager does not exist (an iPhone Safari tab) push.js keeps
    it hidden, so there is never a dead button."""
    if not account or not account.get("hotel_id"):
        return ""
    text = (_("Urgent rooms, repairs and requests will reach this "
              "device even when BellmanBoard is closed. We ask only "
              "this once; later it is in your account settings.")
            if desktop else
            _("Urgent rooms, repairs and requests will reach this "
              "phone even when BellmanBoard is closed. We ask only "
              "this once; later it is in your account settings."))
    return (
        '<section id="bb-push-first" class="%s" hidden%s>'
        '<b style="display:block;font-size:18px;margin-bottom:6px">%s</b>'
        '<p class="muted" style="margin:0 0 12px">%s</p>'
        '<div%s><button class="btn gold" type="button" '
        'data-push-enable>%s</button><button class="btn" type="button" '
        'data-push-later>%s</button></div></section>'
        % ("card card-pad mt" if desktop else "card pad",
           _attrs(account), esc(_("Turn on notifications?")), esc(text),
           ' style="display:flex;gap:10px;flex-wrap:wrap"' if desktop
           else ' class="two"',
           esc(_("Turn on")), esc(_("Not now"))))


def settings(account):
    if not account or not account.get("hotel_id"):
        return ""
    return (
        '<div id="bb-push-settings"%s><p class="muted" '
        'data-push-status style="margin:0 0 12px">%s</p>'
        '<button class="btn navy" type="button" data-push-toggle '
        'disabled>%s</button></div>'
        % (_attrs(account), esc(_("One moment…")), esc(_("Turn on"))))


def _json(body, status=200):
    return Response(json.dumps(body), status, "application/json",
                    {"Cache-Control": "no-store"})


def page_config(req):
    if not req.account.get("hotel_id"):
        return _json({"publicKey": ""})
    return _json({"publicKey": webpush.public_key(req.conn)})


def act_subscribe(req):
    try:
        webpush.subscribe(req.conn, req.account, req.f("endpoint"),
                          req.f("p256dh"), req.f("auth"))
    except (ValueError, PermissionError) as exc:
        return _json({"ok": False, "error": str(exc)}, 400)
    return _json({"ok": True})


def act_unsubscribe(req):
    return _json({"ok": webpush.unsubscribe(req.conn, req.account,
                                            req.f("endpoint"))})


def page_alert(req):
    """What an empty push was about.  Only the signed-in person's own
    newest unread line; the push service never saw it."""
    rows = services.unread_notifications(req.conn, req.account) \
        if req.account.get("hotel_id") else []
    if not rows:
        return _json({"notification": None,
                      "generic": _("You have a new notification.")})
    row = rows[0]
    link = row["link"] or "/"
    if not link.startswith("/") or link.startswith("//"):
        link = "/"
    return _json({"notification": {
        "id": row["id"], "text": row["text"], "link": link, "tag": "bb",
        "unread": len(rows)}})


def register(app):
    app.add(G, "/push/config", "AUTH", page_config)
    app.add(P, "/push/subscribe", "AUTH", act_subscribe)
    app.add(P, "/push/unsubscribe", "AUTH", act_unsubscribe)
    app.add(G, "/push/alert", "AUTH", page_alert)
