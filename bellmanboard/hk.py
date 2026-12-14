"""Housekeeping app: the housekeeper's shift and the room queue.

Iron rule (owner, 2026-12-07): the housekeeper never chooses a room.
The system -- or a manager -- decides the order; the app shows one room
at a time and the next one only when it is finished.  A manager can
pin a room to a person, raise its priority or park it (guests still
in); the system then re-plans everyone's queue by itself.

Balance is by standard minutes (hotel standards), not by room count.
URGENT rooms go to the most efficient housekeeper on shift who is not
on a break; her current room is paused and resumed afterwards.

Housekeepers never see time.  Managers see it on the board; the
housekeeper sees only her weekly hours (shift time, breaks deducted if
the hotel says so).
"""
from datetime import timedelta

from . import clock, services
from . import roles as roles_mod
from .i18n import _

ACTIVITIES = ("rooms", "laundry", "areas")
PHOTOS_BEFORE = 3
PHOTOS_AFTER = 3
# Owner, 08.12: stayovers need no photos -- Start, clean, Stop.
NO_PHOTO_KINDS = ("stayover", "stayover_full")


def photos_needed(kind):
    """(before, after) photos a room of this kind needs."""
    if kind in NO_PHOTO_KINDS:
        return 0, 0
    return PHOTOS_BEFORE, PHOTOS_AFTER
FLOOR_CHANGE_PENALTY = 6        # minutes: keeps a person on one floor
# Departures first (they are sold tonight), then arrivals, then stayovers
# (guests are often still in during the morning).
KIND_RANK = {"checkout": 0, "arrival": 1, "stayover_full": 2, "stayover": 2}
TRAINER_SHARE = 0.75            # a trainer gets a quarter less work
GUESTS_IN_RETRY = 30            # minutes before a "guests still in" room
                                # comes back into the queues
_ACTOR_CAPS = {"hk.work", "rooms.view", "rooms.clean", "photos.upload",
               "tickets.create"}


def _actor(account):
    """The housekeeper acting through the app: just enough rights for
    the cleaning steps, which this module checks room by room."""
    if account.get("role") != "HOUSEKEEPER" or \
            not roles_mod.has_cap(account, "hk.work"):
        _deny()
    services.require_hotel_account(account)
    return dict(account, _caps=set(_ACTOR_CAPS))


def _deny():
    raise PermissionError("housekeeping app only")


def _now():
    return services._iso()


def _today(conn, hotel_id):
    return clock.hotel_today(conn, hotel_id)


# ------------------------------------------------------------- shift

def open_shift(conn, account):
    return conn.execute(
        "SELECT * FROM shifts WHERE account_id=? AND hotel_id=? AND "
        "ended_at IS NULL AND source='app' ORDER BY id DESC LIMIT 1",
        (account["id"], account["hotel_id"])).fetchone()


def open_break(conn, shift):
    if shift is None:
        return None
    return conn.execute(
        "SELECT * FROM shift_breaks WHERE shift_id=? AND ended_at IS NULL",
        (shift["id"],)).fetchone()


def _distance_m(lat1, lng1, lat2, lng2):
    from math import asin, cos, radians, sin, sqrt
    p1, p2 = radians(lat1), radians(lat2)
    dp, dl = p2 - p1, radians(lng2 - lng1)
    a = sin(dp / 2) ** 2 + cos(p1) * cos(p2) * sin(dl / 2) ** 2
    return 2 * 6371000 * asin(sqrt(a))


def _check_location(conn, hotel_id, geo):
    """Location read once, when Start Shift is pressed (with the person's
    permission).  Returns (status, lat, lng, accuracy, distance)."""
    hotel = _rules(conn, hotel_id)
    geo = geo or {}
    if geo.get("status") in ("denied", "none"):
        return geo["status"], None, None, None, None
    try:
        lat, lng = float(geo["lat"]), float(geo["lng"])
        accuracy = min(float(geo.get("acc") or 0), 5000.0)
    except (KeyError, TypeError, ValueError):
        return "none", None, None, None, None
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return "none", None, None, None, None
    if hotel["lat"] is None or hotel["lng"] is None:
        return "unset", lat, lng, accuracy, None
    dist = int(round(_distance_m(lat, lng, hotel["lat"], hotel["lng"])))
    allowed = (hotel["geo_radius_m"] or 300) + min(accuracy, 500)
    return ("ok" if dist <= allowed else "far"), lat, lng, accuracy, dist


def start_shift(conn, account, activity, geo=None):
    act = _actor(account)
    if activity not in ACTIVITIES:
        raise ValueError(_("choose Rooms, Laundry or Public Areas"))
    if open_shift(conn, act):
        raise ValueError(_("your shift has already started"))
    status, lat, lng, accuracy, dist = _check_location(
        conn, act["hotel_id"], geo)
    conn.execute(
        "INSERT INTO shifts(hotel_id, account_id, date, started_at, "
        "activity, source, recorded_by, start_lat, start_lng, "
        "start_accuracy, start_distance_m, start_geo) "
        "VALUES (?,?,?,?,?,'app',?,?,?,?,?,?)",
        (act["hotel_id"], act["id"], _today(conn, act["hotel_id"]), _now(),
         activity, act["id"], lat, lng, accuracy, dist, status))
    services._log(conn, act, _today(conn, act["hotel_id"]), "shift_start",
                  None, details=activity)
    conn.commit()
    rebalance(conn, act["hotel_id"])


def _require_shift(conn, account):
    shift = open_shift(conn, account)
    if shift is None:
        raise ValueError(_("start your shift first"))
    return shift


def open_work(conn, account):
    """What must be finished before a break, a switch or the end of the
    shift: a room being cleaned (paused ones included) or a public area
    that was started."""
    out = []
    for r in conn.execute(
            "SELECT dr.id, r.number, dr.paused_at FROM day_rooms dr JOIN "
            "rooms r ON r.id=dr.room_id WHERE dr.hotel_id=? AND "
            "dr.assignee_id=? AND dr.status='in_progress'",
            (account["hotel_id"], account["id"])):
        out.append(("room", r["number"], r["id"]))
    h = open_help(conn, account)
    if h is not None and h["started_at"]:
        out.append(("help", h["number"], h["day_room_id"]))
    for t in conn.execute(
            "SELECT m.id, t.name FROM hk_task_marks m JOIN hk_tasks t ON "
            "t.id=m.task_id WHERE m.hotel_id=? AND m.account_id=? AND "
            "m.done_at IS NULL", (account["hotel_id"], account["id"])):
        out.append(("area", t["name"], t["id"]))
    return out


def switch_activity(conn, account, activity):
    act = _actor(account)
    shift = _require_shift(conn, act)
    if activity not in ACTIVITIES:
        raise ValueError(_("unknown activity"))
    if open_work(conn, act):
        raise ValueError(_("finish what you started first"))
    conn.execute("UPDATE shifts SET activity=? WHERE id=?",
                 (activity, shift["id"]))
    services._log(conn, act, _today(conn, act["hotel_id"]), "shift_switch",
                  None, details=activity)
    _release_queue(conn, act)
    conn.commit()
    rebalance(conn, act["hotel_id"])


def start_break(conn, account):
    act = _actor(account)
    shift = _require_shift(conn, act)
    if open_break(conn, shift):
        return
    busy = [w for w in open_work(conn, act)
            if not (w[0] == "room" and _is_paused(conn, w[2]))]
    if busy:
        raise ValueError(_("finish %s first") % busy[0][1])
    conn.execute("INSERT INTO shift_breaks(hotel_id, shift_id, started_at) "
                 "VALUES (?,?,?)", (act["hotel_id"], shift["id"], _now()))
    services._log(conn, act, _today(conn, act["hotel_id"]), "break_start",
                  None)
    conn.commit()


def end_break(conn, account):
    act = _actor(account)
    shift = _require_shift(conn, act)
    br = open_break(conn, shift)
    if br:
        conn.execute("UPDATE shift_breaks SET ended_at=? WHERE id=?",
                     (_now(), br["id"]))
        services._log(conn, act, _today(conn, act["hotel_id"]),
                      "break_end", None)
        conn.commit()
    rebalance(conn, act["hotel_id"])


def _break_minutes(conn, shift_id, until=None):
    total = 0
    for b in conn.execute("SELECT * FROM shift_breaks WHERE shift_id=?",
                          (shift_id,)):
        total += clock.minutes_between(b["started_at"],
                                       b["ended_at"] or until or _now()) or 0
    return int(round(total))


def end_shift(conn, account):
    """Refuses (ValueError with the open item) while work is open;
    otherwise closes the shift and hands unstarted rooms back."""
    act = _actor(account)
    shift = _require_shift(conn, act)
    work = open_work(conn, act)
    if work:
        kind, name, _id = work[0]
        raise ValueError((_("finish room %s first") if kind in ("room",
                                                                "help")
                          else _("finish %s first")) % name)
    now = _now()
    br = open_break(conn, shift)
    if br:
        conn.execute("UPDATE shift_breaks SET ended_at=? WHERE id=?",
                     (now, br["id"]))
    hotel = conn.execute("SELECT hours_minus_breaks FROM hotels WHERE id=?",
                         (act["hotel_id"],)).fetchone()
    minutes = _break_minutes(conn, shift["id"], now) \
        if hotel["hours_minus_breaks"] else 0
    conn.execute("UPDATE shifts SET ended_at=?, break_minutes=? WHERE id=?",
                 (now, minutes, shift["id"]))
    _release_queue(conn, act, include_pinned=True)
    services._log(conn, act, _today(conn, act["hotel_id"]), "shift_end",
                  None)
    conn.commit()
    rebalance(conn, act["hotel_id"])


def _release_queue(conn, account, include_pinned=False):
    conn.execute(
        "UPDATE day_rooms SET assignee_id=NULL, offered=0, pinned=0 WHERE "
        "hotel_id=? AND assignee_id=? AND status='pending' AND "
        "paused_at IS NULL" + ("" if include_pinned else " AND pinned=0"),
        (account["hotel_id"], account["id"]))


# ----------------------------------------------------------- planning

def _minutes(conn, hotel_id, row):
    return services.standard_minutes(conn, hotel_id, row["kind"],
                                     row["building"])


def _floor_key(row):
    try:
        f = int(row["floor"])
    except (TypeError, ValueError):
        f = 0
    num = row["number"] or ""
    return (row["building"] or "", f, len(num), num)


def on_shift(conn, hotel_id, activity="rooms"):
    """Housekeepers with an open app shift doing `activity`, with a flag
    for being on a break."""
    rows = conn.execute(
        "SELECT a.id, a.full_name, s.id AS shift_id, s.activity, "
        "s.started_at, (SELECT COUNT(*) FROM shift_breaks b WHERE "
        "b.shift_id=s.id AND b.ended_at IS NULL) AS on_break FROM shifts s "
        "JOIN accounts a ON a.id=s.account_id WHERE s.hotel_id=? AND "
        "s.ended_at IS NULL AND s.source='app' AND a.active=1 AND "
        "a.role='HOUSEKEEPER'" + (" AND s.activity=?" if activity else "")
        + " ORDER BY s.started_at",
        (hotel_id, activity) if activity else (hotel_id,)).fetchall()
    return rows


def efficiency(conn, hotel_id, account_id, days=30):
    """Actual minutes / standard minutes over recent finished cleans
    (lower is faster).  1.0 when there is no history yet."""
    since = (clock.now_utc() - timedelta(days=days)).isoformat()
    actual = standard = 0.0
    for r in conn.execute(
            "SELECT cs.started_at, cs.finished_at, dr.kind, rm.building "
            "FROM cleaning_sessions cs JOIN day_rooms dr ON "
            "dr.id=cs.day_room_id JOIN rooms rm ON rm.id=dr.room_id WHERE "
            "cs.hotel_id=? AND cs.cleaner_id=? AND cs.finished_at IS NOT "
            "NULL AND cs.started_at>=?", (hotel_id, account_id, since)):
        actual += clock.minutes_between(r["started_at"],
                                        r["finished_at"]) or 0
        standard += services.standard_minutes(conn, hotel_id, r["kind"],
                                              r["building"])
    return actual / standard if standard else 1.0


def _board_rows(conn, hotel_id, day):
    return conn.execute(
        "SELECT dr.*, r.number, r.building, r.floor, r.out_of_order "
        "FROM day_rooms dr JOIN rooms r ON r.id=dr.room_id WHERE "
        "dr.hotel_id=? AND dr.date=?", (hotel_id, day)).fetchall()


def rebalance(conn, hotel_id):
    """Re-plan today's queues for everyone on a Rooms shift.  Rooms in
    progress, pinned by a manager or already shown to a housekeeper
    stay where they are; everything else is spread by standard minutes,
    priority rooms first, keeping each person on as few floors as
    possible.  URGENT rooms are handed out first (see _dispatch_urgent).
    Safe to call at any time and from anywhere."""
    day = _today(conn, hotel_id)
    if not conn.in_transaction:
        # read the board and write the plan under one write lock, so a
        # Start pressed meanwhile is never overwritten by a stale plan
        conn.execute("BEGIN IMMEDIATE")
    trainees = _trainees_today(conn, hotel_id)
    trainers = _trainers_today(conn, hotel_id)
    # "guests still in" holds expire by themselves
    conn.execute("UPDATE day_rooms SET parked=0, hold_until=NULL WHERE "
                 "hotel_id=? AND parked=1 AND hold_until IS NOT NULL AND "
                 "hold_until<=?", (hotel_id, _now()))
    # a trainee works beside her trainer: no rooms of her own
    workers = [w for w in on_shift(conn, hotel_id) if w["id"] not in trainees]
    ids = {w["id"] for w in workers}
    rows = _board_rows(conn, hotel_id, day)

    # rooms held by someone no longer on a Rooms shift go back to the pool
    for r in rows:
        if r["status"] == "pending" and r["assignee_id"] and \
                r["assignee_id"] not in ids and not r["pinned"] and \
                r["paused_at"] is None:
            conn.execute("UPDATE day_rooms SET assignee_id=NULL, offered=0 "
                         "WHERE id=? AND status='pending'", (r["id"],))
    if not workers:
        conn.commit()
        return
    _dispatch_urgent(conn, hotel_id, day,
                     [w for w in workers if w["id"] not in trainers])
    rows = _board_rows(conn, hotel_id, day)

    load = {w["id"]: 0.0 for w in workers}
    last_floor = {w["id"]: None for w in workers}
    movable = []
    for r in rows:
        mins = _minutes(conn, hotel_id, r)
        who = r["assignee_id"]
        fixed = r["status"] != "pending" or r["pinned"] or r["offered"] \
            or r["paused_at"] is not None
        if who in load and fixed:
            load[who] += mins
            if r["status"] in ("in_progress",) or r["offered"]:
                last_floor[who] = _floor_key(r)[:2]
        elif r["status"] == "pending" and not fixed:
            if r["dnd"] or r["parked"] or r["out_of_order"] or \
                    (r["not_before"] and r["not_before"] > _now()):
                if who is not None:
                    conn.execute("UPDATE day_rooms SET assignee_id=NULL "
                                 "WHERE id=? AND status='pending'",
                                 (r["id"],))
                continue
            movable.append((r, mins))
    movable.sort(key=lambda x: (-x[0]["priority"], -x[0]["urgent"],
                                KIND_RANK.get(x[0]["kind"], 3),
                                _floor_key(x[0])))
    capacity = {w: (TRAINER_SHARE if w in trainers else 1.0) for w in load}
    for r, mins in movable:
        floor = _floor_key(r)[:2]
        best = min(load, key=lambda w: (
            (load[w] + (FLOOR_CHANGE_PENALTY if last_floor[w] not in
                        (None, floor) else 0)) / capacity[w], w))
        load[best] += mins
        last_floor[best] = floor
        if r["assignee_id"] != best:
            # guarded: only if nobody started or took it meanwhile
            conn.execute("UPDATE day_rooms SET assignee_id=? WHERE id=? AND "
                         "status='pending' AND offered=0 AND pinned=0 AND "
                         "assignee_id IS ?", (best, r["id"],
                                              r["assignee_id"]))
    conn.commit()


def _dispatch_urgent(conn, hotel_id, day, workers):
    urgent = conn.execute(
        "SELECT dr.*, r.number FROM day_rooms dr JOIN rooms r ON "
        "r.id=dr.room_id WHERE dr.hotel_id=? AND dr.date=? AND "
        "dr.urgent=1 AND dr.status='pending' AND dr.offered=0 AND "
        "dr.dnd=0 AND dr.parked=0 AND r.out_of_order=0", (hotel_id, day))
    for room in urgent.fetchall():
        free = [w for w in workers if not w["on_break"] and not
                conn.execute("SELECT 1 FROM day_rooms WHERE hotel_id=? AND "
                             "date=? AND assignee_id=? AND urgent=1 AND "
                             "offered=1 AND status IN ('pending', "
                             "'in_progress') AND paused_at IS NULL",
                             (hotel_id, day, w["id"])).fetchone()]
        if not free:
            return
        best = min(free, key=lambda w: (
            efficiency(conn, hotel_id, w["id"]), w["id"]))
        now = _now()
        for cur in conn.execute(
                "SELECT id FROM day_rooms WHERE hotel_id=? AND "
                "assignee_id=? AND status='in_progress' AND paused_at IS "
                "NULL", (hotel_id, best["id"])).fetchall():
            conn.execute("UPDATE cleaning_sessions SET finished_at=? WHERE "
                         "day_room_id=? AND finished_at IS NULL",
                         (now, cur["id"]))
            conn.execute("UPDATE day_rooms SET paused_at=? WHERE id=?",
                         (now, cur["id"]))
        conn.execute("UPDATE day_rooms SET offered=0 WHERE hotel_id=? AND "
                     "assignee_id=? AND status='pending' AND offered=1",
                     (hotel_id, best["id"]))
        conn.execute("UPDATE day_rooms SET assignee_id=?, offered=1 WHERE "
                     "id=? AND status='pending'", (best["id"], room["id"]))
        services._log(conn, {"id": best["id"], "hotel_id": hotel_id}, day,
                      "urgent_dispatched", room["room_id"],
                      details=best["full_name"])
        services.notify(conn, hotel_id, best["id"],
                        _("URGENT: room %s") % room["number"], "/hk")
    conn.commit()


# --------------------------------------------------------- the queue

def _room(conn, day_room_id):
    return conn.execute(
        "SELECT dr.*, r.number, r.building, r.floor, r.room_type FROM "
        "day_rooms dr JOIN rooms r ON r.id=dr.room_id WHERE dr.id=?",
        (day_room_id,)).fetchone()


def _is_paused(conn, day_room_id):
    r = conn.execute("SELECT paused_at FROM day_rooms WHERE id=?",
                     (day_room_id,)).fetchone()
    return bool(r and r["paused_at"])


def my_queue(conn, account):
    """Today's rooms of this housekeeper in working order (not yet
    finished): what My Plan shows after the finished ones."""
    rows = conn.execute(
        "SELECT dr.*, r.number, r.building, r.floor FROM day_rooms dr "
        "JOIN rooms r ON r.id=dr.room_id WHERE dr.hotel_id=? AND "
        "dr.date=? AND dr.assignee_id=? AND dr.status IN ('pending', "
        "'in_progress') AND dr.dnd=0 AND dr.parked=0",
        (account["hotel_id"], _today(conn, account["hotel_id"]),
         account["id"])).fetchall()

    def key(r):
        if r["status"] == "in_progress" and not r["paused_at"]:
            rank = 0
        elif r["urgent"] and r["offered"]:
            rank = 1
        elif r["paused_at"]:
            rank = 2
        elif r["offered"]:
            rank = 3
        else:
            rank = 4
        pos = r["queue_pos"] if r["queue_pos"] is not None else 10 ** 6
        return (rank, pos, -r["priority"], -r["urgent"],
                KIND_RANK.get(r["kind"], 3), _floor_key(r))
    return sorted(rows, key=key)


def _available(r):
    """A pending room whose 'clean after' time has not come yet waits."""
    return not (r["status"] == "pending" and r["not_before"]
                and r["not_before"] > _now())


def my_finished(conn, account):
    return conn.execute(
        "SELECT dr.*, r.number FROM day_rooms dr JOIN rooms r ON "
        "r.id=dr.room_id WHERE dr.hotel_id=? AND dr.date=? AND "
        "dr.assignee_id=? AND dr.status IN ('awaiting_check', 'done') "
        "ORDER BY dr.finished_at", (account["hotel_id"],
                                    _today(conn, account["hotel_id"]),
                                    account["id"])).fetchall()


def current(conn, account):
    """(room row or None, mode).  mode: cleaning | urgent | resume |
    next | waiting.  The room shown is fixed (offered) so a re-plan
    cannot move it away while she walks there."""
    act = _actor(account)
    h = open_help(conn, act)
    if h is not None:
        return _room(conn, h["day_room_id"]), "help"
    queue = [r for r in my_queue(conn, act) if _available(r)]
    if not queue:
        return None, "waiting"
    r = queue[0]
    if r["status"] == "in_progress" and not r["paused_at"]:
        return _room(conn, r["id"]), "cleaning"
    if r["urgent"] and r["offered"]:
        return _room(conn, r["id"]), "urgent"
    if r["paused_at"]:
        return _room(conn, r["id"]), "resume"
    if not r["offered"]:
        conn.execute("UPDATE day_rooms SET offered=1 WHERE id=?", (r["id"],))
        conn.commit()
    return _room(conn, r["id"]), "next"


def _own_room(conn, act, day_room_id):
    dr = services._row(conn, "day_rooms", day_room_id, act["hotel_id"])
    if dr["assignee_id"] != act["id"]:
        raise PermissionError("not your room")
    return dr


def start_room(conn, account, day_room_id):
    act = _actor(account)
    shift = _require_shift(conn, act)
    if open_break(conn, shift):
        raise ValueError(_("end your break first"))
    room, mode = current(conn, act)
    if room is None or room["id"] != int(day_room_id):
        raise ValueError(_("this is not your next room"))
    dr = _own_room(conn, act, day_room_id)
    if mode == "resume":
        now = _now()
        conn.execute("UPDATE day_rooms SET paused_at=NULL WHERE id=?",
                     (dr["id"],))
        conn.execute(
            "INSERT INTO cleaning_sessions(hotel_id, day_room_id, "
            "cleaner_id, recorded_by, started_at) VALUES (?,?,?,?,?)",
            (act["hotel_id"], dr["id"], act["id"], act["id"], now))
        services._log(conn, act, dr["date"], "clean_resume", dr["room_id"])
        conn.commit()
        return
    services.start_clean(conn, act, dr["id"], expect_assignee=act["id"])


STAYOVER_KINDS = ("stayover", "stayover_full")


def door_button(room):
    """Owner, 08.12: Do Not Disturb belongs to stayovers (guests stay and
    hang the sign); Guests still in belongs to check-outs (guests have
    not left yet).  Arrivals are empty rooms: neither."""
    if room["kind"] in STAYOVER_KINDS:
        return "dnd"
    if room["kind"] == "checkout":
        return "guests"
    return None


def mark_dnd(conn, account, day_room_id):
    """Do Not Disturb on the door of her next room: the room leaves her
    queue (back to the pool, flagged DND for the managers) and the next
    room is shown.  A manager lifts DND on the board when it is time."""
    act = _actor(account)
    _require_shift(conn, act)
    room, mode = current(conn, act)
    if room is None or room["id"] != int(day_room_id) or \
            mode not in ("next", "urgent"):
        raise ValueError(_("this is not your next room"))
    if door_button(room) != "dnd":
        raise ValueError(_("Do Not Disturb is for stayover rooms"))
    conn.execute("UPDATE day_rooms SET dnd=1, offered=0, pinned=0, "
                 "assignee_id=NULL WHERE id=? AND status='pending'",
                 (room["id"],))
    services._log(conn, act, room["date"], "dnd_on", room["room_id"],
                  details=act["full_name"])
    conn.commit()
    rebalance(conn, act["hotel_id"])
    return room["number"]


def mark_guests_in(conn, account, day_room_id):
    """Guests have not left yet: the room is held for a while
    (GUESTS_IN_RETRY minutes, or until a manager releases it) and she
    goes on to her next room instead of waiting at the door."""
    act = _actor(account)
    _require_shift(conn, act)
    room, mode = current(conn, act)
    if room is None or room["id"] != int(day_room_id) or \
            mode not in ("next", "urgent"):
        raise ValueError(_("this is not your next room"))
    if door_button(room) != "guests":
        raise ValueError(_("Guests still in is for check-out rooms"))
    until = clock.iso(clock.now_utc() + timedelta(minutes=GUESTS_IN_RETRY))
    conn.execute("UPDATE day_rooms SET parked=1, hold_until=?, offered=0, "
                 "pinned=0, assignee_id=NULL WHERE id=? AND "
                 "status='pending'", (until, room["id"]))
    services._log(conn, act, room["date"], "guests_in", room["room_id"],
                  details=act["full_name"])
    conn.commit()
    rebalance(conn, act["hotel_id"])
    return room["number"]


def photo_counts(conn, day_room_id):
    """Photos of the current attempt only: a room sent back by the
    checker needs a fresh set."""
    out = {"before": 0, "after": 0}
    for r in conn.execute(
            "SELECT phase, COUNT(*) AS n FROM clean_photos WHERE "
            "day_room_id=? AND attempt=(SELECT returned_count FROM "
            "day_rooms WHERE id=?) GROUP BY phase",
            (day_room_id, day_room_id)):
        out[r["phase"]] = r["n"]
    return out


def add_photos(conn, account, day_room_id, stored, client_id=None):
    """stored: [(stored_name, content_type)].  Fills 'before' first,
    then 'after'; the third photo after finishes the room by itself.
    Returns True when the room was finished."""
    act = _actor(account)
    dr = _own_room(conn, act, day_room_id)
    if client_id and conn.execute(
            "SELECT 1 FROM clean_photos WHERE day_room_id=? AND client_id=?",
            (dr["id"], client_id)).fetchone():
        return False                     # the phone sent it twice
    if dr["status"] != "in_progress" or dr["paused_at"]:
        raise ValueError(_("press Start first"))
    need_b, need_a = photos_needed(dr["kind"])
    if not need_b and not need_a:
        raise ValueError(_("no photos are needed for this room"))
    for name, ctype in stored:
        counts = photo_counts(conn, dr["id"])
        if counts["before"] < need_b:
            phase = "before"
        elif counts["after"] < need_a:
            phase = "after"
        else:
            break
        services.add_clean_photo(conn, act, dr["id"], phase, name, ctype,
                                 client_id if len(stored) == 1 else None)
    counts = photo_counts(conn, dr["id"])
    if counts["before"] >= need_b and counts["after"] >= need_a:
        _finish(conn, act, dr)
        return True
    return False


def stop_room(conn, account, day_room_id):
    act = _actor(account)
    dr = _own_room(conn, act, day_room_id)
    if dr["status"] != "in_progress" or dr["paused_at"]:
        raise ValueError(_("press Start first"))
    counts = photo_counts(conn, dr["id"])
    need_b, need_a = photos_needed(dr["kind"])
    missing_b = need_b - counts["before"]
    missing_a = need_a - counts["after"]
    if missing_b > 0:
        raise ValueError(_("take %d more photos before") % missing_b)
    if missing_a > 0:
        raise ValueError(_("take %d more photos after") % missing_a)
    _finish(conn, act, dr)


def _finish(conn, act, dr):
    close_room_help(conn, dr["id"])
    services.finish_clean(conn, act, dr["id"])
    conn.execute("UPDATE day_rooms SET offered=0, urgent=0 WHERE id=?",
                 (dr["id"],))
    conn.commit()
    rebalance(conn, act["hotel_id"])


def report_problem(conn, account, text, photo, day_room_id=None):
    """Maintenance button: a few words and, when she can, a photo.
    The ticket lands with Maintenance at once; the front office
    triages it (urgent, out of order, later).  Words alone are a
    request too (owner remark, 09.12 late: a housekeeper in the
    laundry has nothing to photograph)."""
    act = _actor(account)
    room_id = None
    number = ""
    if day_room_id:
        dr = _own_room(conn, act, day_room_id)
        room_id = dr["room_id"]
        number = services._room_number(conn, room_id)
    text = (text or "").strip()[:500]
    if not text and not (photo and photo[0]):
        raise ValueError(_("say what is wrong, or take a photo"))
    title = text[:80] or ("Problem in room %s" % number if number
                          else "Problem reported")
    tid = services.create_ticket(conn, act, title, text, "normal", room_id)
    if photo and photo[0]:
        conn.execute(
            "INSERT INTO ticket_photos(hotel_id, ticket_id, stored_name, "
            "content_type, uploaded_by, uploaded_at) VALUES (?,?,?,?,?,?)",
            (act["hotel_id"], tid, photo[0], photo[1], act["id"], _now()))
    conn.commit()
    return tid


def report_note(conn, account, text, photo=None, day_room_id=None):
    """Her own note to her supervisors (owner remark, 09.12 late):
    anything that is not a defect -- a guest's words, a missing thing,
    a word about a room.  Lands as a remark of the housekeeping team
    (the managers' remark list, status open) and the nearest managers
    are told.  A photo is welcome, never required."""
    from . import remarks
    act = _actor(account)
    text = (text or "").strip()[:500]
    if not text and not (photo and photo[0]):
        raise ValueError(_("write a few words or take a photo"))
    room_id = None
    if day_room_id:
        room_id = _own_room(conn, act, day_room_id)["room_id"]
    cur = conn.execute(
        "INSERT INTO remarks(hotel_id, created_by, created_at, text, "
        "room_id, place, team) VALUES (?,?,?,?,?,'','housekeeping')",
        (act["hotel_id"], act["id"], _now(), text or _("(photo)"),
         room_id))
    rid = cur.lastrowid
    if photo and photo[0]:
        conn.execute(
            "INSERT INTO remark_photos(hotel_id, remark_id, phase, "
            "stored_name, content_type, uploaded_by, uploaded_at) "
            "VALUES (?,?,'remark',?,?,?,?)",
            (act["hotel_id"], rid, photo[0], photo[1], act["id"], _now()))
    services._log(conn, act, _today(conn, act["hotel_id"]), "note_sent",
                  room_id, details=text[:200])
    conn.commit()
    number = services._room_number(conn, room_id) if room_id else ""
    msg = _("Note from %s%s: %s") % (
        act["full_name"],
        (" · " + _("room %s") % number) if number else "", text)
    for m in remarks._managers(conn, act["hotel_id"], "HOUSEKEEPER"):
        services.notify(conn, act["hotel_id"], m["id"], msg,
                        "/m/remarks/%d" % rid)
    conn.commit()
    return rid


def request_help(conn, account, day_room_id):
    """She asks for a second pair of hands on her room (owner remark,
    09.12 late: help used to be something only a manager could start).
    Her managers are told once per room; they answer from Plans with
    the usual send-help.  Returns False when she already asked and
    nobody has been sent yet."""
    from . import remarks
    act = _actor(account)
    _require_shift(conn, act)
    dr = _own_room(conn, act, day_room_id)
    if dr["status"] not in ("pending", "in_progress"):
        raise ValueError(_("this room is already cleaned"))
    today = _today(conn, act["hotel_id"])
    number = services._room_number(conn, dr["room_id"])
    asked = conn.execute(
        "SELECT 1 FROM day_log WHERE hotel_id=? AND date=? AND "
        "actor_id=? AND action='help_requested' AND room_number=?",
        (act["hotel_id"], today, act["id"], number)).fetchone()
    sent = conn.execute("SELECT 1 FROM hk_help WHERE day_room_id=?",
                        (dr["id"],)).fetchone()
    if asked and not sent:
        return False
    services._log(conn, act, today, "help_requested", dr["room_id"])
    conn.commit()
    msg = _("%s asks for help with room %s") % (act["full_name"], number)
    for m in remarks._managers(conn, act["hotel_id"], "HOUSEKEEPER"):
        services.notify(conn, act["hotel_id"], m["id"], msg, "/plans")
    conn.commit()
    return True


# ------------------------------------------------- laundry and areas

def tasks(conn, hotel_id, kind, active_only=True):
    return conn.execute(
        "SELECT * FROM hk_tasks WHERE hotel_id=? AND kind=?"
        + (" AND active=1" if active_only else "")
        + " ORDER BY position, id", (hotel_id, kind)).fetchall()


def add_task(conn, account, kind, name):
    services.require_cap(account, "laundry.manage")
    if kind not in ("laundry", "area"):
        raise ValueError(_("bad kind"))
    name = services._text(name, 80, "name")
    pos = conn.execute("SELECT COALESCE(MAX(position), 0)+1 FROM hk_tasks "
                       "WHERE hotel_id=? AND kind=?",
                       (account["hotel_id"], kind)).fetchone()[0]
    conn.execute("INSERT INTO hk_tasks(hotel_id, kind, name, position) "
                 "VALUES (?,?,?,?)", (account["hotel_id"], kind, name, pos))
    conn.commit()


def set_task_active(conn, account, task_id, active):
    services.require_cap(account, "laundry.manage")
    t = services._row(conn, "hk_tasks", task_id, account["hotel_id"])
    conn.execute("UPDATE hk_tasks SET active=? WHERE id=?",
                 (1 if active else 0, t["id"]))
    conn.commit()


def day_marks(conn, hotel_id, kind, day=None):
    day = day or _today(conn, hotel_id)
    return {r["task_id"]: r for r in conn.execute(
        "SELECT m.*, a.full_name FROM hk_task_marks m JOIN hk_tasks t ON "
        "t.id=m.task_id JOIN accounts a ON a.id=m.account_id WHERE "
        "m.hotel_id=? AND m.date=? AND t.kind=?", (hotel_id, day, kind))}


def _require_activity(conn, act, activity):
    shift = _require_shift(conn, act)
    if shift["activity"] != activity:
        raise ValueError(_("switch to %s in More Actions") % activity)
    if open_break(conn, shift):
        raise ValueError(_("end your break first"))
    return shift


def toggle_laundry(conn, account, task_id):
    act = _actor(account)
    _require_activity(conn, act, "laundry")
    t = services._row(conn, "hk_tasks", task_id, act["hotel_id"])
    if t["kind"] != "laundry":
        raise LookupError("task")
    day = _today(conn, act["hotel_id"])
    mark = conn.execute("SELECT * FROM hk_task_marks WHERE task_id=? AND "
                        "date=?", (t["id"], day)).fetchone()
    if mark:
        if mark["account_id"] != act["id"]:
            raise ValueError(_("marked by somebody else"))
        conn.execute("DELETE FROM hk_task_marks WHERE id=?", (mark["id"],))
        conn.execute("DELETE FROM laundry_records WHERE hotel_id=? AND "
                     "date=? AND performer_id=? AND item=? AND loads=0 AND "
                     "minutes=0", (act["hotel_id"], day, act["id"],
                                   t["name"][:60]))
    else:
        now = _now()
        conn.execute("INSERT INTO hk_task_marks(hotel_id, date, task_id, "
                     "account_id, started_at, done_at) VALUES (?,?,?,?,?,?)",
                     (act["hotel_id"], day, t["id"], act["id"], now, now))
        conn.execute("INSERT INTO laundry_records(hotel_id, date, "
                     "performer_id, item, loads, minutes, recorded_by) "
                     "VALUES (?,?,?,?,0,0,?)", (act["hotel_id"], day,
                                                act["id"], t["name"][:60],
                                                act["id"]))
    conn.commit()


def start_area(conn, account, task_id):
    act = _actor(account)
    _require_activity(conn, act, "areas")
    t = services._row(conn, "hk_tasks", task_id, act["hotel_id"])
    if t["kind"] != "area":
        raise LookupError("zone")
    if [w for w in open_work(conn, act) if w[0] == "area"]:
        raise ValueError(_("finish the zone you started first"))
    day = _today(conn, act["hotel_id"])
    if conn.execute("SELECT 1 FROM hk_task_marks WHERE task_id=? AND "
                    "date=?", (t["id"], day)).fetchone():
        raise ValueError(_("this zone is already taken today"))
    conn.execute("INSERT INTO hk_task_marks(hotel_id, date, task_id, "
                 "account_id, started_at) VALUES (?,?,?,?,?)",
                 (act["hotel_id"], day, t["id"], act["id"], _now()))
    conn.commit()


def finish_area(conn, account, task_id):
    act = _actor(account)
    t = services._row(conn, "hk_tasks", task_id, act["hotel_id"])
    mark = conn.execute(
        "SELECT * FROM hk_task_marks WHERE task_id=? AND account_id=? AND "
        "done_at IS NULL", (t["id"], act["id"])).fetchone()
    if mark is None:
        raise ValueError(_("press Start on this zone first"))
    now = _now()
    conn.execute("UPDATE hk_task_marks SET done_at=? WHERE id=?",
                 (now, mark["id"]))
    conn.execute(
        "INSERT INTO public_area_records(hotel_id, date, zone, "
        "performer_id, minutes, recorded_by) VALUES (?,?,?,?,?,?)",
        (act["hotel_id"], mark["date"], t["name"][:60], act["id"],
         int(round(clock.minutes_between(mark["started_at"], now) or 0)),
         act["id"]))
    conn.commit()


# ------------------------------------------------------------- hours

def week_hours(conn, account, today=None):
    """Monday-to-Sunday hours of this housekeeper's shifts (app and
    manual), breaks taken off when the hotel counts that way."""
    services.require_hotel_account(account)
    hid = account["hotel_id"]
    today = today or clock.hotel_now(conn, hid).date()
    monday = today - timedelta(days=today.weekday())
    days = [monday + timedelta(days=i) for i in range(7)]
    minus = conn.execute("SELECT hours_minus_breaks FROM hotels WHERE id=?",
                         (hid,)).fetchone()["hours_minus_breaks"]
    per = {d.isoformat(): 0.0 for d in days}
    for s in conn.execute(
            "SELECT * FROM shifts WHERE hotel_id=? AND account_id=? AND "
            "date>=? AND date<=?", (hid, account["id"], days[0].isoformat(),
                                    days[-1].isoformat())):
        mins = clock.minutes_between(s["started_at"],
                                     s["ended_at"] or _now()) or 0
        if s["ended_at"]:
            mins -= s["break_minutes"] or 0
        elif minus:
            mins -= _break_minutes(conn, s["id"])
        per[s["date"]] = per.get(s["date"], 0.0) + max(0.0, mins)
    rows = [(d, round(per[d.isoformat()] / 60.0, 1)) for d in days]
    return rows, round(sum(h for _d, h in rows), 1), bool(minus)


def _hm_to_utc(conn, hotel_id, day, hm):
    from datetime import datetime
    try:
        local = datetime.fromisoformat("%s %s" % (day, hm))
    except ValueError:
        raise ValueError(_("bad time: %s") % hm)
    return clock.iso(local.replace(tzinfo=clock.hotel_tz(conn, hotel_id)))


def _shift_snapshot(conn, hotel_id, s):
    return "%s %s–%s, %s" % (s["date"], clock.local_hm(conn, hotel_id,
                                                      s["started_at"]),
                             clock.local_hm(conn, hotel_id, s["ended_at"])
                             or "open", s["break_minutes"])


def edit_shift(conn, account, shift_id, start_hm, end_hm, break_minutes,
               reason):
    """A manager corrects a shift -- typically a housekeeper who forgot
    End Shift.  Times are hotel-local; a reason is required; the old and
    new values are kept in shift_edits.  Nobody corrects their own
    shift; only payroll holders correct managers' shifts."""
    services.require_cap(account, "timesheets.edit")
    services.require_hotel_account(account)
    s = services._row(conn, "shifts", shift_id, account["hotel_id"])
    if s["account_id"] == account["id"]:
        raise PermissionError("not your own shift")
    person = conn.execute("SELECT * FROM accounts WHERE id=?",
                          (s["account_id"],)).fetchone()
    if not roles_mod.has_cap(account, "payroll.view") and \
            person["role"] not in ("HOUSEKEEPER", "HKS", "CHECKER",
                                   "FOS", "GSS", "MAINTENANCE"):
        raise PermissionError("ask the General Manager")
    reason = (reason or "").strip()[:200]
    if len(reason) < 3:
        raise ValueError(_("write the reason for the correction"))
    hid = account["hotel_id"]
    start = _hm_to_utc(conn, hid, s["date"], start_hm)
    end = _hm_to_utc(conn, hid, s["date"], end_hm) if end_hm else None
    if end and end <= start:
        end = clock.iso(clock.to_local(conn, hid, end) + timedelta(days=1))
    if end and clock.minutes_between(start, end) > 18 * 60:
        raise ValueError(_("a shift cannot be longer than 18 hours"))
    if end and end > _now():
        raise ValueError(_("the end cannot be in the future"))
    brk = int(break_minutes or 0)
    if not 0 <= brk <= 240:
        raise ValueError(_("break must be 0-240 minutes"))
    before = _shift_snapshot(conn, hid, s)
    if end and s["ended_at"] is None:
        # closing a forgotten shift: close her break, hand rooms back
        conn.execute("UPDATE shift_breaks SET ended_at=? WHERE shift_id=? "
                     "AND ended_at IS NULL", (end, s["id"]))
        _release_queue(conn, person, include_pinned=True)
    conn.execute("UPDATE shifts SET started_at=?, ended_at=?, "
                 "break_minutes=? WHERE id=?", (start, end, brk, s["id"]))
    after = _shift_snapshot(conn, hid, conn.execute(
        "SELECT * FROM shifts WHERE id=?", (s["id"],)).fetchone())
    conn.execute("INSERT INTO shift_edits(hotel_id, shift_id, edited_by, "
                 "edited_at, before, after, reason) VALUES (?,?,?,?,?,?,?)",
                 (hid, s["id"], account["id"], _now(), before, after,
                  reason))
    conn.commit()
    rebalance(conn, hid)


def shifts_for_review(conn, account, date_from, date_to):
    services.require_cap(account, "timesheets.edit")
    return conn.execute(
        "SELECT s.*, a.full_name, a.role, (SELECT COUNT(*) FROM shift_edits "
        "e WHERE e.shift_id=s.id) AS edits FROM shifts s JOIN accounts a ON "
        "a.id=s.account_id WHERE s.hotel_id=? AND (s.ended_at IS NULL OR "
        "(s.date>=? AND s.date<=?)) ORDER BY s.ended_at IS NOT NULL, "
        "s.date DESC, a.full_name", (account["hotel_id"], date_from,
                                     date_to)).fetchall()


def shift_history(conn, account, limit=50):
    services.require_cap(account, "timesheets.edit")
    return conn.execute(
        "SELECT e.*, a.full_name AS editor, p.full_name AS person FROM "
        "shift_edits e JOIN accounts a ON a.id=e.edited_by JOIN shifts s ON "
        "s.id=e.shift_id JOIN accounts p ON p.id=s.account_id WHERE "
        "e.hotel_id=? ORDER BY e.id DESC LIMIT ?",
        (account["hotel_id"], limit)).fetchall()


def set_hours_rule(conn, account, minus_breaks):
    services.require_cap(account, "settings.manage")
    conn.execute("UPDATE hotels SET hours_minus_breaks=? WHERE id=?",
                 (1 if minus_breaks else 0, account["hotel_id"]))
    conn.commit()


# --------------------------------------------------- manager controls

def set_priority(conn, account, day_room_id, value):
    services.require_cap(account, "rooms.status")
    dr = services._row(conn, "day_rooms", day_room_id, account["hotel_id"])
    conn.execute("UPDATE day_rooms SET priority=?, priority_manual="
                 "priority_manual | 1 WHERE id=?",
                 (1 if value else 0, dr["id"]))
    services._log(conn, account, dr["date"],
                  "priority_on" if value else "priority_off", dr["room_id"])
    conn.commit()
    rebalance(conn, account["hotel_id"])


def set_parked(conn, account, day_room_id, value):
    """Guests still in the room: hold it out of every queue."""
    services.require_cap(account, "rooms.status")
    dr = services._row(conn, "day_rooms", day_room_id, account["hotel_id"])
    if value and dr["status"] != "pending":
        raise ValueError(_("cleaning already started"))
    conn.execute("UPDATE day_rooms SET hold_until=NULL WHERE id=?",
                 (dr["id"],))
    conn.execute("UPDATE day_rooms SET parked=?, offered=CASE WHEN ? THEN 0 "
                 "ELSE offered END, assignee_id=CASE WHEN ? AND pinned=0 "
                 "THEN NULL ELSE assignee_id END WHERE id=?",
                 (1 if value else 0, 1 if value else 0, 1 if value else 0,
                  dr["id"]))
    services._log(conn, account, dr["date"],
                  "parked_on" if value else "parked_off", dr["room_id"])
    conn.commit()
    rebalance(conn, account["hotel_id"])


# ------------------------------------------- activity, idle, alerts

def touch(conn, account):
    """Record that the housekeeper did something in the app (not a mere
    page view or refresh): the idle rules work from this."""
    conn.execute("UPDATE shifts SET last_activity=? WHERE account_id=? AND "
                 "hotel_id=? AND ended_at IS NULL AND source='app'",
                 (_now(), account["id"], account["hotel_id"]))
    conn.commit()


def _rules(conn, hotel_id):
    return conn.execute("SELECT * FROM hotels WHERE id=?",
                        (hotel_id,)).fetchone()


def _last(s):
    return s["last_activity"] or s["started_at"]


def _activity(conn, hotel_id, s):
    """Last action of a shift.  A trainee shadows her trainer and presses
    nothing herself: she counts as active while her trainer is."""
    last = _last(s)
    trainer = conn.execute(
        "SELECT trainer_id FROM training_days WHERE hotel_id=? AND date=? "
        "AND trainee_id=?", (hotel_id, s["date"], s["account_id"])
    ).fetchone()
    if trainer:
        t = conn.execute("SELECT * FROM shifts WHERE account_id=? AND date=? "
                         "ORDER BY id DESC LIMIT 1",
                         (trainer["trainer_id"], s["date"])).fetchone()
        if t is not None:
            last = max(last, _last(t) if t["ended_at"] is None
                       else t["ended_at"])
    return last


def close_idle_shifts(conn, hotel_id):
    """Countermeasure for a forgotten End Shift: an app shift with no
    action for `idle_close_hours` is closed at the time of the last
    action and flagged for the manager (auto_closed)."""
    rules = _rules(conn, hotel_id)
    limit = float(rules["idle_close_hours"] or 0)
    if limit <= 0:
        return 0
    closed = 0
    for s in conn.execute(
            "SELECT s.*, a.full_name FROM shifts s JOIN accounts a ON "
            "a.id=s.account_id WHERE s.hotel_id=? AND s.ended_at IS NULL "
            "AND s.source='app'", (hotel_id,)).fetchall():
        last = _activity(conn, hotel_id, s)
        if (clock.minutes_between(last, _now()) or 0) < limit * 60:
            continue
        conn.execute("UPDATE shift_breaks SET ended_at=? WHERE shift_id=? "
                     "AND ended_at IS NULL", (last, s["id"]))
        minutes = _break_minutes(conn, s["id"], last) \
            if rules["hours_minus_breaks"] else 0
        conn.execute("UPDATE shifts SET ended_at=?, break_minutes=?, "
                     "auto_closed=1 WHERE id=?", (last, minutes, s["id"]))
        person = conn.execute("SELECT * FROM accounts WHERE id=?",
                              (s["account_id"],)).fetchone()
        _release_queue(conn, person, include_pinned=True)
        services._log(conn, person, s["date"], "shift_auto_closed", None,
                      details=s["full_name"])
        closed += 1
    if closed:
        conn.commit()
        rebalance(conn, hotel_id)
    return closed


def worked_minutes(conn, shift):
    total = clock.minutes_between(shift["started_at"],
                                  shift["ended_at"] or _now()) or 0
    return max(0.0, total - _break_minutes(conn, shift["id"]))


def needs_break(conn, account):
    """For the app's gentle reminder (no numbers are shown)."""
    shift = open_shift(conn, account)
    if shift is None or open_break(conn, shift):
        return False
    rules = _rules(conn, account["hotel_id"])
    if conn.execute("SELECT 1 FROM shift_breaks WHERE shift_id=?",
                    (shift["id"],)).fetchone():
        return False
    return worked_minutes(conn, shift) >= float(
        rules["break_after_hours"] or 0) * 60 > 0


def _local_passed(conn, hotel_id, hm):
    now = clock.hotel_now(conn, hotel_id)
    try:
        h, m = (int(x) for x in (hm or "").split(":"))
    except ValueError:
        return False
    return (now.hour, now.minute) >= (h, m)


def manager_alerts(conn, hotel_id):
    """What needs a manager's attention right now: (level, text, href).
    level is 'red' or 'amber'."""
    rules = _rules(conn, hotel_id)
    day = _today(conn, hotel_id)
    out = []
    week_start = clock.hotel_now(conn, hotel_id).date()
    week_start = (week_start - timedelta(days=week_start.weekday())
                  ).isoformat()
    for s in conn.execute(
            "SELECT s.*, a.full_name, (SELECT COUNT(*) FROM shift_breaks b "
            "WHERE b.shift_id=s.id AND b.ended_at IS NULL) AS on_break, "
            "(SELECT COUNT(*) FROM shift_breaks b WHERE b.shift_id=s.id) AS "
            "breaks FROM shifts s JOIN accounts a ON a.id=s.account_id "
            "WHERE s.hotel_id=? AND s.ended_at IS NULL", (hotel_id,)):
        name = s["full_name"]
        idle = clock.minutes_between(_activity(conn, hotel_id, s),
                                     _now()) or 0
        if s["source"] == "app" and not s["on_break"] and \
                idle >= int(rules["idle_alert_minutes"] or 0) > 0:
            out.append(("amber", _("%s: no action in the app for %d min — "
                                   "still working, or forgot End Shift?")
                        % (name, idle), "/timesheets"))
        worked = worked_minutes(conn, s)
        if worked >= float(rules["ot_daily_hours"] or 0) * 60 > 0:
            out.append(("red", _("%s is past %.0f hours today (overtime).")
                        % (name, rules["ot_daily_hours"]), "/timesheets"))
        if not s["breaks"] and worked >= float(
                rules["break_after_hours"] or 0) * 60 > 0:
            out.append(("amber", _("%s has worked %.0f hours without a "
                                   "break.") % (name, worked / 60.0),
                        "/timesheets"))
    weekly = []
    for p in conn.execute(
            "SELECT a.full_name, SUM((julianday(COALESCE(s.ended_at, ?)) - "
            "julianday(s.started_at)) * 1440 - s.break_minutes) AS mins "
            "FROM shifts s JOIN accounts a ON a.id=s.account_id WHERE "
            "s.hotel_id=? AND s.date>=? GROUP BY s.account_id",
            (_now(), hotel_id, week_start)):
        if (p["mins"] or 0) >= float(rules["ot_weekly_hours"] or 0) * 60 > 0:
            weekly.append(p["full_name"])
    # one line for the week's overtime, not one per person (owner, 13.12:
    # twelve identical lines pushed everything else off the screen); it
    # asks for attention (yellow), not for action this minute
    if len(weekly) == 1:
        out.append(("amber", _("%s is past %.0f hours this week "
                               "(overtime).") % (weekly[0],
                                                 rules["ot_weekly_hours"]),
                    "/timesheets"))
    elif weekly:
        out.append(("amber", _("%d people are past %.0f hours this week "
                               "(overtime): %s") % (
            len(weekly), rules["ot_weekly_hours"],
            ", ".join(weekly[:4]) + (" …" if len(weekly) > 4 else "")),
            "/timesheets"))
    if _local_passed(conn, hotel_id, rules["checkin_time"]):
        late = [r["number"] for r in conn.execute(
            "SELECT r.number FROM day_rooms dr JOIN rooms r ON "
            "r.id=dr.room_id WHERE dr.hotel_id=? AND dr.date=? AND "
            "dr.kind IN ('checkout', 'arrival') AND dr.status<>'done'",
            (hotel_id, day))]
        if late:
            out.append(("red", _("Check-in time has passed and these rooms "
                                 "are not ready: %s") % ", ".join(late[:20]),
                        "/rooms"))
    if _local_passed(conn, hotel_id, rules["dnd_cutoff"]):
        dnd = [r["number"] for r in conn.execute(
            "SELECT r.number FROM day_rooms dr JOIN rooms r ON "
            "r.id=dr.room_id WHERE dr.hotel_id=? AND dr.date=? AND "
            "dr.dnd=1 AND dr.status='pending' AND dr.kind IN ('stayover', "
            "'stayover_full')", (hotel_id, day))]
        if dnd:
            out.append(("amber", _("Stayovers still Do Not Disturb after %s "
                                   "— call the guest or record service "
                                   "refused: %s") % (rules["dnd_cutoff"],
                                            ", ".join(dnd[:20])), "/rooms"))
    waiting = conn.execute(
        "SELECT r.number, dr.finished_at FROM day_rooms dr JOIN rooms r ON "
        "r.id=dr.room_id WHERE dr.hotel_id=? AND dr.date=? AND "
        "dr.status='awaiting_check'", (hotel_id, day)).fetchall()
    slow = [w["number"] for w in waiting
            if (clock.minutes_between(w["finished_at"], _now()) or 0) >= 30]
    if slow:
        out.append(("amber", _("Waiting for a check for over 30 min (not "
                               "ready for sale): %s") % ", ".join(slow[:20]),
                    "/inspect"))
    for s in conn.execute(
            "SELECT a.full_name FROM shifts s JOIN accounts a ON "
            "a.id=s.account_id WHERE s.hotel_id=? AND s.auto_closed=1 AND "
            "s.date>=? AND s.id NOT IN (SELECT shift_id FROM shift_edits)",
            (hotel_id, (clock.hotel_now(conn, hotel_id).date()
                        - timedelta(days=7)).isoformat())):
        out.append(("amber", _("%s did not end the shift; the system closed "
                               "it at the last action. Check the "
                               "timesheet.") % s["full_name"], "/timesheets"))
    return out


def report_found(conn, account, text, photo, day_room_id=None):
    """Lost & Found from the phone: one photo, a few words, the room."""
    act = _actor(account)
    if not photo:
        raise ValueError(_("take one photo of the item"))
    room_id = None
    if day_room_id:
        dr = services._row(conn, "day_rooms", day_room_id, act["hotel_id"])
        room_id = dr["room_id"]
    text = (text or "").strip()[:500] or _("Item found")
    cur = conn.execute(
        "INSERT INTO lost_found(hotel_id, room_id, description, created_by, "
        "created_at) VALUES (?,?,?,?,?)",
        (act["hotel_id"], room_id, text, act["id"], _now()))
    conn.execute(
        "INSERT INTO lostfound_photos(hotel_id, item_id, stored_name, "
        "content_type, uploaded_by, uploaded_at) VALUES (?,?,?,?,?,?)",
        (act["hotel_id"], cur.lastrowid, photo[0], photo[1], act["id"],
         _now()))
    conn.commit()
    return cur.lastrowid


def hotel_has_rooms_left(conn, hotel_id):
    return bool(conn.execute(
        "SELECT 1 FROM day_rooms dr JOIN rooms r ON r.id=dr.room_id WHERE "
        "dr.hotel_id=? AND dr.date=? AND dr.status IN ('pending', "
        "'in_progress') AND dr.dnd=0 AND r.out_of_order=0 LIMIT 1",
        (hotel_id, _today(conn, hotel_id))).fetchone())


def overtime_summary(conn, account, date_from, date_to):
    """Per person: worked hours, daily overtime (over the daily limit,
    day by day) and weekly overtime (over the weekly limit, not double
    counting) for the period."""
    services.require_cap(account, "timesheets.edit")
    hid = account["hotel_id"]
    rules = _rules(conn, hid)
    per = {}
    for s in conn.execute(
            "SELECT s.*, a.full_name FROM shifts s JOIN accounts a ON "
            "a.id=s.account_id WHERE s.hotel_id=? AND s.date>=? AND "
            "s.date<=?", (hid, date_from, date_to)):
        mins = (clock.minutes_between(s["started_at"], s["ended_at"]
                                      or _now()) or 0) - (s["break_minutes"]
                                                          or 0)
        p = per.setdefault(s["account_id"], {"name": s["full_name"],
                                             "days": {}})
        p["days"][s["date"]] = p["days"].get(s["date"], 0) + max(0, mins)
    out = []
    dl = float(rules["ot_daily_hours"] or 0) * 60
    wl = float(rules["ot_weekly_hours"] or 0) * 60
    for p in per.values():
        total = sum(p["days"].values())
        daily = sum(max(0, m - dl) for m in p["days"].values()) if dl else 0
        weekly = max(0, total - daily - wl) if wl else 0
        out.append((p["name"], round(total / 60, 1), round(daily / 60, 1),
                    round(weekly / 60, 1)))
    return sorted(out)


def set_rules(conn, account, *, inspect, checkin, dnd, otd, otw, brk, idle,
              close):
    services.require_cap(account, "settings.manage")
    services.require_hotel_account(account)

    def num(v, lo, hi, kind=float):
        try:
            x = kind(v)
        except (TypeError, ValueError):
            raise ValueError(_("check the numbers"))
        if not lo <= x <= hi:
            raise ValueError(_("check the numbers"))
        return x

    def hm(v):
        v = (v or "").strip()
        try:
            h, m = (int(x) for x in v.split(":"))
        except ValueError:
            raise ValueError(_("bad time: %s") % v)
        if not (0 <= h < 24 and 0 <= m < 60):
            raise ValueError(_("bad time: %s") % v)
        return "%02d:%02d" % (h, m)
    conn.execute(
        "UPDATE hotels SET inspect_percent=?, checkin_time=?, dnd_cutoff=?, "
        "ot_daily_hours=?, ot_weekly_hours=?, break_after_hours=?, "
        "idle_alert_minutes=?, idle_close_hours=? WHERE id=?",
        (num(inspect, 0, 100, int), hm(checkin), hm(dnd), num(otd, 0, 24),
         num(otw, 0, 80), num(brk, 0, 12), num(idle, 0, 600, int),
         num(close, 0, 12), account["hotel_id"]))
    conn.commit()


def set_clean_after(conn, account, day_room_id, hm):
    """Late check-out or 'please clean after 13:00': the room is not
    given to anyone before that hotel time.  Empty clears it."""
    services.require_cap(account, "rooms.status")
    dr = services._row(conn, "day_rooms", day_room_id, account["hotel_id"])
    if dr["status"] != "pending":
        raise ValueError(_("cleaning already started"))
    value = None
    if hm:
        value = services._local_hm_to_utc(conn, account["hotel_id"],
                                          dr["date"], hm)
        if value is None:
            raise ValueError(_("bad time: %s") % hm)
    conn.execute("UPDATE day_rooms SET not_before=?, offered=CASE WHEN ? "
                 "IS NULL THEN offered ELSE 0 END, priority_manual="
                 "priority_manual | 2 WHERE id=?", (value, value, dr["id"]))
    services._log(conn, account, dr["date"], "clean_after", dr["room_id"],
                  details=hm or "-")
    conn.commit()
    rebalance(conn, account["hotel_id"])


def map_link(lat, lng):
    return ("https://www.openstreetmap.org/?mlat=%.6f&mlon=%.6f#map=17/"
            "%.6f/%.6f" % (lat, lng, lat, lng))


def location_alerts(conn, hotel_id):
    """For the GM: shifts started today away from the hotel, or without
    a location.  (level, text, href)"""
    out = []
    for s in conn.execute(
            "SELECT s.*, a.full_name FROM shifts s JOIN accounts a ON "
            "a.id=s.account_id WHERE s.hotel_id=? AND s.date=? AND "
            "s.start_geo IN ('far', 'denied', 'none')",
            (hotel_id, _today(conn, hotel_id))):
        when = clock.local_hm(conn, hotel_id, s["started_at"])
        if s["start_geo"] == "far":
            out.append(("red", _("%s pressed Start Shift at %s about %s m "
                                 "from the hotel.")
                        % (s["full_name"], when,
                           "{:,}".format(s["start_distance_m"]).replace(
                               ",", " ")),
                        map_link(s["start_lat"], s["start_lng"])))
        else:
            out.append(("amber", _("%s pressed Start Shift at %s without "
                                   "sharing the location.")
                        % (s["full_name"], when), "/timesheets"))
    return out


def set_location(conn, account, lat, lng, radius):
    services.require_cap(account, "settings.manage")
    lat = (lat or "").strip()
    lng = (lng or "").strip()
    if not lat and not lng:
        conn.execute("UPDATE hotels SET lat=NULL, lng=NULL WHERE id=?",
                     (account["hotel_id"],))
        conn.commit()
        return
    try:
        la, lo, ra = float(lat), float(lng), int(radius or 300)
    except ValueError:
        raise ValueError(_("check the numbers"))
    if not (-90 <= la <= 90 and -180 <= lo <= 180 and 50 <= ra <= 5000):
        raise ValueError(_("check the numbers"))
    conn.execute("UPDATE hotels SET lat=?, lng=?, geo_radius_m=? WHERE id=?",
                 (la, lo, ra, account["hotel_id"]))
    conn.commit()


# ------------------------------------------------- managers' plans page

def plans(conn, account):
    """Every housekeeper on a Rooms shift with her queue in order, and
    the rooms nobody holds (with the reason)."""
    services.require_cap(account, "rooms.assign")
    hid = account["hotel_id"]
    out = []
    for w in on_shift(conn, hid):
        person = {"id": w["id"], "hotel_id": hid}
        out.append((w, my_queue(conn, person), my_finished(conn, person)))
    pool = conn.execute(
        "SELECT dr.*, r.number, r.floor, r.building, r.out_of_order FROM "
        "day_rooms dr JOIN rooms r ON r.id=dr.room_id WHERE dr.hotel_id=? "
        "AND dr.date=? AND dr.status='pending' AND (dr.assignee_id IS NULL "
        "OR dr.dnd=1 OR dr.parked=1)", (hid, _today(conn, hid))).fetchall()
    pool = sorted(pool, key=lambda r: (KIND_RANK.get(r["kind"], 3),
                                       _floor_key(r)))
    return out, pool


def _queue_ids(conn, hid, person_id):
    return [r["id"] for r in my_queue(conn, {"id": person_id,
                                             "hotel_id": hid})
            if r["status"] == "pending" and not r["paused_at"]]


def move_in_queue(conn, account, day_room_id, step):
    """Move a room one place up (-1) or down (+1) in its housekeeper's
    queue.  The manager's order then holds (the rooms are pinned)."""
    services.require_cap(account, "rooms.assign")
    hid = account["hotel_id"]
    dr = services._row(conn, "day_rooms", day_room_id, hid)
    if dr["status"] != "pending" or not dr["assignee_id"]:
        raise ValueError(_("only rooms waiting in a queue can be moved"))
    ids = _queue_ids(conn, hid, dr["assignee_id"])
    i = ids.index(dr["id"])
    j = i + (1 if int(step) > 0 else -1)
    if 0 <= j < len(ids):
        ids[i], ids[j] = ids[j], ids[i]
    for pos, rid in enumerate(ids, start=1):
        conn.execute("UPDATE day_rooms SET queue_pos=?, pinned=1, offered="
                     "CASE WHEN ?=1 THEN offered ELSE 0 END WHERE id=?",
                     (pos, pos, rid))
    services._log(conn, account, dr["date"], "queue_moved", dr["room_id"])
    conn.commit()


def give_room(conn, account, day_room_id, person_id):
    """Hand a room to a housekeeper (pinned to her) or, with no person,
    back to the system."""
    services.require_cap(account, "rooms.assign")
    hid = account["hotel_id"]
    if person_id in (None, "", "0", 0):
        conn.execute("UPDATE day_rooms SET queue_pos=NULL WHERE id=? AND "
                     "hotel_id=?", (int(day_room_id), hid))
        services.assign_room(conn, account, day_room_id, None)
        return
    services.assign_room(conn, account, day_room_id, person_id)
    # her list keeps the system's order (departures, floors); the manager
    # can still move it with up/down
    conn.execute("UPDATE day_rooms SET queue_pos=NULL, dnd=0, parked=0, "
                 "hold_until=NULL WHERE id=?", (int(day_room_id),))
    conn.commit()


# ------------------------------------------------------------ help

def open_help(conn, account):
    return conn.execute(
        "SELECT h.*, dr.room_id, r.number, a.full_name AS owner_name FROM "
        "hk_help h JOIN day_rooms dr ON dr.id=h.day_room_id JOIN rooms r ON "
        "r.id=dr.room_id LEFT JOIN accounts a ON a.id=dr.assignee_id WHERE "
        "h.helper_id=? AND h.hotel_id=? AND h.finished_at IS NULL AND "
        "h.cancelled=0 ORDER BY h.id LIMIT 1",
        (account["id"], account["hotel_id"])).fetchone()


def _pause_current(conn, hotel_id, person_id):
    now = _now()
    for cur in conn.execute(
            "SELECT id FROM day_rooms WHERE hotel_id=? AND assignee_id=? AND "
            "status='in_progress' AND paused_at IS NULL",
            (hotel_id, person_id)).fetchall():
        conn.execute("UPDATE cleaning_sessions SET finished_at=? WHERE "
                     "day_room_id=? AND finished_at IS NULL AND cleaner_id=?",
                     (now, cur["id"], person_id))
        conn.execute("UPDATE day_rooms SET paused_at=? WHERE id=?",
                     (now, cur["id"]))
    conn.execute("UPDATE day_rooms SET offered=0 WHERE hotel_id=? AND "
                 "assignee_id=? AND status='pending' AND offered=1 AND "
                 "urgent=0", (hotel_id, person_id))


def rush_room(conn, account, day_room_id, person_id, now=False):
    """A manager gives one room to one housekeeper by hand, as a priority
    (owner, 13.12: "Maria is the fastest -- 302 must be ready now").
    now=False: it is her very next room.  now=True: her current cleaning
    pauses and she goes to it at once; the paused room resumes after."""
    services.require_cap(account, "rooms.assign")
    hid = account["hotel_id"]
    dr = services._row(conn, "day_rooms", day_room_id, hid)
    if dr["status"] != "pending":
        raise ValueError(_("cleaning already started"))
    person = conn.execute("SELECT * FROM accounts WHERE id=? AND hotel_id=? "
                          "AND role='HOUSEKEEPER' AND active=1",
                          (int(person_id), hid)).fetchone()
    if person is None:
        raise PermissionError("pick a housekeeper of this hotel")
    services.assign_room(conn, account, dr["id"], person["id"])  # pins
    if now:
        _pause_current(conn, hid, person["id"])
    conn.execute("UPDATE day_rooms SET offered=0 WHERE hotel_id=? AND "
                 "assignee_id=? AND status='pending' AND id<>?",
                 (hid, person["id"], dr["id"]))
    conn.execute("UPDATE day_rooms SET priority=1, priority_manual="
                 "priority_manual | 1, offered=1, queue_pos=-1, urgent=? "
                 "WHERE id=?", (1 if now else dr["urgent"], dr["id"]))
    number = services._room_number(conn, dr["room_id"])
    services._log(conn, account, dr["date"], "room_rushed", dr["room_id"],
                  details="%s%s" % (person["full_name"],
                                    " (now)" if now else " (next)"))
    services.notify(conn, hid, person["id"], (
        _("Urgent: go to room %s now") if now else
        _("Your next room: %s (priority)")) % number, "/hk")
    conn.commit()
    return person["full_name"], number


def send_help(conn, account, day_room_id, helper_id):
    """A manager sends a housekeeper to help on someone's room (a room
    that must be ready fast).  Her own room is paused and resumed after."""
    services.require_cap(account, "rooms.assign")
    hid = account["hotel_id"]
    dr = services._row(conn, "day_rooms", day_room_id, hid)
    if dr["status"] not in ("pending", "in_progress"):
        raise ValueError(_("this room is already cleaned"))
    helper = conn.execute("SELECT * FROM accounts WHERE id=? AND hotel_id=? "
                          "AND role='HOUSEKEEPER' AND active=1",
                          (int(helper_id), hid)).fetchone()
    if helper is None:
        raise PermissionError("pick a housekeeper of this hotel")
    if helper["id"] == dr["assignee_id"]:
        raise ValueError(_("this is already her room"))
    shift = open_shift(conn, helper)
    if shift is None:
        raise ValueError(_("%s is not on shift") % helper["full_name"])
    if open_break(conn, shift):
        raise ValueError(_("%s is on a break") % helper["full_name"])
    if open_help(conn, helper):
        raise ValueError(_("%s is already helping") % helper["full_name"])
    _pause_current(conn, hid, helper["id"])
    conn.execute("INSERT INTO hk_help(hotel_id, day_room_id, helper_id, "
                 "requested_by, created_at) VALUES (?,?,?,?,?)",
                 (hid, dr["id"], helper["id"], account["id"], _now()))
    services._log(conn, account, dr["date"], "help_sent", dr["room_id"],
                  details=helper["full_name"])
    services.notify(conn, hid, helper["id"],
                    _("Help needed: room %s") %
                    services._room_number(conn, dr["room_id"]), "/hk")
    conn.commit()


def start_help(conn, account, help_id):
    act = _actor(account)
    h = open_help(conn, act)
    if h is None or h["id"] != int(help_id):
        raise ValueError(_("no help request"))
    if h["started_at"]:
        return
    now = _now()
    conn.execute("UPDATE hk_help SET started_at=? WHERE id=?", (now, h["id"]))
    conn.execute("INSERT INTO cleaning_sessions(hotel_id, day_room_id, "
                 "cleaner_id, recorded_by, started_at, helping) VALUES "
                 "(?,?,?,?,?,1)", (act["hotel_id"], h["day_room_id"],
                                   act["id"], act["id"], now))
    conn.commit()


def finish_help(conn, account, help_id):
    act = _actor(account)
    h = open_help(conn, act)
    if h is None or h["id"] != int(help_id):
        raise ValueError(_("no help request"))
    _close_help(conn, h["id"], h["day_room_id"], act["id"])
    conn.commit()
    rebalance(conn, act["hotel_id"])


def _close_help(conn, help_id, day_room_id, helper_id):
    now = _now()
    conn.execute("UPDATE hk_help SET finished_at=? WHERE id=?",
                 (now, help_id))
    conn.execute("UPDATE cleaning_sessions SET finished_at=? WHERE "
                 "day_room_id=? AND cleaner_id=? AND helping=1 AND "
                 "finished_at IS NULL", (now, day_room_id, helper_id))


def close_room_help(conn, day_room_id):
    """The room is finished: everybody helping there is released."""
    for h in conn.execute("SELECT id, helper_id FROM hk_help WHERE "
                          "day_room_id=? AND finished_at IS NULL AND "
                          "cancelled=0", (day_room_id,)).fetchall():
        _close_help(conn, h["id"], day_room_id, h["helper_id"])


def helpers_of(conn, day_room_id):
    return [r["full_name"] for r in conn.execute(
        "SELECT a.full_name FROM hk_help h JOIN accounts a ON "
        "a.id=h.helper_id WHERE h.day_room_id=? AND h.finished_at IS NULL "
        "AND h.cancelled=0", (day_room_id,))]


# ---------------------------------------------------------- training

def set_training(conn, account, day, trainer_id, trainee_id=None, note=""):
    """A manager makes someone (manager or housekeeper) a trainer for a
    day, optionally with the new person they teach."""
    services.require_cap(account, "training.manage")
    services.require_hotel_account(account)
    hid = account["hotel_id"]
    day = services._date(day)

    def person(pid):
        p = conn.execute("SELECT * FROM accounts WHERE id=? AND hotel_id=? "
                         "AND active=1", (int(pid), hid)).fetchone()
        if p is None:
            raise PermissionError("another hotel")
        return p
    trainer = person(trainer_id)
    trainee = person(trainee_id) if trainee_id else None
    if trainee and trainee["id"] == trainer["id"]:
        raise ValueError(_("a trainer cannot train themselves"))
    if conn.execute("SELECT 1 FROM training_days WHERE hotel_id=? AND date=? "
                    "AND (trainer_id=? OR trainee_id=?)",
                    (hid, day, trainer["id"], trainer["id"])).fetchone():
        raise ValueError(_("%s already has a training that day")
                         % trainer["full_name"])
    conn.execute("INSERT INTO training_days(hotel_id, date, trainer_id, "
                 "trainee_id, note, created_by, created_at) VALUES "
                 "(?,?,?,?,?,?,?)", (hid, day, trainer["id"],
                                     trainee["id"] if trainee else None,
                                     (note or "").strip()[:200],
                                     account["id"], _now()))
    services._log(conn, account, day, "training_set", None,
                  details=trainer["full_name"])
    conn.commit()


def delete_training(conn, account, training_id):
    services.require_cap(account, "training.manage")
    t = services._row(conn, "training_days", training_id,
                      account["hotel_id"])
    conn.execute("DELETE FROM training_days WHERE id=?", (t["id"],))
    conn.commit()


def trainings(conn, hotel_id, date_from, date_to=None):
    return conn.execute(
        "SELECT t.*, a.full_name AS trainer, a.role AS trainer_role, "
        "b.full_name AS trainee, b.role AS trainee_role FROM training_days t "
        "JOIN accounts a ON a.id=t.trainer_id LEFT JOIN accounts b ON "
        "b.id=t.trainee_id WHERE t.hotel_id=? AND t.date>=? AND t.date<=? "
        "ORDER BY t.date, a.full_name",
        (hotel_id, date_from, date_to or date_from)).fetchall()


def training_today(conn, account):
    """('trainer', row) or ('trainee', row) for today, or (None, None)."""
    day = _today(conn, account["hotel_id"])
    r = conn.execute(
        "SELECT t.*, a.full_name AS trainer, b.full_name AS trainee FROM "
        "training_days t JOIN accounts a ON a.id=t.trainer_id LEFT JOIN "
        "accounts b ON b.id=t.trainee_id WHERE t.hotel_id=? AND t.date=? "
        "AND (t.trainer_id=? OR t.trainee_id=?)",
        (account["hotel_id"], day, account["id"], account["id"])).fetchone()
    if r is None:
        return None, None
    return ("trainer" if r["trainer_id"] == account["id"] else "trainee"), r


def _trainees_today(conn, hotel_id):
    return {r["trainee_id"] for r in conn.execute(
        "SELECT trainee_id FROM training_days WHERE hotel_id=? AND date=? "
        "AND trainee_id IS NOT NULL", (hotel_id, _today(conn, hotel_id)))}


def _trainers_today(conn, hotel_id):
    return {r["trainer_id"] for r in conn.execute(
        "SELECT trainer_id FROM training_days WHERE hotel_id=? AND date=?",
        (hotel_id, _today(conn, hotel_id)))}
