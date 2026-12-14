"""Owner menu -> System -> Mail server (owner, 13.12): the product's own
mail on its own server -- status, the DNS records with their live state,
the mailboxes.  Only the platform owner and the system administrator
(cap platform.mail); every hotel role gets 403 and never sees the menu
item.  The checks are honest: the page says "mail works" only when every
piece is in place, and names the missing piece and the step otherwise.
"""
import threading
import time

from . import mailer, mailserver
from .i18n import _
from .web import Redirect, card, csrf_field, esc, field, pill, row_edit, table

G, P = "GET", "POST"
_CACHE = {}
_LOCK = threading.Lock()
CACHE_SECONDS = 300

_PILL = {"ok": ("green", "OK"), "missing": ("red", "Missing"),
         "wrong": ("red", "Wrong value"), "unknown": ("amber", "Unknown"),
         "blocked": ("red", "Blocked"), "invalid": ("red", "Not valid"),
         "expiring": ("amber", "Expires soon"), "off": ("red", "Not running"),
         "warn": ("amber", "Check")}


def _p(state):
    colour, word = _PILL.get(state, ("gray", state))
    return pill(_(word), colour)


def _run_checks(cfg):
    """All live checks; the slow ones (DNS, port 25, TLS) in one go."""
    res = {"at": time.time()}
    res["dns"] = mailserver.dns_state(cfg)
    res["out25"] = mailserver.outbound_25()
    res["services"] = mailserver.service_states()
    res["ports"] = mailserver.local_ports()
    res["tls"] = mailserver.tls_state(cfg)
    res["queue"] = mailserver.queue_size()
    return res


def _checks(cfg, fresh=False):
    """Cached for five minutes; the first look starts them in the
    background and the page refreshes itself until they are in."""
    key = (cfg["domain"], cfg["host"], cfg["ip"], cfg["dir"])
    with _LOCK:
        hit = _CACHE.get(key)
        if hit and hit.get("running"):
            return None
        if hit and not fresh and time.time() - hit["at"] < CACHE_SECONDS:
            return hit
        _CACHE[key] = {"running": True, "at": time.time()}

    def work():
        try:
            res = _run_checks(cfg)
        except Exception as exc:                      # noqa: BLE001
            res = {"at": time.time(), "error": str(exc)}
        with _LOCK:
            _CACHE[key] = res
    threading.Thread(target=work, daemon=True, name="bb-mail-check").start()
    return None


def _missing_steps(cfg, chk, boxes):
    """[(text, owner step)] -- everything that stops mail from working."""
    steps = []
    if not mailserver.installed(cfg):
        return [(_("The mail service is not installed on this server."),
                 _("System administrator: run deploy/mail/setup-mail.sh "
                   "once as root (see RUNBOOK, Mail server)."))]
    off = [u for u, st in chk["services"].items() if st != "active"]
    if off:
        steps.append((_("Not running: %s") % ", ".join(off), _(
            "System administrator: sudo systemctl restart %s; then look at "
            "journalctl -u %s.") % (" ".join(off), off[0])))
    if not mailserver.writable(cfg):
        steps.append((_("The panel cannot write the mail files in %s, so "
                        "mailboxes cannot be created.") % cfg["dir"], _(
            "System administrator: run deploy/mail/setup-mail.sh again (it "
            "gives the panel write access to this folder only), then "
            "sudo systemctl restart bellmanboard.")))
    # checked from this server itself, so a firewall is never the cause
    # here: a port that does not answer is a service not listening
    closed = [str(p) for p, ok in chk["ports"].items() if not ok]
    if closed:
        steps.append((_("No answer on this server on: %s") % ", ".join(
            closed), _(
            "System administrator: the mail service behind these ports is "
            "not listening -- sudo ss -ltnp | grep -E ':(25|465|587|993) ', "
            "then sudo systemctl restart postfix dovecot and look at "
            "journalctl -u postfix -u dovecot.")))
    if chk["out25"]["state"] != "ok":
        steps.append((_("Outbound port 25 is blocked: this server cannot "
                        "hand mail to other mail servers."), _(
            "Owner: open a ticket at Vultr (Support -> New ticket) asking to "
            "unblock outbound SMTP port 25 for the instance %s, for the "
            "company's own business mail (a few dozen messages a day, SPF, "
            "DKIM and DMARC in place). Vultr decides case by case.")
            % (cfg["ip"] or _("of this server"))))
    for rec in chk["dns"]:
        if rec["state"] == "ok":
            continue
        if rec["key"] == "ptr":
            steps.append((_("Reverse DNS of %s does not name %s.")
                           % (cfg["ip"], cfg["host"]), _(
                "Owner: Vultr -> the instance -> Settings -> IPv4 -> Reverse "
                "DNS: set %s to %s (takes effect within hours).")
                % (cfg["ip"], cfg["host"])))
        elif rec["want"]:
            steps.append((_("DNS %s record %s: %s") % (
                rec["type"], rec["host_field"] or "@",
                _(_PILL.get(rec["state"], ("", rec["state"]))[1])), _(
                "Owner: Porkbun -> bellmanboard.com -> DNS: set it to the "
                "value in the table below.")))
    if chk["tls"]["state"] != "ok":
        steps.append((_("No valid TLS certificate for %s.") % cfg["host"], _(
            "It arrives by itself within a day once the A record of %s "
            "points here (System administrator can run "
            "/usr/local/sbin/bellmanboard-mail-cert).") % cfg["host"]))
    if not boxes:
        steps.append((_("No mailbox yet."), _("Create the first one below; "
                                              "it also receives "
                                              "postmaster@ and abuse@.")))
    return steps


def page_mail(req):
    mailserver.require(req.account)
    cfg = mailserver.config()
    conn = req.conn
    boxes = mailserver.list_boxes(conn)
    chk = _checks(cfg, fresh=req.query.get("fresh") == "1")
    body = []
    if not cfg["domain"] or not cfg["ip"]:
        body.append(card('<p>%s</p>' % esc(_(
            "Set BB_MAIL_DOMAIN, BB_MAIL_HOST and BB_MAIL_IP in "
            "env.production and restart the app.")), _("Not configured")))
        return req.page(_("Mail server"), "".join(body),
                        active="/operator/mail")
    if chk is None:
        body.append('<meta http-equiv="refresh" content="3">' + card(
            '<p>%s</p>' % esc(_("Checking the mail server, its ports and the "
                                "domain's DNS... this page refreshes by "
                                "itself.")), _("Checking")))
    elif "error" in chk:
        body.append(card('<p>%s</p>' % esc(chk["error"]), _("Check failed")))
    else:
        steps = _missing_steps(cfg, chk, boxes)
        if not steps:
            head = ('<div class="attn-box calm"><span class="attn-dot green">'
                    '</span>%s</div>' % esc(_(
                        "Mail works: the service runs, other mail servers "
                        "can be reached, and the DNS records, reverse DNS "
                        "and certificate are in place.")))
        else:
            head = ('<div class="attn-box"><div class="attn-title">%s</div>'
                    '%s</div>' % (esc(_("Mail does not fully work yet -- "
                                        "what is missing")), "".join(
                        '<div class="attn-row red" style="display:block">'
                        '<div>%s</div><div class="sub" style="font-weight:'
                        '500;color:var(--ink);margin-top:3px">%s</div></div>'
                        % (esc(t), esc(s)) for t, s in steps)))
        body.append(head)
        body.append(_service_card(cfg, chk))
        body.append(_dns_card(cfg, chk))
    body.append(_boxes_card(req, cfg, boxes))
    body.append(_apps_card(cfg))
    when = ""
    if chk and "at" in chk:
        when = _("checked %d min ago") % ((time.time() - chk["at"]) // 60)
    actions = ('<span class="updated-stamp">%s</span> <a class="btn small '
               'soft" href="/operator/mail?fresh=1">%s</a> <a class="btn small '
               'soft" href="/operator/outbox">%s</a>'
               % (esc(when), esc(_("Check again")),
                  esc(_("Sending queue"))))
    return req.page(_("Mail server"), "".join(body), active="/operator/mail",
                    subtitle="%s · %s" % (cfg["domain"], cfg["host"]),
                    head_actions=actions)


def _service_card(cfg, chk):
    rows = []
    for unit, st in chk["services"].items():
        rows.append([esc(unit.capitalize()), _p("ok" if st == "active"
                                               else "off"), esc(st)])
    for port, ok in chk["ports"].items():
        rows.append([esc(_("Port %d on this server") % port),
                     _p("ok" if ok else "off"),
                     esc({25: _("mail from other servers"),
                          465: _("sending from mail apps (SSL)"),
                          587: _("sending from mail apps (STARTTLS)"),
                          993: _("reading mail (IMAP)")}[port])])
    rows.append([esc(_("Outbound port 25")), _p(chk["out25"]["state"]),
                 esc(chk["out25"]["detail"])])
    ptr = next((r for r in chk["dns"] if r["key"] == "ptr"), None)
    if ptr:
        rows.append([esc(_("Reverse DNS (PTR) of %s") % cfg["ip"]),
                     _p(ptr["state"]), esc(", ".join(ptr["found"]) or "—")])
    rows.append([esc(_("TLS certificate for %s") % cfg["host"]),
                 _p(chk["tls"]["state"]), esc(chk["tls"]["detail"])])
    if chk["queue"] is not None:
        rows.append([esc(_("Messages waiting to leave")),
                     _p("ok" if chk["queue"] < 20 else "warn"),
                     esc(str(chk["queue"]))])
    product = mailer.settings()
    rows.append([esc(_("The product's own e-mail (resets, reports)")),
                 _p("ok" if product and product["host"] in
                    ("127.0.0.1", "localhost") else "warn"),
                 esc(_("through this mail server") if product and
                     product["host"] in ("127.0.0.1", "localhost") else
                     _("not through this server: set BB_SMTP_HOST=127.0.0.1"
                       " (setup-mail.sh does it)"))])
    return card(table([_("What"), _("State"), _("Detail")], rows),
                _("Service"))


def _dns_card(cfg, chk):
    rows = []
    for rec in chk["dns"]:
        where = (_("Vultr: Settings -> IPv4 -> Reverse DNS")
                 if rec["where"] == "host" else "Porkbun")
        want = rec["want"] or "—"
        rows.append([
            "<b>%s</b>" % esc({"a": _("Mail host address"), "mx": "MX",
                               "spf": "SPF", "dkim": "DKIM",
                               "dmarc": "DMARC",
                               "ptr": _("Reverse DNS")}[rec["key"]]),
            esc(where),
            esc(rec["type"]),
            esc(rec["host_field"] or "(" + _("empty") + ")"),
            '<code style="word-break:break-all;font-size:12px">%s</code>'
            % esc(want),
            esc(rec["priority"] or ""),
            '<span style="word-break:break-all;font-size:12px">%s</span>'
            % esc(" | ".join(rec["found"]) or "—"),
            _p(rec["state"]) + ('<div class="sub">%s</div>'
                                % esc(_(rec["note"])) if rec["note"]
                                else ""),
        ])
    return card(table([_("Record"), _("Where"), _("Type"), _("Host"),
                       _("Answer to set"), _("Priority"), _("Now in DNS"),
                       _("State")], rows), _("DNS records"),
                _("Live from public DNS. TTL 600 is fine. Changes need "
                  "minutes to hours to show here."))


def _pw_fields():
    return (field(_("Password"), '<input type="password" name="password" '
                  'autocomplete="new-password" minlength="12" required>') +
            field(_("Once more"), '<input type="password" name="again" '
                  'autocomplete="new-password" minlength="12" required>'))


def _boxes_card(req, cfg, boxes):
    acc = req.account
    rows = []
    for b in boxes:
        reset = ('<form method="post" action="/operator/mail/password" '
                 'class="inline">%s<input type="hidden" name="id" value="%d">'
                 '%s<button class="btn small navy" type="submit">%s</button>'
                 '</form>' % (csrf_field(acc), b["id"], _pw_fields(),
                              esc(_("Set the new password"))))
        service = "" if b["service"] else (
            '<form method="post" action="/operator/mail/service" class='
            '"inline">%s<input type="hidden" name="id" value="%d"><button '
            'class="btn small" type="submit">%s</button></form>'
            % (csrf_field(acc), b["id"], esc(_("Make it the service "
                                               "mailbox"))))
        delete = ('<form method="post" action="/operator/mail/delete" '
                  'class="inline">%s<input type="hidden" name="id" value="%d">'
                  '<label class="chk"><input type="checkbox" name="sure" '
                  'value="1" required> %s</label><button class="btn small '
                  'danger" type="submit">%s</button></form>'
                  % (csrf_field(acc), b["id"], esc(_("Yes, delete")),
                     esc(_("Delete"))))
        rows.append([
            "<b>%s</b>" % esc(b["address"]),
            esc(b["display_name"]),
            pill(_("receives postmaster@ and abuse@"), "violet")
            if b["service"] else "",
            b["created_at"][:10],
            row_edit(_("Change"), (_("Reset the password"), reset),
                     ("", service), (_("Delete the mailbox"), delete))])
    new = (
        '<form method="post" action="/operator/mail/create" style="display:'
        'grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:'
        '12px;align-items:end">%s%s%s%s<div><button class="btn gold" type='
        '"submit">%s</button></div></form>'
        % (csrf_field(acc),
           field(_("Address"), '<div style="display:flex;align-items:center;'
                 'gap:6px"><input name="local" required autocapitalize='
                 '"none" spellcheck="false" placeholder="info"><span class='
                 '"sub">@%s</span></div>' % esc(cfg["domain"])),
           field(_("Name shown to recipients"), '<input name="name" '
                 'placeholder="BellmanBoard">'),
           _pw_fields(), esc(_("Create the mailbox"))))
    note = '<p class="sub" style="margin-top:10px">%s</p>' % esc(_(
        "Passwords are stored only as a hash in the mail server and are "
        "never shown again. Deleting a mailbox stops its address at once; "
        "messages already received stay on the server."))
    return card(table([_("Mailbox"), _("Name"), "", _("Created"), ""],
                      rows, _("No mailbox yet.")) +
                '<h3 style="margin:18px 0 10px">%s</h3>%s%s'
                % (esc(_("New mailbox")), new, note), _("Mailboxes"))


def _apps_card(cfg):
    rows = [[esc(_("Incoming (IMAP)")), esc(cfg["host"]), "993",
             esc(_("SSL/TLS"))],
            [esc(_("Outgoing (SMTP)")), esc(cfg["host"]), "465",
             esc(_("SSL/TLS"))],
            [esc(_("Outgoing, alternative")), esc(cfg["host"]), "587",
             "STARTTLS"]]
    return card(table([_("Server"), _("Host"), _("Port"), _("Security")],
                      rows) + '<p class="sub" style="margin-top:8px">%s</p>'
                % esc(_("User name: the full address. Works in Apple Mail, "
                        "Outlook, Thunderbird and phone mail apps.")),
                _("Connect a mail app"))


# --------------------------------------------------------------- actions

def _done(req, msg, reloaded=True):
    if not reloaded:
        raise Redirect("/operator/mail", ("err", msg + " " + _(
            "The mail server was not told to reload: the system "
            "administrator runs sudo postfix reload, then checks "
            "systemctl status bellmanboard-mail-reload.path.")))
    raise Redirect("/operator/mail", ("ok", msg))


def act_create(req):
    cfg = mailserver.config()
    try:
        address, ok = mailserver.create_box(
            req.conn, cfg, req.account, req.f("local"), req.f("name"),
            req.f("password"), req.f("again"))
    except mailserver.MailError as exc:
        raise Redirect("/operator/mail", ("err", _(str(exc))))
    req.audit("mailbox_created", target=address)
    _done(req, _("Mailbox %s created.") % address, ok)


def act_password(req):
    cfg = mailserver.config()
    try:
        address = mailserver.reset_password(
            req.conn, cfg, req.account, req.f("id"),
            req.f("password"), req.f("again"))
    except mailserver.MailError as exc:
        raise Redirect("/operator/mail", ("err", _(str(exc))))
    req.audit("mailbox_password_reset", target=address)
    _done(req, _("New password set for %s.") % address)


def act_delete(req):
    if req.f("sure") != "1":
        raise Redirect("/operator/mail", ("err", _("Tick the box first.")))
    try:
        address, ok = mailserver.delete_box(req.conn, mailserver.config(),
                                            req.account, req.f("id"))
    except mailserver.MailError as exc:
        raise Redirect("/operator/mail", ("err", _(str(exc))))
    req.audit("mailbox_deleted", target=address)
    _done(req, _("Mailbox %s deleted.") % address, ok)


def act_service(req):
    try:
        address, ok = mailserver.make_service(
            req.conn, mailserver.config(), req.account, req.f("id"))
    except mailserver.MailError as exc:
        raise Redirect("/operator/mail", ("err", _(str(exc))))
    req.audit("mailbox_service", target=address)
    _done(req, _("postmaster@ and abuse@ now go to %s.") % address, ok)


def register(app):
    app.add(G, "/operator/mail", "platform.mail", page_mail)
    app.add(P, "/operator/mail/create", "platform.mail", act_create)
    app.add(P, "/operator/mail/password", "platform.mail", act_password)
    app.add(P, "/operator/mail/delete", "platform.mail", act_delete)
    app.add(P, "/operator/mail/service", "platform.mail", act_service)
