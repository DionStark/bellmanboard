"""Operator console logic: service health, errors explained, diagnostics.

The Operator (system administrator / support) sees:
- health: database integrity and size, last backup, background jobs,
  PMS connections, webhook queue, mail queue, sessions, error rate;
- errors grouped by fingerprint, each with a plain-language cause and
  what to do (the RUNBOOK below), with the technical trace on demand;
- per-hotel diagnostics (always available; every look is audited).

Recording an error never stores passwords, tokens or form contents.
"""
import hashlib
import os
import re
import sqlite3
import traceback
from datetime import timedelta

from . import clock

# Known failure patterns -> (title, cause, what to do).  Matched against
# "<ExceptionType>: <message>" in order; the first match wins.
RUNBOOK = [
    (r"database is locked|OperationalError: locked",
     "The database was busy",
     "Several writes arrived at the same moment and one waited longer "
     "than 15 seconds.",
     "Usually clears by itself. If it repeats, check disk speed and that "
     "no backup or copy holds the database file open."),
    (r"disk I/O error|No space left|database or disk is full",
     "The server disk is full or failing",
     "SQLite could not write to the disk.",
     "Free disk space (old backups, logs) and run the integrity check "
     "below. If the check fails, restore the latest good backup."),
    (r"malformed|integrity",
     "Database damage detected",
     "The integrity check found a problem in the database file.",
     "Stop the service, restore the latest backup that passes the "
     "integrity check, then start the service again."),
    (r"could not read the PMS|URLError|timed out|Name or service",
     "The PMS did not answer",
     "BellmanBoard could not reach the hotel's PMS address.",
     "Check the PMS address and key on the hotel's PMS screen, and ask "
     "the hotel whether their PMS export is running. The board keeps the "
     "last loaded day meanwhile."),
    (r"unknown state|not in the room stock|no room number",
     "The PMS file does not match the profile",
     "The PMS sent states or rooms the profile does not know.",
     "Open the hotel's PMS screen, upload the file in Preview and add "
     "the missing state values or rooms to the room stock."),
    (r"PermissionError",
     "Someone tried an action their role does not allow",
     "The server refused an action outside the account's rights.",
     "Normally harmless (an old open page). Many in a row from one "
     "account may mean misuse: check the audit log for that account."),
    (r"KeyError|ValueError",
     "A form arrived incomplete or with bad values",
     "A request was missing a field or carried an invalid value.",
     "Usually an outdated page in someone's browser. If one page "
     "repeats it, report the page path to development."),
]


def explain(kind, message):
    text = "%s: %s" % (kind, message)
    for pattern, title, cause, action in RUNBOOK:
        if re.search(pattern, text, re.IGNORECASE):
            return {"title": title, "cause": cause, "action": action}
    return {"title": "Unexpected program error",
            "cause": "The code met a situation it does not handle.",
            "action": "Note the request ID and the time and pass the "
                      "technical trace to development. Users saw a "
                      "neutral error page; no data was lost by the error "
                      "itself."}


def _fingerprint(kind, tb_text):
    frames = re.findall(r'File "([^"]+)", line \d+, in (\S+)', tb_text)
    tail = "|".join("%s:%s" % (os.path.basename(f), fn)
                    for f, fn in frames[-3:])
    return hashlib.sha1(("%s|%s" % (kind, tail)).encode()).hexdigest()[:12]


_SECRET_RE = re.compile(
    r"(password|token|secret|csrf|bb_session|authorization)"
    r"(['\"]?\s*[:=]\s*)\S+", re.IGNORECASE)


def scrub(text):
    return _SECRET_RE.sub(r"\1\2[hidden]", text or "")


def record_error(conn, exc, *, request_id="", method="", path="",
                 account=None):
    kind = type(exc).__name__
    tb_text = scrub("".join(traceback.format_exception(
        type(exc), exc, exc.__traceback__))[-6000:])
    try:
        conn.execute(
            "INSERT INTO error_log(at, request_id, fingerprint, kind, "
            "message, method, path, account_id, hotel_id, traceback) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (clock.iso(), request_id, _fingerprint(kind, tb_text), kind,
             scrub(str(exc))[:500], method[:10], path[:200],
             account["id"] if account else None,
             account["hotel_id"] if account else None, tb_text))
        conn.commit()
    except sqlite3.Error:
        pass


def error_groups(conn, days=7):
    since = clock.iso(clock.now_utc() - timedelta(days=days))
    groups = conn.execute(
        "SELECT fingerprint, kind, MAX(message) AS message, COUNT(*) AS n, "
        "MAX(at) AS last_at, MIN(at) AS first_at, MAX(path) AS path, "
        "SUM(CASE WHEN resolved_at='' THEN 1 ELSE 0 END) AS open_n, "
        "COUNT(DISTINCT account_id) AS people, MAX(id) AS last_id "
        "FROM error_log WHERE at>=? GROUP BY fingerprint "
        "ORDER BY open_n DESC, last_at DESC LIMIT 100", (since,)).fetchall()
    out = []
    for g in groups:
        d = dict(g)
        d.update(explain(g["kind"], g["message"]))
        out.append(d)
    return out


def error_detail(conn, error_id):
    row = conn.execute("SELECT * FROM error_log WHERE id=?",
                       (int(error_id),)).fetchone()
    if row is None:
        raise LookupError("not found")
    d = dict(row)
    d.update(explain(row["kind"], row["message"]))
    return d


def find_by_request(conn, request_id):
    return conn.execute(
        "SELECT * FROM error_log WHERE request_id=? ORDER BY id",
        ((request_id or "").strip()[:40],)).fetchall()


def resolve_group(conn, account, fingerprint):
    conn.execute(
        "UPDATE error_log SET resolved_at=?, resolved_by=? WHERE "
        "fingerprint=? AND resolved_at=''",
        (clock.iso(), account["id"], fingerprint[:20]))
    conn.commit()


# ----------------------------------------------------------------- health

def _status(level, title, detail, action=""):
    return {"level": level, "title": title, "detail": detail,
            "action": action}


def health(conn, db_path, backup_dir):
    from . import diskcare
    checks = []
    try:
        st = diskcare.disk_state(os.path.dirname(os.path.abspath(db_path)))
        checks.append(_status(
            st["level"], "Disk space", "%s free of %s (%.0f %%)" % (
                diskcare.human(st["free"]), diskcare.human(st["total"]),
                st["pct"]),
            "" if st["level"] == "ok" else
            "Press Free up space. If it stays low, the server needs a "
            "bigger disk from the hosting provider."))
    except OSError as exc:
        checks.append(_status("warn", "Disk space", str(exc), ""))
    try:
        ok = conn.execute("PRAGMA quick_check").fetchone()[0]
    except sqlite3.Error as exc:
        ok = str(exc)
    checks.append(_status(
        "ok" if ok == "ok" else "bad", "Database integrity",
        "quick check: %s" % ok,
        "" if ok == "ok" else "Restore the latest good backup."))
    size = os.path.getsize(db_path) if os.path.exists(db_path) else 0
    checks.append(_status("ok", "Database size", "%.1f MB" % (size / 1e6)))
    from . import backup as backup_mod
    backups = backup_mod.list_backups(backup_dir)
    if backups:
        age = (clock.now_utc().timestamp() - os.path.getmtime(
            os.path.join(backup_dir, backups[-1]))) / 3600.0
        checks.append(_status(
            "ok" if age < 26 else "warn", "Last backup",
            "%s, %.0f h ago, %d kept" % (backups[-1], age, len(backups)),
            "" if age < 26 else "Run a backup now and check the "
                                "scheduler below."))
        if backups[-1].endswith(".db"):
            checks.append(_status(
                "warn", "Backup content", "database only (old format)",
                "Run a backup now: new backups hold photos and reports."))
    else:
        checks.append(_status("warn", "Last backup", "no backup yet",
                              "Run a backup now."))
    vrow = conn.execute("SELECT * FROM job_runs WHERE job='backup_check'"
                        ).fetchone()
    if vrow:
        when = vrow["last_finished_at"][:16].replace("T", " ")
        detail = vrow["last_detail"]
        if vrow["last_status"] == "ok":
            level, action = "ok", ""
        elif vrow["last_status"] == "incomplete":
            level = "warn"
            action = ("Restore is allowed; the missing files stay missing. "
                      "Find out why they left the disk.")
        else:
            level = "bad"
            msg = detail.split(": ", 1)[-1] if detail.startswith(
                "BackupError") else detail
            if backup_mod.NO_BACKUP not in msg:
                detail = backup_mod.damaged_line(msg)
            action = ("The newest backup cannot be restored. Run a backup "
                      "now and check disk space.")
        checks.append(_status(level, "Restore check",
                              "%s · %s" % (when, detail), action))
    else:
        checks.append(_status("warn", "Restore check", "not run yet",
                              "It runs daily after the backup; or use "
                              "'python3 -m bellmanboard verify'."))
    for job in conn.execute("SELECT * FROM job_runs ORDER BY job"):
        level = "ok" if job["last_status"] == "ok" else "warn"
        checks.append(_status(level, "Job: %s" % job["job"],
                              "%s · %s · %s" % (
                                  job["last_finished_at"][:16].replace(
                                      "T", " "),
                                  job["last_status"], job["last_detail"])))
    since = clock.iso(clock.now_utc() - timedelta(hours=24))
    errors = conn.execute(
        "SELECT COUNT(*) AS n FROM error_log WHERE at>=? AND "
        "kind NOT IN ('PermissionError','ValueError','KeyError')",
        (since,)).fetchone()["n"]
    checks.append(_status("ok" if errors == 0 else
                          ("warn" if errors < 10 else "bad"),
                          "Program errors, last 24 h", str(errors),
                          "" if not errors else "See Errors below."))
    for c in conn.execute(
            "SELECT p.*, h.name FROM pms_connections p JOIN hotels h ON "
            "h.id=p.hotel_id WHERE p.active=1"):
        level = "ok" if c["last_status"] == "ok" else (
            "warn" if not c["last_status"] else "bad")
        checks.append(_status(
            level, "PMS: %s" % c["name"],
            "%s via %s · last %s · %s" % (
                c["system"], c["source"], c["last_sync_at"][:16] or "never",
                c["last_detail"][:120]),
            "" if level == "ok" else explain("PMS", c["last_detail"])
            ["action"]))
    stale = clock.iso(clock.now_utc() - timedelta(minutes=30))
    for w in conn.execute(
            "SELECT h.name, COUNT(*) AS n, MIN(o.created_at) AS oldest, "
            "MAX(o.error) AS err FROM pms_outbox o JOIN hotels h ON "
            "h.id=o.hotel_id WHERE o.sent_at IS NULL AND o.created_at<? "
            "GROUP BY o.hotel_id", (stale,)):
        checks.append(_status(
            "warn", "PMS status back: %s" % w["name"],
            "%d room statuses not sent to the PMS since %s%s" % (
                w["n"], w["oldest"][:16].replace("T", " "),
                ("; last error: %s" % w["err"][:100]) if w["err"] else ""),
            "Check the hotel's PMS connection; statuses are sent again "
            "in order when it answers."))
    failed = conn.execute(
        "SELECT COUNT(*) AS n FROM webhook_deliveries WHERE status='failed'"
    ).fetchone()["n"]
    pending = conn.execute(
        "SELECT COUNT(*) AS n FROM webhook_deliveries WHERE "
        "status='pending'").fetchone()["n"]
    checks.append(_status("ok" if not failed else "warn",
                          "Webhook queue", "%d pending, %d failed"
                          % (pending, failed)))
    from . import mailer
    m = mailer.queue_state(conn)
    if not m["configured"]:
        mail_level, mail_text = "ok", "%d waiting (offline build: SMTP not " \
            "set, mail stays queued)" % m["pending"]
    else:
        stuck = (m["oldest_minutes"] or 0) > 30
        mail_level = "warn" if (stuck or m["failed"]) else "ok"
        hotels = [r[0] for r in conn.execute(
            "SELECT DISTINCT h.name FROM mail_outbox m JOIN hotels h ON "
            "h.id=m.hotel_id WHERE m.status IN ('queued','sending','failed') "
            "AND m.error<>''")]
        mail_text = ("hotels: %s · " % ", ".join(hotels) if hotels else "") \
            + "%d waiting%s, %d failed%s" % (
            m["pending"], (", oldest %d min" % m["oldest_minutes"])
            if m["oldest_minutes"] is not None else "", m["failed"],
            ("; last error: %s" % m["last_error"]) if m["last_error"]
            else "")
    checks.append(_status(mail_level, "Mail queue", mail_text))
    sessions = conn.execute(
        "SELECT COUNT(*) AS n FROM sessions WHERE expires_at>?",
        (clock.iso(),)).fetchone()["n"]
    checks.append(_status("ok", "Open sessions", str(sessions)))
    return checks


def hotel_snapshot(conn, hotel_id):
    """Read-only diagnostics of one hotel for support."""
    hotel = conn.execute("SELECT * FROM hotels WHERE id=?",
                         (hotel_id,)).fetchone()
    if hotel is None:
        raise LookupError("not found")
    day = clock.hotel_today(conn, hotel_id)
    q = conn.execute
    return {
        "hotel": hotel,
        "day": day,
        "roles": [r["role"] for r in q(
            "SELECT role FROM hotel_roles WHERE hotel_id=? ORDER BY role",
            (hotel_id,))],
        "people": q("SELECT id, full_name, role, email, phone, active, "
                    "totp_enabled FROM accounts WHERE hotel_id=? ORDER BY "
                    "role, full_name", (hotel_id,)).fetchall(),
        "board": q("SELECT dr.status, COUNT(*) AS n FROM day_rooms dr "
                   "WHERE dr.hotel_id=? AND dr.date=? GROUP BY dr.status",
                   (hotel_id, day)).fetchall(),
        "rooms": q("SELECT COUNT(*) AS n, SUM(out_of_order) AS ooo FROM "
                   "rooms WHERE hotel_id=?", (hotel_id,)).fetchone(),
        "tickets_open": q("SELECT COUNT(*) AS n FROM tickets WHERE "
                          "hotel_id=? AND status<>'closed' AND "
                          "deleted_at=''", (hotel_id,)).fetchone()["n"],
        "pms": q("SELECT * FROM pms_connections WHERE hotel_id=?",
                 (hotel_id,)).fetchone(),
        "pms_log": q("SELECT * FROM pms_sync_log WHERE hotel_id=? ORDER BY "
                     "id DESC LIMIT 10", (hotel_id,)).fetchall(),
        "errors": q("SELECT * FROM error_log WHERE hotel_id=? ORDER BY id "
                    "DESC LIMIT 15", (hotel_id,)).fetchall(),
        "audit": q("SELECT al.*, a.full_name FROM audit_log al LEFT JOIN "
                   "accounts a ON a.id=al.actor_id WHERE al.hotel_id=? "
                   "ORDER BY al.id DESC LIMIT 30", (hotel_id,)).fetchall(),
        "journal": q("SELECT dl.*, a.full_name FROM day_log dl JOIN "
                     "accounts a ON a.id=dl.actor_id WHERE dl.hotel_id=? "
                     "AND dl.date=? ORDER BY dl.id DESC LIMIT 30",
                     (hotel_id, day)).fetchall(),
    }


def audit_search(conn, *, hotel_id=None, actor=None, actor_id=None,
                 action=None, kind=None, important=False, since=None,
                 limit=200):
    sql = ("SELECT al.*, a.full_name, h.name AS hotel_name FROM audit_log "
           "al LEFT JOIN accounts a ON a.id=al.actor_id LEFT JOIN hotels h "
           "ON h.id=al.hotel_id WHERE 1=1")
    args = []
    if hotel_id:
        sql += " AND al.hotel_id=?"
        args.append(int(hotel_id))
    if actor_id:
        sql += " AND al.actor_id=?"
        args.append(int(actor_id))
    if actor:
        sql += " AND (a.email LIKE ? OR a.full_name LIKE ?)"
        args += ["%" + actor[:60] + "%"] * 2
    if action:
        sql += " AND al.action LIKE ?"
        args.append("%" + action[:60] + "%")
    if since:
        sql += " AND al.at>=?"
        args.append(since)
    rows = conn.execute(sql + " ORDER BY al.id DESC LIMIT ?",
                        args + [int(limit) * 4 if (kind or important)
                                else int(limit)]).fetchall()
    if kind or important:
        rows = [r for r in rows
                if (not kind or audit_kind(r["action"]) == kind)
                and (not important or audit_important(r["action"]))]
    return rows[:int(limit)]


# ------------------------------------------------------- readable audit
#
# The audit log in plain words (owner decision 09.12, item 2): every
# action belongs to a kind with an icon and a colour, and reads as one
# sentence -- "20:13 · Rodion (Owner) ran the check of Audit Test
# Hotel".  Kind colours follow the product colour system: blue in
# progress, green good, gold attention, red action/deletion, violet
# checks, grey the rest.

AUDIT_KIND_STYLE = {
    "signin": ("→", "blue"),
    "failed": ("✕", "red"),
    "staff": ("✎", "green"),
    "settings": ("⚙", "gold"),
    "checks": ("✓", "violet"),
    "delete": ("✕", "red"),
    "other": ("·", "gray"),
}

AUDIT_KIND_LABELS = {
    "signin": "Sign-ins", "failed": "Failed sign-ins", "staff": "Staff",
    "settings": "Settings", "checks": "Checks", "delete": "Deletions",
    "other": "Other",
}

_STAFF_ACTIONS = {
    "staff_created", "staff_details", "role_changed", "account_active",
    "operator_created", "operator_active", "gm_invited",
    "password_reset_by_gm", "staffing_approved", "shift_corrected",
}
_SETTINGS_ACTIONS = {
    "hotel_created", "hotel_settings", "hotel_role", "hotel_chain",
    "hotel_integration", "hotel_status", "hotel_card_saved",
    "hotel_contact_saved", "hotel_location_saved", "hotel_contract_file",
    "pms_saved", "pms_writeback_saved", "sso_saved", "hk_rules_saved",
    "chain_saved", "vacation_set", "vacation_cancelled",
    "api_token_created", "api_token_revoked", "webhook_created",
    "rooms_built",
}
_CHECK_ACTIONS = {"hotel_check", "operator_viewed_hotel"}
_IMPORTANT_KINDS = {"failed", "delete", "staff"}


def audit_kind(action):
    if action == "login_failed":
        return "failed"
    if action == "login":
        return "signin"
    if action.endswith("_deleted"):
        return "delete"
    if action in _STAFF_ACTIONS:
        return "staff"
    if action in _CHECK_ACTIONS:
        return "checks"
    if action in _SETTINGS_ACTIONS:
        return "settings"
    return "other"


def audit_important(action):
    return audit_kind(action) in _IMPORTANT_KINDS


_AUDIT_SENTENCES = {
    "login": "signed in",
    "login_failed": "failed to sign in as {target}",
    "hotel_check": "ran the check of {hotel}",
    "operator_viewed_hotel": "looked at {hotel} (read-only)",
    "staff_created": "created the account {detail}",
    "staff_details": "edited the details of {target}",
    "role_changed": "changed a role: {detail}",
    "account_active": "changed an account's access: {detail}",
    "operator_created": "created the operator {detail}",
    "operator_active": "changed an operator's access: {detail}",
    "gm_invited": "invited the General Manager {detail} at {hotel}",
    "password_reset_by_gm": "reset the password of {target}",
    "staffing_approved": "approved the staffing: {detail}",
    "shift_corrected": "corrected a shift: {detail}",
    "hotel_created": "connected the hotel {detail}",
    "hotel_settings": "saved the settings of {hotel}",
    "hotel_role": "changed the roles of {hotel}: {detail}",
    "hotel_chain": "moved {hotel} to another chain",
    "hotel_integration": "changed the integrations of {hotel}: {detail}",
    "hotel_status": "changed the status of {hotel}: {detail}",
    "hotel_card_saved": "edited the card of {hotel}",
    "hotel_contact_saved": "edited the contacts of {hotel}",
    "hotel_location_saved": "edited the location of {hotel}",
    "hotel_contract_file": "attached the contract of {hotel}",
    "pms_saved": "saved the PMS connection of {hotel}",
    "pms_writeback_saved": "saved the PMS write-back of {hotel}",
    "sso_saved": "saved the single sign-on of {hotel}",
    "hk_rules_saved": "saved the housekeeping rules of {hotel}",
    "chain_saved": "saved a chain: {detail}",
    "vacation_set": "set a GM vacation {detail} at {hotel}",
    "vacation_cancelled": "cancelled a GM vacation at {hotel}",
    "api_token_created": "created an API key: {detail}",
    "api_token_revoked": "revoked an API key",
    "webhook_created": "created a webhook: {detail}",
    "rooms_built": "built {detail} at {hotel}",
    "api_call": "called the API: {target}",
    "system_started": "the service started — {detail}",
    "job_failed": "a background job failed — {detail}",
    "job_recovered": "a background job is healthy again — {detail}",
    "backup_done": "the daily backup finished — {detail}",
    "backup_check_done": "the backup restore check passed — {detail}",
    "cleanup_done": "the nightly clean-up finished — {detail}",
    "backup": "made a backup",
    "cleanup": "ran the clean-up",
    "day_report_sent": "sent the daily summary of {hotel}",
    "error_resolved": "marked an error resolved",
    "support_bundle": "downloaded the support bundle",
    "report_template_deleted": "deleted a report template at {hotel}",
    "hotel_deleted": "deleted the hotel {detail}",
}


def _human_action(action):
    return action.replace("_", " ")


def audit_sentence(row):
    """The event as one plain sentence (without the actor's name)."""
    action = row["action"]
    hotel = row["hotel_name"] or ""
    detail = (row["detail"] or "").strip()
    target = (row["target"] or "").strip()
    tpl = _AUDIT_SENTENCES.get(action)
    if tpl is None and action.endswith("_deleted"):
        tpl = "deleted: %s" % _human_action(action[:-len("_deleted")])
        if detail:
            tpl += " ({detail})"
        if hotel:
            tpl += " at {hotel}"
    if tpl is None:
        tpl = _human_action(action)
        if detail:
            tpl += ": {detail}"
        elif target:
            tpl += " ({target})"
        if hotel and "{hotel}" not in tpl:
            tpl += " at {hotel}"
    out = tpl.replace("{hotel}", hotel or "the platform")
    out = out.replace("{detail}", detail).replace("{target}", target)
    return out.strip()


def audit_line(conn, row):
    """One audit row ready for the page: local time, day, kind style,
    the plain sentence with the actor, and the raw details."""
    from . import roles as roles_mod
    row = dict(row)
    if not row.get("hotel_name") and str(row.get("target") or "").isdigit():
        # platform actions (a hotel check, an invite) carry the hotel
        # in the target, not in the row's hotel column
        found = conn.execute("SELECT name FROM hotels WHERE id=?",
                             (int(row["target"]),)).fetchone()
        if found:
            row["hotel_name"] = found[0]
    kind = audit_kind(row["action"])
    icon, colour = AUDIT_KIND_STYLE[kind]
    local = clock.to_local(conn, row["hotel_id"], row["at"])
    name = row["full_name"] or "The system"
    role = ""
    if row["actor_role"]:
        try:
            role = " (%s)" % roles_mod.title(row["actor_role"])
        except KeyError:
            role = ""
    return {
        "kind": kind, "icon": icon, "colour": colour,
        "important": audit_important(row["action"]),
        "hm": local.strftime("%H:%M") if local else row["at"][11:16],
        "day": local.date().isoformat() if local else row["at"][:10],
        "sentence": "%s%s %s" % (name, role, audit_sentence(row)),
        "action": row["action"], "target": row["target"],
        "detail": row["detail"], "ip": row["ip"],
        "hotel_name": row["hotel_name"] or "",
    }


# ------------------------------------------------------ service journal
#
# The Owner's journal is the SERVICE's journal (owner remark, 09.12
# late): updates, errors, tests, backups, the state of the system and
# platform-level events.  What hotel staff do inside a hotel -- a
# housekeeper signing in, a password change -- is the hotel's own
# business and never lands here; the full audit_log keeps it for the
# per-hotel support view.

SERVICE_KIND_LABELS = {
    "update": "Updates", "error": "Errors", "test": "Tests and checks",
    "backup": "Backups", "system": "System", "platform": "Platform",
}

SERVICE_KIND_STYLE = {
    "update": ("↑", "blue"), "error": ("✕", "red"),
    "test": ("✓", "violet"), "backup": ("▣", "green"),
    "system": ("⚙", "gold"), "platform": ("◆", "gray"),
}

_SERVICE_ACTIONS = {
    "update": {"system_started"},
    "error": {"job_failed"},
    "test": {"backup_check_done", "hotel_check"},
    "backup": {"backup_done", "backup"},
    "system": {"job_recovered", "cleanup_done", "cleanup"},
    "platform": {"hotel_created", "hotel_deleted", "operator_created",
                 "operator_active", "chain_saved", "chain_deleted",
                 "support_bundle", "error_resolved"},
}

_SERVICE_IMPORTANT = {"job_failed", "hotel_deleted", "system_started"}


def service_kind(action):
    for kind, actions in _SERVICE_ACTIONS.items():
        if action in actions:
            return kind
    return None


def service_important(action):
    return action in _SERVICE_IMPORTANT


def system_event(conn, action, detail=""):
    """One line of the service journal, written by the system itself
    (no actor).  Callers keep these rare and meaningful: a start, a
    job failing or recovering, the daily backup and its check."""
    conn.execute(
        "INSERT INTO audit_log(at, actor_id, actor_role, hotel_id, "
        "action, target, detail, ip) VALUES (?,?,?,?,?,?,?,?)",
        (clock.iso(), None, "", None, action[:80], "",
         str(detail)[:1000], ""))
    conn.commit()


def service_events(conn, *, kind=None, important=False, since=None,
                   limit=200):
    actions = [a for k, acts in _SERVICE_ACTIONS.items()
               if not kind or k == kind for a in acts]
    if not actions:
        return []
    sql = ("SELECT al.*, a.full_name, h.name AS hotel_name FROM "
           "audit_log al LEFT JOIN accounts a ON a.id=al.actor_id "
           "LEFT JOIN hotels h ON h.id=al.hotel_id WHERE al.action IN "
           "(%s)" % ",".join("?" * len(actions)))
    args = list(actions)
    if since:
        sql += " AND al.at>=?"
        args.append(since)
    rows = conn.execute(sql + " ORDER BY al.id DESC LIMIT ?",
                        args + [int(limit) * 2]).fetchall()
    if important:
        rows = [r for r in rows if service_important(r["action"])]
    return rows[:int(limit)]


def service_line(conn, row):
    """One service-journal row ready for the page.  System rows read
    as a sentence of their own ("The daily backup finished — ...");
    platform rows keep their actor ("Olga Owner (Owner) connected
    the hotel ...")."""
    row = dict(row)
    if not row.get("hotel_name") and str(row.get("target") or "").isdigit():
        found = conn.execute("SELECT name FROM hotels WHERE id=?",
                             (int(row["target"]),)).fetchone()
        if found:
            row["hotel_name"] = found[0]
    kind = service_kind(row["action"]) or "platform"
    icon, colour = SERVICE_KIND_STYLE[kind]
    local = clock.to_local(conn, row["hotel_id"], row["at"])
    sentence = audit_sentence(row)
    if row["full_name"]:
        from . import roles as roles_mod
        role = ""
        if row["actor_role"]:
            try:
                role = " (%s)" % roles_mod.title(row["actor_role"])
            except KeyError:
                role = ""
        sentence = "%s%s %s" % (row["full_name"], role, sentence)
    else:
        sentence = sentence[:1].upper() + sentence[1:]
    return {
        "kind": kind, "icon": icon, "colour": colour,
        "important": service_important(row["action"]),
        "hm": local.strftime("%H:%M") if local else row["at"][11:16],
        "day": local.date().isoformat() if local else row["at"][:10],
        "sentence": sentence,
        "action": row["action"], "target": row["target"],
        "detail": row["detail"], "ip": row["ip"],
        "hotel_name": row["hotel_name"] or "",
    }


def support_bundle(conn, db_path, backup_dir):
    """A text summary to attach to a support case: health, error groups
    and job states -- no personal data, no secrets."""
    lines = ["BellmanBoard support bundle %s UTC" % clock.iso()]
    for c in health(conn, db_path, backup_dir):
        lines.append("[%s] %s: %s" % (c["level"].upper(), c["title"],
                                      c["detail"]))
    lines.append("")
    for g in error_groups(conn, days=7):
        lines.append("%s x%d %s at %s — %s" % (
            g["fingerprint"], g["n"], g["kind"], g["path"], g["title"]))
    return "\n".join(lines)
