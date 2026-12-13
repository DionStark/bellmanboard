"""Time helpers.

Stored timestamps are UTC ISO-8601 strings.  Everything a person sees
or filters by -- "today", the board's day, time-of-day filters, report
periods -- is the HOTEL's local time (hotels.timezone), never the
server's clock and never UTC.
"""
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # pragma: no cover
    ZoneInfo = None
    ZoneInfoNotFoundError = Exception

DEFAULT_TZ = "America/Edmonton"
_override_now = None
_base = None          # (fake start, real start): tests run on a fixed day
_thread = threading.local()   # at(): one thread's moment, nobody else's


def set_now(dt):
    """Test hook: freeze 'now' (a timezone-aware datetime) or None."""
    global _override_now
    _override_now = dt


def set_base(dt):
    """Test hook: unfrozen time runs from `dt` instead of the real clock,
    so the suite gives the same result at any hour (late evening in the
    hotel's zone included). None = the real clock."""
    global _base
    _base = None if dt is None else (dt, datetime.now(timezone.utc))


@contextmanager
def at(dt):
    """Run this thread at `dt` for a while.  The demo simulation
    (demosim.py) lives a past or just-due moment through the app's own
    service calls inside the scheduler thread; the global test hooks
    above would drag every request thread of the live server along
    with it, so the simulation's clock is thread-local and nested
    moments restore the one before."""
    before = getattr(_thread, "now", None)
    _thread.now = dt
    try:
        yield
    finally:
        _thread.now = before


def now_utc():
    mine = getattr(_thread, "now", None)
    if mine is not None:
        return mine.astimezone(timezone.utc)
    if _override_now is not None:
        return _override_now.astimezone(timezone.utc)
    if _base is not None:
        return (_base[0] + (datetime.now(timezone.utc) - _base[1])
                ).astimezone(timezone.utc)
    return datetime.now(timezone.utc)


def iso(dt=None):
    return (dt or now_utc()).astimezone(timezone.utc).replace(
        microsecond=0).isoformat()


def tz(name):
    try:
        return ZoneInfo(name or DEFAULT_TZ)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return ZoneInfo(DEFAULT_TZ)


def valid_tz(name):
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return False


def hotel_tz(conn, hotel_id):
    if not hotel_id:
        return tz(DEFAULT_TZ)
    row = conn.execute("SELECT timezone FROM hotels WHERE id=?",
                       (hotel_id,)).fetchone()
    return tz(row["timezone"] if row else DEFAULT_TZ)


def hotel_now(conn, hotel_id):
    return now_utc().astimezone(hotel_tz(conn, hotel_id))


def hotel_today(conn, hotel_id):
    return hotel_now(conn, hotel_id).date().isoformat()


def to_local(conn, hotel_id, stamp):
    """UTC ISO string -> hotel-local datetime (or None)."""
    if not stamp:
        return None
    try:
        dt = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(hotel_tz(conn, hotel_id))


def local_hm(conn, hotel_id, stamp):
    dt = to_local(conn, hotel_id, stamp)
    return dt.strftime("%H:%M") if dt else ""


_MON = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
        "Oct", "Nov", "Dec")


def human(conn, hotel_id, stamp, time=True, today_word=False):
    """One way to show a moment everywhere in the hotel's pages (review
    12.12: the panel mixed '2026-12-07 17:20', '07.12 17:20' and a UTC
    date beside a local time).  Hotel-local: '7 Dec 17:20', the year
    only when it is not this year, and with today_word 'Today 17:20'.
    A plain date ('2026-12-07') gives '7 Dec'."""
    from .i18n import _
    if not stamp:
        return ""
    text = str(stamp)
    if len(text) == 10:
        try:
            d = datetime.fromisoformat(text).date()
        except ValueError:
            return text
        local, time = None, False
    else:
        local = to_local(conn, hotel_id, text) if hotel_id else None
        if local is None:
            try:
                local = datetime.fromisoformat(text)
            except ValueError:
                return text
        d = local.date()
    now = hotel_now(conn, hotel_id) if hotel_id else now_utc()
    if today_word and d == now.date():
        out = _("Today")
    else:
        out = "%d\u00a0%s" % (d.day, _(_MON[d.month - 1]))
        if d.year != now.year:
            out += "\u00a0%d" % d.year
    if time and local is not None:
        out += "\u00a0" + local.strftime("%H:%M")   # never broken apart
    return out


def minutes_between(start, end):
    if not start or not end:
        return None
    try:
        a = datetime.fromisoformat(start)
        b = datetime.fromisoformat(end)
    except ValueError:
        return None
    return max(0.0, (b - a).total_seconds() / 60.0)
