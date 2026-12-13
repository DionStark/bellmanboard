"""Staff access cards (owner, 12.12): every person gets her own one-time
QR code -- from the GM's phone or printed from the panel -- scans it,
chooses her own password and is signed in to the app of her role.
Nobody reads a password out loud or sends one in a message.

One helper for both the phone (/m/staff) and the panel (/staff), so the
two can never drift apart: who may make a card, how long it lives, what
its link is."""
from urllib.parse import quote

from . import auth, clock, services
from . import roles as roles_mod
from .i18n import _


def make(req, person_id):
    """A fresh card for one person of the manager's own hotel: cancels
    every earlier card of hers.  Returns a dict for the page."""
    acc, conn = req.account, req.conn
    services.require_cap(acc, "staff.manage")
    person = services._person(conn, acc, int(person_id))
    if not person["active"]:
        raise ValueError(_("This person is blocked. Activate first."))
    token, expires = auth.create_invite(conn, person["id"])
    auth.audit(conn, acc, "staff_invite", target=str(person["id"]),
               ip=req.ip)
    base = req.h.server.app.public_origin or (
        "https://" + req.h.headers.get("Host", "localhost"))
    url = "%s/welcome?t=%s" % (base, token)
    hotel = conn.execute("SELECT name FROM hotels WHERE id=?",
                         (acc["hotel_id"],)).fetchone()
    hotel_name = hotel["name"] if hotel else ""
    message = _("%s, your BellmanBoard access for %s: open this link and "
                "choose your password (one use, 7 days): %s") % (
        person["full_name"], hotel_name, url)
    return {
        "person": person, "url": url, "hotel": hotel_name,
        "role": roles_mod.title(person["role"]),
        "login": person["username"] or person["email"] or "",
        "until": clock.human(conn, acc["hotel_id"], expires),
        "sms": "sms:%s?&body=%s" % (quote(person["phone"] or ""),
                                    quote(message)),
        "whatsapp": "https://wa.me/%s?text=%s" % (
            "".join(ch for ch in (person["phone"] or "") if ch.isdigit()),
            quote(message)),
        "mail": "mailto:%s?subject=%s&body=%s" % (
            quote(person["email"] or ""), quote(_("Your BellmanBoard access")),
            quote(message)) if person["email"] else "",
    }
