"""Sign-in, profile, staff, settings, room stock, platform administration,
the Operator console and the read-only API."""
import re
import json
import secrets
import os
import urllib.parse

from . import (auth, clock, integrations, mailer, opsconsole, pms,
               pushpages, services)
from . import hotelcheck, hotelinfo, invites, qr, xlsxio
from . import roles as roles_mod
from .i18n import _
from .web import (Redirect, Response, auth_card, back_button, card,
                  csrf_field, esc,
                  bare_page, field, home_for, options, pill, post_button,
                  table, SESSION_COOKIE)

TIMEZONES = ["America/Vancouver", "America/Edmonton", "America/Regina",
             "America/Winnipeg", "America/Toronto", "America/Halifax",
             "America/St_Johns", "America/Los_Angeles", "America/Denver",
             "America/Chicago", "America/New_York", "Europe/London",
             "Europe/Paris", "UTC"]


# ------------------------------------------------------------- sign-in

def _lang_links():
    return ('<div class="sub mt"><a href="?lang=en">English</a> · '
            '<a href="?lang=fr">Français</a></div>')


def page_login(req):
    if req.account:
        # Through / exactly as a fresh sign-in and the BB logo do, so
        # the device decides the landing page in one place.
        raise Redirect("/")
    error = _("Wrong login or password, or the account is not active.") \
        if req.query.get("error") else None
    note = req.query.get("ok")
    sso_hotels = req.conn.execute(
        "SELECT h.id, h.name FROM hotels h JOIN sso_configs c ON "
        "c.hotel_id=h.id WHERE h.sso_enabled=1 AND c.active=1").fetchall()
    sso = "".join('<a class="btn wide mt" href="/sso/start?hotel=%d">%s %s'
                  '</a>' % (h["id"], esc(_("Company sign-in:")),
                            esc(h["name"])) for h in sso_hotels)
    inner = ('<form method="post" action="/login">%s%s<button class="btn '
             'gold wide" type="submit">%s</button></form>%s<div class="sub '
             'mt"><a href="/forgot">%s</a></div>%s'
             % (field(_("E-mail or login"), '<input name="email" '
                      'autocomplete="username" autocapitalize="none" '
                      'spellcheck="false" required>'),
                field(_("Password"), '<input name="password" type="password"'
                      ' autocomplete="current-password" required>'),
                esc(_("Sign in")), sso, esc(_("Forgot your password?")),
                _lang_links()))
    return auth_card(_("Sign in"), inner, error, note)


def _start_session(req, account):
    token = auth.create_session(req.conn, account["id"], req.ip)
    auth.audit(req.conn, account, "login", ip=req.ip)
    app = req.h.server.app
    raise Redirect("/", cookies=[app.cookie(SESSION_COOKIE, token)])


def act_login(req):
    email = req.f("email")
    account = auth.authenticate(req.conn, email, req.f("password"), req.ip)
    if account is None:
        auth.audit(req.conn, None, "login_failed", target=email[:120],
                   ip=req.ip)
        raise Redirect("/login?error=1")
    # owner, 09.12: no two-factor sign-in -- login and password only
    _start_session(req, account)


def act_logout(req):
    token = req.h._cookie(SESSION_COOKIE)
    if req.account:
        auth.audit(req.conn, req.account, "logout", ip=req.ip)
    auth.destroy_session(req.conn, token)
    raise Redirect("/login", cookies=[
        req.h.server.app.cookie(SESSION_COOKIE, "", 0)])


def page_forgot(req):
    note = _("If the address belongs to an account, a reset link was "
             "sent.") if req.query.get("sent") else None
    inner = back_button("/login") + (
        '<form method="post" action="/forgot">%s<button class="btn navy '
        'wide" type="submit">%s</button></form>'
        % (field(_("Email"), '<input name="email" type="email" required>'),
           esc(_("Send reset link"))))
    return auth_card(_("Reset your password"), inner, note=note)


def act_forgot(req):
    token = None
    key = "forgot:" + req.ip
    if not auth.is_locked(req.conn, "", req.ip) and \
            not _forgot_locked(req.conn, key):
        auth._record_failure(req.conn, key, 10)
        token = auth.create_password_reset(req.conn, req.f("email"))
        if token:
            base = req.h.server.app.public_origin or (
                "http://" + req.h.headers.get("Host", "localhost"))
            mailer.queue(
                req.conn, req.f("email"), "BellmanBoard password reset",
                "Open this link within one hour to choose a new password:\n"
                "%s/reset?token=%s\nIf you did not ask for it, ignore this "
                "message." % (base, token), kind="reset")
        req.conn.commit()
        if token:
            mailer.kick(req.h.server.app.db_path)
    raise Redirect("/forgot?sent=1")


def _forgot_locked(conn, key):
    row = conn.execute("SELECT locked_until FROM login_attempts WHERE key=?",
                       (key,)).fetchone()
    return bool(row and row["locked_until"] and
                row["locked_until"] > clock.iso())


def page_reset(req):
    token = req.query.get("token", "")[:100]
    error = req.query.get("err")
    inner = back_button("/login") + (
        '<form method="post" action="/reset">%s<input type="hidden" '
             'name="token" value="%s">%s<button class="btn gold wide" '
             'type="submit">%s</button></form>'
             % ("", esc(token), field(_("New password"),
                                      '<input type="password" name="password'
                                      '" autocomplete="new-password" '
                                      'minlength="10" required>',
                                      _("At least 10 characters.")),
                esc(_("Save password"))))
    return auth_card(_("Choose a new password"), inner, error)


def act_reset(req):
    token = req.f("token")
    try:
        account_id = auth.consume_password_reset(req.conn, token,
                                                 req.f("password"))
    except (PermissionError, ValueError) as exc:
        raise Redirect("/reset?token=%s&err=%s" % (
            urllib.parse.quote(token), urllib.parse.quote(str(exc))))
    row = req.conn.execute("SELECT * FROM accounts WHERE id=?",
                           (account_id,)).fetchone()
    auth.audit(req.conn, row, "password_reset", ip=req.ip)
    raise Redirect("/login?ok=" + urllib.parse.quote(
        _("Password changed. Sign in with the new password.")))


def act_sso_start(req):
    try:
        hotel_id = int(req.query.get("hotel", "0"))
    except ValueError:
        raise LookupError("not found")
    url = integrations.sso_start(req.conn, hotel_id, _sso_redirect(req))
    raise _ExternalRedirect(url)


class _ExternalRedirect(Exception):
    def __init__(self, url):
        super().__init__(url)
        self.url = url


def _sso_redirect(req):
    base = req.h.server.app.public_origin or (
        "http://" + req.h.headers.get("Host", "localhost"))
    return base + "/sso/callback"


def sso_start_raw(req):
    try:
        act_sso_start(req)
    except _ExternalRedirect as r:
        req.h._send("", 303, headers={"Location": r.url})
    except PermissionError:
        req.h._redirect("/login?error=1")


def sso_callback(req):
    try:
        account = integrations.sso_finish(req.conn, req.query.get("state"),
                                          req.query.get("code"),
                                          _sso_redirect(req))
    except (PermissionError, ValueError, OSError) as exc:
        auth.audit(req.conn, None, "sso_failed", detail=str(exc)[:200],
                   ip=req.ip)
        raise Redirect("/login?error=1")
    _start_session(req, account)


# --------------------------------------------------------------- profile

def page_profile(req):
    acc = req.account
    body = (card('<div class="sub">%s · %s · %s</div>' % (
        esc(roles_mod.title(acc["role"])), esc(acc["email"]),
        esc(acc["hotel_name"] or _("Platform"))), acc["full_name"]) +
        '<div class="grid grid-2">%s%s</div>' % (
            card('<form method="post" action="/profile/password">%s%s%s'
                 '<button class="btn navy" type="submit">%s</button></form>'
                 % (csrf_field(acc), field(
                     _("Current password"), '<input type="password" '
                     'name="current" autocomplete="current-password" '
                     'required>'), field(
                     _("New password"), '<input type="password" name="new" '
                     'autocomplete="new-password" minlength="10" required>',
                     _("At least 10 characters. You will sign in again.")),
                    esc(_("Change password"))), _("Change password")),
            card('<form method="post" action="/profile/lang">%s%s<button '
                 'class="btn navy" type="submit">%s</button></form>'
                 % (csrf_field(acc), field(_("Interface language"),
                                           '<select name="lang">%s</select>'
                                           % options([("en", "English"),
                                                      ("fr", "Français")],
                                                     acc["lang"])),
                    esc(_("Save"))), _("Interface language"))))
    if acc["hotel_id"]:
        body += card(pushpages.settings(acc),
                     _("Notifications on this device"),
                     _("Urgent rooms, repairs and requests, even when "
                       "BellmanBoard is closed."))
        body += '<script src="/assets/push.js" defer></script>'
    return req.page(_("Profile"), body)


def page_first_password(req):
    acc = req.account
    return req.page(_("Choose your password"), card(
        '<p>%s</p><form method="post" action="/profile/first-password">%s%s%s'
        '<button class="btn gold" type="submit">%s</button></form>'
        % (esc(_("Your account was created with a temporary password. "
                 "Choose your own before you continue.")), csrf_field(acc),
           field(_("Temporary password"), '<input type="password" '
                 'name="current" required>'),
           field(_("New password"), '<input type="password" name="new" '
                 'minlength="10" required>', _("At least 10 characters.")),
           esc(_("Save password")))), active="/profile")


def act_password(req):
    try:
        auth.change_own_password(req.conn, req.account, req.f("current"),
                                 req.f("new"))
    except PermissionError:
        raise ValueError(_("The current password is not correct."))
    auth.audit(req.conn, req.account, "password_changed", ip=req.ip)
    raise Redirect("/login?ok=" + urllib.parse.quote(
        _("Password changed. Sign in with the new password.")), cookies=[
        req.h.server.app.cookie(SESSION_COOKIE, "", 0)])


def act_lang(req):
    lang = req.f("lang")
    if lang in ("en", "fr"):
        req.conn.execute("UPDATE accounts SET lang=? WHERE id=?",
                         (lang, req.account["id"]))
        req.conn.commit()
    raise Redirect("/profile")


def page_staff(req):
    acc, conn = req.account, req.conn
    manage = roles_mod.has_cap(acc, "staff.manage")
    people = services.hotel_staff(conn, acc)
    enabled = services.hotel_enabled_roles(conn, acc["hotel_id"])
    rows = []
    for p in people:
        acts = []
        if manage and p["id"] != acc["id"]:
            acts.append(
                '<form method="post" action="/staff/role" class="inline">%s'
                '<input type="hidden" name="id" value="%d"><select name="role"'
                '>%s</select> <button class="btn small" type="submit">%s'
                '</button></form>' % (csrf_field(acc), p["id"], options(
                    [(r, roles_mod.title(r)) for r in enabled], p["role"]),
                    esc(_("Save"))))
            acts.append(post_button(acc, "/staff/active", {
                "id": p["id"], "active": "0" if p["active"] else "1"},
                _("Deactivate") if p["active"] else _("Activate"),
                "btn small danger" if p["active"] else "btn small"))
            acts.append(
                '<form method="post" action="/staff/password" '
                'class="inline">%s<input type="hidden" name="id" '
                'value="%d"><input type="password" name="password" '
                'placeholder="%s" minlength="10" style="width:140px"> '
                '<button class="btn small" type="submit">%s</button>'
                '</form>' % (csrf_field(acc), p["id"],
                             esc(_("temporary password")),
                             esc(_("Reset"))))
            acts.append(
                '<form method="post" action="/staff/details" class="inline">'
                '%s<input type="hidden" name="id" value="%d"><input '
                'name="phone" value="%s" placeholder="%s" style="width:'
                '130px"> <input type="number" step="0.01" min="0" name="rate" '
                'value="%s" style="width:80px" title="%s"> <button class="btn '
                'small" type="submit">%s</button></form>'
                % (csrf_field(acc), p["id"], esc(p["phone"]), esc(_("Phone")),
                   esc(p["hourly_rate"]), esc(_("hourly rate")),
                   esc(_("Save"))))
        # the four edit forms fold under one Edit button per person
        # (review 12.12: a row of selects, inputs and five buttons per
        # person made the staff list hard to read)
        edit = ""
        if acts:
            card_btn = (
                '<form method="post" action="/staff/invite" class="inline" '
                'target="_blank">%s<input type="hidden" name="id" value="%d">'
                '<button class="btn small navy" type="submit">%s</button>'
                '</form>' % (csrf_field(acc), p["id"],
                             esc(_("Access card (QR)")))) \
                if p["active"] else ""
            edit = ('<details class="row-edit"><summary class="btn small">'
                    '%s</summary><div class="row-edit-body">%s'
                    '<div><b>%s</b>%s</div><div><b>%s</b>%s</div>'
                    '<div><b>%s</b>%s</div><div>%s</div></div></details>'
                    % (esc(_("Edit")), card_btn, esc(_("Role")), acts[0],
                       esc(_("Phone and hourly rate")), acts[3],
                       esc(_("New temporary password")), acts[2], acts[1]))
        rows.append(['<span class="pill" style="background:%s;color:#fff">'
                     '&nbsp;</span> %s' % (esc(p["color"]),
                                           esc(p["full_name"])),
                     esc(roles_mod.title(p["role"])),
                     esc(p["email"] or p["username"] or ""),
                     esc(p["phone"] or ""),
                     pill(_("active") if p["active"] else _("blocked"),
                          "green" if p["active"] else "gray"),
                     edit])
    body = card(table([_("Name"), _("Role"), _("Sign-in"), _("Phone"),
                       _("Status"), ""], rows), _("People"))
    if manage:
        body += card(
            '<form method="post" action="/staff/create"><div class="grid '
            'grid-2">%s%s%s%s%s%s%s%s</div><button class="btn gold" '
            'type="submit">%s</button></form>'
            % (csrf_field(acc),
               field(_("Full name"), '<input name="name" required>'),
               field(_("Role"), '<select name="role">%s</select>' % options(
                   [(r, roles_mod.title(r)) for r in enabled])),
               field(_("E-mail"), '<input type="email" name="email">',
                     _("Leave empty for staff without e-mail.")),
               field(_("Login name"), '<input name="username" '
                     'autocapitalize="none" spellcheck="false" '
                     'placeholder="maria.lopez">',
                     _("For staff without e-mail, such as housekeepers.")),
               field(_("Temporary password (optional)"),
                     '<input type="password" name="password" '
                     'minlength="10" autocomplete="new-password">',
                     _("Leave empty: you get an access card with a QR code "
                       "and the person chooses her own password.")),
               field(_("Phone (optional)"), '<input name="phone" '
                     'inputmode="tel">'),
               field(_("Hourly rate"), '<input type="number" step="0.01" '
                     'min="0" name="rate" value="0">'),
               esc(_("Create account"))), _("New person"))
    return req.page(_("Staff"), body)


def act_staff_create(req):
    password = req.f("password")
    pid = services.create_staff(
        req.conn, req.account, full_name=req.f("name"), role=req.f("role"),
        email=req.f("email"), phone=req.f("phone"),
        # no password typed: nobody knows the first one, the QR card
        # lets the person choose hers (owner, 12.12)
        password=password or secrets.token_urlsafe(18),
        hourly_rate=req.f("rate") or 0, username=req.f("username"))
    req.audit("staff_created", target=req.f("email") or req.f("username"),
              detail=req.f("role"))
    if not password:
        return _invite_card(req, pid)
    raise Redirect("/staff", ("ok", _("Saved.")))


def act_staff_invite(req):
    return _invite_card(req, int(req.f("id")))


def _invite_card(req, person_id):
    """A printable access card: one person, one QR code, one use, seven
    days.  The GM prints it, shows it on the screen or sends its link;
    the person scans it and chooses a password -- nobody reads one out
    loud (owner, 12.12).  The phone has the same card at /m/staff."""
    d = invites.make(req, person_id)
    body = (
        '<div class="invite-wrap"><div class="invite-tools no-print">'
        '<a class="btn small" href="/staff">← %s</a><span class="muted">%s'
        '</span></div><div class="invite-card"><div class="invite-head">'
        '<div class="monogram">BB</div><div><div class="invite-hotel">%s'
        '</div><div class="muted">BellmanBoard</div></div></div>'
        '<h1>%s</h1><div class="invite-role">%s</div>'
        '<div class="invite-qr">%s</div>'
        '<ol class="invite-steps"><li>%s</li><li>%s</li><li>%s</li></ol>'
        '<div class="invite-login"><span>%s</span><b>%s</b></div>'
        '<div class="invite-foot">%s</div>'
        '<div class="invite-link no-print"><span>%s</span><input readonly '
        'value="%s"></div></div></div>'
        % (esc(_("Staff")),
           esc(_("Print this page, show it on the screen, or send the "
                 "link below.")),
           esc(d["hotel"]), esc(d["person"]["full_name"]), esc(d["role"]),
           qr.svg(d["url"], 240),
           esc(_("Open the camera on your phone and point it at the code.")),
           esc(_("Tap the link that appears.")),
           esc(_("Choose your password -- you are in.")),
           esc(_("Your login")), esc(d["login"]),
           esc(_("One use only. Valid until %s. A new card cancels this "
                 "one.") % d["until"]),
           esc(_("Link to send")), esc(d["url"])))
    return Response(bare_page(_("Access card"), body, body_class="invite"),
                    headers={"Cache-Control": "no-store",
                             "Referrer-Policy": "no-referrer"})


def page_welcome(req):
    token = req.query.get("t", "")[:100]
    person = auth.invite_account(req.conn, token)
    if person is None:
        return auth_card(_("This card no longer works"), '<p>%s</p>' % esc(
            _("It was used already, it is older than seven days, or a "
              "newer card replaced it. Ask your manager for a new card.")))
    hotel = req.conn.execute("SELECT name FROM hotels WHERE id=?",
                             (person["hotel_id"],)).fetchone()
    inner = (
        '<p>%s</p><div class="invite-login" style="margin:0 0 14px"><span>'
        '%s</span><b>%s</b></div><form method="post" action="/welcome">'
        '<input type="hidden" name="t" value="%s">%s%s<button class="btn '
        'gold wide" type="submit">%s</button></form>'
        % (esc(_("%s · %s") % (hotel["name"] if hotel else "",
                               roles_mod.title(person["role"]))),
           esc(_("Your login")),
           esc(person["username"] or person["email"] or ""), esc(token),
           field(_("Choose a password"), '<input type="password" name='
                 '"password" autocomplete="new-password" minlength="10" '
                 'required>', _("At least 10 characters.")),
           field(_("Once more"), '<input type="password" name="again" '
                 'autocomplete="new-password" minlength="10" required>'),
           esc(_("Save and sign in"))))
    return auth_card(_("Welcome, %s") % person["full_name"], inner,
                     req.query.get("err"))


def act_welcome(req):
    token = req.f("t")[:100]
    back = "/welcome?t=%s&err=" % urllib.parse.quote(token)
    if req.f("password") != req.f("again"):
        raise Redirect(back + urllib.parse.quote(
            _("The two passwords are not the same.")))
    person = auth.invite_account(req.conn, token)
    try:
        if person is None:
            raise PermissionError(_("This card no longer works."))
        auth.consume_password_reset(req.conn, token, req.f("password"))
    except (PermissionError, ValueError) as exc:
        raise Redirect(back + urllib.parse.quote(str(exc)))
    account = req.conn.execute("SELECT * FROM accounts WHERE id=?",
                               (person["id"],)).fetchone()
    auth.audit(req.conn, account, "invite_used", ip=req.ip)
    _start_session(req, account)


def act_staff_role(req):
    services.change_staff_role(req.conn, req.account, req.f("id"),
                               req.f("role"))
    req.audit("role_changed", target=req.f("id"), detail=req.f("role"))
    raise Redirect("/staff", ("ok", _("Role changed. Open sessions of that "
                                      "person were closed.")))


def act_staff_active(req):
    services.set_staff_active(req.conn, req.account, req.f("id"),
                              req.f("active") == "1")
    req.audit("account_active" if req.f("active") == "1"
              else "account_blocked", target=req.f("id"))
    raise Redirect("/staff")


def act_staff_password(req):
    services.reset_staff_password(req.conn, req.account, req.f("id"),
                                  req.f("password"))
    req.audit("password_reset_by_gm", target=req.f("id"))
    raise Redirect("/staff", ("ok", _("Temporary password set.")))


def act_staff_details(req):
    services.update_staff_details(req.conn, req.account, req.f("id"),
                                  phone=req.f("phone"),
                                  hourly_rate=req.f("rate") or 0)
    req.audit("staff_details", target=req.f("id"))
    raise Redirect("/staff", ("ok", _("Saved.")))


# -------------------------------------------------------------- settings

def page_settings(req):
    acc, conn = req.account, req.conn
    hotel = conn.execute("SELECT * FROM hotels WHERE id=?",
                         (acc["hotel_id"],)).fetchone()
    blocks = []
    # Time zone, spot-check window and report times are the platform's
    # settings, not the GM's (owner, 13.12): they live on the owner's
    # hotel card and the system administrator's hotel page.
    if roles_mod.has_cap(acc, "standards.manage"):
        std_rows = [[esc(s["name"]), esc(_(services.KIND_LABEL.get(
            s["kind"], s["kind"]))), esc(s["building"] or _("all")), (
            '<form method="post" action="/settings/standard-edit" '
            'class="inline">%s<input type="hidden" name="id" value="%d">'
            '<input type="number" name="minutes" value="%d" min="1" max="600"'
            ' style="width:80px"> <button class="btn small" type="submit">%s'
            '</button></form>' % (csrf_field(acc), s["id"], s["minutes"],
                                  esc(_("Save")))),
            post_button(acc, "/settings/standard-edit", {
                "id": s["id"], "active": "0" if s["active"] else "1"},
                _("Deactivate") if s["active"] else _("Activate"))]
            for s in services.list_standards(conn, acc)]
        blocks.append(card(table([_("Standard"), _("Type"), _("Building"),
                                  _("Minutes"), ""], std_rows) +
                           '<form method="post" action="/settings/standard" '
                           'class="mt" style="display:flex;gap:10px;'
                           'align-items:end;flex-wrap:wrap">%s%s%s%s%s'
                           '<button class="btn gold" type="submit">%s'
                           '</button></form>' % (
                               csrf_field(acc),
                               field(_("Name"), '<input name="name" '
                                     'required>'),
                               field(_("Type"), '<select name="kind">%s'
                                     '</select>' % options(
                                         [(k, _(services.KIND_LABEL[k]))
                                          for k in services.ROOM_KINDS])),
                               field(_("Building"), '<input name="building" '
                                     'placeholder="%s">' % esc(_("all"))),
                               field(_("Minutes"), '<input type="number" '
                                     'name="minutes" value="30" min="1" '
                                     'max="600">'), esc(_("Add standard"))),
                           _("Cleaning standards"),
                           _("A building-specific standard wins over a "
                             "hotel-wide one.")))
    if roles_mod.has_cap(acc, "vacation.manage") and acc["role"] == "GM":
        deputy = roles_mod.vacation_deputy_role(
            services.hotel_enabled_roles(conn, acc["hotel_id"]))
        vrows = [[esc(v["start_date"]), esc(v["end_date"]),
                  pill(_("cancelled"), "gray") if v["cancelled_at"] else
                  post_button(acc, "/settings/vacation-cancel",
                              {"id": v["id"]}, _("Cancel"))]
                 for v in services.list_vacations(conn, acc["hotel_id"])]
        blocks.append(card(
            '<p class="sub">%s</p>%s<form method="post" action="/settings/'
            'vacation" class="mt" style="display:flex;gap:10px;align-items:'
            'end">%s%s%s<button class="btn navy" type="submit">%s</button>'
            '</form>' % (esc(_("During the window %s receives your rights "
                               "except staff management. Every use is "
                               "logged.") % (roles_mod.title(deputy)
                                             if deputy else _("nobody"))),
                         table([_("From"), _("To"), ""], vrows),
                         csrf_field(acc),
                         field(_("From"), '<input type="date" name="from" '
                               'required>'),
                         field(_("To"), '<input type="date" name="to" '
                               'required>'), esc(_("Set vacation"))),
            _("Vacation")))
    if roles_mod.has_cap(acc, "settings.manage"):
        blocks.append(_hierarchy_body(req, acc["hotel_id"], "/settings"))
        # The PMS connection is owner-only since 09.12 (evening): its
        # form lives on the hotel card, not in the hotel's Settings.
        blocks.append(_integrations_block(req, hotel))
    return req.page(_("Settings"), "".join(blocks))


def _pms_block(req, hotel_id, back):
    conn, acc = req.conn, req.account
    c = pms.get_connection(conn, hotel_id)
    prof = pms.profile_of(c)
    pairs = list(prof.get("kind_values", {}).items()) + [("", "")] * 4
    kind_opts = [(k, _(services.KIND_LABEL[k])) for k in services.ROOM_KINDS]
    kv = ('<input type="hidden" name="kv_n" value="%d"><table class="kv">'
          '<thead><tr><th>%s</th><th>%s</th></tr></thead><tbody>%s</tbody>'
          '</table>' % (len(pairs), esc(_("Value in the PMS")),
                        esc(_("Day type")), "".join(
                            '<tr><td><input name="kv_key_%d" value="%s" '
                            'maxlength="40"></td><td><select name="kv_kind_%d">'
                            '%s</select></td></tr>' % (
                                i, esc(k), i, options(kind_opts, v,
                                                      blank="—"))
                            for i, (k, v) in enumerate(pairs))))
    log = table([_("When"), _("Trigger"), _("Status"), _("Details")], [
        [esc(r["at"][:16].replace("T", " ")), esc(r["trigger"]),
         pill(r["status"], "green" if r["status"] == "ok" else "red"),
         esc(r["detail"])] for r in pms.sync_log(conn, hotel_id, 8)])
    form = (
        '<form method="post" action="/pms/save" autocomplete="off">%s'
        '<input type="hidden" '
        'name="hotel" value="%d"><input type="hidden" name="back" value="%s">'
        '<div class="grid grid-3">%s%s%s%s%s%s</div><div class="grid grid-3">'
        '%s%s%s%s%s%s%s%s%s</div>%s<label><input type="checkbox" name="active" '
        'value="1"%s> %s</label> <button class="btn gold" type="submit">%s'
        '</button></form>'
        % (csrf_field(acc), hotel_id, esc(back),
           field(_("PMS"), '<select name="system">%s</select>' % options(
               [(k, k) for k in pms.PRESETS], c["system"] if c
               else "HotelKey")),
           field(_("Source"), '<select name="source">%s</select>' % options(
               [("upload", _("File upload")), ("url", _("HTTPS address")),
                ("folder", _("Drop folder"))], c["source"] if c
               else "upload")),
           field(_("Address or folder"), '<input name="location" '
                 'autocomplete="off" value="%s">'
                 % esc(c["location"] if c else "")),
           field(_("Authorization header"), '<input type="password" '
                 'name="secret" autocomplete="new-password" placeholder="%s">'
                 % esc(_("unchanged") if c and c["secret"] else "")),
           field(_("Format"), '<select name="format">%s</select>' % options(
               [("csv", "CSV"), ("json", "JSON")], c["format"] if c
               else "csv")),
           field(_("Every (minutes)"), '<input type="number" name="interval"'
                 ' min="15" max="1440" value="%d">' % (
                     c["interval_minutes"] if c else 60)),
           field(_("Room column"), '<input name="room_field" value="%s">'
                 % esc(prof["room_field"])),
           field(_("State column"), '<input name="kind_field" value="%s">'
                 % esc(prof["kind_field"])),
           field(_("Occupied column"), '<input name="occupied_field" '
                 'value="%s">' % esc(prof["occupied_field"])),
           field(_("Occupied values"), '<input name="occupied_values" '
                 'value="%s">' % esc(", ".join(prof["occupied_values"]))),
           field(_("DND column"), '<input name="dnd_field" value="%s">'
                 % esc(prof["dnd_field"])),
           field(_("Skip values (out of order)"), '<input name="skip_values"'
                 ' value="%s">' % esc(", ".join(prof["skip_values"]))),
           field(_("Priority column"), '<input name="priority_field" '
                 'value="%s">' % esc(prof.get("priority_field", ""))),
           field(_("Priority values (VIP, early check-in…)"),
                 '<input name="priority_values" value="%s">'
                 % esc(", ".join(prof.get("priority_values", [])))),
           field(_("Late check-out time column"), '<input name="after_field" '
                 'value="%s">' % esc(prof.get("after_field", ""))),
           field(_("PMS state values and the day type each means"), kv,
                 _("Leave a row empty to remove it.")),
           " checked" if (c is None or c["active"]) else "",
           esc(_("Pull on schedule")), esc(_("Save"))))
    preview = ('<form method="post" action="/pms/preview" enctype="multipart/'
               'form-data" class="mt">%s<input type="hidden" name="hotel" '
               'value="%d"><input type="hidden" name="back" value="%s">%s'
               '<button class="btn" type="submit">%s</button> '
               '</form>' % (csrf_field(acc), hotel_id, esc(back), field(
                   _("Try a PMS file against this profile"),
                   '<input type="file" name="file" required>'),
                   esc(_("Preview"))))
    sync = post_button(acc, "/pms/sync", {"hotel": hotel_id, "back": back},
                       _("Pull now")) if c and c["source"] != "upload" else ""
    wb = ""
    if c:
        out = table([_("When"), _("Room"), _("Status"), _("Result")], [
            [esc(o["created_at"][:16].replace("T", " ")),
             esc(o["room_number"]), esc(o["status"]),
             pill(_("sent"), "green") if o["sent_at"] and not o["error"]
             else pill(o["error"][:60] or _("waiting"),
                       "red" if o["sent_at"] else "amber")]
            for o in pms.outbox_state(conn, hotel_id, 8)], _("Nothing sent "
                                                           "yet."))
        wb = (
            '<h3 class="mt">%s</h3><p class="sub">%s</p><form method="post" '
            'action="/pms/writeback" autocomplete="off">%s'
            '<input type="hidden" name="hotel" '
            'value="%d"><input type="hidden" name="back" value="%s"><div '
            'class="grid grid-3">%s%s%s</div><label><input type="checkbox" '
            'name="enabled" value="1"%s> %s</label> <button class="btn navy" '
            'type="submit">%s</button></form>%s'
            % (esc(_("Send room statuses back to the PMS")), esc(_(
                "When a room is ready, checked or sent back, BellmanBoard "
                "tells the PMS so the front desk sees it there. Use {room} "
                "and {status} (clean, inspected, dirty) in the address or "
                "the body. The Authorization header above is used.")),
               csrf_field(acc), hotel_id, esc(back),
               field(_("Address"), '<input name="url" autocomplete="off" '
                     'value="%s" placeholder="https://…/rooms/{room}/status">'
                     % esc(c["writeback_url"])),
               field(_("Method"), '<select name="method">%s</select>'
                     % options([(m, m) for m in ("POST", "PUT", "PATCH")],
                               c["writeback_method"])),
               field(_("Body (JSON)"), '<input name="body" value="%s" '
                     'placeholder=\'{"room": "{room}", "status": '
                     '"{status}"}\'>' % esc(c["writeback_body"])),
               " checked" if c["writeback_enabled"] else "",
               esc(_("Send statuses")), esc(_("Save")), out))
    return card(form + preview + '<div class="mt">%s</div>' % sync + log
                + wb,
                _("PMS connection"),
                _("Last: %s") % ((c["last_sync_at"][:16].replace("T", " ")
                                  + " · " + c["last_detail"]) if c and
                                 c["last_sync_at"] else _("never")))


def _integrations_block(req, hotel):
    acc, conn = req.account, req.conn
    parts = []
    if hotel["api_enabled"]:
        rows = [[esc(t["name"]), esc(t["prefix"]) + "…",
                 esc(t["last_used_at"][:16] or "—"),
                 pill(_("revoked"), "gray") if t["revoked_at"] else
                 post_button(acc, "/integrations/token-revoke",
                             {"id": t["id"]}, _("Revoke"),
                             "btn small danger")]
                for t in integrations.list_api_tokens(conn, acc)]
        new = req.query.get("token", "")
        shown = ('<div class="flash ok">%s <span class="mono">%s</span>'
                 '</div>' % (esc(_("Copy the key now, it is shown once:")),
                             esc(new))) if new.startswith("bbk_") else ""
        parts.append(card(shown + table([_("Name"), _("Key"), _("Last used"),
                                         ""], rows) +
                          '<form method="post" action="/integrations/token" '
                          'class="mt" style="display:flex;gap:10px;align-items'
                          ':end">%s%s<button class="btn navy" type="submit">'
                          '%s</button></form>' % (
                              csrf_field(acc), field(_("Name"), '<input '
                                                     'name="name" required>'),
                              esc(_("Create key"))),
                          _("API keys"), _("Read-only access for the chain's "
                                           "own systems: /api/v1/rooms, "
                                           "/api/v1/tickets, /api/v1/stats")))
    if hotel["webhooks_enabled"]:
        rows = [[esc(w["url"]), esc(", ".join(json.loads(w["events"]))),
                 pill(_("%d failed") % w["failed"], "red") if w["failed"]
                 else "", post_button(acc, "/integrations/webhook-toggle", {
                     "id": w["id"], "active": "0" if w["active"] else "1"},
                     _("Pause") if w["active"] else _("Resume"))]
                for w in integrations.list_webhooks(conn, acc)]
        secret = req.query.get("whsecret", "")
        shown = ('<div class="flash ok">%s <span class="mono">%s</span></div>'
                 % (esc(_("Signing secret, shown once:")), esc(secret))
                 if len(secret) == 64 else "")
        checks = "".join('<label style="display:block"><input type="checkbox"'
                         ' name="events" value="%s"> %s</label>'
                         % (esc(k), esc(_(v)))
                         for k, v in integrations.EVENTS.items())
        parts.append(card(shown + table([_("Address"), _("Events"), "", ""],
                                        rows) +
                          '<form method="post" action="/integrations/webhook"'
                          ' class="mt">%s%s%s<button class="btn navy" '
                          'type="submit">%s</button></form>' % (
                              csrf_field(acc), field(
                                  _("HTTPS address"), '<input name="url" '
                                  'required placeholder="https://">'),
                              checks, esc(_("Add webhook"))),
                          _("Webhooks"), _("Signed with HMAC-SHA256 in the "
                                           "X-BellmanBoard-Signature header.")))
    return "".join(parts)


def hotel_ops_form(req, hotel, back):
    """Hotel time zone, spot checks and report times -- owner and system
    administrator only (owner, 13.12)."""
    acc = req.account
    return card(
        '<form method="post" action="/admin/hotels/ops">%s<input type='
        '"hidden" name="hotel" value="%d"><input type="hidden" name="back" '
        'value="%s"><div class="grid grid-3">%s%s%s%s%s%s</div><button '
        'class="btn navy" type="submit">%s</button></form>'
        % (csrf_field(acc), hotel["id"], esc(back),
           field(_("Time zone"), '<select name="tz">%s</select>' % options(
               [(z, z) for z in TIMEZONES], hotel["timezone"])),
           field(_("Random spot checks per day"), '<input type="number" '
                 'name="spots" min="0" max="10" value="%d">'
                 % hotel["spot_checks_per_day"]),
           field(_("Spot-check window from"), '<input type="time" '
                 'name="win_from" value="%s">'
                 % esc(hotel["spot_window_start"])),
           field(_("to"), '<input type="time" name="win_to" value="%s">'
                 % esc(hotel["spot_window_end"])),
           field(_("Daily summary to the GM at"), '<input type="time" '
                 'name="day_report" value="%s">'
                 % esc(hotel["day_report_time"]),
                 _("Hotel time. The GM gets the day's summary under the "
                   "bell and by e-mail.")),
           field(_("Daily reports without a night audit at"),
                 '<input type="time" name="report_fallback" '
                 'value="%s">' % esc(hotel["report_fallback_time"]),
                 _("The next morning, hotel time. A closed night "
                   "audit builds the day's reports at once; this is "
                   "the time they are built when no audit was "
                   "closed.")), esc(_("Save"))),
        _("Hotel operations settings"),
        _("Owner and system administrator only"))


def act_settings_hotel(req):
    try:
        hid = int(req.f("hotel"))
    except ValueError:
        raise ValueError(_("Choose a hotel."))
    if req.conn.execute("SELECT 1 FROM hotels WHERE id=?",
                        (hid,)).fetchone() is None:
        raise ValueError(_("Choose a hotel."))
    tz = req.f("tz")
    if not clock.valid_tz(tz):
        raise ValueError("unknown time zone")
    spots = int(req.f("spots") or 2)
    if not 0 <= spots <= 10:
        raise ValueError(_("Spot checks per day must be 0-10."))
    w_from, w_to = req.f("win_from") or "09:00", req.f("win_to") or "17:00"
    if w_from >= w_to:
        raise ValueError(_("The window must start before it ends."))
    rep = (req.f("day_report") or "23:30")[:5]
    fallback = (req.f("report_fallback") or "06:00")[:5]
    if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", rep) or \
            not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", fallback):
        raise ValueError(_("Enter the time as HH:MM."))
    req.conn.execute(
        "UPDATE hotels SET spot_checks_per_day=?, spot_window_start=?, "
        "spot_window_end=?, day_report_time=?, report_fallback_time=?, "
        "timezone=? WHERE id=?",
        (spots, w_from[:5], w_to[:5], rep, fallback, tz, hid))
    req.conn.commit()
    req.audit("hotel_settings", target=hid)
    back = req.f("back")
    if not back.startswith(("/admin/hotels", "/operator/hotel/")):
        back = "/admin/hotels/%d" % hid
    raise Redirect(back, ("ok", _("Saved.")))


def act_standard_add(req):
    services.add_standard(req.conn, req.account, req.f("name"),
                          req.f("minutes"), req.f("kind"),
                          req.f("building"))
    raise Redirect("/settings", ("ok", _("Saved.")))


def act_standard_edit(req):
    active = None
    if "active" in req.form:
        active = req.f("active") == "1"
    services.update_standard(req.conn, req.account, req.f("id"),
                             req.f("minutes") or None, active)
    raise Redirect("/settings", ("ok", _("Saved.")))


def act_vacation(req):
    services.create_vacation(req.conn, req.account, req.f("from"),
                             req.f("to"), req.f("hotel") or None)
    req.audit("vacation_set", detail="%s..%s" % (req.f("from"), req.f("to")))
    raise Redirect(req.f("back") or "/settings", ("ok", _("Saved.")))


def act_vacation_cancel(req):
    services.cancel_vacation(req.conn, req.account, req.f("id"))
    req.audit("vacation_cancelled", target=req.f("id"))
    raise Redirect(req.f("back") or "/settings")


def _profile_from_form(req):
    return {"room_field": req.f("room_field"),
            "kind_field": req.f("kind_field"),
            "occupied_field": req.f("occupied_field"),
            "occupied_values": req.f("occupied_values"),
            "dnd_field": req.f("dnd_field"),
            "skip_values": req.f("skip_values"),
            "priority_field": req.f("priority_field"),
            "priority_values": req.f("priority_values"),
            "after_field": req.f("after_field"),
            "kind_values": _kind_values_from_form(req)}


def _kind_values_from_form(req):
    pairs = {}
    try:
        n = min(int(req.f("kv_n") or 0), 60)
    except ValueError:
        n = 0
    for i in range(n):
        key = (req.f("kv_key_%d" % i) or "").strip()
        kind = req.f("kv_kind_%d" % i)
        if key and kind in services.ROOM_KINDS:
            pairs[key[:40]] = kind
    return pairs


def act_pms_save(req):
    hotel_id = int(req.f("hotel") or 0)
    pms.save_connection(req.conn, req.account, hotel_id,
                        system=req.f("system") or "HotelKey",
                        source=req.f("source"), location=req.f("location"),
                        secret=req.f("secret"), fmt=req.f("format"),
                        interval_minutes=req.f("interval") or 60,
                        active=req.f("active") == "1",
                        profile=_profile_from_form(req))
    req.audit("pms_saved", target=hotel_id)
    raise Redirect(_safe_back(req.f("back")), ("ok", _("Saved.")))


def act_pms_writeback(req):
    hotel_id = int(req.f("hotel") or 0)
    pms.save_writeback(req.conn, req.account, hotel_id,
                       req.f("enabled") == "1", req.f("url"),
                       req.f("method") or "POST", req.f("body"))
    req.audit("pms_writeback_saved", target=hotel_id)
    raise Redirect(_safe_back(req.f("back")), ("ok", _("Saved.")))


def _safe_back(back):
    return back if back in ("/settings",) or \
        (back or "").startswith(("/admin/hotels", "/admin/connect")) \
        else "/settings"


def act_pms_preview(req):
    hotel_id = int(req.f("hotel") or 0)
    if not roles_mod.has_cap(req.account, "hotels.manage"):
        raise PermissionError("not allowed")
    c = pms.get_connection(req.conn, hotel_id)
    if "file" not in req.files:
        raise ValueError(_("Choose a file."))
    try:
        res = pms.preview(req.files["file"][1], c["format"] if c else "csv",
                          pms.profile_of(c))
    except ValueError as exc:
        raise ValueError(_("The file could not be read: %s") % exc)
    rows = [[esc(n), esc(_(services.KIND_LABEL.get(k, k))),
             esc(", ".join(x for x, on in e.items() if on))]
            for n, k, e in res["entries"]]
    body = card('<p class="sub">%s</p><p class="sub">%s</p>%s%s' % (
        esc(_("Columns in the file: %s") % ", ".join(res["columns"])),
        esc(_("%d rows read, %d understood") % (res["rows"], res["mapped"])),
        table([_("Room"), _("Day type"), _("Flags")], rows),
        "".join('<div class="flash err">%s</div>' % esc(p)
                for p in res["problems"])), _("Preview of the PMS file"))
    target = _safe_back(req.f("back")) if req.f("back") else \
        ("/settings" if req.account["hotel_id"] else "/admin/hotels")
    return req.page(_("PMS preview"), body, active="/settings",
                    back=target)


def act_pms_sync(req):
    hotel_id = int(req.f("hotel") or 0)
    if not roles_mod.has_cap(req.account, "hotels.manage"):
        raise PermissionError("not allowed")
    res = pms.sync(req.conn, hotel_id, "manual")
    if res is None:
        raise ValueError(_("This connection is filled by file upload."))
    raise Redirect(_safe_back(req.f("back")),
                   ("ok" if res[0] == "ok" else "err", res[1]))


def act_token_create(req):
    token = integrations.create_api_token(req.conn, req.account,
                                          req.f("name"))
    req.audit("api_token_created", detail=req.f("name"))
    raise Redirect("/settings?token=" + urllib.parse.quote(token))


def act_token_revoke(req):
    integrations.revoke_api_token(req.conn, req.account, req.f("id"))
    req.audit("api_token_revoked", target=req.f("id"))
    raise Redirect("/settings")


def act_webhook_create(req):
    secret = integrations.create_webhook(req.conn, req.account, req.f("url"),
                                         req.multi("events"))
    req.audit("webhook_created", detail=req.f("url")[:120])
    raise Redirect("/settings?whsecret=" + secret)


def act_webhook_toggle(req):
    integrations.set_webhook_active(req.conn, req.account, req.f("id"),
                                    req.f("active") == "1")
    raise Redirect("/settings")


# ------------------------------------------------------------ room stock
#
# The builder lives on the Owner's contour only (/admin/rooms?hotel=N,
# linked from the hotel card): since 09.12 (evening) the room stock is
# set up by the platform Owner, never by the hotel's managers.  Nothing
# about any particular hotel is built in.

def _stock_ctx(req):
    """(hotel_id, base path) for the current page or action.  The base
    is /admin/rooms, or /admin/connect/rooms inside the wizard."""
    try:
        hid = int(req.query.get("hotel") or req.f("hotel"))
    except (TypeError, ValueError):
        raise LookupError("hotel")
    if not req.conn.execute("SELECT 1 FROM hotels WHERE id=?",
                            (hid,)).fetchone():
        raise LookupError("hotel")
    if req.path.startswith("/admin/connect"):
        return hid, "/admin/connect/rooms"
    return hid, "/admin/rooms"


def _stock_back(base, hid):
    if base == "/admin/connect/rooms":
        return "/admin/connect?step=2&hotel=%d" % hid
    return base + "?hotel=%d" % hid


def _numbering_options(selected):
    return options([(k, _(v)) for k, v in services.NUMBERING.items()],
                   selected)


def page_room_stock(req):
    hid, base = _stock_ctx(req)
    hotel = req.conn.execute("SELECT * FROM hotels WHERE id=?",
                             (hid,)).fetchone()
    title = _("Room stock") + " — " + hotel["name"]
    return req.page(title, _stock_body(req, hid, base))


def _stock_body(req, hid, base):
    """The room stock builder as a page fragment: summary, numbering
    builder with preview, single-room form and the room list.  Used by
    the stock page and by step 2 of the connect-a-hotel wizard; the
    forms post to `base` + /build, /add, /toggle, /delete."""
    acc, conn = req.account, req.conn
    hotel = conn.execute("SELECT * FROM hotels WHERE id=?",
                         (hid,)).fetchone()
    rooms = services.hotel_rooms(conn, acc, hid)
    owner = True
    hidden = csrf_field(acc) + ('<input type="hidden" name="hotel" '
                                'value="%d">' % hid)
    q = req.query
    # --- summary
    summary = services.room_stock_summary(conn, hid)
    planned = hotel["planned_rooms"]
    head = '<div class="kpi"><b>%d</b> %s' % (len(rooms), esc(_("rooms set up")))
    if planned:
        head += ' %s <b>%d</b>' % (esc(_("of planned")), planned)
        if planned != len(rooms):
            head += ' · %s' % pill(_("%d left") % (planned - len(rooms))
                                   if planned > len(rooms) else
                                   _("%d over plan") % (len(rooms) - planned),
                                   "gold")
        else:
            head += ' · %s' % pill(_("complete"), "green")
    head += "</div>"
    planned_form = ""
    if owner:
        planned_form = ('<form method="post" action="' + base + '/planned" '
                        'class="mt" style="display:flex;gap:10px;align-'
                        'items:end">%s%s<button class="btn" type="submit">'
                        '%s</button></form>'
                        % (hidden, field(
                            _("Planned total (a figure to check the stock "
                              "against — not rooms by itself)"),
                            '<input type="number" name="total" min="0" '
                            'max="20000" value="%d">' % planned),
                           esc(_("Save"))))
    stab = table([_("Building"), _("Floor"), _("Rooms"), _("Numbers"),
                  _("Out of order")],
                 [[esc(r["building"] or "—"), esc(r["floor"] or "—"),
                   str(r["n"]), esc("%s – %s" % (r["first"], r["last"])),
                   str(r["ooo"] or 0)] for r in summary],
                 _("No rooms yet. Use the builder below."))
    # --- builder (GET preview, POST create)
    vals = {k: q.get(k, "") for k in ("building", "floor_from", "floor_to",
                                       "per_floor", "numbering", "prefix",
                                       "start", "type")}
    numbering = vals["numbering"] or "floor2"
    preview = ""
    if q.get("preview"):
        try:
            planned_rooms = services.plan_room_numbers(
                vals["building"], vals["floor_from"], vals["floor_to"],
                vals["per_floor"], numbering, vals["prefix"],
                vals["start"] or 1)
            existing = {r["number"] for r in rooms}
            clash = [n for n, _b, _f in planned_rooms if n in existing]
            by_floor = {}
            for n, _b, f in planned_rooms:
                by_floor.setdefault(f, []).append(n)
            lines = "".join(
                '<div class="sub">%s %s: %s</div>'
                % (esc(_("Floor")), esc(f), esc(", ".join(ns)))
                for f, ns in by_floor.items())
            keep = "".join('<input type="hidden" name="%s" value="%s">'
                           % (k, esc(v)) for k, v in vals.items()
                           if k != "numbering")
            preview = card(
                '%s%s<form method="post" action="%s/build" class="mt">%s%s'
                '<input type="hidden" name="numbering" value="%s">'
                '<button class="btn gold" type="submit"%s>%s</button></form>'
                % ('<div class="help">%s</div>' % esc(
                    _("These numbers already exist: %s")
                    % ", ".join(clash[:15])) if clash else "",
                   lines, base, hidden, keep, esc(numbering),
                   " disabled" if clash else "",
                   esc(_("Create %d rooms") % len(planned_rooms))),
                _("Preview: building %s — %d rooms")
                % (vals["building"], len(planned_rooms))
                if vals["building"] else
                _("Preview: %d rooms") % len(planned_rooms))
        except ValueError as exc:
            preview = card('<div class="help">%s</div>' % esc(_(str(exc))),
                           _("Preview"))
    builder = card(
        '<form method="get" action="%s">%s<div class="grid grid-2">%s%s%s%s'
        '%s%s%s%s</div><input type="hidden" name="preview" value="1">'
        '<button class="btn navy" type="submit">%s</button></form>'
        '<div class="help">%s</div>'
        % (base, '<input type="hidden" name="hotel" value="%d">' % hid
           if owner else "",
           field(_("Building"), '<input name="building" maxlength="40" '
                 'value="%s" placeholder="%s">'
                 % (esc(vals["building"]),
                    esc(_("Main — leave empty if the hotel has one")))),
           field(_("Room type (optional)"), '<input name="type" '
                 'maxlength="40" value="%s">' % esc(vals["type"])),
           field(_("From floor"), '<input type="number" name="floor_from" '
                 'required value="%s">' % esc(vals["floor_from"])),
           field(_("To floor"), '<input type="number" name="floor_to" '
                 'required value="%s">' % esc(vals["floor_to"])),
           field(_("Rooms per floor"), '<input type="number" '
                 'name="per_floor" min="1" max="300" required value="%s">'
                 % esc(vals["per_floor"])),
           field(_("Numbering pattern"), '<select name="numbering">%s'
                 '</select>' % _numbering_options(numbering),
                 _("How every number is made: the floor and the room's "
                   "place on it, or one running list for the whole "
                   "building.")),
           field(_("Building letter (optional)"), '<input name="prefix" '
                 'maxlength="8" value="%s">' % esc(vals["prefix"]),
                 _("Goes in front of every number of this building: "
                   "A101, A102 …")),
           field(_("First number on a floor"), '<input type="number" '
                 'name="start" min="0" value="%s">'
                 % esc(vals["start"] or "1")),
           esc(_("Show the numbers")),
           esc(_("Describe one building at a time. If floors differ, add "
                 "them separately (for example floors 2–5 with 24 rooms, "
                 "then floor 6 with 12)."))),
        _("Room stock builder"),
        _("One building at a time: its name, its floors, the rooms on "
          "each floor and the numbering pattern. The stock is built "
          "from buildings — inside a building, floors — on a floor, "
          "rooms."))
    single = card(
        '<form method="post" action="%s/add">%s<div class="grid grid-2">%s%s'
        '%s%s</div><button class="btn navy" type="submit">%s</button></form>'
        % (base, hidden,
           field(_("Room number"), '<input name="number" required '
                 'maxlength="20">'),
           field(_("Building"), '<input name="building" maxlength="40">'),
           field(_("Floor"), '<input name="floor" maxlength="10">'),
           field(_("Room type"), '<input name="type" maxlength="40">'),
           esc(_("Add room"))), _("One room with its own number"))
    rows = []
    for r in rooms:
        actions = [post_button(acc, base + "/toggle", dict(
            {"id": r["id"], "flag": "0" if r["out_of_order"] else "1"},
            **({"hotel": hid} if owner else {})),
            _("Back in service") if r["out_of_order"] else _("Out of order"))]
        if not r["used"]:
            actions.append(post_button(acc, base + "/delete", dict(
                {"id": r["id"]}, **({"hotel": hid} if owner else {})),
                _("Delete")))
        rows.append([esc(r["number"]), esc(r["building"] or "—"),
                     esc(r["floor"] or "—"), esc(r["room_type"]),
                     pill(_("Out of order"), "red") if r["out_of_order"]
                     else "", " ".join(actions)])
    listing = '<details class="mt"><summary>%s</summary>%s</details>' % (
        esc(_("All rooms (%d)") % len(rooms)),
        table([_("Room"), _("Building"), _("Floor"), _("Type"), "", ""],
              rows))
    # the builder leads: the planned-total figure used to sit on top
    # and read as "just type how many rooms" (owner, 09.12 late) --
    # it now closes the summary card it belongs to
    return (builder + preview + single
            + card(head + stab + planned_form, _("Summary"))
            + card(listing, _("Rooms")))


def act_room_build(req):
    hid, base = _stock_ctx(req)
    planned = services.plan_room_numbers(
        req.f("building"), req.f("floor_from"), req.f("floor_to"),
        req.f("per_floor"), req.f("numbering") or "floor2", req.f("prefix"),
        req.f("start") or 1)
    n = services.add_planned_rooms(req.conn, req.account, hid, planned,
                                   req.f("type"))
    req.audit("rooms_built", target=hid, detail="%d rooms" % n)
    raise Redirect(_stock_back(base, hid), ("ok", _("%d rooms added.") % n))


def act_room_add(req):
    hid, base = _stock_ctx(req)
    services.add_room(req.conn, req.account, req.f("number"),
                      req.f("building"), req.f("floor"), req.f("type"),
                      hotel_id=hid)
    raise Redirect(_stock_back(base, hid), ("ok", _("Saved.")))


def act_room_toggle(req):
    hid, base = _stock_ctx(req)
    services.set_room_out_of_order(req.conn, req.account, req.f("id"),
                                   req.f("flag") == "1", hotel_id=hid)
    raise Redirect(_stock_back(base, hid))


def act_room_delete(req):
    hid, base = _stock_ctx(req)
    services.delete_room(req.conn, req.account, req.f("id"), hotel_id=hid)
    req.audit("room_deleted", target=req.f("id"))
    raise Redirect(_stock_back(base, hid), ("ok", _("Room deleted.")))


def act_rooms_planned(req):
    hid, base = _stock_ctx(req)
    services.set_planned_rooms(req.conn, req.account, hid, req.f("total"))
    raise Redirect(_stock_back(base, hid), ("ok", _("Saved.")))


def _hierarchy_body(req, hid, base):
    """Who reports to whom in this hotel (owner remark, 09.12 late):
    one select per role -- the built-in line, another role of this
    hotel, or nobody.  The General Manager is the top and is not
    listed.  Used by the hotel's Settings, the Owner's hotel card and
    step 4 of the connect wizard; the form posts to base + /hierarchy.
    """
    acc, conn = req.account, req.conn
    enabled = services.hotel_enabled_roles(conn, hid)
    overrides = services.hotel_superiors(conn, hid)
    rows = []
    for role in roles_mod.hotel_roles():
        if role == "GM" or role not in enabled:
            continue
        default = roles_mod.SUPERIOR.get(role)
        choices = [("", _("Default: %s") % (
            roles_mod.title(default) if default else _("nobody"))),
            ("none", _("Nobody — the top for this role"))]
        choices += [(r, roles_mod.title(r)) for r in enabled
                    if r != role]
        current = overrides.get(role)
        current = "none" if current == "" and role in overrides \
            else (current or "")
        rows.append([esc(roles_mod.title(role)),
                     '<select name="sup_%s">%s</select>'
                     % (role, options(choices, current))])
    form = ('<form method="post" action="%s/hierarchy">%s'
            '<input type="hidden" name="hotel" value="%d">%s'
            '<button class="btn navy" type="submit">%s</button></form>'
            % (base, csrf_field(acc), hid,
               table([_("Role"), _("Reports to")], rows,
                     _("Only the General Manager is switched on.")),
               esc(_("Save the reporting lines"))))
    return card(form, _("Who reports to whom"),
                _("Reports, alerts and remarks climb these lines. A "
                  "step whose role is switched off is skipped, as "
                  "before. The General Manager is the top of the "
                  "hotel."))


def act_hierarchy(req):
    if req.path == "/settings/hierarchy":
        hid, back = req.account["hotel_id"], "/settings"
    else:
        try:
            hid = int(req.f("hotel"))
        except (TypeError, ValueError):
            raise LookupError("hotel")
        back = ("/admin/connect?step=4&hotel=%d" % hid
                if req.path.startswith("/admin/connect")
                else "/admin/hotels/%d" % hid)
    mapping = {role: req.form["sup_" + role]
               for role in roles_mod.hotel_roles()
               if "sup_" + role in req.form}
    services.set_hotel_superiors(req.conn, req.account, hid, mapping)
    req.audit("hierarchy_set", target=hid,
              detail=", ".join("%s>%s" % kv for kv in mapping.items()))
    raise Redirect(back, ("ok", _("Saved.")))


# --------------------------------------------------------- platform: owner

def hotel_settings_html(req, h, chains):
    """Settings of one hotel: rooms, chain, roles, integrations, GM,
    vacations, PMS (shown on the hotel's card)."""
    acc, conn = req.account, req.conn
    enabled = services.hotel_enabled_roles(conn, h["id"])
    toggles = " ".join(
        post_button(acc, "/admin/hotels/role", {
            "hotel": h["id"], "role": r,
            "on": "0" if r in enabled else "1"},
            ("✓ " if r in enabled else "+ ") + roles_mod.title(r),
            "btn small navy" if r in enabled else "btn small")
        for r in roles_mod.hotel_roles())
    gms = conn.execute(
        "SELECT full_name, email, active FROM accounts WHERE hotel_id=? "
        "AND role='GM'", (h["id"],)).fetchall()
    integ = " ".join(
        post_button(acc, "/admin/hotels/integration", {
            "hotel": h["id"], "kind": kind, "on": "0" if h[col] else "1"},
            ("✓ " if h[col] else "+ ") + label,
            "btn small navy" if h[col] else "btn small")
        for kind, col, label in (("api", "api_enabled", "API"),
                                 ("webhooks", "webhooks_enabled",
                                  "Webhooks"),
                                 ("sso", "sso_enabled", "SSO")))
    vac = table([_("From"), _("To"), ""], [
        [esc(v["start_date"]), esc(v["end_date"]),
         pill(_("cancelled"), "gray") if v["cancelled_at"] else
         post_button(acc, "/settings/vacation-cancel", {
             "id": v["id"], "back": "/admin/hotels/%d" % h["id"]}, _("Cancel"))]
        for v in services.list_vacations(conn, h["id"])])
    sso_form = ""
    if h["sso_enabled"]:
        cfg = conn.execute("SELECT * FROM sso_configs WHERE hotel_id=?",
                           (h["id"],)).fetchone()
        g = (lambda k: esc(cfg[k]) if cfg else "")
        sso_form = (
            '<details class="mt"><summary>%s</summary><form method="post"'
            ' action="/admin/hotels/sso">%s<input type="hidden" '
            'name="hotel" value="%d"><div class="grid grid-2">%s%s%s%s%s'
            '%s%s</div><button class="btn navy" type="submit">%s</button>'
            '</form></details>'
            % (esc(_("Single sign-on (OpenID Connect)")), csrf_field(acc),
               h["id"],
               field("Issuer", '<input name="issuer" value="%s">'
                     % g("issuer")),
               field("Client ID", '<input name="client_id" value="%s">'
                     % g("client_id")),
               field("Client secret", '<input type="password" '
                     'name="client_secret" placeholder="%s">'
                     % esc(_("unchanged") if cfg else "")),
               field("Authorize URL", '<input name="authorize_url" '
                     'value="%s">' % g("authorize_url")),
               field("Token URL", '<input name="token_url" value="%s">'
                     % g("token_url")),
               field("JWKS URL", '<input name="jwks_url" value="%s">'
                     % g("jwks_url")),
               field(_("Allowed e-mail domain"), '<input '
                     'name="email_domain" value="%s">'
                     % g("email_domain")), esc(_("Save"))))
    n_rooms = conn.execute("SELECT COUNT(*) FROM rooms WHERE hotel_id=?",
                           (h["id"],)).fetchone()[0]
    stock_line = (
        '<div class="sub" style="display:flex;gap:10px;align-items:center;'
        'flex-wrap:wrap">%s <a class="btn small navy" href="/admin/rooms?'
        'hotel=%d">%s</a> <a class="btn small" href="/admin/hotels/delete'
        '?hotel=%d">%s</a></div>'
        % (esc(_("Rooms: %d set up") % n_rooms + (
            " " + _("of %d planned") % h["planned_rooms"]
            if h["planned_rooms"] else "")), h["id"],
           esc(_("Room stock")), h["id"], esc(_("Delete hotel…"))))
    chain_form = (
        '<form method="post" action="/admin/hotels/chain" class="mt" '
        'style="display:flex;gap:8px;align-items:end;flex-wrap:wrap">%s'
        '<input type="hidden" name="hotel" value="%d">%s<button class="'
        'btn small" type="submit">%s</button></form>' % (
            csrf_field(acc), h["id"],
            field(_("Chain"), '<select name="chain"><option value="">%s'
                  '</option>%s</select>' % (
                      esc(_("Independent hotel")), "".join(
                          '<option value="%d"%s>%s</option>' % (
                              c["id"], " selected" if c["id"] ==
                              h["chain_id"] else "", esc(c["name"]))
                          for c in chains))),
            esc(_("Move"))))
    return (
        stock_line + chain_form +
        '<div class="sub">%s: %s</div><div class="mt"><div class="side-'
        'label">%s</div>%s</div><div class="mt"><div class="side-label">'
        '%s</div>%s<div class="help">%s</div></div>%s<div class="mt"><div '
        'class="side-label">%s</div>%s</div><form method="post" action="'
        '/admin/hotels/gm" class="mt" style="display:flex;gap:10px;'
        'align-items:end;flex-wrap:wrap">%s<input type="hidden" '
        'name="hotel" value="%d">%s%s%s<button class="btn gold" '
        'type="submit">%s</button></form><form method="post" action="'
        '/settings/vacation" class="mt" style="display:flex;gap:10px;'
        'align-items:end">%s<input type="hidden" name="hotel" value="%d">'
        '<input type="hidden" name="back" value="/admin/hotels/%d">%s%s'
        '<button class="btn" type="submit">%s</button></form>%s'
        % (esc(_("General Manager")), esc(", ".join(
            "%s <%s>" % (g["full_name"], g["email"]) for g in gms)
            or _("not invited yet")),
           esc(_("Roles in this hotel")), toggles,
           esc(_("Integrations")), integ,
           esc(_("API: the chain pulls data into its own reporting. "
                 "Webhooks: the chain's systems are told about events "
                 "(room ready, new repair). SSO: staff sign in with the "
                 "chain's company accounts. Switch on only when the "
                 "client asks.")), sso_form,
           esc(_("GM vacations")), vac, csrf_field(acc), h["id"],
           field(_("GM name"), '<input name="name" required>'),
           field(_("GM e-mail"), '<input type="email" name="email" '
                 'required>'),
           field(_("Temporary password"), '<input type="password" '
                 'name="password" minlength="10" required>'),
           esc(_("Invite General Manager")), csrf_field(acc), h["id"],
           h["id"],
           field(_("Vacation from"), '<input type="date" name="from" '
                 'required>'),
           field(_("to"), '<input type="date" name="to" required>'),
           esc(_("Set GM vacation")),
           _pms_block(req, h["id"], "/admin/hotels/%d" % h["id"]))
        + hotel_ops_form(req, h, "/admin/hotels/%d" % h["id"])
        + _hierarchy_body(req, h["id"], "/admin/hotels"))


def create_hotel_card(req):
    """Connect a hotel: the basics and the owner's contact at once; the
    rest is filled on the hotel's card."""
    acc = req.account
    chains = services.list_chains(req.conn, acc)
    return card(
        '<form method="post" action="/admin/hotels/create"><div class="grid '
        'grid-2">%s%s%s%s%s%s</div><div class="grid grid-3">%s%s%s</div>'
        '<div class="field"><label>%s</label>%s</div><button class="btn '
        'gold" type="submit">%s</button></form>'
        % (csrf_field(acc) + field(_("Hotel name"), '<input name="name" '
                                   'required>'),
           field(_("City"), '<input name="city">'),
           field(_("Total rooms"), '<input type="number" name="planned" '
                 'min="0" max="20000" placeholder="120">',
                 _("Floors, buildings and numbering are set up next, in the "
                   "hotel's Room stock.")),
           field(_("Time zone"), '<select name="tz">%s</select>' % options(
               [(z, z) for z in TIMEZONES], "America/Edmonton")),
           field(_("Chain"), '<select name="chain">%s</select>' % options(
               [(c["id"], c["name"]) for c in chains],
               blank=_("Independent hotel"))),
           field(_("Status"), '<select name="status">%s</select>' % options(
               [(k, _(t)) for k, t in hotelinfo.STATUSES], "onboarding")),
           field(_("Owner's name"), '<input name="owner_name">'),
           field(_("Owner's phone"), '<input type="tel" name="owner_phone">'),
           field(_("Owner's e-mail"), '<input type="email" '
                 'name="owner_email">'),
           esc(_("Roles")), "".join(
               '<label style="display:inline-block;margin:0 12px 6px 0">'
               '<input type="checkbox" name="roles" value="%s" checked> %s'
               '</label>' % (r, esc(roles_mod.title(r)))
               for r in roles_mod.hotel_roles()),
           esc(_("Connect hotel"))), _("Connect a hotel"),
        _("Contacts, contract and payment are filled on the hotel's card."))


def _chains_overview(req, chains, hotels):
    """The owner's list at a glance: each chain with its owner and hotels,
    then independent hotels; create, rename or remove a chain."""
    acc = req.account
    by_chain = {}
    for h in hotels:
        by_chain.setdefault(h["chain_id"], []).append(h)

    def links(items):
        return ", ".join('<a href="/admin/hotels/%d">%s</a>' % (h["id"],
                                                         esc(h["name"]))
                         for h in items) or '<span class="sub">%s</span>' \
            % esc(_("no hotels yet"))
    rows = []
    for c in chains:
        edit = (
            '<details><summary class="btn small">%s</summary><form method="'
            'post" action="/admin/chains/save" class="mt" style="display:'
            'flex;gap:8px;align-items:end;flex-wrap:wrap">%s<input type="'
            'hidden" name="id" value="%d">%s%s%s<button class="btn small '
            'navy" type="submit">%s</button></form><div class="mt">%s</div>'
            '</details>' % (
                esc(_("Edit")), csrf_field(acc), c["id"],
                field(_("Chain name"), '<input name="name" value="%s" '
                      'required>' % esc(c["name"])),
                field(_("Owner"), '<input name="owner" value="%s">'
                      % esc(c["owner_name"])),
                field(_("Owner contact"), '<input name="contact" value="%s">'
                      % esc(c["owner_contact"])),
                esc(_("Save")),
                post_button(acc, "/admin/chains/delete", {"id": c["id"]},
                            _("Remove chain (hotels stay)"), "btn small")))
        owner = esc(c["owner_name"]) or '<span class="sub">—</span>'
        if c["owner_contact"]:
            owner += '<div class="sub">%s</div>' % esc(c["owner_contact"])
        rows.append(['<b>%s</b>' % esc(c["name"]), owner,
                     esc(c["hotels"]), links(by_chain.get(c["id"], [])),
                     edit])
    if by_chain.get(None):
        rows.append(['<b>%s</b>' % esc(_("Independent hotels")), "",
                     esc(len(by_chain[None])), links(by_chain[None]), ""])
    create = (
        '<form method="post" action="/admin/chains/save" class="mt" style="'
        'display:flex;gap:8px;align-items:end;flex-wrap:wrap">%s%s%s%s'
        '<button class="btn gold" type="submit">%s</button></form>' % (
            csrf_field(acc),
            field(_("Chain name"), '<input name="name" required>'),
            field(_("Owner"), '<input name="owner">'),
            field(_("Owner contact"), '<input name="contact" '
                  'placeholder="%s">' % esc(_("phone or e-mail"))),
            esc(_("Create chain"))))
    return card(table([_("Chain"), _("Owner"), _("Hotels"), _("Which"), ""],
                      rows, _("No hotels yet.")) + create,
                _("Hotel chains"),
                _("Only a grouping of your list: one owner, several hotels. "
                  "It gives nobody access to any hotel's data."))


def act_chain_save(req):
    cid = services.save_chain(req.conn, req.account, req.f("name"),
                              req.f("owner"), req.f("contact"),
                              chain_id=req.f("id") or None)
    req.audit("chain_saved", target=cid, detail=req.f("name"))
    raise Redirect("/admin/hotels", ("ok", _("Saved.")))


def act_chain_delete(req):
    row = services.delete_chain(req.conn, req.account, req.f("id"))
    req.audit("chain_deleted", target=row["id"], detail=row["name"])
    raise Redirect("/admin/hotels", ("ok", _(
        "Chain removed. Its hotels are independent now.")))


def act_hotel_chain(req):
    services.set_hotel_chain(req.conn, req.account, req.f("hotel"),
                             req.f("chain"))
    req.audit("hotel_chain", target=req.f("hotel"), detail=req.f("chain"))
    raise Redirect("/admin/hotels/%d" % int(req.f("hotel")),
                   ("ok", _("Saved.")))


def act_hotel_create(req):
    hid = services.create_hotel(req.conn, req.account, req.f("name"),
                                req.multi("roles"), req.f("tz"),
                                req.f("planned") or 0)
    if req.f("chain"):
        services.set_hotel_chain(req.conn, req.account, hid,
                                 int(req.f("chain")))
    hotelinfo.save_profile(req.conn, req.account, hid,
                           {"city": req.f("city")})
    hotelinfo.set_status(req.conn, req.account, hid,
                         req.f("status") or "onboarding",
                         _("hotel connected"))
    if req.f("owner_name") or req.f("owner_phone") or req.f("owner_email"):
        hotelinfo.save_contact(req.conn, req.account, hid, "owner",
                               req.f("owner_name"), req.f("owner_phone"),
                               req.f("owner_email"), "")
    req.audit("hotel_created", target=hid, detail=req.f("name"))
    raise Redirect("/admin/rooms?hotel=%d" % hid, ("ok", _(
        "Hotel connected. Now set up its rooms; the hotel's card is in Our "
        "hotels.")))


def page_hotel_delete(req):
    acc, conn = req.account, req.conn
    try:
        hid = int(req.query.get("hotel"))
    except (TypeError, ValueError):
        raise LookupError("hotel")
    hotel = conn.execute("SELECT * FROM hotels WHERE id=?",
                         (hid,)).fetchone()
    if not hotel:
        raise LookupError("hotel")
    foot = services.hotel_footprint(conn, hid)
    body = (
        '<p>%s</p>%s<form method="post" action="/admin/hotels/delete" '
        'class="mt">%s<input type="hidden" name="hotel" value="%d">%s'
        '<button class="btn" style="background:#b42318;color:#fff" '
        'type="submit">%s</button> <a class="btn" href="/admin/hotels">%s</a>'
        '</form>'
        % (esc(_("Everything recorded for this hotel will be erased: staff "
                 "accounts, rooms, day boards, photos, tickets, reports and "
                 "logs. A backup of the whole database is written first.")),
           table([_("Data"), _("Records")],
                 [[esc(t), str(n)] for t, n in sorted(foot.items())],
                 _("No data yet.")),
           csrf_field(acc), hid,
           field(_("Type the hotel name to confirm: %s") % hotel["name"],
                 '<input name="confirm" required autocomplete="off">'),
           esc(_("Delete hotel for good")), esc(_("Cancel"))))
    return req.page(_("Delete hotel"), card(body, hotel["name"]))


def act_hotel_delete(req):
    from . import backup as backup_mod
    app = _app(req)
    try:
        hid = int(req.f("hotel"))
    except (TypeError, ValueError):
        raise LookupError("hotel")
    hotel = req.conn.execute("SELECT name FROM hotels WHERE id=?",
                             (hid,)).fetchone()
    if not hotel:
        raise LookupError("hotel")
    if (req.f("confirm") or "").strip() != hotel["name"]:
        raise Redirect("/admin/hotels/delete?hotel=%d" % hid, ("err", _(
            "The name did not match. Nothing was deleted.")))
    target = backup_mod.make_backup(app.db_path, app.backup_dir, keep=0,
                                    storage_dir=app.storage_dir)
    files = services.delete_hotel(req.conn, req.account, hid,
                                  req.f("confirm"))
    # Photos and reports are moved aside, not destroyed, so the backup
    # together with this folder can bring the hotel back if needed.
    aside = os.path.join(app.storage_dir, "_deleted",
                         "hotel-%d-%s" % (hid, os.path.basename(target)[13:-3]))
    for name in files:
        src = os.path.join(app.storage_dir, os.path.basename(name))
        if os.path.isfile(src):
            os.makedirs(aside, exist_ok=True)
            os.replace(src, os.path.join(aside, os.path.basename(name)))
    req.audit("hotel_deleted", target=hid, detail="%s; backup %s" % (
        hotel["name"], os.path.basename(target)))
    raise Redirect("/admin/hotels", ("ok", _(
        "Hotel deleted. Backup: %s") % os.path.basename(target)))


def act_hotel_role(req):
    services.set_hotel_role_enabled(req.conn, req.account,
                                    int(req.f("hotel")), req.f("role"),
                                    req.f("on") == "1")
    req.audit("hotel_role", target=req.f("hotel"),
              detail="%s=%s" % (req.f("role"), req.f("on")))
    raise Redirect("/admin/hotels/%d" % int(req.f("hotel")))


def act_hotel_integration(req):
    integrations.set_hotel_integration(req.conn, req.account,
                                       int(req.f("hotel")), req.f("kind"),
                                       req.f("on") == "1")
    req.audit("hotel_integration", target=req.f("hotel"),
              detail="%s=%s" % (req.f("kind"), req.f("on")))
    raise Redirect("/admin/hotels/%d" % int(req.f("hotel")))


def act_hotel_sso(req):
    integrations.save_sso_config(
        req.conn, req.account, int(req.f("hotel")), issuer=req.f("issuer"),
        client_id=req.f("client_id"), client_secret=req.f("client_secret"),
        authorize_url=req.f("authorize_url"), token_url=req.f("token_url"),
        jwks_url=req.f("jwks_url"), email_domain=req.f("email_domain"))
    req.audit("sso_saved", target=req.f("hotel"))
    raise Redirect("/admin/hotels/%d" % int(req.f("hotel")), ("ok", _("Saved.")))


def act_hotel_gm(req):
    hotel_id = int(req.f("hotel"))
    if req.conn.execute("SELECT 1 FROM hotels WHERE id=?",
                        (hotel_id,)).fetchone() is None:
        raise LookupError("not found")
    auth.create_account(req.conn, email=req.f("email"),
                        full_name=req.f("name"), role="GM",
                        password=req.f("password"), hotel_id=hotel_id,
                        created_by=req.account["id"], must_change=True)
    req.audit("gm_invited", target=hotel_id, detail=req.f("email"))
    raise Redirect("/admin/hotels/%d" % int(req.f("hotel")), ("ok", _("General Manager account "
                                             "created.")))


def page_operators(req):
    acc, conn = req.account, req.conn
    ops = conn.execute("SELECT * FROM accounts WHERE role='OPERATOR' ORDER BY "
                       "full_name").fetchall()
    rows = [[esc(o["full_name"]), esc(o["email"]),
             pill(_("active") if o["active"] else _("blocked"),
                  "green" if o["active"] else "gray"),
             post_button(acc, "/admin/operators/active", {
                 "id": o["id"], "active": "0" if o["active"] else "1"},
                 _("Deactivate") if o["active"] else _("Activate"))]
            for o in ops]
    form = card('<form method="post" action="/admin/operators/create" style="'
                'display:flex;gap:10px;align-items:end;flex-wrap:wrap">%s%s%s'
                '%s<button class="btn gold" type="submit">%s</button></form>'
                % (csrf_field(acc), field(_("Name"), '<input name="name" '
                                          'required>'),
                   field(_("Email"), '<input type="email" name="email" '
                         'required>'),
                   field(_("Temporary password"), '<input type="password" '
                         'name="password" minlength="10" required>'),
                   esc(_("Create operator"))), _("New operator"),
                _("Operators run the system and support: health, errors, "
                  "backups, PMS sync. They can read every hotel's data; each "
                  "look is logged."))
    return req.page(_("Operators"), form + card(table(
        [_("Name"), _("Email"), _("Status"), "", ""], rows)))


def act_operator_create(req):
    auth.create_account(req.conn, email=req.f("email"),
                        full_name=req.f("name"), role="OPERATOR",
                        password=req.f("password"),
                        created_by=req.account["id"], must_change=True)
    req.audit("operator_created", detail=req.f("email"))
    raise Redirect("/admin/operators", ("ok", _("Saved.")))


def act_operator_active(req):
    row = req.conn.execute("SELECT * FROM accounts WHERE id=? AND "
                           "role='OPERATOR'",
                           (int(req.f("id") or 0),)).fetchone()
    if row is None:
        raise LookupError("not found")
    auth.set_active(req.conn, row["id"], req.f("active") == "1")
    req.audit("operator_active", target=row["id"], detail=req.f("active"))
    raise Redirect("/admin/operators")


# ------------------------------------------------------ operator console

def _app(req):
    return req.h.server.app


def page_operator(req):
    app = _app(req)
    checks = opsconsole.health(req.conn, app.db_path, app.backup_dir)
    rows = [['<b class="lvl-%s">●</b> %s' % (c["level"], esc(c["title"])),
             esc(c["detail"]), esc(c["action"])] for c in checks]
    bad = sum(1 for c in checks if c["level"] == "bad")
    warn = sum(1 for c in checks if c["level"] == "warn")
    summary = '<div class="grid grid-4">%s</div>' % "".join(
        '<div class="card kpi"><div class="k-label">%s</div><div class='
        '"k-value">%s</div><div class="k-note">%s</div></div>' % x for x in [
            (esc(_("Overall")), esc(_("OK")) if not bad and not warn else
             esc(_("Attention")) if not bad else esc(_("Problem")),
             esc(_("%d warnings, %d problems") % (warn, bad))),
            (esc(_("Hotels")), req.conn.execute(
                "SELECT COUNT(*) FROM hotels").fetchone()[0], ""),
            (esc(_("Errors, 7 days")), sum(g["n"] for g in
                                           opsconsole.error_groups(req.conn)),
             esc(_("grouped by cause"))),
            (esc(_("Server time (UTC)")), esc(clock.iso()[11:16]),
             esc(clock.iso()[:10]))])
    tools = ('<div class="q-actions">%s <a class="btn small" href="/operator/'
             'bundle">%s</a> <a class="btn small" href="/operator/outbox">%s</a>'
             '</div><form method="get" action="/operator/request" class="mt" '
             'style="display:flex;gap:10px;align-items:end">%s<button '
             'class="btn navy" type="submit">%s</button></form>'
             % (post_button(req.account, "/operator/backup", {},
                            _("Back up now"), "btn small navy") + " " +
                post_button(req.account, "/operator/cleanup", {},
                            _("Free up space"), "btn small"),
                esc(_("Download support bundle")), esc(_("Mail queue")),
                field(_("Find by request ID"), '<input name="id" '
                      'placeholder="e.g. 3f9a1c2b7d01">'), esc(_("Find"))))
    return req.page(_("System"), summary + card(tools, _("Tools")) + card(
        table([_("Check"), _("State"), _("What to do")], rows),
        _("Health")))


def page_operator_errors(req):
    groups = opsconsole.error_groups(req.conn, days=int(
        req.query.get("days", "7") or 7) if req.query.get(
        "days", "7").isdigit() else 7)
    out = []
    for g in groups:
        out.append(
            '<div class="q-row"><span class="pill %s">×%d</span><div class='
            '"q-main"><h4>%s</h4><p><b>%s</b> %s</p><p><b>%s</b> %s</p><p '
            'class="sub">%s · %s · %s %s · %s %s</p></div><div '
            'class="q-actions"><a class="btn small" href="/operator/error/%d">'
            '%s</a>%s</div></div>'
            % ("red" if g["open_n"] else "gray", g["n"], esc(g["title"]),
               esc(_("Cause:")), esc(g["cause"]), esc(_("What to do:")),
               esc(g["action"]), esc(g["kind"]), esc(g["path"]),
               esc(_("last")), esc(g["last_at"][:16].replace("T", " ")),
               esc(g["people"]), esc(_("people affected")), g["last_id"],
               esc(_("Details")),
               post_button(req.account, "/operator/resolve",
                           {"fp": g["fingerprint"]}, _("Mark solved"))
               if g["open_n"] else pill(_("solved"), "green")))
    return req.page(_("Errors"), card("".join(out) or
                                      '<div class="empty-note">%s</div>'
                                      % esc(_("No errors in this period."))),
                    subtitle=_("Grouped by cause, last 7 days"))


def page_operator_error(req):
    d = opsconsole.error_detail(req.conn, req.int_param("id"))
    body = card('<p><b>%s</b> %s</p><p><b>%s</b> %s</p><p class="sub">%s · '
                '%s %s · %s %s · %s %s</p><pre class="trace">%s</pre>'
                % (esc(_("Cause:")), esc(d["cause"]), esc(_("What to do:")),
                   esc(d["action"]), esc(d["at"]), esc(d["method"]),
                   esc(d["path"]), esc(_("request")), esc(d["request_id"]),
                   esc(_("hotel")), esc(d["hotel_id"] or "—"),
                   esc(d["traceback"])), d["title"])
    return req.page(_("Error details"), body, active="/operator/errors")


def page_operator_request(req):
    rows = opsconsole.find_by_request(req.conn, req.query.get("id", ""))
    return req.page(_("Request"), card(table(
        [_("When"), _("Error"), _("Path"), ""], [
            [esc(r["at"]), esc(r["kind"]), esc(r["path"]),
             '<a href="/operator/error/%d">%s</a>' % (r["id"],
                                                      esc(_("Details")))]
            for r in rows], _("No error was recorded for this request ID."))),
        active="/operator")


def act_operator_resolve(req):
    opsconsole.resolve_group(req.conn, req.account, req.f("fp"))
    req.audit("error_resolved", target=req.f("fp"))
    raise Redirect("/operator/errors")


def act_operator_backup(req):
    from . import backup as backup_mod
    target = backup_mod.make_backup(_app(req).db_path, _app(req).backup_dir,
                                    storage_dir=_app(req).storage_dir)
    req.audit("backup", detail=os.path.basename(target))
    raise Redirect("/operator", ("ok", _("Backup written: %s")
                                 % os.path.basename(target)))


def act_operator_cleanup(req):
    from . import diskcare
    app = _app(req)
    res = diskcare.cleanup(req.conn, app.db_path, app.storage_dir,
                           app.backup_dir)
    st = diskcare.disk_state(os.path.dirname(os.path.abspath(app.db_path)))
    req.audit("cleanup", detail=diskcare.human(res["freed"]))
    raise Redirect("/operator", ("ok", _(
        "Freed %s. Free now: %s (%.0f %%). Backups and hotel data were not "
        "touched.") % (diskcare.human(res["freed"]), diskcare.human(
            st["free"]), st["pct"])))


def operator_bundle(req):
    app = _app(req)
    text = opsconsole.support_bundle(req.conn, app.db_path, app.backup_dir)
    req.audit("support_bundle")
    return Response(text, 200, "text/plain; charset=utf-8", {
        "Content-Disposition": 'attachment; filename="support-bundle.txt"'})


def page_operator_mail(req):
    from . import mailer
    st = mailer.queue_state(req.conn)
    rows = req.conn.execute(
        "SELECT id, to_addr, subject, kind, created_at, sent_at, status, "
        "attempts, next_at, error FROM mail_outbox ORDER BY id DESC LIMIT "
        "100").fetchall()
    label = {"queued": _("Waiting"), "sending": _("Sending"),
             "sent": _("Accepted by mail server"), "failed": _("Failed")}
    head = ('<div class="grid grid-4">%s</div>' % "".join(
        '<div class="card kpi"><div class="k-label">%s</div><div class="'
        'k-value">%s</div><div class="k-note">%s</div></div>'
        % (esc(a), esc(b), esc(c)) for a, b, c in (
            (_("Waiting"), st["pending"], _("oldest: %s min")
             % (st["oldest_minutes"] if st["oldest_minutes"] is not None
                else "—")),
            (_("Failed"), st["failed"], _("gave up")),
            (_("SMTP"), _("set") if st["configured"] else _("not set"),
             _("BB_SMTP_HOST in the environment")),
            (_("Last error"), "", st["last_error"] or "—"))))
    return req.page(_("Mail queue"), head + card(table(
        [_("To"), _("Subject"), _("Kind"), _("Queued"), _("Status"),
         _("Attempts"), _("Next try"), _("Sent"), _("Error")], [
            [esc(r["to_addr"]), esc(r["subject"]), esc(r["kind"]),
             esc(r["created_at"][:16]),
             esc(label.get(r["status"], r["status"])), esc(r["attempts"]),
             esc(r["next_at"][:16] if r["status"] == "queued" else "—"),
             esc(r["sent_at"][:16] or "—"), esc(r["error"])]
            for r in rows]),
        _("Outgoing mail"), _("Message bodies (they may hold reset links) "
                              "are not shown here.")), active="/operator")


def page_operator_hotels(req):
    hotels = services.list_hotels(req.conn, req.account)
    rows = [['<a href="/operator/hotel/%d">%s</a>' % (h["id"], esc(h["name"])),
             esc(h["timezone"]), esc(h["created_at"][:10])] for h in hotels]
    return req.page(_("Hotels"), card(table([_("Hotel"), _("Time zone"),
                                             _("Connected")], rows),
                                      _("Hotels"),
                                      _("Opening a hotel is written to the "
                                        "audit log.")))


def page_operator_hotel(req):
    hid = req.int_param("id")
    snap = opsconsole.hotel_snapshot(req.conn, hid)
    req.audit("operator_viewed_hotel", target=hid)
    h = snap["hotel"]
    board = ", ".join("%s: %d" % (_(b["status"].replace("_", " ")), b["n"])
                      for b in snap["board"]) or _("no board today")
    pms_c = snap["pms"]
    body = (card('<div class="sub">%s</div><div class="sub">%s</div><div '
                 'class="sub">%s</div>' % (
                     esc(_("Roles: %s") % ", ".join(
                         roles_mod.title(r) for r in snap["roles"])),
                     esc(_("Today (%s): %s · rooms %s, out of order %s · open "
                           "tickets %s") % (snap["day"], board,
                                            snap["rooms"]["n"],
                                            snap["rooms"]["ooo"] or 0,
                                            snap["tickets_open"])),
                     esc(_("PMS: %s") % ("%s via %s · %s · %s" % (
                         pms_c["system"], pms_c["source"],
                         pms_c["last_status"] or "—", pms_c["last_detail"])
                         if pms_c else _("not connected")))),
                 h["name"], h["timezone"]) +
            card(table([_("Name"), _("Role"), _("Sign-in"), _("Status")], [
                [esc(p["full_name"]), esc(roles_mod.title(p["role"])),
                 esc(p["email"] or p["phone"]),
                 pill(_("active") if p["active"] else _("blocked"),
                      "green" if p["active"] else "gray")]
                for p in snap["people"]]), _("People")) +
            card(table([_("When"), _("Status"), _("Details")], [
                [esc(r["at"][:16]), esc(r["status"]), esc(r["detail"])]
                for r in snap["pms_log"]]), _("PMS sync")) +
            card(table([_("When"), _("Error"), _("Path"), ""], [
                [esc(e["at"][:16]), esc(e["kind"]), esc(e["path"]),
                 '<a href="/operator/error/%d">%s</a>' % (
                     e["id"], esc(_("Details")))] for e in snap["errors"]]),
                _("Errors in this hotel")) +
            card(table([_("When"), _("Who"), _("Action"), _("Target")], [
                [esc(a["at"][:16]), esc(a["full_name"] or "—"),
                 esc(a["action"]), esc(a["target"])] for a in snap["audit"]]),
                _("Audit log")) +
            (hotel_ops_form(req, h, "/operator/hotel/%d" % hid)
             if roles_mod.has_cap(req.account, "platform.tech") else "") +
            card(table([_("Who"), _("Action"), _("Room"), _("Details")], [
                [esc(j["full_name"]), esc(j["action"]),
                 esc(j["room_number"]), esc(j["details"])]
                for j in snap["journal"]]), _("Today's journal")))
    return req.page(h["name"], body, active="/operator/hotels",
                    subtitle=_("Read-only support view"))


def page_operator_audit(req):
    """The Owner's journal is the SERVICE journal (owner remark,
    09.12 late): updates, errors, tests, backups, system state and
    platform events.  Hotel staff activity -- a housekeeper signing
    in, a password change -- is not here; it stays in the hotel's own
    records and the per-hotel support view."""
    conn = req.conn
    q = req.query
    period = q.get("period") or ""
    since = None
    if period == "today":
        since = clock.iso(clock.now_utc().replace(hour=0, minute=0,
                                                  second=0, microsecond=0))
    elif period in ("7", "30"):
        from datetime import timedelta
        since = clock.iso(clock.now_utc() - timedelta(days=int(period)))
    rows = opsconsole.service_events(
        conn, kind=q.get("kind") or None,
        important=q.get("important") == "1", since=since)
    form = ('<form method="get" action="/operator/audit" style="display:flex;'
            'gap:10px;align-items:end;flex-wrap:wrap">%s%s<label>'
            '<input type="checkbox" name="important" value="1"%s> %s'
            '</label><button class="btn navy" type="submit">%s</button></form>'
            % (field(_("Kind"), '<select name="kind">%s</select>' % options(
                   [(k, _(v)) for k, v in
                    opsconsole.SERVICE_KIND_LABELS.items()],
                   q.get("kind", ""), _("All kinds"))),
               field(_("Period"), '<select name="period">%s</select>'
                     % options([("today", _("Today")),
                                ("7", _("Last 7 days")),
                                ("30", _("Last 30 days"))],
                               period, _("All time"))),
               " checked" if q.get("important") == "1" else "",
               esc(_("Important only")), esc(_("Filter"))))
    lines, day = [], None
    for r in rows:
        line = opsconsole.service_line(conn, r)
        if line["day"] != day:
            day = line["day"]
            lines.append('<h3 class="mt">%s</h3>' % esc(day))
        more = ""
        bits = []
        if line["target"]:
            bits.append("%s: %s" % (_("Target"), line["target"]))
        if line["detail"]:
            bits.append(line["detail"])
        if bits:
            more = ('<details><summary>%s</summary><div class="sub">%s'
                    '</div></details>' % (esc(_("Details")),
                                         esc(" · ".join(bits))))
        lines.append(
            '<div style="display:flex;gap:10px;align-items:baseline;'
            'padding:6px 0;border-bottom:1px solid var(--line)">'
            '<span class="pill %s">%s</span><span style="white-space:nowrap">'
            '%s</span><span>%s%s</span></div>'
            % (line["colour"], esc(line["icon"]), esc(line["hm"]),
               esc(line["sentence"]), more))
    body = card(form) + card("".join(lines) or '<div class="empty-note">'
                             '%s</div>' % esc(_("Nothing in the journal "
                                                "for this filter.")),
                             _("Service journal"),
                             _("The service itself: updates, errors, "
                               "tests, backups and the platform. What "
                               "hotel staff do inside a hotel is the "
                               "hotel's own record, not this journal."))
    return req.page(_("Service journal"), body)


# ------------------------------------------------------------------- API

def api_handler(req):
    h = req.h
    raw = (h.headers.get("Authorization") or "")
    token = raw[7:].strip() if raw.lower().startswith("bearer ") else ""
    row = integrations.resolve_api_token(req.conn, token)
    if row is None:
        return h._send(json.dumps({"error": "unauthorized"}), 401,
                       "application/json", {"WWW-Authenticate": "Bearer"})
    resource = req.params.get("resource", "")
    try:
        payload = integrations.api_payload(req.conn, row, resource,
                                           req.query)
    except LookupError:
        return h._send(json.dumps({"error": "not found"}), 404,
                       "application/json")
    except ValueError as exc:
        return h._send(json.dumps({"error": str(exc)}), 400,
                       "application/json")
    auth.audit(req.conn, None, "api_call", target=resource,
               detail="key %s" % row["prefix"], hotel_id=row["hotel_id"],
               ip=req.ip)
    return h._send(json.dumps(payload, ensure_ascii=False), 200,
                   "application/json; charset=utf-8")


def root(req):
    if req.account is None:
        raise Redirect("/login")
    from .web import is_phone
    raise Redirect(home_for(req.account, is_phone(
        req.h.headers.get("User-Agent", ""))))


# ------------------------------------------------------------- register


# ------------------------------------------------- per-hotel health check

LEVEL_PILL = {"ok": ("OK", "green"), "warn": ("Attention", "amber"),
              "bad": ("Problem", "red")}


def _level_pill(level):
    text, color = LEVEL_PILL.get(level, ("—", "gray"))
    return pill(_(text), color)


def page_hotel_checks(req):
    conn = req.conn
    last = hotelcheck.latest(conn)
    rows = []
    for h in conn.execute("SELECT id, name FROM hotels ORDER BY name"):
        c = last.get(h["id"])
        rows.append([
            esc(h["name"]),
            _level_pill(c["level"]) if c else esc(_("not checked yet")),
            esc("%s · %s" % (clock.local_hm(conn, h["id"], c["finished_at"])
                             + " " + c["finished_at"][:10],
                             _("night") if c["trigger"] == "nightly"
                             else _("by hand"))) if c else "",
            (esc(_("%d problems, %d warnings") % (c["problems"],
                                                  c["warnings"]))
             if c else ""),
            post_button(req.account, "/operator/hotel-checks/run",
                        {"hotel": h["id"]}, _("Check"), "btn small navy") +
            (' <a class="btn small" href="/operator/hotel-checks/%d">%s</a>'
             % (c["id"], esc(_("Result"))) if c else "")])
    intro = ('<p class="sub">%s</p><div class="q-actions">%s</div>' % (
        esc(_("Checks only read the hotel's data: staff working in the "
              "hotel do not notice them. Every night at 3:00-5:00 hotel "
              "time each hotel is checked by itself; on a problem the owner "
              "and operators get an e-mail.")),
        post_button(req.account, "/operator/hotel-checks/run",
                    {"hotel": "all"}, _("Check all hotels"), "btn gold")))
    return req.page(_("Hotel checks"), card(intro) + card(table(
        [_("Hotel"), _("Result"), _("When"), _("Found"), ""], rows,
        _("No hotels yet.")), _("Hotels")), active="/operator/hotel-checks")


def act_hotel_checks_run(req):
    app = _app(req)
    which = req.f("hotel")
    if which == "all":
        ids = hotelcheck.run_all(req.conn, app.db_path, app.storage_dir,
                                 app.backup_dir, req.account)
        req.audit("hotel_check", detail="all (%d)" % len(ids))
        raise Redirect("/operator/hotel-checks",
                       ("ok", _("%d hotels checked.") % len(ids)))
    cid = hotelcheck.run(req.conn, app.db_path, int(which or 0),
                         app.storage_dir, app.backup_dir, req.account)
    req.audit("hotel_check", target=which)
    raise Redirect("/operator/hotel-checks/%d" % cid)


def page_hotel_check(req):
    conn = req.conn
    c = hotelcheck.get(conn, req.params["id"])
    results = json.loads(c["results"])
    blocks = []
    for key, title in hotelcheck.GROUPS:
        items = [r for r in results if r["group"] == key]
        if not items:
            continue
        blocks.append(card(table([_("Check"), _("Result"), _("What we "
                                                             "found"),
                                  _("What to do")], [
            [esc(_(r["title"])), _level_pill(r["level"]), esc(r["detail"]),
             esc(r["action"]) or "—"] for r in items]), _(title)))
    hist = table([_("When"), _("How"), _("By"), _("Result"), ""], [
        [esc(h["finished_at"][:16].replace("T", " ")),
         esc(_("night") if h["trigger"] == "nightly" else _("by hand")),
         esc(h["by_name"] or "—"), _level_pill(h["level"]),
         '<a href="/operator/hotel-checks/%d">%s</a>' % (h["id"],
                                                        esc(_("Open")))]
        for h in hotelcheck.history(conn, c["hotel_id"])])
    head = ('<div class="q-actions">%s <a class="btn small" href="/operator/'
            'hotel-checks/%d.xlsx">%s</a> <a class="btn small" href="/'
            'operator/hotel-checks">%s</a></div><p class="sub mt">%s</p>' % (
                post_button(req.account, "/operator/hotel-checks/run",
                            {"hotel": c["hotel_id"]}, _("Check again"),
                            "btn small navy"), c["id"],
                esc(_("Download report")), esc(_("All hotels")),
                esc(_("%s · %s · %d problems, %d warnings") % (
                    c["finished_at"][:16].replace("T", " ") + " UTC",
                    _("night") if c["trigger"] == "nightly" else
                    _("by hand") + (" (%s)" % c["by_name"] if c["by_name"]
                                    else ""),
                    c["problems"], c["warnings"]))))
    return req.page(_("Hotel check: %s") % c["hotel_name"],
                    card(head) + "".join(blocks) + card(hist, _("History")),
                    active="/operator/hotel-checks")


def hotel_check_xlsx(req):
    c = hotelcheck.get(req.conn, req.params["id"])
    rows = [[_("Hotel check"), c["hotel_name"]],
            [_("When (UTC)"), c["finished_at"].replace("T", " ")],
            [_("Result"), _(LEVEL_PILL[c["level"]][0])], [],
            [_("Area"), _("Check"), _("Result"), _("What we found"),
             _("What to do")]]
    names = dict(hotelcheck.GROUPS)
    for r in json.loads(c["results"]):
        rows.append([_(names.get(r["group"], r["group"])), _(r["title"]),
                     _(LEVEL_PILL[r["level"]][0]), r["detail"], r["action"]])
    return Response(xlsxio.write_rows(rows, "Check"), 200,
                    "application/vnd.openxmlformats-officedocument."
                    "spreadsheetml.sheet",
                    {"Content-Disposition": 'attachment; filename="hotel-'
                     'check-%d.xlsx"' % c["id"]})

def register(app):
    G, P = "GET", "POST"
    app.add(G, "/", "AUTH", root, public=True)
    app.add(G, "/login", "AUTH", page_login, public=True)
    app.add(P, "/login", "AUTH", act_login, public=True)
    app.add(G, "/forgot", "AUTH", page_forgot, public=True)
    app.add(P, "/forgot", "AUTH", act_forgot, public=True)
    app.add(G, "/reset", "AUTH", page_reset, public=True)
    app.add(P, "/reset", "AUTH", act_reset, public=True)
    app.add(G, "/sso/start", "AUTH", sso_start_raw, raw=True, public=True)
    app.add(G, "/sso/callback", "AUTH", sso_callback, public=True)
    app.add(P, "/logout", "AUTH", act_logout)
    app.add(G, "/profile", "AUTH", page_profile)
    app.add(G, "/profile/first-password", "AUTH", page_first_password)
    app.add(P, "/profile/first-password", "AUTH", act_password)
    app.add(P, "/profile/password", "AUTH", act_password)
    app.add(P, "/profile/lang", "AUTH", act_lang)
    app.add(G, "/staff", "HOTEL:staff.view", page_staff)
    app.add(P, "/staff/create", "HOTEL:staff.manage", act_staff_create)
    app.add(P, "/staff/invite", "HOTEL:staff.manage", act_staff_invite)
    app.add(G, "/welcome", "AUTH", page_welcome, public=True)
    app.add(P, "/welcome", "AUTH", act_welcome, public=True)
    app.add(P, "/staff/role", "HOTEL:staff.manage", act_staff_role)
    app.add(P, "/staff/active", "HOTEL:staff.manage", act_staff_active)
    app.add(P, "/staff/password", "HOTEL:staff.manage", act_staff_password)
    app.add(P, "/staff/details", "HOTEL:staff.manage", act_staff_details)
    app.add(G, "/settings", ("settings.view", "standards.manage"),
            page_settings)
    app.add(P, "/admin/hotels/ops", ("hotels.manage", "platform.tech"),
            act_settings_hotel)
    app.add(P, "/settings/hierarchy", "HOTEL:settings.manage",
            act_hierarchy)
    app.add(P, "/admin/hotels/hierarchy", "hotels.manage", act_hierarchy)
    app.add(P, "/settings/standard", "HOTEL:standards.manage",
            act_standard_add)
    app.add(P, "/settings/standard-edit", "HOTEL:standards.manage",
            act_standard_edit)
    app.add(P, "/settings/vacation", ("vacation.manage", "hotels.manage"),
            act_vacation)
    app.add(P, "/settings/vacation-cancel",
            ("vacation.manage", "hotels.manage"), act_vacation_cancel)
    app.add(P, "/pms/save", "hotels.manage", act_pms_save)
    app.add(P, "/pms/writeback", "hotels.manage", act_pms_writeback)
    app.add(P, "/pms/preview", "hotels.manage", act_pms_preview)
    app.add(P, "/pms/sync", "hotels.manage", act_pms_sync)
    app.add(P, "/integrations/token", "HOTEL:integrations.manage",
            act_token_create)
    app.add(P, "/integrations/token-revoke", "HOTEL:integrations.manage",
            act_token_revoke)
    app.add(P, "/integrations/webhook", "HOTEL:integrations.manage",
            act_webhook_create)
    app.add(P, "/integrations/webhook-toggle", "HOTEL:integrations.manage",
            act_webhook_toggle)
    # The old GM-contour address stays registered under the Owner's
    # cap, so hotel staff get a clear refusal instead of a dead link.
    app.add(G, "/room-stock", "hotels.manage", page_room_stock)
    app.add(G, "/admin/rooms", "hotels.manage", page_room_stock)
    app.add(P, "/admin/rooms/build", "hotels.manage", act_room_build)
    app.add(P, "/admin/rooms/add", "hotels.manage", act_room_add)
    app.add(P, "/admin/rooms/toggle", "hotels.manage", act_room_toggle)
    app.add(P, "/admin/rooms/delete", "hotels.manage", act_room_delete)
    app.add(P, "/admin/rooms/planned", "hotels.manage", act_rooms_planned)
    app.add(G, "/admin/hotels/delete", "hotels.manage", page_hotel_delete)
    app.add(P, "/admin/hotels/delete", "hotels.manage", act_hotel_delete)
    from . import hotelcard
    app.add(G, "/admin/hotels", "hotels.manage", hotelcard.page_list)
    hotelcard.register(app)
    from . import mailpages, movepages
    movepages.register(app)
    mailpages.register(app)
    app.add(P, "/admin/hotels/create", "hotels.manage", act_hotel_create)
    app.add(P, "/admin/hotels/role", "hotels.manage", act_hotel_role)
    app.add(P, "/admin/hotels/integration", "hotels.manage",
            act_hotel_integration)
    app.add(P, "/admin/hotels/sso", "hotels.manage", act_hotel_sso)
    app.add(P, "/admin/hotels/gm", "hotels.manage", act_hotel_gm)
    app.add(P, "/admin/hotels/chain", "hotels.manage", act_hotel_chain)
    app.add(P, "/admin/chains/save", "hotels.manage", act_chain_save)
    app.add(P, "/admin/chains/delete", "hotels.manage", act_chain_delete)
    app.add(G, "/admin/operators", "hotels.manage", page_operators)
    app.add(P, "/admin/operators/create", "hotels.manage",
            act_operator_create)
    app.add(P, "/admin/operators/active", "hotels.manage",
            act_operator_active)
    app.add(G, "/operator", "platform.tech", page_operator)
    app.add(G, "/operator/errors", "platform.tech", page_operator_errors)
    app.add(G, r"/operator/error/(?P<id>\d+)", "platform.tech",
            page_operator_error)
    app.add(G, "/operator/request", "platform.tech", page_operator_request)
    app.add(P, "/operator/resolve", "platform.tech", act_operator_resolve)
    app.add(P, "/operator/backup", "platform.tech", act_operator_backup)
    app.add(P, "/operator/cleanup", "platform.tech", act_operator_cleanup)
    app.add(G, "/operator/bundle", "platform.tech", operator_bundle)
    # the product's sending queue (the mail server page is /operator/mail)
    app.add(G, "/operator/outbox", "platform.tech", page_operator_mail)
    app.add(G, "/operator/hotels", "platform.view_hotels",
            page_operator_hotels)
    app.add(G, r"/operator/hotel/(?P<id>\d+)", "platform.view_hotels",
            page_operator_hotel)
    app.add(G, "/operator/audit", "platform.tech", page_operator_audit)
    app.add(G, "/operator/hotel-checks", "platform.tech", page_hotel_checks)
    app.add(P, "/operator/hotel-checks/run", "platform.tech",
            act_hotel_checks_run)
    app.add(G, r"/operator/hotel-checks/(?P<id>\d+)", "platform.tech",
            page_hotel_check)
    app.add(G, r"/operator/hotel-checks/(?P<id>\d+)\.xlsx", "platform.tech",
            hotel_check_xlsx)
    app.add(G, r"/api/v1/(?P<resource>[a-z]+)", "AUTH", api_handler,
            raw=True, public=True)
