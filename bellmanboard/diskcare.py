"""Disk space: warn early, clean up safely, never touch what matters
(owner decision 09.12).

- disk_state(): free space of the data disk, level ok / warn / bad.
- watch(): scheduler; e-mails the owner and operators (and the addresses
  in BB_ALERT_EMAILS) once per level per day when free space falls under
  20 % / 10 %.
- cleanup(): nightly and from System -> "Free up space".  Removes only:
  cleaning photos older than 7 days (the existing rule), technical
  pre-update copies beyond the newest 5, old logs (errors, sent mail,
  deliveries, PMS sync log, expired sessions, hotel-check history) and
  upload files no record points to (older than 2 days).  Daily backups
  and hotel data are never touched.
"""
import os
import shutil
from datetime import timedelta

from . import backup as backup_mod, clock, mailer, services

WARN_PCT = float(os.environ.get("BB_DISK_WARN", "20"))
BAD_PCT = float(os.environ.get("BB_DISK_BAD", "10"))
KEEP_PRE_UPDATE = 5
LOG_RULES = (   # table, date column, days kept, extra condition
    ("error_log", "at", 90, ""),
    ("mail_outbox", "created_at", 90, "status='sent'"),
    ("webhook_deliveries", "created_at", 90, "status='sent'"),
    ("push_outbox", "created_at", 30, "status IN ('sent','failed')"),
    ("pms_sync_log", "at", 90, ""),
    ("hotel_checks", "started_at", 180, ""),
)
ORPHAN_MIN_AGE_H = 48


def disk_state(path):
    path = path if os.path.isdir(path) else os.path.dirname(path) or "."
    du = shutil.disk_usage(path)
    pct = 100.0 * du.free / du.total if du.total else 0.0
    level = "bad" if pct < BAD_PCT else ("warn" if pct < WARN_PCT else "ok")
    return {"free": du.free, "total": du.total, "pct": pct, "level": level}


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return ("%.0f %s" if unit in ("B", "KB") else "%.1f %s") % (
                n, unit)
        n /= 1024.0


def _meta(conn, key, value=None):
    if value is None:
        row = conn.execute("SELECT value FROM schema_meta WHERE key=?",
                           (key,)).fetchone()
        return row[0] if row else ""
    conn.execute("INSERT INTO schema_meta(key, value) VALUES (?,?) ON "
                 "CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, value))
    conn.commit()


def _recipients(conn):
    out = [r[0] for r in conn.execute(
        "SELECT email FROM accounts WHERE hotel_id IS NULL AND active=1 AND "
        "role IN ('OWNER','OPERATOR') AND email<>''")]
    out += [e.strip() for e in os.environ.get("BB_ALERT_EMAILS", "")
            .split(",") if "@" in e]
    return sorted(set(out))


def watch(conn, data_dir):
    """Scheduler (hourly): one e-mail per level per day."""
    st = disk_state(data_dir)
    if st["level"] == "ok":
        return "free %.0f %%" % st["pct"]
    key = "%s:%s" % (st["level"], clock.now_utc().date().isoformat())
    if _meta(conn, "disk_alert") == key:
        return "free %.0f %% (already told today)" % st["pct"]
    text = ("Free space on the BellmanBoard server: %s of %s (%.0f %%).\n"
            "Open System -> Free up space. If it is still low, the server "
            "needs a bigger disk from the hosting provider.\n"
            "Daily backups and hotel data are never removed automatically."
            % (human(st["free"]), human(st["total"]), st["pct"]))
    subject = ("BellmanBoard: disk almost full (%.0f %% free)" if
               st["level"] == "bad" else
               "BellmanBoard: disk space getting low (%.0f %% free)") % \
        st["pct"]
    for email in _recipients(conn):
        mailer.queue(conn, email, subject, text, kind="ops")
    _meta(conn, "disk_alert", key)
    return "alert sent: free %.0f %%" % st["pct"]


def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def cleanup(conn, db_path, storage_dir, backup_dir):
    """Safe clean-up.  Returns {'freed': bytes, 'items': {what: count}}."""
    freed, items = 0, {}
    before = _size(db_path + "-wal")
    # 1. old cleaning photos (the 7-day rule)
    if storage_dir and os.path.isdir(storage_dir):
        sizes = {n: _size(os.path.join(storage_dir, n))
                 for n in os.listdir(storage_dir)}
        n = services.purge_old_photos(conn, storage_dir) or 0
        gone = [k for k in sizes
                if not os.path.exists(os.path.join(storage_dir, k))]
        freed += sum(sizes[k] for k in gone)
        items["old photos"] = n if isinstance(n, int) else len(gone)
    # 2. technical copies made before updates: keep the newest few
    pre = os.path.join(os.path.dirname(os.path.abspath(backup_dir or "."))
                       , "pre-update")
    if os.path.isdir(pre):
        names = sorted((os.path.join(pre, f) for f in os.listdir(pre)
                        if f.startswith("bellmanboard-")),
                       key=os.path.getmtime)
        old = names[:-KEEP_PRE_UPDATE] if len(names) > KEEP_PRE_UPDATE \
            else []
        for path in old:
            freed += _size(path)
            os.unlink(path)
        items["pre-update copies"] = len(old)
    # 3. old logs
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    for table, col, days, extra in LOG_RULES:
        if table not in tables:
            continue
        limit = clock.iso(clock.now_utc() - timedelta(days=days))
        cur = conn.execute("DELETE FROM %s WHERE %s<?%s" % (
            table, col, (" AND " + extra) if extra else ""), (limit,))
        items[table] = cur.rowcount
    cur = conn.execute("DELETE FROM sessions WHERE expires_at<?",
                       (clock.iso(),))
    items["expired sessions"] = cur.rowcount
    conn.commit()
    # 4. upload files no record points to (failed or abandoned uploads)
    if storage_dir and os.path.isdir(storage_dir):
        conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
        refs, _hotels, _version = backup_mod._referenced_files(db_path)
        referenced = {r["name"] for r in refs}
        cutoff = clock.now_utc().timestamp() - ORPHAN_MIN_AGE_H * 3600
        n = 0
        for name in os.listdir(storage_dir):
            path = os.path.join(storage_dir, name)
            if name in referenced or not os.path.isfile(path) or \
                    os.path.getmtime(path) > cutoff:
                continue
            freed += _size(path)
            os.unlink(path)
            n += 1
        items["files without a record"] = n
    # 5. give the journal file back to the disk
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except Exception:                                 # noqa: BLE001
        pass
    freed += max(0, before - _size(db_path + "-wal"))
    return {"freed": freed, "items": items}
