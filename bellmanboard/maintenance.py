"""Maintenance mode and a planned-work notice (owner, 13.12: moving to
another server must be comfortable for the people using the app, with
nothing lost).

Two small files next to the database, so they never travel inside a
backup and a new server never starts in maintenance by accident:

  MAINTENANCE  -- on: the app is read-only.  Pages still open; every
                  save is refused with a calm "back in a few minutes"
                  page (503 + Retry-After).  The phone app keeps its
                  photos queued and sends them by itself afterwards (its
                  queue retries on any 5xx).  The scheduler pauses, so
                  the old server writes nothing after the final export.
  ANNOUNCE     -- a notice shown on top of every page beforehand
                  ("Planned maintenance tonight 02:00-02:15"); nothing
                  is blocked.

Both are plain text: the first line is the message shown to people.
"""
import json
import os
import time
from datetime import datetime, timedelta, timezone

_CACHE = {}


def _path(db_path, name):
    return os.path.join(os.path.dirname(os.path.abspath(db_path)), name)


def _read(path):
    """Text of a flag file, or None; checked at most once a second."""
    now = time.monotonic()
    hit = _CACHE.get(path)
    if hit and now - hit[0] < 1.0:
        return hit[1]
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read().strip()
        value = text or ""
    except OSError:
        value = None
    _CACHE[path] = (now, value)
    return value


def state(db_path):
    """(maintenance message or None, announcement or None)."""
    return (_read(_path(db_path, "MAINTENANCE")),
            _read(_path(db_path, "ANNOUNCE")))


def is_on(db_path):
    return state(db_path)[0] is not None


def _write(db_path, name, text):
    path = _path(db_path, name)
    _CACHE.pop(path, None)
    if text is None:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        return
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text.strip() + "\n")


def turn_on(db_path, message=""):
    _write(db_path, "MAINTENANCE", message or "")


def turn_off(db_path):
    _write(db_path, "MAINTENANCE", None)


def announce(db_path, message):
    _write(db_path, "ANNOUNCE", message if message else None)


# ------------------------------------------------------------- move plan
# MOVE_PLAN (JSON): {"start": UTC ISO, "minutes": 20, "note": ""}.  From
# seven days before, every page carries the notice in the reader's own
# hotel time; after the window it is shown no more.

WARN_DAYS = 7


def plan(db_path):
    raw = _read(_path(db_path, "MOVE_PLAN"))
    if not raw:
        return None
    try:
        p = json.loads(raw)
        p["start_dt"] = datetime.fromisoformat(p["start"])
        return p
    except (ValueError, KeyError, TypeError):
        return None


def set_plan(db_path, start_utc, minutes, note=""):
    _write(db_path, "MOVE_PLAN", json.dumps({
        "start": start_utc.astimezone(timezone.utc).replace(
            microsecond=0).isoformat(),
        "minutes": int(minutes), "note": note[:300]}))


def clear_plan(db_path):
    _write(db_path, "MOVE_PLAN", None)


def plan_notice(db_path, tzinfo, now=None, translate=None):
    """The week-ahead line for a reader in `tzinfo`, or None."""
    p = plan(db_path)
    if p is None:
        return None
    _ = translate or (lambda s: s)
    if now is None:
        from . import clock
        now = clock.now_utc()
    start = p["start_dt"]
    end = start + timedelta(minutes=p["minutes"])
    if not start - timedelta(days=WARN_DAYS) <= now <= end:
        return None
    a, b = start.astimezone(tzinfo), end.astimezone(tzinfo)
    when = "%s %d %s, %s-%s" % (_(a.strftime("%a")), a.day,
                                _(a.strftime("%b")), a.strftime("%H:%M"),
                                b.strftime("%H:%M"))
    text = _("Planned maintenance %s: the app will be read-only for about "
             "%d minutes. Nothing is lost -- photos wait on the phone.") % (
        when, p["minutes"])
    if p.get("note"):
        text += " " + p["note"]
    return text
