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


def audit_search(conn, *, hotel_id=None, actor=None, action=None,
                 limit=200):
    sql = ("SELECT al.*, a.full_name, h.name AS hotel_name FROM audit_log "
           "al LEFT JOIN accounts a ON a.id=al.actor_id LEFT JOIN hotels h "
           "ON h.id=al.hotel_id WHERE 1=1")
    args = []
    if hotel_id:
        sql += " AND al.hotel_id=?"
        args.append(int(hotel_id))
    if actor:
        sql += " AND (a.email LIKE ? OR a.full_name LIKE ?)"
        args += ["%" + actor[:60] + "%"] * 2
    if action:
        sql += " AND al.action LIKE ?"
        args.append("%" + action[:60] + "%")
    return conn.execute(sql + " ORDER BY al.id DESC LIMIT ?",
                        args + [int(limit)]).fetchall()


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
