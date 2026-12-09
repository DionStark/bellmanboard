"""PMS connector: any PMS by configuration, not by code.

A hotel has one connection.  The connection says WHERE the data comes
from and a PROFILE says HOW to read it:

  source   upload  -- a person uploads the PMS export file
           url     -- BellmanBoard fetches an HTTPS address (with an
                      optional Authorization header) on schedule
           folder  -- the PMS drops files into a folder on the server
                      (inside BB_PMS_DROP_DIR); the newest file is read
  format   csv | json
  profile  which column holds the room number, which holds the room's
           state, and how each state value maps onto BellmanBoard's
           day kinds (check-out, stayover, arrival, vacant clean),
           plus optional occupied / DND columns.

Built-in presets (HotelKey, Opera, Generic) fill the profile; every
field stays editable on the screen, so a new PMS is a new profile.
The scheduler pulls every `interval_minutes` (default 60).  A pull
never overwrites a room whose cleaning has already started.
"""
import csv
import io
import json
import os
import urllib.error
import urllib.request
from datetime import timedelta

from . import clock, services

PRESETS = {
    # Column names follow HotelKey's housekeeping/room-status export.
    # Confirm them against the pilot hotel's real file in the preview
    # before switching the schedule on.
    "HotelKey": {
        "records_path": "",
        "room_field": "Room",
        "kind_field": "Reservation Status",
        "kind_values": {
            "Departure": "checkout", "Due Out": "checkout",
            "Checked Out": "checkout", "Stayover": "stayover",
            "Stay Over": "stayover", "In House": "stayover",
            "Arrival": "arrival", "Due In": "arrival",
            "Vacant": "vacant_clean",
        },
        "default_kind": "",
        "occupied_field": "Front Desk Status",
        "occupied_values": ["Occupied", "OCC"],
        "dnd_field": "DND",
        "dnd_values": ["Yes", "Y", "true", "1"],
        "skip_values": ["Out of Order", "OOO"],
    },
    "Opera": {
        "records_path": "",
        "room_field": "ROOM",
        "kind_field": "RESV_STATUS",
        "kind_values": {"DUE OUT": "checkout", "DEPARTED": "checkout",
                        "STAYOVER": "stayover", "DUE IN": "arrival",
                        "VACANT": "vacant_clean"},
        "default_kind": "",
        "occupied_field": "FO_STATUS",
        "occupied_values": ["OCC"],
        "dnd_field": "",
        "dnd_values": [],
        "skip_values": ["OOO", "OOS"],
    },
    "Generic": {
        "records_path": "",
        "room_field": "room",
        "kind_field": "kind",
        "kind_values": {"checkout": "checkout", "stayover": "stayover",
                        "arrival": "arrival", "vacant": "vacant_clean"},
        "default_kind": "",
        "occupied_field": "",
        "occupied_values": [],
        "dnd_field": "",
        "dnd_values": [],
        "skip_values": [],
    },
}

MAX_BYTES = 5 * 1024 * 1024


def get_connection(conn, hotel_id):
    return conn.execute("SELECT * FROM pms_connections WHERE hotel_id=?",
                        (hotel_id,)).fetchone()


def profile_of(connection):
    if connection is None:
        return dict(PRESETS["HotelKey"])
    try:
        prof = json.loads(connection["mapping"] or "{}")
    except json.JSONDecodeError:
        prof = {}
    base = dict(PRESETS.get(connection["system"], PRESETS["Generic"]))
    base.update(prof)
    return base


def save_connection(conn, account, hotel_id, *, system, source, location,
                    secret, fmt, interval_minutes, active, profile):
    """Owner (pms.manage) or the hotel's GM contour (settings.manage for
    its own hotel) configures the connection."""
    allowed = services.roles_mod.has_cap(account, "pms.manage") or (
        services.roles_mod.has_cap(account, "settings.manage")
        and account["hotel_id"] == int(hotel_id))
    if not allowed:
        raise PermissionError("not allowed")
    if source not in ("upload", "url", "folder"):
        raise ValueError("bad source")
    if fmt not in ("csv", "json"):
        raise ValueError("bad format")
    if source == "url" and not (location or "").startswith("https://"):
        raise ValueError("the PMS address must start with https://")
    if source == "folder":
        _drop_dir_path(location)
    interval = int(interval_minutes or 60)
    if not 15 <= interval <= 1440:
        raise ValueError("interval must be 15-1440 minutes")
    clean = _clean_profile(profile, system)
    existing = get_connection(conn, int(hotel_id))
    conn.execute(
        "INSERT INTO pms_connections(hotel_id, system, source, location, "
        "secret, format, mapping, interval_minutes, active) "
        "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(hotel_id) DO UPDATE SET "
        "system=excluded.system, source=excluded.source, "
        "location=excluded.location, secret=CASE WHEN excluded.secret<>'' "
        "THEN excluded.secret ELSE pms_connections.secret END, "
        "format=excluded.format, mapping=excluded.mapping, "
        "interval_minutes=excluded.interval_minutes, active=excluded.active",
        (int(hotel_id), system[:40], source, (location or "")[:500],
         (secret or "")[:500] if secret else
         (existing["secret"] if existing else ""), fmt,
         json.dumps(clean), interval, 1 if active else 0))
    conn.commit()


def _clean_profile(profile, system):
    base = dict(PRESETS.get(system, PRESETS["Generic"]))
    for key in ("records_path", "room_field", "kind_field", "default_kind",
                "occupied_field", "dnd_field", "priority_field",
                "after_field"):
        if key in profile:
            base[key] = str(profile[key] or "")[:80]
    for key in ("occupied_values", "dnd_values", "skip_values",
                "priority_values"):
        if key in profile:
            vals = profile[key]
            if isinstance(vals, str):
                vals = [v.strip() for v in vals.split(",") if v.strip()]
            base[key] = [str(v)[:40] for v in vals][:50]
    if "kind_values" in profile:
        kv = profile["kind_values"]
        if isinstance(kv, str):
            pairs = {}
            for line in kv.splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    if v.strip() in services.ROOM_KINDS:
                        pairs[k.strip()[:40]] = v.strip()
            kv = pairs
        base["kind_values"] = {str(k)[:40]: v for k, v in kv.items()
                               if v in services.ROOM_KINDS}
    if base.get("default_kind") and \
            base["default_kind"] not in services.ROOM_KINDS:
        base["default_kind"] = ""
    return base


def _drop_dir_path(location):
    base = os.path.realpath(os.environ.get("BB_PMS_DROP_DIR", "")
                            or "/nonexistent-drop-dir")
    target = os.path.realpath(os.path.join(base, location or ""))
    if not (target == base or target.startswith(base + os.sep)):
        raise ValueError("the folder must be inside the PMS drop folder")
    return target


# ------------------------------------------------------------- parsing

def _records(data, fmt, profile):
    if len(data) > MAX_BYTES:
        raise ValueError("the PMS file is larger than 5 MB")
    text = data.decode("utf-8-sig", "replace")
    if fmt == "json":
        obj = json.loads(text)
        for part in [p for p in (profile.get("records_path") or "")
                     .split(".") if p]:
            obj = obj.get(part, []) if isinstance(obj, dict) else []
        if not isinstance(obj, list):
            raise ValueError("records_path does not point to a list")
        return [r for r in obj if isinstance(r, dict)]
    sample = text[:2048]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return list(csv.DictReader(io.StringIO(text), dialect=dialect))


def _get(record, field):
    if not field:
        return ""
    if field in record:
        return str(record[field] or "").strip()
    low = {str(k).strip().lower(): v for k, v in record.items()}
    return str(low.get(field.strip().lower(), "") or "").strip()


def _match(value, options):
    v = value.strip().lower()
    return any(v == str(o).strip().lower() for o in options)


def map_records(records, profile):
    """Turn PMS records into day entries.  Returns (entries, problems)."""
    entries, problems = [], []
    kinds = {str(k).strip().lower(): v
             for k, v in profile.get("kind_values", {}).items()}
    for i, rec in enumerate(records, start=1):
        if not isinstance(rec, dict):
            # a stray text line in the export: report it, load the rest
            problems.append("row %d: not a record, skipped" % i)
            continue
        room = _get(rec, profile.get("room_field"))
        if not room:
            problems.append("row %d: no room number" % i)
            continue
        state = _get(rec, profile.get("kind_field"))
        if state and _match(state, profile.get("skip_values", [])):
            continue
        kind = kinds.get(state.lower()) or profile.get("default_kind")
        if not kind:
            problems.append("room %s: unknown state '%s'" % (room, state))
            continue
        extra = {}
        if profile.get("occupied_field"):
            extra["occupied"] = _match(
                _get(rec, profile["occupied_field"]),
                profile.get("occupied_values", []))
        if profile.get("dnd_field"):
            extra["dnd"] = _match(_get(rec, profile["dnd_field"]),
                                  profile.get("dnd_values", []))
        if profile.get("priority_field"):
            # VIP, early check-in, same-day arrival -- whatever the PMS
            # marks; the values that count are listed in the profile
            extra["priority"] = _match(_get(rec, profile["priority_field"]),
                                       profile.get("priority_values", []))
        if profile.get("after_field"):
            hm = _time_of(_get(rec, profile["after_field"]))
            if hm:
                extra["not_before"] = hm       # late check-out
        entries.append((room, kind, extra))
    return entries, problems


def _time_of(value):
    """'13:00', '1:00 PM', '2026-12-08 13:00' or '2026-12-08T13:00' ->
    '13:00' (hotel time); anything else -> ''."""
    import re
    v = (value or "").strip().upper()
    m = re.search(r"(\d{1,2}):(\d{2})(?::\d{2})?\s*(AM|PM)?$", v)
    if not m:
        return ""
    h, mi = int(m.group(1)), int(m.group(2))
    if m.group(3) == "PM" and h < 12:
        h += 12
    if m.group(3) == "AM" and h == 12:
        h = 0
    if not (0 <= h < 24 and 0 <= mi < 60):
        return ""
    return "%02d:%02d" % (h, mi)


def preview(data, fmt, profile, limit=15):
    records = _records(data, fmt, profile)
    entries, problems = map_records(records, profile)
    columns = list(records[0].keys()) if records else []
    return {"columns": columns, "rows": len(records),
            "entries": entries[:limit], "mapped": len(entries),
            "problems": problems[:20]}


# --------------------------------------------------------------- import

def import_data(conn, hotel_id, data, fmt, profile, trigger, actor=None):
    try:
        records = _records(data, fmt, profile)
        entries, problems = map_records(records, profile)
        day = clock.hotel_today(conn, hotel_id)
        result = services._load_day(conn, hotel_id, actor, day, entries,
                                    "pms", False)
        services._replan(conn, hotel_id)
        detail = "%d mapped, %d updated" % (len(entries), result["updated"])
        if result["unknown"]:
            detail += "; rooms not in the room stock: %s" % ", ".join(
                result["unknown"][:15])
        if problems:
            detail += "; %d rows skipped (%s)" % (len(problems), problems[0])
        status = "ok"
        rows, updated = len(records), result["updated"]
    except (ValueError, json.JSONDecodeError, csv.Error) as exc:
        status, detail, rows, updated = "error", str(exc)[:500], 0, 0
    conn.execute(
        "INSERT INTO pms_sync_log(hotel_id, at, trigger, status, rows_read, "
        "rooms_updated, detail) VALUES (?,?,?,?,?,?,?)",
        (hotel_id, clock.iso(), trigger, status, rows, updated, detail))
    conn.execute(
        "UPDATE pms_connections SET last_sync_at=?, last_status=?, "
        "last_detail=? WHERE hotel_id=?",
        (clock.iso(), status, detail, hotel_id))
    conn.commit()
    return status, detail


def upload(conn, account, data):
    services.require_cap(account, "day.manage")
    connection = get_connection(conn, account["hotel_id"])
    profile = profile_of(connection)
    fmt = connection["format"] if connection else "csv"
    return import_data(conn, account["hotel_id"], data, fmt, profile,
                       "upload", actor=account)


def _fetch(connection):
    if connection["source"] == "url":
        from .integrations import _NoRedirect, _public_host
        _public_host(connection["location"])
        headers = {"User-Agent": "BellmanBoard-PMS/1"}
        if connection["secret"]:
            headers["Authorization"] = connection["secret"]
        req = urllib.request.Request(connection["location"],
                                     headers=headers)
        opener = urllib.request.build_opener(_NoRedirect)
        with opener.open(req, timeout=20) as resp:
            return resp.read(MAX_BYTES + 1)
    if connection["source"] == "folder":
        folder = _drop_dir_path(connection["location"])
        files = [os.path.join(folder, f) for f in os.listdir(folder)
                 if f.lower().endswith((".csv", ".json", ".txt"))]
        if not files:
            raise ValueError("no PMS file in the folder yet")
        newest = max(files, key=os.path.getmtime)
        with open(newest, "rb") as fh:
            return fh.read(MAX_BYTES + 1)
    raise ValueError("this connection is filled by upload")


def sync(conn, hotel_id, trigger="schedule"):
    connection = get_connection(conn, hotel_id)
    if connection is None or not connection["active"]:
        return None
    if connection["source"] == "upload":
        return None
    try:
        data = _fetch(connection)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        detail = "could not read the PMS: %s" % str(exc)[:300]
        conn.execute(
            "INSERT INTO pms_sync_log(hotel_id, at, trigger, status, detail)"
            " VALUES (?,?,?,?,?)",
            (hotel_id, clock.iso(), trigger, "error", detail))
        conn.execute(
            "UPDATE pms_connections SET last_sync_at=?, last_status='error',"
            " last_detail=? WHERE hotel_id=?",
            (clock.iso(), detail, hotel_id))
        conn.commit()
        return ("error", detail)
    return import_data(conn, hotel_id, data, connection["format"],
                       profile_of(connection), trigger)


def due(conn, connection):
    if not connection["active"] or connection["source"] == "upload":
        return False
    if not connection["last_sync_at"]:
        return True
    last = clock.to_local(conn, connection["hotel_id"],
                          connection["last_sync_at"])
    age = (clock.now_utc() - last).total_seconds() / 60.0
    return age >= connection["interval_minutes"]


def sync_log(conn, hotel_id, limit=20):
    return conn.execute(
        "SELECT * FROM pms_sync_log WHERE hotel_id=? ORDER BY id DESC "
        "LIMIT ?", (hotel_id, int(limit))).fetchall()


# ------------------------------------------------------------ write-back
#
# Room statuses go back to the PMS so the front desk sees them where it
# works.  Like reading, it is configuration, not code: an HTTPS address
# (may contain {room} and {status}), a method and a JSON body template
# with the same placeholders; the connection's Authorization header is
# reused.  Statuses wait in pms_outbox and are retried with back-off.
# HotelKey's exact endpoint and status words come from HotelKey; they are
# typed into this form when the hotel receives API access.

WRITEBACK_STATUSES = ("clean", "inspected", "dirty")
_RETRY_MINUTES = (1, 5, 15, 60, 180)


def save_writeback(conn, account, hotel_id, enabled, url, method, body):
    allowed = services.roles_mod.has_cap(account, "pms.manage") or (
        services.roles_mod.has_cap(account, "settings.manage")
        and account["hotel_id"] == int(hotel_id))
    if not allowed:
        raise PermissionError("not allowed")
    url = (url or "").strip()
    if enabled and not url.startswith("https://"):
        raise ValueError("the write-back address must start with https://")
    if method not in ("POST", "PUT", "PATCH"):
        raise ValueError("bad method")
    body = (body or "").strip()
    if body:
        try:
            json.loads(body.replace("{room}", "1").replace("{status}", "x"))
        except ValueError:
            raise ValueError("the body must be JSON")
    if get_connection(conn, int(hotel_id)) is None:
        raise ValueError("set up the PMS connection first")
    conn.execute(
        "UPDATE pms_connections SET writeback_enabled=?, writeback_url=?, "
        "writeback_method=?, writeback_body=? WHERE hotel_id=?",
        (1 if enabled else 0, url[:500], method, body[:2000],
         int(hotel_id)))
    conn.commit()


def queue_status(conn, hotel_id, room_number, status):
    if status not in WRITEBACK_STATUSES:
        raise ValueError("bad status")
    c = get_connection(conn, hotel_id)
    if c is None or not c["writeback_enabled"] or not c["writeback_url"]:
        return False
    now = services._iso()
    conn.execute("INSERT INTO pms_outbox(hotel_id, room_number, status, "
                 "created_at, next_at) VALUES (?,?,?,?,?)",
                 (hotel_id, room_number, status, now, now))
    return True


def _render(template, room, status):
    def fill(text):
        return text.replace("{room}", json.dumps(room)[1:-1]).replace(
            "{status}", json.dumps(status)[1:-1])
    return fill(template)


def _send(connection, room, status):
    from urllib.parse import quote
    from .integrations import _NoRedirect, _public_host
    url = connection["writeback_url"].replace(
        "{room}", quote(room, safe="")).replace("{status}",
                                                quote(status, safe=""))
    _public_host(url)
    body = _render(connection["writeback_body"] or
                   '{"room": "{room}", "status": "{status}"}', room, status)
    headers = {"User-Agent": "BellmanBoard-PMS/1",
               "Content-Type": "application/json"}
    if connection["secret"]:
        headers["Authorization"] = connection["secret"]
    req = urllib.request.Request(url, data=body.encode(), headers=headers,
                                 method=connection["writeback_method"])
    opener = urllib.request.build_opener(_NoRedirect)
    with opener.open(req, timeout=15) as resp:
        if not 200 <= resp.status < 300:
            raise ValueError("PMS answered %s" % resp.status)


def send_outbox(conn, sender=None, limit=50):
    """Scheduler job: send due statuses, oldest first; newer statuses for
    the same room supersede older ones."""
    sender = sender or _send
    now = services._iso()
    sent = 0
    rows = conn.execute(
        "SELECT * FROM pms_outbox WHERE sent_at IS NULL AND next_at<=? "
        "ORDER BY id LIMIT ?", (now, limit)).fetchall()
    for r in rows:
        newer = conn.execute(
            "SELECT 1 FROM pms_outbox WHERE hotel_id=? AND room_number=? "
            "AND id>? LIMIT 1", (r["hotel_id"], r["room_number"],
                                 r["id"])).fetchone()
        if newer:
            conn.execute("UPDATE pms_outbox SET sent_at=?, error='superseded'"
                         " WHERE id=?", (now, r["id"]))
            continue
        c = get_connection(conn, r["hotel_id"])
        if c is None or not c["writeback_enabled"]:
            continue
        try:
            sender(c, r["room_number"], r["status"])
            conn.execute("UPDATE pms_outbox SET sent_at=?, error='' WHERE "
                         "id=?", (now, r["id"]))
            sent += 1
        except Exception as exc:          # network, HTTP, address rules
            n = r["attempts"] + 1
            if n > len(_RETRY_MINUTES):
                conn.execute("UPDATE pms_outbox SET attempts=?, sent_at=?, "
                             "error=? WHERE id=?",
                             (n, now, ("gave up: %s" % exc)[:300], r["id"]))
            else:
                nxt = clock.iso(clock.now_utc() + timedelta(
                    minutes=_RETRY_MINUTES[n - 1]))
                conn.execute("UPDATE pms_outbox SET attempts=?, next_at=?, "
                             "error=? WHERE id=?",
                             (n, nxt, str(exc)[:300], r["id"]))
    conn.commit()
    return sent


def outbox_state(conn, hotel_id, limit=15):
    return conn.execute(
        "SELECT * FROM pms_outbox WHERE hotel_id=? ORDER BY id DESC LIMIT ?",
        (hotel_id, limit)).fetchall()
