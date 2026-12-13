"""Owner menu -> System -> Server move (owner, 13.12): the whole move on
one page, step by step, each step a button, with what modern teams do
and why.  The commands behind it are the same as in deploy/RUNBOOK.md.
"""
import os
import subprocess
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import clock, maintenance, moveops
from .i18n import _
from .web import Redirect, card, csrf_field, esc, field, options, pill

G, P = "GET", "POST"
TIMEZONES = ["America/Vancouver", "America/Edmonton", "America/Regina",
             "America/Winnipeg", "America/Toronto", "America/Halifax",
             "America/St_Johns", "Europe/London", "UTC"]
_STATE = {"ok": ("green", "Done"), "fail": ("red", "Stopped"),
          "running": ("blue", "Running"), "warn": ("amber", "Check")}
_KIND = {"rehearsal": "Rehearsal", "export": "Final export",
         "test-ssh": "Connection test", "copy": "Copy to the new server"}


def _paths(req):
    app = req.h.server.app
    return app.db_path, app.storage_dir


def _form(req, action, inner, button, cls="btn navy", extra=""):
    return ('<form method="post" action="%s" class="inline" style="display:'
            'inline-flex;gap:8px;align-items:center;flex-wrap:wrap">%s%s'
            '<button class="%s" type="submit"%s>%s</button></form>'
            % (action, csrf_field(req.account), inner, cls, extra,
               esc(button)))


def _hidden(name, value):
    return '<input type="hidden" name="%s" value="%s">' % (name, esc(value))


def _step(n, title, why, body, done=False):
    return card(
        '<div style="display:flex;gap:14px;align-items:flex-start">'
        '<div style="flex:0 0 34px;height:34px;border-radius:50%%;display:'
        'flex;align-items:center;justify-content:center;font-weight:700;'
        'background:%s;color:#fff">%s</div><div style="flex:1;min-width:0">'
        '<h3 style="margin:2px 0 4px">%s</h3><p class="sub" style="margin:0 '
        '0 10px">%s</p>%s</div></div>'
        % ("#177a45" if done else "#2f5aa8", "✓" if done else n,
           esc(title), esc(why), body))


def _public_key():
    for name in ("id_ed25519.pub", "id_rsa.pub"):
        path = os.path.expanduser("~/.ssh/" + name)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                return fh.read().strip()
    return None


def page_move(req):
    db_path, storage = _paths(req)
    plan = maintenance.plan(db_path)
    down = maintenance.is_on(db_path)
    st = moveops.status(db_path)
    target = moveops.target(db_path)
    final_ready = os.path.isfile(os.path.join(moveops.move_dir(db_path),
                                              "final", "migration.json"))
    head = []
    if st:
        colour, word = _STATE.get("running" if st["running"] else
                                  st.get("state", "fail"), ("gray", ""))
        lines = "".join(
            '<div class="alert-line"><span>%s</span><span>%s</span></div>'
            % (pill(_(_STATE.get(lvl, ("gray", lvl))[1]),
                    _STATE.get(lvl, ("gray", ""))[0]), esc(text))
            for lvl, text in st.get("lines", []))
        facts = []
        if st.get("size"):
            facts.append(_("export %.1f MB") % (st["size"] / 1e6))
        if st.get("export_s") is not None:
            facts.append(_("export %s s, restore and compare %s s")
                         % (st["export_s"], st["import_s"]))
        if st.get("seconds") is not None and not st["running"]:
            facts.append(_("%s s in all") % st["seconds"])
        head.append(card(
            '<div style="display:flex;gap:10px;align-items:center;'
            'flex-wrap:wrap">%s <b>%s</b><span class="sub">%s</span></div>'
            '%s<details style="margin-top:8px"><summary class="btn small '
            'soft">%s</summary><pre style="white-space:pre-wrap;font-size:'
            '12px;max-height:320px;overflow:auto">%s</pre></details>'
            % (pill(_(word), colour), esc(_(_KIND.get(st["kind"],
                                                      st["kind"]))),
               esc(" · ".join(facts)), lines, esc(_("Log")),
               esc(st.get("log", ""))), _("Last step")))
    refresh = '<meta http-equiv="refresh" content="4">' \
        if st and st["running"] else ""

    # 1 -- plan and the week-ahead notice
    tzname = req.query.get("tz") or "America/Vancouver"
    if plan:
        local = plan["start_dt"].astimezone(ZoneInfo(tzname))
        shown_from = plan["start_dt"] - timedelta(days=maintenance.WARN_DAYS)
        plan_body = (
            '<p><b>%s</b> · %s</p><p class="sub">%s</p>%s'
            % (esc(local.strftime("%a %d %b %Y, %H:%M")) + " " + esc(tzname),
               esc(_("%d minutes") % plan["minutes"]),
               esc(_("People see the notice on every page from %s, in "
                     "their own hotel time.")
                   % clock.human(None, None, shown_from.isoformat())),
               _form(req, "/operator/move/plan/clear", "", _("Cancel the "
                                                             "plan"),
                     "btn small danger")))
    else:
        tomorrow = (datetime.now(ZoneInfo(tzname)) + timedelta(days=7))
        plan_body = _form(req, "/operator/move/plan", "".join((
            field(_("Day"), '<input type="date" name="day" value="%s" '
                  'required>' % tomorrow.strftime("%Y-%m-%d")),
            field(_("Start"), '<input type="time" name="time" value='
                  '"02:00" required>'),
            field(_("Time zone"), '<select name="tz">%s</select>'
                  % options([(t, t) for t in TIMEZONES], tzname)),
            field(_("Minutes"), '<input type="number" name="minutes" '
                  'value="20" min="5" max="240" style="width:90px">'),
            field(_("Extra words (optional)"), '<input name="note" '
                  'maxlength="200">'))), _("Plan and warn everybody"),
            "btn gold")
    steps = [_step(1, _("Plan the night and warn people a week ahead"),
                   _("Pick a quiet hour. From seven days before, every "
                     "page and phone shows a yellow line with the date in "
                     "each hotel's own time."), plan_body, bool(plan))]

    # 2 -- rehearsal
    reh_ok = bool(st and st.get("kind") == "rehearsal" and
                  st.get("state") == "ok")
    steps.append(_step(
        2, _("Rehearsal (nobody notices)"),
        _("Exports everything while people keep working, restores it into "
          "a scratch folder here and compares table by table and file by "
          "file. It tells you how long the real night will take."),
        _form(req, "/operator/move/run", _hidden("kind", "rehearsal"),
              _("Run the rehearsal")), reh_ok))

    # 3 -- the new server
    key = _public_key()
    key_html = (
        '<details style="margin-top:10px"><summary class="btn small soft">'
        '%s</summary><p class="sub">%s</p><textarea readonly rows="3" '
        'style="width:100%%;font-size:12px">%s</textarea></details>'
        % (esc(_("This server's key")), esc(_(
            "Whoever installs the new server adds this line to "
            "~bellman/.ssh/authorized_keys there. Then the copy needs no "
            "password.")), esc(key))) if key else _form(
        req, "/operator/move/sshkey", "", _("Create this server's key"),
        "btn small")
    ssh_ok = bool(st and st.get("kind") == "test-ssh" and
                  st.get("state") == "ok")
    steps.append(_step(
        3, _("Prepare the new server"),
        _("Install the same app version there (RUNBOOK: First install), "
          "with the same domain in Caddy; do not start it. Enter its "
          "address and test the connection."),
        _form(req, "/operator/move/target", "".join((
            field(_("Address (IP or name)"), '<input name="host" value="%s" '
                  'required>' % esc(target.get("host", ""))),
            field(_("User"), '<input name="user" value="%s" style="width:'
                  '110px">' % esc(target.get("user", "bellman"))),
            field(_("SSH port"), '<input name="port" value="%s" style="'
                  'width:80px">' % esc(target.get("port", "22"))),
            field(_("Folder"), '<input name="remote_dir" value="%s">'
                  % esc(target.get("remote_dir", "/opt/bellmanboard"))))),
              _("Save")) + ' ' + (_form(
                  req, "/operator/move/run", _hidden("kind", "test-ssh"),
                  _("Test the connection"), "btn") if target.get("host")
                  else "") + key_html, ssh_ok))

    # 4 -- maintenance
    steps.append(_step(
        4, _("At the planned time: maintenance on"),
        _("The app becomes read-only for everybody: pages open, saving "
          "waits. Phones keep their photos and send them later. Wait two "
          "minutes after turning it on."),
        _form(req, "/operator/move/maintenance", _hidden("on", "0"),
              _("Maintenance off"), "btn") if down else
        _form(req, "/operator/move/maintenance", _hidden("on", "1") +
              '<label class="chk"><input type="checkbox" name="sure" '
              'value="1" required> %s</label>' % esc(_(
                  "I understand: saving pauses for everybody")),
              _("Maintenance on"), "btn navy"), down))

    # 5 -- final export
    steps.append(_step(
        5, _("Final export"),
        _("Only in maintenance: one verified archive of the database, every "
          "photo and report, and the fingerprint the new server must "
          "match."),
        _form(req, "/operator/move/run", _hidden("kind", "export"),
              _("Make the final export"), "btn navy",
              "" if down else " disabled"), final_ready and down))

    # 6 -- copy
    steps.append(_step(
        6, _("Copy to the new server and check"),
        _("Copies the export and the settings, imports them there, proves "
          "the copy identical, starts the service and checks that it "
          "answers. The old server is not changed."),
        _form(req, "/operator/move/run", _hidden("kind", "copy"),
              _("Copy and check"), "btn gold",
              "" if final_ready and target.get("host") else " disabled"),
        bool(st and st.get("kind") == "copy" and st.get("state") == "ok")))

    # 7 -- switch
    steps.append(_step(
        7, _("Switch the address and keep the old server read-only"),
        _("At your domain provider change the A record of the app's "
          "address to the new server's IP (the TTL was lowered to 5 "
          "minutes the day before). Leave this old server in maintenance "
          "for 48 hours, then stop it; keep its data 14 days."),
        '<p class="sub"><b>%s</b> %s</p>' % (esc(_("The way back:")), esc(_(
            "until people save on the new server, switch the address back "
            "and turn maintenance off here -- nothing was lost.")))))

    body = refresh + "".join(head) + "".join(steps) + _guide()
    return req.page(_("Server move"), body, active="/operator/move",
                    subtitle=_("Move to another server with nothing lost"))


def _guide():
    rows = [
        ("✓", _("Announce a maintenance window a week ahead"),
         _("Every serious service publishes its window in advance; people "
           "plan around it instead of being surprised.")),
        ("✓", _("Rehearse first (a 'game day')"),
         _("The real night repeats a run you already timed and watched "
           "succeed.")),
        ("✓", _("Freeze writes, then take the final copy"),
         _("Read-only mode means nothing changes after the snapshot, so "
           "nothing can be lost between the two servers.")),
        ("✓", _("Prove the copy with checksums"),
         _("Row counts and SHA-256 of every table and file -- not a look "
           "at a page, a proof.")),
        ("✓", _("Blue-green: the old server stays intact"),
         _("The new one is started and checked beside the old; the switch "
           "is one DNS change and so is the way back.")),
        ("✓", _("Low DNS TTL"), _(
            "Set to 5 minutes a day before, so the switch reaches everybody "
            "quickly; raise it again a few days later.")),
        ("✓", _("Smoke test before the switch"), _(
            "The new server must answer and accept a sign-in before anyone "
            "is sent to it.")),
        ("✓", _("Clients keep working offline"), _(
            "The phone app queues photos and sends them when the server "
            "answers again.")),
        ("→", _("Next step: continuous off-site copy"), _(
            "Tools such as Litestream stream every SQLite change to cloud "
            "storage (S3, Backblaze). A move or a lost server then needs "
            "minutes of downtime and loses at most seconds of data. "
            "Recommended before the chain goes live.")),
        ("→", _("Next step: a public status page"), _(
            "A small page on another host (status.yourdomain) that says "
            "'maintenance' or 'all good' even when the main server is "
            "down.")),
    ]
    tools = [
        (_("SSH and rsync"), _("copy the export securely and resumably")),
        (_("Your domain provider's panel"), _("lower the TTL, switch the A "
                                              "record")),
        (_("Caddy"), _("gets the HTTPS certificate on the new server by "
                       "itself")),
        (_("systemd"), _("starts the app and keeps it running")),
        (_("BellmanBoard commands"), "maintenance · migrate-export · "
         "migrate-import · migrate-verify · deploy/move.sh"),
    ]
    return card(
        '<details open><summary class="btn small soft">%s</summary>'
        '<div style="margin-top:12px">%s</div><h3 style="margin:16px 0 6px">'
        '%s</h3>%s<p class="sub" style="margin-top:12px">%s</p></details>'
        % (esc(_("Show / hide")), "".join(
            '<div class="alert-line" style="align-items:flex-start"><b style='
            '"flex:0 0 22px;color:%s">%s</b><span><b>%s</b><br><span class='
            '"sub">%s</span></span></div>'
            % ("#177a45" if mark == "✓" else "#2f5aa8", mark, esc(t),
               esc(d)) for mark, t, d in rows),
           esc(_("Tools")), "".join(
               '<div class="alert-line"><b style="flex:0 0 220px">%s</b>'
               '<span class="sub">%s</span></div>' % (esc(t), esc(d))
               for t, d in tools),
           esc(_("✓ = BellmanBoard does it already. → = recommended next."
                 " The full written procedure: deploy/RUNBOOK.md, section "
                 "\"Moving to another server\"."))),
        _("How modern teams move a live service"))


# ---------------------------------------------------------------- actions

def act_plan(req):
    db_path, _s = _paths(req)
    try:
        tz = ZoneInfo(req.f("tz") if req.f("tz") in TIMEZONES else "UTC")
        start = datetime.fromisoformat("%sT%s" % (req.f("day"),
                                                  req.f("time"))).replace(
            tzinfo=tz)
        minutes = max(5, min(240, int(req.f("minutes") or 20)))
    except ValueError:
        raise ValueError(_("Check the day and the time."))
    if start < clock.now_utc():
        raise ValueError(_("The time is in the past."))
    maintenance.set_plan(db_path, start, minutes, req.f("note"))
    req.audit("move_planned", detail=start.isoformat())
    raise Redirect("/operator/move?tz=%s" % tz.key, ("ok", _(
        "Planned. People see the notice from seven days before.")))


def act_plan_clear(req):
    maintenance.clear_plan(_paths(req)[0])
    req.audit("move_plan_cancelled")
    raise Redirect("/operator/move", ("ok", _("Plan cancelled.")))


def act_target(req):
    moveops.save_target(_paths(req)[0], req.f("host"), req.f("user"),
                        req.f("port"), req.f("remote_dir"))
    raise Redirect("/operator/move", ("ok", _("Saved.")))


def act_run(req):
    kind = req.f("kind")
    if kind not in ("rehearsal", "export", "test-ssh", "copy"):
        raise LookupError("not found")
    db_path, storage = _paths(req)
    if not moveops.start(kind, db_path, storage):
        raise Redirect("/operator/move", ("err", _(
            "Another step is still running.")))
    req.audit("move_" + kind.replace("-", "_"))
    raise Redirect("/operator/move", ("ok", _("Started.")))


def act_maintenance(req):
    db_path, _s = _paths(req)
    if req.f("on") == "1":
        if req.f("sure") != "1":
            raise ValueError(_("Tick the box first."))
        maintenance.turn_on(db_path)
        req.audit("maintenance_on")
        msg = _("Maintenance is on. Wait two minutes, then make the final "
                "export.")
    else:
        maintenance.turn_off(db_path)
        req.audit("maintenance_off")
        msg = _("Maintenance is off: saving works again.")
    raise Redirect("/operator/move", ("ok", msg))


def act_sshkey(req):
    path = os.path.expanduser("~/.ssh/id_ed25519")
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        subprocess.run(["ssh-keygen", "-t", "ed25519", "-N", "", "-C",
                        "bellmanboard-move", "-f", path],
                       capture_output=True, timeout=30, check=False)
    req.audit("move_ssh_key")
    raise Redirect("/operator/move", ("ok", _("Key ready.")))


def register(app):
    app.add(G, "/operator/move", "platform.tech", page_move)
    app.add(P, "/operator/move/plan", "platform.tech", act_plan)
    app.add(P, "/operator/move/plan/clear", "platform.tech", act_plan_clear)
    app.add(P, "/operator/move/target", "platform.tech", act_target)
    app.add(P, "/operator/move/run", "platform.tech", act_run)
    app.add(P, "/operator/move/maintenance", "platform.tech",
            act_maintenance)
    app.add(P, "/operator/move/sshkey", "platform.tech", act_sshkey)
