"""Connect a hotel, step by step (owner decision 09.12, evening).

One wizard on the Owner's contour, five steps, each one a screen of
its own: 1 hotel data, 2 room stock, 3 PMS connection, 4 roles,
5 General Manager invite.  Every step reuses the service functions
the hotel card uses -- `services.create_hotel`, the room stock
builder, `pms.save_connection`, `services.set_hotel_role_enabled`,
`auth.create_account` plus a password-reset link by e-mail -- so the
wizard and the card can never drift apart.  The Owner can leave after
any step and come back: the hotel exists from step 1 on, and its card
holds the same forms.
"""
import secrets

from . import auth, hotelinfo, mailer, pms, services
from . import roles as roles_mod
from .adminpages import TIMEZONES, _pms_block, _stock_body
from .i18n import _
from .web import Redirect, card, csrf_field, esc, field, options, pill, \
    post_button, table

G, P = "GET", "POST"

STEPS = (("1", "Hotel"), ("2", "Rooms"), ("3", "PMS connection"),
         ("4", "Roles"), ("5", "General Manager"))


def _hotel(req):
    try:
        hid = int(req.query.get("hotel") or req.f("hotel"))
    except (TypeError, ValueError):
        raise LookupError("hotel")
    row = req.conn.execute("SELECT * FROM hotels WHERE id=?",
                           (hid,)).fetchone()
    if row is None:
        raise LookupError("hotel")
    return row


def _steps_html(step, hid):
    items = []
    for num, label in STEPS:
        text = esc(_(label))
        before = step == "done" or (str(step).isdigit()
                                    and int(num) < int(step))
        if hid and before:
            items.append('<a href="/admin/connect?step=%s&hotel=%d">%s. %s'
                         '</a>' % (num, hid, num, text))
        elif num == str(step):
            items.append('<b>%s. %s</b>' % (num, text))
        else:
            items.append('<span>%s. %s</span>' % (num, text))
    return '<nav class="subtabs">%s</nav>' % "".join(items)


def _next(step, hid, label=None):
    return ('<p class="mt"><a class="btn gold" href="/admin/connect?step='
            '%s&hotel=%d">%s</a></p>' % (step, hid,
                                         esc(label or _("Continue"))))


def page_connect(req):
    acc, conn = req.account, req.conn
    step = req.query.get("step") or "1"
    if req.path == "/admin/connect/rooms":
        step = "2"      # the stock builder's preview form lands here
    if step == "1":
        chains = services.list_chains(conn, acc)
        form = (
            '<form method="post" action="/admin/connect/create"><div '
            'class="grid grid-2">%s%s%s%s%s%s</div><div class="grid '
            'grid-3">%s%s%s</div><button class="btn gold" type="submit">'
            '%s</button></form>'
            % (csrf_field(acc) + field(_("Hotel name"), '<input '
                                       'name="name" required>'),
               field(_("City"), '<input name="city">'),
               field(_("Total rooms"), '<input type="number" '
                     'name="planned" min="0" max="20000" placeholder="120">',
                     _("Buildings, floors and numbering come in the next "
                       "step.")),
               field(_("Time zone"), '<select name="tz">%s</select>'
                     % options([(z, z) for z in TIMEZONES],
                               "America/Edmonton")),
               field(_("Chain"), '<select name="chain">%s</select>'
                     % options([(c["id"], c["name"]) for c in chains],
                               blank=_("Independent hotel"))),
               field(_("Status"), '<select name="status">%s</select>'
                     % options([(k, _(t)) for k, t in hotelinfo.STATUSES],
                               "onboarding")),
               field(_("Owner's name"), '<input name="owner_name">'),
               field(_("Owner's phone"), '<input type="tel" '
                     'name="owner_phone">'),
               field(_("Owner's e-mail"), '<input type="email" '
                     'name="owner_email">'),
               esc(_("Create the hotel and continue"))))
        body = _steps_html("1", None) + card(
            form, _("Step 1 of 5: the hotel"),
            _("Rooms, the PMS connection, roles and the General Manager "
              "follow, one step at a time."))
        return req.page(_("Connect a hotel"), body,
                        active="/admin/connect")
    hotel = _hotel(req)
    hid = hotel["id"]
    head = _steps_html(step, hid)
    if step == "2":
        body = head + _stock_body(req, hid, "/admin/connect/rooms") \
            + _next("3", hid, _("Continue to the PMS connection"))
    elif step == "3":
        body = head + _pms_block(req, hid,
                                 "/admin/connect?step=3&hotel=%d" % hid) \
            + _next("4", hid, _("Continue to roles"))
    elif step == "4":
        enabled = services.hotel_enabled_roles(conn, hid)
        toggles = " ".join(
            post_button(acc, "/admin/connect/role", {
                "hotel": hid, "role": r,
                "on": "0" if r in enabled else "1"},
                ("✓ " if r in enabled else "+ ") + roles_mod.title(r),
                "btn small navy" if r in enabled else "btn small")
            for r in roles_mod.hotel_roles())
        from .adminpages import _hierarchy_body
        body = head + card(
            '<div class="sub">%s: %s</div><div class="mt">%s</div>'
            % (esc(_("Roles in this hotel")),
               esc(", ".join(roles_mod.title(r) for r in enabled)),
               toggles),
            _("Step 4 of 5: roles"),
            _("The General Manager role is always on. Switch on the "
              "roles this hotel works with; accounts can only be "
              "created for roles that are on.")) \
            + _hierarchy_body(req, hid, "/admin/connect") \
            + _next("5", hid, _("Continue to the General Manager"))
    elif step == "5":
        gms = conn.execute(
            "SELECT full_name, email FROM accounts WHERE hotel_id=? "
            "AND role='GM'", (hid,)).fetchall()
        invited = ""
        if gms:
            invited = '<p class="sub">%s: %s</p>' % (
                esc(_("Invited")), esc(", ".join(
                    "%s <%s>" % (g["full_name"], g["email"]) for g in gms)))
        form = (
            '<form method="post" action="/admin/connect/gm" '
            'style="display:flex;gap:10px;align-items:end;flex-wrap:wrap">'
            '%s<input type="hidden" name="hotel" value="%d">%s%s<button '
            'class="btn gold" type="submit">%s</button></form>'
            % (csrf_field(acc), hid,
               field(_("GM name"), '<input name="name" required>'),
               field(_("GM e-mail"), '<input type="email" name="email" '
                     'required>'),
               esc(_("Invite the General Manager"))))
        body = head + card(
            invited + form, _("Step 5 of 5: the General Manager"),
            _("The account is created at once and the General Manager "
              "gets an e-mail with a link to choose a password."))
    elif step == "done":
        n_rooms = conn.execute("SELECT COUNT(*) FROM rooms WHERE "
                               "hotel_id=?", (hid,)).fetchone()[0]
        c = pms.get_connection(conn, hid)
        enabled = services.hotel_enabled_roles(conn, hid)
        gms = conn.execute(
            "SELECT full_name, email FROM accounts WHERE hotel_id=? "
            "AND role='GM'", (hid,)).fetchall()
        rows = [
            [_("Rooms set up"), str(n_rooms)],
            [_("PMS connection"),
             pill(_("on"), "green") if c and c["active"]
             else pill(_("not switched on"), "gray")],
            [_("Roles on"), esc(", ".join(roles_mod.title(r)
                                          for r in enabled))],
            [_("General Manager"),
             esc(", ".join("%s <%s>" % (g["full_name"], g["email"])
                           for g in gms)) or esc(_("not invited yet"))],
        ]
        body = head + card(
            table([_("Part"), _("State")], rows)
            + '<p class="mt"><a class="btn gold" href="/admin/hotels/%d">'
              '%s</a></p>' % (hid, esc(_("Open the hotel's card"))),
            _("Connected: %s") % hotel["name"],
            _("Everything above can be changed later on the hotel's "
              "card."))
    else:
        raise LookupError("step")
    return req.page(_("Connect a hotel"), body, active="/admin/connect")


def act_connect_create(req):
    hid = services.create_hotel(req.conn, req.account, req.f("name"),
                                ["GM"], req.f("tz"),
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
    raise Redirect("/admin/connect?step=2&hotel=%d" % hid,
                   ("ok", _("Hotel created. Now its rooms.")))


def act_connect_role(req):
    hotel = _hotel(req)
    services.set_hotel_role_enabled(req.conn, req.account, hotel["id"],
                                    req.f("role"), req.f("on") == "1")
    raise Redirect("/admin/connect?step=4&hotel=%d" % hotel["id"])


def act_connect_gm(req):
    hotel = _hotel(req)
    email = req.f("email")
    auth.create_account(req.conn, email=email,
                        full_name=req.f("name"), role="GM",
                        password=secrets.token_urlsafe(18),
                        hotel_id=hotel["id"], created_by=req.account["id"],
                        must_change=True)
    token = auth.create_password_reset(req.conn, email)
    if token:
        base = req.h.server.app.public_origin or (
            "http://" + req.h.headers.get("Host", "localhost"))
        mailer.queue(
            req.conn, email, _("Welcome to BellmanBoard"),
            _("Your General Manager account at %s is ready.\nOpen this "
              "link within one hour to choose your password:\n"
              "%s/reset?token=%s\n") % (hotel["name"], base, token),
            kind="reset", hotel_id=hotel["id"])
        req.conn.commit()
        mailer.kick(req.h.server.app.db_path)
    req.audit("gm_invited", target=hotel["id"], detail=email)
    raise Redirect("/admin/connect?step=done&hotel=%d" % hotel["id"],
                   ("ok", _("General Manager account created.")))


def register(app):
    cap = "hotels.manage"
    app.add(G, "/admin/connect", cap, page_connect)
    app.add(P, "/admin/connect/create", cap, act_connect_create)
    app.add(P, "/admin/connect/role", cap, act_connect_role)
    from .adminpages import act_hierarchy
    app.add(P, "/admin/connect/hierarchy", cap, act_hierarchy)
    app.add(P, "/admin/connect/gm", cap, act_connect_gm)
    # the room stock builder inside step 2 (same actions as /admin/rooms)
    from .adminpages import act_room_add, act_room_build, act_room_delete, \
        act_room_toggle, act_rooms_planned
    app.add(G, "/admin/connect/rooms", cap, page_connect)
    app.add(P, "/admin/connect/rooms/build", cap, act_room_build)
    app.add(P, "/admin/connect/rooms/add", cap, act_room_add)
    app.add(P, "/admin/connect/rooms/toggle", cap, act_room_toggle)
    app.add(P, "/admin/connect/rooms/delete", cap, act_room_delete)
    app.add(P, "/admin/connect/rooms/planned", cap, act_rooms_planned)
