"""Per-hotel health check (owner decision 08.12).

Run by hand from System -> Hotel checks ("Check" / "Check all") or every
night at a quiet hour of each hotel.  Every check only READS: the data is
opened through a separate read-only connection, so staff of the hotel
never notice a check running (no locks held, nothing written).  The only
write is the result, into hotel_checks, through the normal connection.

Each result: group, title, level (ok | warn | bad), detail and what to do.
"""
import json
import os
import sqlite3
from datetime import datetime, timedelta

from . import backup as backup_mod, clock, mailer

GROUPS = (("data", "Hotel data"), ("links", "Connections"),
          ("people", "People and access"), ("backup", "Backup"))
MANAGER_ROLES = ("GM", "AGM", "OM", "RDM", "FOM")
QUIET_HOURS = (3, 4)            # hotel time: the nightly run starts then
STUCK_SHIFT_HOURS = 16


def _r(group, level, title, detail, action=""):
    return {"group": group, "level": level, "title": title,
            "detail": detail, "action": action}


def _readonly(db_path):
    conn = sqlite3.connect("file:%s?mode=ro" % os.path.abspath(db_path),
                           uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=1")
    return conn


def _count(c, sql, args=()):
    return c.execute(sql, args).fetchone()[0]


def _ago(iso_text):
    try:
        then = datetime.fromisoformat(iso_text)
    except (TypeError, ValueError):
        return None
    return (clock.now_utc() - then).total_seconds() / 3600.0


# ---------------------------------------------------------------- groups

def _data(c, hid, storage_dir):
    out = []
    hotel = c.execute("SELECT * FROM hotels WHERE id=?", (hid,)).fetchone()
    rooms = _count(c, "SELECT COUNT(*) FROM rooms WHERE hotel_id=?", (hid,))
    out.append(_r("data", "ok" if rooms else "bad", "Room stock",
                  "%d rooms" % rooms, "" if rooms else
                  "Add the rooms in Room stock."))
    out.append(_r("data", "ok" if clock.valid_tz(hotel["timezone"])
                  else "bad", "Time zone", hotel["timezone"] or "—",
                  "" if clock.valid_tz(hotel["timezone"]) else
                  "Set the hotel's time zone in Settings."))
    day = clock.hotel_now(c, hid).date().isoformat()
    board = _count(c, "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND "
                      "date=?", (hid, day))
    out.append(_r("data", "ok" if board else "warn", "Today's board",
                  "%d rooms on the board for %s" % (board, day),
                  "" if board else "Load the day (Day page) or check the "
                  "PMS connection."))
    odd = []
    checks = [
        ("rooms in cleaning with nobody on them",
         "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND "
         "status='in_progress' AND assignee_id IS NULL"),
        ("ready rooms without a finish time",
         "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND status='done' "
         "AND kind<>'vacant_clean' AND finished_at IS NULL AND "
         "started_at IS NOT NULL"),
        ("board rows pointing to another hotel's room",
         "SELECT COUNT(*) FROM day_rooms d JOIN rooms r ON r.id=d.room_id "
         "WHERE d.hotel_id=? AND r.hotel_id<>d.hotel_id"),
        ("rooms given to someone from another hotel or switched off",
         "SELECT COUNT(*) FROM day_rooms d JOIN accounts a ON "
         "a.id=d.assignee_id WHERE d.hotel_id=? AND d.status<>'done' AND "
         "(a.hotel_id IS NOT d.hotel_id OR a.active=0)"),
        ("repair tickets on another hotel's room",
         "SELECT COUNT(*) FROM tickets t JOIN rooms r ON r.id=t.room_id "
         "WHERE t.hotel_id=? AND r.hotel_id<>t.hotel_id"),
        ("photos attached to another hotel's room",
         "SELECT COUNT(*) FROM clean_photos p JOIN day_rooms d ON "
         "d.id=p.day_room_id WHERE p.hotel_id=? AND d.hotel_id<>p.hotel_id"),
    ]
    for label, sql in checks:
        n = _count(c, sql, (hid,))
        if n:
            odd.append("%d %s" % (n, label))
    out.append(_r("data", "bad" if odd else "ok", "Records agree",
                  "; ".join(odd) or "no contradictions found",
                  "Send this report to support: the records need a fix."
                  if odd else ""))
    if storage_dir:
        names = backup_mod._hotel_files(c, "main", hid)
        lost = sorted(n for n in names
                      if not os.path.isfile(os.path.join(storage_dir, n)))
        out.append(_r("data", "warn" if lost else "ok", "Photos and files",
                      "%d files, %d missing on disk%s" % (
                          len(names), len(lost),
                          (" (%s)" % ", ".join(lost[:5])) if lost else ""),
                      "Missing files cannot be opened; restore them from a "
                      "backup if they are needed." if lost else ""))
    return out


def _links(c, hid):
    out = []
    p = c.execute("SELECT * FROM pms_connections WHERE hotel_id=?",
                  (hid,)).fetchone()
    if p is None or not p["active"]:
        out.append(_r("links", "warn", "PMS", "not connected",
                      "Connect the hotel's PMS (Settings -> PMS) or load "
                      "each day by hand."))
    else:
        age = _ago(p["last_sync_at"])
        late = age is None or age * 60 > max(p["interval_minutes"], 15) * 3
        level = "bad" if p["last_status"] not in ("", "ok") else (
            "warn" if late else "ok")
        out.append(_r("links", level, "PMS", "%s via %s · last %s · %s" % (
            p["system"], p["source"],
            (p["last_sync_at"][:16].replace("T", " ") or "never"),
            p["last_detail"][:120] or p["last_status"] or "—"),
            "" if level == "ok" else "Check the PMS address and key in "
            "Settings -> PMS; the hotel's IT contact can confirm access."))
        stale = clock.iso(clock.now_utc() - timedelta(minutes=30))
        n = _count(c, "SELECT COUNT(*) FROM pms_outbox WHERE hotel_id=? AND "
                      "sent_at IS NULL AND created_at<?", (hid, stale))
        out.append(_r("links", "warn" if n else "ok", "Statuses back to "
                      "the PMS", "%d waiting longer than 30 min" % n,
                      "They are sent in order once the PMS answers." if n
                      else ""))
    failed = _count(c, "SELECT COUNT(*) FROM mail_outbox WHERE hotel_id=? "
                       "AND status='failed'", (hid,))
    stuck = _count(c, "SELECT COUNT(*) FROM mail_outbox WHERE hotel_id=? AND "
                      "status IN ('queued','sending') AND created_at<?",
                   (hid, clock.iso(clock.now_utc() - timedelta(hours=1))))
    configured = mailer.settings() is not None
    if not configured:
        out.append(_r("links", "warn", "Mail", "the server has no mail "
                      "account: %d messages wait" % stuck,
                      "Set BB_SMTP_* on the server."))
    else:
        level = "bad" if failed else ("warn" if stuck else "ok")
        out.append(_r("links", level, "Mail", "%d failed, %d waiting over "
                      "1 h" % (failed, stuck), "" if level == "ok" else
                      "Open System -> Mail queue for the error."))
    hooks = _count(c, "SELECT COUNT(*) FROM webhooks WHERE hotel_id=? AND "
                      "active=1", (hid,))
    if hooks:
        bad = _count(c, "SELECT COUNT(*) FROM webhook_deliveries WHERE "
                        "hotel_id=? AND status='failed'", (hid,))
        out.append(_r("links", "warn" if bad else "ok", "Webhooks",
                      "%d active, %d failed deliveries" % (hooks, bad),
                      "Check the receiving address with the hotel's IT."
                      if bad else ""))
    sso = c.execute("SELECT * FROM sso_configs WHERE hotel_id=?",
                    (hid,)).fetchone()
    if sso is not None and sso["active"]:
        complete = all(sso[k] for k in ("issuer", "client_id",
                                        "authorize_url", "token_url",
                                        "jwks_url"))
        out.append(_r("links", "ok" if complete else "bad", "SSO sign-in",
                      sso["issuer"] if complete else "settings incomplete",
                      "" if complete else "Fill every SSO field or switch "
                      "SSO off."))
    return out


def _people(c, hid):
    out = []
    gms = _count(c, "SELECT COUNT(*) FROM accounts WHERE hotel_id=? AND "
                    "role='GM' AND active=1", (hid,))
    out.append(_r("people", "ok" if gms else "bad", "General Manager",
                  "%d active" % gms, "" if gms else
                  "Invite the hotel's GM in Our hotels."))
    no2fa = [r["full_name"] for r in c.execute(
        "SELECT full_name FROM accounts WHERE hotel_id=? AND active=1 AND "
        "role IN (%s) AND totp_enabled=0" % ",".join("?" * len(
            MANAGER_ROLES)), (hid,) + MANAGER_ROLES)]
    out.append(_r("people", "warn" if no2fa else "ok", "Two-factor sign-in "
                  "for managers", ", ".join(no2fa[:8]) or "on for everyone",
                  "Ask them to turn it on in Profile." if no2fa else ""))
    limit = clock.iso(clock.now_utc() - timedelta(hours=STUCK_SHIFT_HOURS))
    stuck = [r["full_name"] for r in c.execute(
        "SELECT a.full_name FROM shifts s JOIN accounts a ON "
        "a.id=s.account_id WHERE s.hotel_id=? AND s.ended_at IS NULL AND "
        "s.started_at<?", (hid, limit))]
    out.append(_r("people", "warn" if stuck else "ok", "Open shifts",
                  ("open more than %d h: %s" % (STUCK_SHIFT_HOURS,
                                               ", ".join(stuck[:8])))
                  if stuck else "none hanging",
                  "A manager can close them in Timesheets." if stuck
                  else ""))
    return out


def _backup(hid, backup_dir, cache):
    if "info" not in cache:
        names = [n for n in backup_mod.list_backups(backup_dir or "")
                 if n.endswith(backup_mod.SUFFIX)] if backup_dir else []
        if not names:
            cache["info"] = None
        else:
            path = os.path.join(backup_dir, names[-1])
            try:
                info = backup_mod.verify(path)
                info["name"] = names[-1]
                info["age_h"] = (clock.now_utc().timestamp()
                                 - os.path.getmtime(path)) / 3600.0
                cache["info"] = info
            except backup_mod.BackupError as exc:
                cache["info"] = {"damaged": str(exc), "name": names[-1]}
    info = cache["info"]
    if info is None:
        return [_r("backup", "bad", "Latest backup", "no backup yet",
                   "System -> Back up now.")]
    if info.get("damaged"):
        return [_r("backup", "bad", "Latest backup",
                   backup_mod.damaged_line(info["damaged"]),
                   "Make a new backup now and check disk space.")]
    ids = {h["id"] for h in info.get("hotels", [])}
    if hid not in ids:
        return [_r("backup", "warn", "Latest backup", "%s does not hold "
                   "this hotel yet" % info["name"],
                   "It will be in the next nightly backup, or press Back up "
                   "now.")]
    missing = [m for m in info.get("missing", [])
               if isinstance(m, dict) and m.get("hotel_id") == hid]
    level = "warn" if info["age_h"] > 26 or missing else "ok"
    return [_r("backup", level, "Latest backup", "%s, %.0f h ago%s" % (
        info["name"], info["age_h"],
        ("; incomplete: %d files missing" % len(missing)) if missing else ""),
        "" if level == "ok" else "Check the nightly backup job in System.")]


# ------------------------------------------------------------------- run

def check_hotel(db_path, hotel_id, storage_dir=None, backup_dir=None,
                cache=None):
    """All checks for one hotel, read-only.  Returns the list of results."""
    cache = {} if cache is None else cache
    c = _readonly(db_path)
    try:
        if c.execute("SELECT 1 FROM hotels WHERE id=?",
                     (hotel_id,)).fetchone() is None:
            raise LookupError("not found")
        results = (_data(c, hotel_id, storage_dir) + _links(c, hotel_id)
                   + _people(c, hotel_id))
    finally:
        c.close()
    return results + _backup(hotel_id, backup_dir, cache)


def level_of(results):
    levels = {r["level"] for r in results}
    return "bad" if "bad" in levels else ("warn" if "warn" in levels
                                          else "ok")


def run(conn, db_path, hotel_id, storage_dir=None, backup_dir=None,
        account=None, trigger="manual", cache=None):
    """Check one hotel and keep the result in the history."""
    started = clock.iso()
    results = check_hotel(db_path, hotel_id, storage_dir, backup_dir, cache)
    level = level_of(results)
    bad = sum(1 for r in results if r["level"] == "bad")
    warn = sum(1 for r in results if r["level"] == "warn")
    cur = conn.execute(
        "INSERT INTO hotel_checks(hotel_id, started_at, finished_at, by_id, "
        "trigger, level, problems, warnings, results) VALUES "
        "(?,?,?,?,?,?,?,?,?)", (hotel_id, started, clock.iso(),
                                account["id"] if account else None, trigger,
                                level, bad, warn, json.dumps(results)))
    conn.commit()
    return cur.lastrowid


def run_all(conn, db_path, storage_dir=None, backup_dir=None, account=None,
            trigger="manual"):
    cache = {}
    return [run(conn, db_path, h["id"], storage_dir, backup_dir, account,
                trigger, cache)
            for h in conn.execute("SELECT id FROM hotels ORDER BY name")]


def latest(conn):
    return {r["hotel_id"]: r for r in conn.execute(
        "SELECT c.* FROM hotel_checks c JOIN (SELECT hotel_id, MAX(id) AS id "
        "FROM hotel_checks GROUP BY hotel_id) m ON m.id=c.id")}


def history(conn, hotel_id, limit=20):
    return conn.execute(
        "SELECT c.*, a.full_name AS by_name FROM hotel_checks c LEFT JOIN "
        "accounts a ON a.id=c.by_id WHERE c.hotel_id=? ORDER BY c.id DESC "
        "LIMIT ?", (hotel_id, limit)).fetchall()


def get(conn, check_id):
    row = conn.execute(
        "SELECT c.*, a.full_name AS by_name, h.name AS hotel_name FROM "
        "hotel_checks c JOIN hotels h ON h.id=c.hotel_id LEFT JOIN accounts "
        "a ON a.id=c.by_id WHERE c.id=?", (int(check_id),)).fetchone()
    if row is None:
        raise LookupError("not found")
    return row


def nightly(conn, db_path, storage_dir=None, backup_dir=None):
    """Scheduler: once a night per hotel, at its quiet hour.  When a
    hotel has a problem the owner and operators get an e-mail."""
    made, cache, problems = 0, {}, []
    for h in conn.execute("SELECT id, name FROM hotels"):
        now = clock.hotel_now(conn, h["id"])
        if now.hour not in QUIET_HOURS:
            continue
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if conn.execute(
                "SELECT 1 FROM hotel_checks WHERE hotel_id=? AND "
                "trigger='nightly' AND started_at>=?",
                (h["id"], clock.iso(day_start))).fetchone():
            continue
        cid = run(conn, db_path, h["id"], storage_dir, backup_dir,
                  trigger="nightly", cache=cache)
        made += 1
        row = get(conn, cid)
        if row["level"] == "bad":
            problems.append((h["name"], row["problems"], cid))
    if problems:
        text = "\n".join("%s: %d problem(s) - /operator/hotel-checks/%d"
                         % p for p in problems)
        for a in conn.execute(
                "SELECT email FROM accounts WHERE hotel_id IS NULL AND "
                "active=1 AND role IN ('OWNER','OPERATOR') AND email<>''"):
            mailer.queue(conn, a["email"], "BellmanBoard: nightly hotel "
                         "check found problems", text, kind="ops")
        conn.commit()
    return made
