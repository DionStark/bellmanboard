"""Our hotels: a short list (search, filters, contract and payment marks)
and one card per hotel with everything about it (owner decision 08.12)."""
import os

from . import clock, hotelinfo, services
from . import roles as roles_mod
from .i18n import _
from .web import (Redirect, Response, card, csrf_field, esc, field, options,
                  pill, table)

G, P = "GET", "POST"


def _hid(req):
    hid = int(req.params["id"])
    if req.conn.execute("SELECT 1 FROM hotels WHERE id=?",
                        (hid,)).fetchone() is None:
        raise LookupError("hotel")
    return hid


def _status_pill(status):
    return pill(_(dict(hotelinfo.STATUSES).get(status, status)),
                hotelinfo.STATUS_COLOR.get(status, "gray"))


def _contract_mark(days):
    if days is None:
        return '<span class="sub">—</span>'
    if days < 0:
        return pill(_("ended %d days ago") % -days, "red")
    if days <= hotelinfo.REMIND_DAYS:
        return pill(_("ends in %d days") % days, "amber")
    return '<span class="sub">%s</span>' % esc(_("%d days left") % days)


def _payment_mark(status):
    if not status:
        return '<span class="sub">—</span>'
    colour = {"paid": "green", "due": "blue", "overdue": "red"}[status]
    return pill(_(dict(hotelinfo.PAYMENT)[status]), colour)


# ------------------------------------------------------------------ list

def page_list(req):
    from .adminpages import _chains_overview, create_hotel_card
    conn, acc = req.conn, req.account
    rows = hotelinfo.overview(conn)
    q = (req.query.get("q") or "").strip().lower()
    f_chain = req.query.get("chain", "")
    f_status = req.query.get("status", "")
    f_city = req.query.get("city", "")
    f_mark = req.query.get("mark", "")
    cities = sorted({r["city"] for r in rows if r["city"]})
    shown = [r for r in rows
             if (not q or q in r["name"].lower() or q in (r["city"] or "")
                 .lower())
             and (not f_chain or (f_chain == "none" and not r["chain_id"])
                  or str(r["chain_id"]) == f_chain)
             and (not f_status or r["status"] == f_status)
             and (not f_city or r["city"] == f_city)
             and (f_mark != "contract" or (r["days_left"] is not None and
                                           r["days_left"] <=
                                           hotelinfo.REMIND_DAYS))
             and (f_mark != "debt" or r["payment"] == "overdue")]
    chains = services.list_chains(conn, acc)
    filters = (
        '<form method="get" action="/admin/hotels" class="filters" style="'
        'display:flex;gap:10px;align-items:end;flex-wrap:wrap">%s%s%s%s%s'
        '<button class="btn navy" type="submit">%s</button>%s</form>' % (
            field(_("Search"), '<input name="q" value="%s" placeholder="%s">'
                  % (esc(req.query.get("q", "")), esc(_("hotel or city")))),
            field(_("Chain"), '<select name="chain">%s</select>' % options(
                [("none", _("Independent hotels"))] +
                [(str(c["id"]), c["name"]) for c in chains], f_chain,
                blank=_("All"))),
            field(_("Status"), '<select name="status">%s</select>' % options(
                [(k, _(v)) for k, v in hotelinfo.STATUSES], f_status,
                blank=_("All"))),
            field(_("City"), '<select name="city">%s</select>' % options(
                [(c, c) for c in cities], f_city, blank=_("All"))),
            field(_("Show"), '<select name="mark">%s</select>' % options(
                [("contract", _("Contract ends within 60 days")),
                 ("debt", _("Payment overdue"))], f_mark,
                blank=_("All hotels"))),
            esc(_("Find")),
            ' <a class="btn" href="/admin/hotels">%s</a>' % esc(_("Reset"))
            if req.query else ""))
    trs = [[
        '<a href="/admin/hotels/%d"><b>%s</b></a>' % (r["id"],
                                                      esc(r["name"])),
        esc(r["chain"] or _("Independent")), esc(r["city"] or "—"),
        _status_pill(r["status"]), _contract_mark(r["days_left"]),
        _payment_mark(r["payment"]), str(r["rooms"]),
        ('<a class="btn small" href="/admin/hotels/%d">%s</a>'
         % (r["id"], esc(_("Open"))))] for r in shown]
    listing = card(filters + '<div class="mt"></div>' + table(
        [_("Hotel"), _("Chain"), _("City"), _("Status"), _("Contract"),
         _("Payment"), _("Rooms"), ""], trs,
        _("No hotel matches.") if rows else _("No hotels yet.")),
        _("Hotels"), _("%d of %d") % (len(shown), len(rows)))
    return req.page(_("Our hotels"), listing +
                    _chains_overview(req, chains,
                                     services.list_hotels(conn, acc)) +
                    create_hotel_card(req), active="/admin/hotels")


# ------------------------------------------------------------------ card

def _contacts_block(req, hid):
    conn, acc = req.conn, req.account
    have = hotelinfo.contacts(conn, hid)
    gms = conn.execute("SELECT full_name, email, phone FROM accounts WHERE "
                       "hotel_id=? AND role='GM' AND active=1",
                       (hid,)).fetchall()
    gm_line = "; ".join("%s · %s%s" % (g["full_name"], g["email"] or "—",
                                        (" · " + g["phone"]) if g["phone"]
                                        else "") for g in gms) or \
        _("not invited yet")
    forms = []
    for kind, label in hotelinfo.CONTACT_KINDS:
        c = have.get(kind)
        v = (lambda k: esc(c[k]) if c else "")
        forms.append(
            '<form method="post" action="/admin/hotels/%d/contact" '
            'class="contact-row">%s<input type="hidden" name="kind" '
            'value="%s"><div class="ct-label">%s</div>%s%s%s%s<button '
            'class="btn small" type="submit">%s</button></form>' % (
                hid, csrf_field(acc), kind, esc(_(label)),
                field(_("Name"), '<input name="name" value="%s">' % v("name")),
                field(_("Phone"), '<input name="phone" type="tel" value="%s">'
                      % v("phone")),
                field(_("E-mail"), '<input name="email" type="email" '
                      'value="%s">' % v("email")),
                field(_("Best way to reach"), '<select name="preferred">%s'
                      '</select>' % options(
                          [(k, _(t)) for k, t in hotelinfo.PREFERRED],
                          c["preferred"] if c else "", blank="—")),
                esc(_("Save"))))
    return card('<div class="contact-row gm"><div class="ct-label">%s</div>'
                '<div>%s <span class="sub">(%s)</span></div></div>%s' % (
                    esc(_("General Manager")), esc(gm_line),
                    esc(_("from the GM's account")), "".join(forms)),
                _("Contacts"))


def _billing_block(req, hid, prof):
    acc = req.account
    v = (lambda k: esc(prof[k] if prof[k] is not None else ""))
    return card(
        '<form method="post" action="/admin/hotels/%d/profile">%s<input '
        'type="hidden" name="part" value="billing"><div class="grid grid-2">'
        '%s%s%s%s</div><div class="grid grid-4">%s%s%s%s</div>%s<button '
        'class="btn navy" type="submit">%s</button></form>' % (
            hid, csrf_field(acc),
            field(_("Legal name"), '<input name="legal_name" value="%s">'
                  % v("legal_name")),
            field(_("Tax number"), '<input name="tax_id" value="%s">'
                  % v("tax_id")),
            field(_("Hotel address"), '<input name="address" value="%s">'
                  % v("address")),
            field(_("Billing address"), '<input name="billing_address" '
                  'value="%s">' % v("billing_address")),
            field(_("City"), '<input name="city" value="%s">' % v("city")),
            field(_("Tariff"), '<input name="tariff_amount" inputmode='
                  '"decimal" value="%s">' % (
                      ("%g" % prof["tariff_amount"])
                      if prof["tariff_amount"] is not None else "")),
            field(_("Per"), '<select name="tariff_unit">%s</select>' % options(
                [(k, _(t)) for k, t in hotelinfo.TARIFF_UNITS],
                prof["tariff_unit"])),
            field(_("Currency"), '<select name="currency">%s</select>'
                  % options([(c, c) for c in hotelinfo.CURRENCIES],
                            prof["currency"])),
            '<div class="grid grid-2">%s%s</div>' % (
                field(_("Payment"), '<select name="payment_status">%s'
                      '</select>' % options(
                          [(k, _(t)) for k, t in hotelinfo.PAYMENT],
                          prof["payment_status"], blank="—")),
                field(_("Payment note"), '<input name="payment_note" '
                      'value="%s">' % v("payment_note"))),
            esc(_("Save"))), _("Legal entity and payment"))


def _contract_block(req, hid, prof):
    acc = req.account
    v = (lambda k: esc(prof[k] or ""))
    days = hotelinfo.days_left(prof)
    file_line = ('<a class="btn small" href="/admin/hotels/%d/contract.pdf">'
                 '%s</a>' % (hid, esc(_("Open the contract (PDF)")))
                 if prof["contract_file"] else
                 '<span class="sub">%s</span>' % esc(_("no file yet")))
    return card(
        '<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap'
        '">%s %s</div><form method="post" action="/admin/hotels/%d/profile" '
        'class="mt">%s<input type="hidden" name="part" value="contract">'
        '<div class="grid grid-4">%s%s%s%s</div>%s<button class="btn navy" '
        'type="submit">%s</button></form><form method="post" action="/admin/'
        'hotels/%d/contract" enctype="multipart/form-data" class="mt" style='
        '"display:flex;gap:10px;align-items:end;flex-wrap:wrap">%s%s<button '
        'class="btn" type="submit">%s</button></form><p class="sub mt">%s'
        '</p>' % (
            _contract_mark(days), file_line, hid, csrf_field(acc),
            field(_("Contract number"), '<input name="contract_no" value="%s"'
                  '>' % v("contract_no")),
            field(_("Starts"), '<input type="date" name="contract_start" '
                  'value="%s">' % v("contract_start")),
            field(_("Ends"), '<input type="date" name="contract_end" '
                  'value="%s">' % v("contract_end")),
            field(_("Renews by itself"), '<select name="auto_renew">%s'
                  '</select>' % options([("1", _("Yes")), ("0", _("No"))],
                                        "1" if prof["auto_renew"] else "0")),
            field(_("Special terms"), '<textarea name="contract_terms" '
                  'rows="3">%s</textarea>' % v("contract_terms")),
            esc(_("Save")), hid, csrf_field(acc),
            field(_("Contract file (PDF)"), '<input type="file" name="file" '
                  'accept="application/pdf,.pdf" required>'),
            esc(_("Upload")),
            esc(_("%d days before the end the owner gets an e-mail.")
                % hotelinfo.REMIND_DAYS)), _("Contract"))


def _status_block(req, hid, prof):
    acc = req.account
    log = table([_("When"), _("Status"), _("By"), _("Note")], [
        [esc(r["at"][:16].replace("T", " ")), _status_pill(r["status"]),
         esc(r["full_name"] or "—"), esc(r["note"] or "")]
        for r in hotelinfo.status_log(req.conn, hid)],
        _("No changes yet."))
    return card(
        '<div style="display:flex;gap:10px;align-items:center">%s</div>'
        '<form method="post" action="/admin/hotels/%d/status" class="mt" '
        'style="display:flex;gap:10px;align-items:end;flex-wrap:wrap">%s%s%s'
        '<button class="btn navy" type="submit">%s</button></form>'
        '<div class="mt">%s</div>' % (
            _status_pill(prof["status"]), hid, csrf_field(acc),
            field(_("New status"), '<select name="status">%s</select>'
                  % options([(k, _(t)) for k, t in hotelinfo.STATUSES],
                            prof["status"])),
            field(_("Why (optional)"), '<input name="note" maxlength="300">'),
            esc(_("Change status")), log), _("Status"))


def _checklist_block(req, hid, prof):
    acc = req.account
    items = hotelinfo.checklist(req.conn, hid)
    done = sum(1 for _l, ok, _h in items if ok)
    rows = "".join(
        '<li class="%s"><span class="tick">%s</span> %s <span class="sub">'
        '%s</span></li>' % ("done" if ok else "", "✓" if ok else "○",
                            esc(_(label)), "" if ok else "· " + esc(_(how)))
        for label, ok, how in items)
    train = ('<form method="post" action="/admin/hotels/%d/profile" '
             'class="mt">%s<input type="hidden" name="part" value="training">'
             '<input type="hidden" name="training_done" value="%s"><button '
             'class="btn small" type="submit">%s</button></form>' % (
                 hid, csrf_field(acc), "0" if prof["training_done"] else "1",
                 esc(_("Mark training as not done") if prof["training_done"]
                     else _("Mark staff as trained"))))
    return card('<ul class="checklist">%s</ul>%s' % (rows, train),
                _("Connection checklist"), _("%d of %d done") % (
                    done, len(items)))


def _passport_block(req, hid):
    conn = req.conn
    pp = hotelinfo.passport(conn, hid)
    live = hotelinfo.live_numbers(conn, hid)
    h = pp["hotel"]
    pms = pp["pms"]
    pms_text = _("not connected") if pms is None or not pms["active"] else \
        "%s · %s · %s" % (pms["system"], pms["last_status"] or "—",
                          (pms["last_sync_at"][:16].replace("T", " ")
                           or _("never")))
    integ = ", ".join(n for n, col in (("API", "api_enabled"),
                                       ("Webhooks", "webhooks_enabled"),
                                       ("SSO", "sso_enabled")) if h[col]) \
        or _("none")
    check = live["check"]
    kpis = [
        (_("Active people, 7 days"), live["active_7d"],
         _("of %d accounts") % live["people"]),
        (_("Last activity"), (clock.local_hm(conn, hid, live["last_seen"])
                              + " " + live["last_seen"][:10])
         if live["last_seen"] else "—", ""),
        (_("Program errors, 7 days"), live["errors_7d"], ""),
        (_("Open repair tickets"), live["tickets_open"], ""),
    ]
    kpi_html = "".join(
        '<div class="card kpi"><div class="k-label">%s</div><div class='
        '"k-value">%s</div><div class="k-note">%s</div></div>' % (
            esc(a), esc(b), esc(c)) for a, b, c in kpis)
    rows = [
        [esc(_("PMS")), esc(pms_text)],
        [esc(_("Rooms")), esc(_("Rooms: %d · floors: %d · out of order: %d")
                              % (pp["rooms"], pp["floors"], pp["ooo"]))],
        [esc(_("Time zone")), esc(h["timezone"])],
        [esc(_("Roles")), esc(", ".join(roles_mod.title(r)
                                        for r in pp["roles"]))],
        [esc(_("Integrations")), esc(integ)],
        [esc(_("Housekeeper app languages")), "English, Français"],
        [esc(_("Last hotel check")),
         ('<a href="/operator/hotel-checks/%d">%s</a>' % (
             check["id"], esc(check["finished_at"][:16].replace("T", " ")
                              + " · " + _({"ok": "OK", "warn": "Attention",
                                           "bad": "Problem"}[check["level"]])
                              ))) if check else esc(_("not checked yet"))],
    ]
    return ('<div class="grid grid-4 mt">%s</div>' % kpi_html +
            card(table([_("What"), _("State")], rows),
                 _("Technical passport")))


def _notes_block(req, hid):
    acc = req.account
    items = "".join(
        '<div class="note-item"><div class="sub">%s · %s</div><div>%s</div>'
        '</div>' % (esc(n["at"][:16].replace("T", " ")),
                    esc(n["full_name"] or "—"), esc(n["text"]))
        for n in hotelinfo.notes(req.conn, hid)) or \
        '<div class="empty-note">%s</div>' % esc(_("No notes yet."))
    return card(
        '<form method="post" action="/admin/hotels/%d/note">%s%s<button '
        'class="btn navy" type="submit">%s</button></form><div class="mt">%s'
        '</div>' % (hid, csrf_field(acc), field(
            _("New note"), '<textarea name="text" rows="3" maxlength="2000" '
            'required placeholder="%s"></textarea>' % esc(
                _("Who called, what was agreed")))
            , esc(_("Add note")), items), _("Notes"))


def page_card(req):
    from .adminpages import hotel_settings_html
    conn, acc = req.conn, req.account
    hid = _hid(req)
    h = conn.execute("SELECT h.*, c.name AS chain FROM hotels h LEFT JOIN "
                     "chains c ON c.id=h.chain_id WHERE h.id=?",
                     (hid,)).fetchone()
    prof = hotelinfo.profile(conn, hid)
    chains = services.list_chains(conn, acc)
    nav = ('<nav class="subtabs card-anchors"><a href="#status">%s</a><a '
           'href="#contacts">%s</a><a href="#billing">%s</a><a href="#'
           'contract">%s</a><a href="#passport">%s</a><a href="#notes">%s</a>'
           '<a href="#settings">%s</a><span class="spacer"></span><a class="'
           'btn small" href="/admin/hotels">%s</a></nav>' % (
               esc(_("Status")), esc(_("Contacts")), esc(_("Payment")),
               esc(_("Contract")), esc(_("Passport")), esc(_("Notes")),
               esc(_("Settings")), esc(_("All hotels"))))
    body = (
        nav +
        '<div id="status" class="grid grid-2">%s%s</div>' % (
            _status_block(req, hid, prof), _checklist_block(req, hid, prof))
        + '<div id="contacts">%s</div>' % _contacts_block(req, hid)
        + '<div id="billing">%s</div>' % _billing_block(req, hid, prof)
        + '<div id="contract">%s</div>' % _contract_block(req, hid, prof)
        + '<div id="passport">%s</div>' % _passport_block(req, hid)
        + '<div id="notes">%s</div>' % _notes_block(req, hid)
        + '<div id="settings">%s</div>' % card(
            hotel_settings_html(req, h, chains), _("Settings"))
        + _twofa_block(req, hid))
    sub = " · ".join(x for x in (
        h["chain"] or _("Independent hotel"), prof["city"],
        _(dict(hotelinfo.STATUSES).get(prof["status"], "")),
        _("connected %s") % h["created_at"][:10]) if x)
    return req.page(h["name"], body, active="/admin/hotels", subtitle=sub)


def _twofa_block(req, hid):
    """Owner: reset the two-factor sign-in of a hotel account (the GM
    lost the phone, or the authenticator is on somebody else's)."""
    from .web import post_button
    rows = req.conn.execute(
        "SELECT id, full_name, role, email FROM accounts WHERE hotel_id=? "
        "AND totp_enabled=1 ORDER BY role, full_name", (hid,)).fetchall()
    trs = [[esc(r["full_name"]), esc(roles_mod.title(r["role"])),
            esc(r["email"] or ""),
            post_button(req.account, "/admin/hotels/%d/reset-2fa" % hid,
                        {"account": r["id"]}, _("Reset two-factor"))]
           for r in rows]
    return '<div id="twofa">%s</div>' % card(
        table([_("Name"), _("Role"), _("Sign-in"), ""], trs,
              _("Nobody in this hotel has two-factor sign-in on.")),
        _("Two-factor sign-in"),
        _("After a reset the person signs in with the password and adds a "
          "new key to an authenticator on their own phone."))


def act_reset_2fa(req):
    from . import auth
    hid = _hid(req)
    row = req.conn.execute("SELECT id, full_name FROM accounts WHERE id=? "
                           "AND hotel_id=?", (int(req.f("account") or 0),
                                              hid)).fetchone()
    if row is None:
        raise LookupError("not found")
    auth.reset_2fa(req.conn, row["id"])
    req.audit("2fa_reset", target=str(row["id"]))
    raise Redirect("/admin/hotels/%d" % hid, (
        "ok", _("Two-factor reset for %s.") % row["full_name"]))


# --------------------------------------------------------------- actions

def act_profile(req):
    hid = _hid(req)
    part = req.f("part")
    keys = {"billing": ("legal_name", "tax_id", "address", "billing_address",
                        "city", "tariff_amount", "tariff_unit", "currency",
                        "payment_status", "payment_note"),
            "contract": ("contract_no", "contract_start", "contract_end",
                         "auto_renew", "contract_terms"),
            "training": ("training_done",)}.get(part, ())
    hotelinfo.save_profile(req.conn, req.account, hid,
                           {k: req.f(k) for k in keys})
    req.audit("hotel_card_saved", target=hid, detail=part)
    raise Redirect("/admin/hotels/%d#%s" % (hid, {"training": "status"}.get(
        part, part)), ("ok", _("Saved.")))


def act_contact(req):
    hid = _hid(req)
    hotelinfo.save_contact(req.conn, req.account, hid, req.f("kind"),
                           req.f("name"), req.f("phone"), req.f("email"),
                           req.f("preferred"))
    req.audit("hotel_contact_saved", target=hid, detail=req.f("kind"))
    raise Redirect("/admin/hotels/%d#contacts" % hid, ("ok", _("Saved.")))


def act_status(req):
    hid = _hid(req)
    hotelinfo.set_status(req.conn, req.account, hid, req.f("status"),
                         req.f("note"))
    req.audit("hotel_status", target=hid, detail=req.f("status"))
    raise Redirect("/admin/hotels/%d#status" % hid, ("ok", _("Saved.")))


def act_note(req):
    hid = _hid(req)
    hotelinfo.add_note(req.conn, req.account, hid, req.f("text"))
    raise Redirect("/admin/hotels/%d#notes" % hid)


def act_contract_file(req):
    hid = _hid(req)
    services.require_cap(req.account, "hotels.manage")
    stored, _ctype = req.save_upload("file", kind="pdf")
    if not stored:
        raise ValueError("choose a PDF file")
    hotelinfo.set_contract_file(req.conn, req.account, hid, stored,
                                req.h.server.app.storage_dir)
    req.audit("hotel_contract_file", target=hid)
    raise Redirect("/admin/hotels/%d#contract" % hid,
                   ("ok", _("Contract file saved.")))


def contract_file(req):
    hid = _hid(req)
    prof = hotelinfo.profile(req.conn, hid)
    if not prof["contract_file"]:
        raise LookupError("no file")
    path = os.path.join(req.h.server.app.storage_dir,
                        os.path.basename(prof["contract_file"]))
    if not os.path.isfile(path):
        raise LookupError("missing")
    with open(path, "rb") as fh:
        data = fh.read()
    return Response(data, 200, "application/pdf",
                    {"Content-Disposition": 'inline; filename="contract-%d.'
                     'pdf"' % hid})


def register(app):
    cap = "hotels.manage"
    app.add(G, r"/admin/hotels/(?P<id>\d+)", cap, page_card)
    app.add(P, r"/admin/hotels/(?P<id>\d+)/profile", cap, act_profile)
    app.add(P, r"/admin/hotels/(?P<id>\d+)/contact", cap, act_contact)
    app.add(P, r"/admin/hotels/(?P<id>\d+)/status", cap, act_status)
    app.add(P, r"/admin/hotels/(?P<id>\d+)/note", cap, act_note)
    app.add(P, r"/admin/hotels/(?P<id>\d+)/reset-2fa", cap, act_reset_2fa)
    app.add(P, r"/admin/hotels/(?P<id>\d+)/contract", cap, act_contract_file)
    app.add(G, r"/admin/hotels/(?P<id>\d+)/contract\.pdf", cap,
            contract_file)
