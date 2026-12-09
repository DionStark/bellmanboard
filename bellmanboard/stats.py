"""Statistics: per-employee numbers, team productivity, report metrics.

Only for accounts holding `stats.view` (GM, AGM, OM, RDM and a vacation
deputy); the per-employee page needs `stats.person` (GM, AGM, OM).
History is kept forever; every query takes a free date range of
hotel-local dates.  Cleaning time comes from cleaning_sessions, so
re-cleans and help are counted, not overwritten.
"""
from datetime import timedelta

from . import clock, services


def _sessions(conn, hotel_id, date_from, date_to):
    return conn.execute(
        "SELECT cs.*, dr.date, dr.kind, r.building, "
        "a.full_name AS cleaner_name, a.color AS cleaner_color "
        "FROM cleaning_sessions cs JOIN day_rooms dr ON dr.id=cs.day_room_id "
        "JOIN rooms r ON r.id=dr.room_id "
        "LEFT JOIN accounts a ON a.id=cs.cleaner_id "
        "WHERE cs.hotel_id=? AND dr.date>=? AND dr.date<=? "
        "AND cs.finished_at IS NOT NULL",
        (hotel_id, date_from, date_to)).fetchall()


def _local_date(conn, hotel_id, stamp):
    dt = clock.to_local(conn, hotel_id, stamp)
    return dt.date().isoformat() if dt else ""


def metric_values(conn, hotel_id, date_from, date_to):
    sessions = _sessions(conn, hotel_id, date_from, date_to)
    durations, within = [], 0
    for s in sessions:
        mins = clock.minutes_between(s["started_at"], s["finished_at"])
        if mins is None:
            continue
        durations.append(mins)
        if mins <= services.standard_minutes(conn, hotel_id, s["kind"],
                                             s["building"]):
            within += 1
    done = conn.execute(
        "SELECT kind, COUNT(*) AS n FROM day_rooms WHERE hotel_id=? AND "
        "date>=? AND date<=? AND status='done' AND kind<>'vacant_clean' "
        "GROUP BY kind", (hotel_id, date_from, date_to)).fetchall()
    kinds = {r["kind"]: r["n"] for r in done}
    tickets = conn.execute(
        "SELECT created_at, closed_at, status FROM tickets WHERE hotel_id=? "
        "AND deleted_at=''", (hotel_id,)).fetchall()
    opened = closed = still_open = 0
    for t in tickets:
        c = _local_date(conn, hotel_id, t["created_at"])
        if date_from <= c <= date_to:
            opened += 1
        if t["closed_at"]:
            cd = _local_date(conn, hotel_id, t["closed_at"])
            if date_from <= cd <= date_to:
                closed += 1
        if t["status"] != "closed":
            still_open += 1
    laundry = conn.execute(
        "SELECT COALESCE(SUM(loads),0) AS loads, "
        "COALESCE(SUM(minutes),0) AS minutes FROM laundry_records "
        "WHERE hotel_id=? AND date>=? AND date<=?",
        (hotel_id, date_from, date_to)).fetchone()
    areas = conn.execute(
        "SELECT COALESCE(SUM(minutes),0) AS minutes FROM "
        "public_area_records WHERE hotel_id=? AND date>=? AND date<=?",
        (hotel_id, date_from, date_to)).fetchone()
    spots = {r["status"]: r["n"] for r in conn.execute(
        "SELECT status, COUNT(*) AS n FROM spot_check_tasks "
        "WHERE hotel_id=? AND date>=? AND date<=? GROUP BY status",
        (hotel_id, date_from, date_to))}
    greq = sum(1 for g in conn.execute(
        "SELECT created_at FROM guest_requests WHERE hotel_id=? AND "
        "deleted_at=''", (hotel_id,))
        if date_from <= _local_date(conn, hotel_id, g["created_at"])
        <= date_to)
    returned = conn.execute(
        "SELECT COALESCE(SUM(returned_count),0) AS n FROM day_rooms WHERE "
        "hotel_id=? AND date>=? AND date<=?",
        (hotel_id, date_from, date_to)).fetchone()["n"]
    incidents = conn.execute(
        "SELECT COUNT(*) AS n FROM incidents WHERE hotel_id=? AND "
        "substr(occurred_at,1,10)>=? AND substr(occurred_at,1,10)<=?",
        (hotel_id, date_from, date_to)).fetchone()["n"]
    minibar = conn.execute(
        "SELECT COALESCE(SUM(m.quantity*i.price),0) AS total FROM "
        "minibar_records m JOIN minibar_items i ON i.id=m.item_id WHERE "
        "m.hotel_id=? AND m.date>=? AND m.date<=?",
        (hotel_id, date_from, date_to)).fetchone()["total"]
    return {
        "cleans_total": sum(kinds.values()),
        "cleans_checkout": kinds.get("checkout", 0),
        "cleans_stayover": kinds.get("stayover", 0)
        + kinds.get("stayover_full", 0),
        "cleans_arrival": kinds.get("arrival", 0),
        "cleaning_sessions": len(durations),
        "avg_clean_minutes": round(sum(durations) / len(durations), 1)
        if durations else 0,
        "within_standard_pct": round(100.0 * within / len(durations), 1)
        if durations else 0,
        "over_standard": len(durations) - within,
        "rooms_returned": returned,
        "tickets_opened": opened,
        "tickets_closed": closed,
        "tickets_open_now": still_open,
        "guest_requests_total": greq,
        "laundry_loads": laundry["loads"],
        "laundry_minutes": laundry["minutes"],
        "public_area_minutes": areas["minutes"],
        "spot_checks_done": spots.get("done", 0),
        "spot_checks_missed": spots.get("missed", 0),
        "incidents": incidents,
        "minibar_revenue": round(minibar, 2),
    }


METRIC_LABELS = {
    "cleans_total": "Rooms cleaned",
    "cleans_checkout": "Check-out cleans",
    "cleans_stayover": "Stayover cleans",
    "cleans_arrival": "Arrival checks",
    "cleaning_sessions": "Cleaning sessions",
    "avg_clean_minutes": "Average clean, minutes",
    "within_standard_pct": "Within standard, %",
    "over_standard": "Over standard",
    "rooms_returned": "Rooms returned by inspection",
    "tickets_opened": "Repair tickets opened",
    "tickets_closed": "Repair tickets closed",
    "tickets_open_now": "Repair tickets open now",
    "guest_requests_total": "Guest requests",
    "laundry_loads": "Laundry loads",
    "laundry_minutes": "Laundry minutes",
    "public_area_minutes": "Public areas, minutes",
    "spot_checks_done": "Spot checks done",
    "spot_checks_missed": "Spot checks missed",
    "incidents": "Incidents",
    "minibar_revenue": "Minibar revenue",
}


def per_person(conn, hotel_id, date_from, date_to):
    """One row per cleaner: cleans, hours, average, within-standard
    share, help sessions, laundry and public-area minutes."""
    people = {}

    def person(pid, name, color):
        return people.setdefault(pid, {
            "id": pid, "name": name, "color": color, "cleans": 0,
            "minutes": 0.0, "within": 0, "timed": 0, "helping": 0,
            "laundry_minutes": 0, "laundry_loads": 0, "area_minutes": 0})

    for s in _sessions(conn, hotel_id, date_from, date_to):
        if not s["cleaner_id"]:
            continue
        p = person(s["cleaner_id"], s["cleaner_name"], s["cleaner_color"])
        p["cleans"] += 1
        if s["helping"]:
            p["helping"] += 1
        mins = clock.minutes_between(s["started_at"], s["finished_at"])
        if mins is not None:
            p["minutes"] += mins
            p["timed"] += 1
            if mins <= services.standard_minutes(conn, hotel_id, s["kind"],
                                                 s["building"]):
                p["within"] += 1
    for row in conn.execute(
            "SELECT l.performer_id, a.full_name, a.color, SUM(l.loads) AS "
            "loads, SUM(l.minutes) AS minutes FROM laundry_records l JOIN "
            "accounts a ON a.id=l.performer_id WHERE l.hotel_id=? AND "
            "l.date>=? AND l.date<=? GROUP BY l.performer_id",
            (hotel_id, date_from, date_to)):
        p = person(row["performer_id"], row["full_name"], row["color"])
        p["laundry_loads"] = row["loads"] or 0
        p["laundry_minutes"] = row["minutes"] or 0
    for row in conn.execute(
            "SELECT p.performer_id, a.full_name, a.color, SUM(p.minutes) AS "
            "minutes FROM public_area_records p JOIN accounts a ON "
            "a.id=p.performer_id WHERE p.hotel_id=? AND p.date>=? AND "
            "p.date<=? GROUP BY p.performer_id",
            (hotel_id, date_from, date_to)):
        p = person(row["performer_id"], row["full_name"], row["color"])
        p["area_minutes"] = row["minutes"] or 0
    for p in people.values():
        p["avg"] = round(p["minutes"] / p["timed"], 1) if p["timed"] else 0
        p["within_pct"] = round(100.0 * p["within"] / p["timed"], 1) \
            if p["timed"] else 0
        p["hours"] = round(p["minutes"] / 60.0, 1)
    return sorted(people.values(), key=lambda p: p["name"] or "")


def person_days(conn, hotel_id, person_id, date_from, date_to):
    """Day-by-day line for one employee (the personal statistics page)."""
    rows = {}
    for s in _sessions(conn, hotel_id, date_from, date_to):
        if s["cleaner_id"] != person_id:
            continue
        d = rows.setdefault(s["date"], {"date": s["date"], "cleans": 0,
                                        "minutes": 0.0, "within": 0})
        d["cleans"] += 1
        mins = clock.minutes_between(s["started_at"], s["finished_at"]) or 0
        d["minutes"] += mins
        if mins <= services.standard_minutes(conn, hotel_id, s["kind"],
                                             s["building"]):
            d["within"] += 1
    out = []
    for day in sorted(rows):
        d = rows[day]
        d["avg"] = round(d["minutes"] / d["cleans"], 1) if d["cleans"] else 0
        out.append(d)
    return out


def team_productivity(conn, hotel_id, date_from, date_to):
    """Rooms per cleaning hour for the whole team, per day."""
    by_day = {}
    for s in _sessions(conn, hotel_id, date_from, date_to):
        d = by_day.setdefault(s["date"], {"date": s["date"], "cleans": 0,
                                          "minutes": 0.0})
        d["cleans"] += 1
        d["minutes"] += clock.minutes_between(
            s["started_at"], s["finished_at"]) or 0
    out = []
    for day in sorted(by_day):
        d = by_day[day]
        hours = d["minutes"] / 60.0
        out.append({"date": day, "cleans": d["cleans"],
                    "rooms_per_hour": round(d["cleans"] / hours, 2)
                    if hours else 0})
    return out


# ------------------------------------------------------------ by room

def room_stats(conn, hotel_id, date_from, date_to):
    """Per room for the period: how often it was cleaned, how long it
    took (actual minutes over all sessions, pauses excluded), how often a
    check sent it back, DND and guests-still-in events and repair
    tickets.  Rooms with no activity are left out."""
    rooms = {r["id"]: {"id": r["id"], "number": r["number"],
                       "floor": r["floor"] or "", "building":
                       r["building"] or "", "cleans": 0, "minutes": 0.0,
                       "standard": 0.0, "returns": 0, "dnd": 0,
                       "guests_in": 0, "tickets": 0, "checkouts": 0,
                       "stayovers": 0, "arrivals": 0}
             for r in conn.execute("SELECT * FROM rooms WHERE hotel_id=?",
                                   (hotel_id,))}
    for d in conn.execute(
            "SELECT dr.id, dr.room_id, dr.kind, dr.status, "
            "dr.returned_count, rm.building FROM day_rooms dr JOIN rooms rm "
            "ON rm.id=dr.room_id WHERE dr.hotel_id=? AND dr.date>=? AND "
            "dr.date<=?", (hotel_id, date_from, date_to)).fetchall():
        r = rooms.get(d["room_id"])
        if r is None:
            continue
        r["returns"] += d["returned_count"] or 0
        if d["status"] in ("done", "awaiting_check") and \
                d["kind"] != "vacant_clean":
            r["cleans"] += 1
            r["standard"] += services.standard_minutes(
                conn, hotel_id, d["kind"], d["building"])
            key = {"checkout": "checkouts", "arrival": "arrivals"}.get(
                d["kind"], "stayovers")
            r[key] += 1
        for s in conn.execute(
                "SELECT started_at, finished_at FROM cleaning_sessions "
                "WHERE day_room_id=? AND finished_at IS NOT NULL",
                (d["id"],)):
            r["minutes"] += clock.minutes_between(s["started_at"],
                                                  s["finished_at"]) or 0
    by_number = {r["number"]: r for r in rooms.values()}
    for e in conn.execute(
            "SELECT room_number, action, COUNT(*) AS n FROM day_log WHERE "
            "hotel_id=? AND date>=? AND date<=? AND action IN ('dnd_on', "
            "'guests_in') GROUP BY room_number, action",
            (hotel_id, date_from, date_to)):
        r = by_number.get(e["room_number"])
        if r is not None:
            r["dnd" if e["action"] == "dnd_on" else "guests_in"] += e["n"]
    for t in conn.execute(
            "SELECT room_id, created_at FROM tickets WHERE hotel_id=? AND "
            "deleted_at='' AND room_id IS NOT NULL", (hotel_id,)):
        if date_from <= _local_date(conn, hotel_id, t["created_at"]) \
                <= date_to and t["room_id"] in rooms:
            rooms[t["room_id"]]["tickets"] += 1
    out = []
    for r in rooms.values():
        if not (r["cleans"] or r["returns"] or r["dnd"] or r["guests_in"]
                or r["tickets"]):
            continue
        r["avg"] = round(r["minutes"] / r["cleans"], 1) if r["cleans"] \
            else 0
        r["avg_standard"] = round(r["standard"] / r["cleans"], 1) \
            if r["cleans"] else 0
        r["minutes"] = round(r["minutes"])
        out.append(r)
    return sorted(out, key=lambda r: (-r["cleans"], r["number"]))


def room_history(conn, hotel_id, room_id, date_from, date_to):
    """One room: per day (cleans, minutes) and who cleaned it."""
    days, people = {}, {}
    for d in conn.execute(
            "SELECT dr.id, dr.date, dr.status, dr.assignee_id, a.full_name, "
            "a.color FROM day_rooms dr LEFT JOIN accounts a ON "
            "a.id=dr.assignee_id WHERE dr.hotel_id=? AND dr.room_id=? AND "
            "dr.date>=? AND dr.date<=? ORDER BY dr.date",
            (hotel_id, room_id, date_from, date_to)).fetchall():
        mins = sum(clock.minutes_between(s["started_at"], s["finished_at"])
                   or 0 for s in conn.execute(
                       "SELECT started_at, finished_at FROM cleaning_sessions "
                       "WHERE day_room_id=? AND finished_at IS NOT NULL",
                       (d["id"],)))
        day = days.setdefault(d["date"], [0, 0.0])
        if d["status"] in ("done", "awaiting_check"):
            day[0] += 1
            day[1] += mins
            if d["full_name"]:
                p = people.setdefault(d["full_name"], [0, d["color"]])
                p[0] += 1
    return ([(k, v[0], round(v[1] / v[0], 1) if v[0] else 0)
             for k, v in sorted(days.items())],
            sorted(((n, c, col) for n, (c, col) in people.items()),
                   key=lambda x: -x[1]))


# ---------------------------------------------------- per housekeeper

def housekeeper_stats(conn, hotel_id, date_from, date_to, person_id=None):
    """Everything about each housekeeper's work in the period.  Times are
    actual cleaning minutes (pauses excluded); 'efficiency' is actual
    against the standard (100% = exactly the standard, lower = faster)."""
    from . import hk
    rules = conn.execute("SELECT ot_daily_hours FROM hotels WHERE id=?",
                         (hotel_id,)).fetchone()
    people = conn.execute(
        "SELECT id, full_name, color, active FROM accounts WHERE hotel_id=? "
        "AND role='HOUSEKEEPER'" + (" AND id=?" if person_id else "") +
        " ORDER BY full_name", (hotel_id, person_id) if person_id
        else (hotel_id,)).fetchall()
    out = {}
    for p in people:
        out[p["id"]] = {
            "id": p["id"], "name": p["full_name"], "color": p["color"],
            "active": p["active"], "cleans": 0, "minutes": 0.0,
            "standard": 0.0, "within": 0, "returned": 0, "dnd": 0,
            "guests_in": 0, "help_sessions": 0, "help_minutes": 0.0,
            "worked_minutes": 0.0, "overtime_minutes": 0.0,
            "auto_closed": 0, "shifts": 0, "laundry_minutes": 0,
            "area_minutes": 0, "by_kind": {}, "days": {},
            "returned_rooms": []}
    if not out:
        return []

    def day(p, d):
        return p["days"].setdefault(d, {"date": d, "cleans": 0,
                                        "minutes": 0.0, "standard": 0.0,
                                        "worked": 0.0, "returned": 0})
    for r in conn.execute(
            "SELECT dr.id, dr.date, dr.kind, dr.assignee_id, "
            "dr.returned_count, rm.number, rm.building FROM day_rooms dr "
            "JOIN rooms rm ON rm.id=dr.room_id WHERE dr.hotel_id=? AND "
            "dr.date>=? AND dr.date<=? AND dr.status IN ('done', "
            "'awaiting_check') AND dr.kind<>'vacant_clean'",
            (hotel_id, date_from, date_to)):
        p = out.get(r["assignee_id"])
        if p is None:
            continue
        std = services.standard_minutes(conn, hotel_id, r["kind"],
                                        r["building"])
        mins = sum(clock.minutes_between(s["started_at"], s["finished_at"])
                   or 0 for s in conn.execute(
                       "SELECT started_at, finished_at FROM cleaning_sessions"
                       " WHERE day_room_id=? AND cleaner_id=? AND helping=0 "
                       "AND finished_at IS NOT NULL", (r["id"], p["id"])))
        p["cleans"] += 1
        p["minutes"] += mins
        p["standard"] += std
        if mins and mins <= std:
            p["within"] += 1
        k = p["by_kind"].setdefault(r["kind"], [0, 0.0, 0.0])
        k[0] += 1
        k[1] += mins
        k[2] += std
        d = day(p, r["date"])
        d["cleans"] += 1
        d["minutes"] += mins
        d["standard"] += std
    # rooms a check sent back count against the housekeeper who cleaned
    # them, finished again or not
    for r in conn.execute(
            "SELECT dr.date, dr.assignee_id, dr.returned_count, rm.number "
            "FROM day_rooms dr JOIN rooms rm ON rm.id=dr.room_id WHERE "
            "dr.hotel_id=? AND dr.date>=? AND dr.date<=? AND "
            "dr.returned_count>0", (hotel_id, date_from, date_to)):
        p = out.get(r["assignee_id"])
        if p is None:
            continue
        p["returned"] += r["returned_count"]
        p["returned_rooms"].append((r["date"], r["number"]))
        day(p, r["date"])["returned"] += r["returned_count"]
    for s in conn.execute(
            "SELECT cs.cleaner_id, cs.started_at, cs.finished_at FROM "
            "cleaning_sessions cs JOIN day_rooms dr ON dr.id=cs.day_room_id "
            "WHERE cs.hotel_id=? AND cs.helping=1 AND dr.date>=? AND "
            "dr.date<=? AND cs.finished_at IS NOT NULL",
            (hotel_id, date_from, date_to)):
        p = out.get(s["cleaner_id"])
        if p is not None:
            p["help_sessions"] += 1
            p["help_minutes"] += clock.minutes_between(
                s["started_at"], s["finished_at"]) or 0
    for e in conn.execute(
            "SELECT actor_id, action, COUNT(*) AS n FROM day_log WHERE "
            "hotel_id=? AND date>=? AND date<=? AND action IN ('dnd_on', "
            "'guests_in') GROUP BY actor_id, action",
            (hotel_id, date_from, date_to)):
        p = out.get(e["actor_id"])
        if p is not None:
            p["dnd" if e["action"] == "dnd_on" else "guests_in"] += e["n"]
    limit = float(rules["ot_daily_hours"] or 0) * 60
    for s in conn.execute(
            "SELECT * FROM shifts WHERE hotel_id=? AND date>=? AND date<=?",
            (hotel_id, date_from, date_to)):
        p = out.get(s["account_id"])
        if p is None:
            continue
        mins = max(0.0, (clock.minutes_between(
            s["started_at"], s["ended_at"] or services._iso()) or 0)
            - (s["break_minutes"] or 0))
        p["worked_minutes"] += mins
        p["shifts"] += 1
        p["auto_closed"] += s["auto_closed"] or 0
        day(p, s["date"])["worked"] += mins
    for p in out.values():
        if limit:
            p["overtime_minutes"] = sum(max(0.0, d["worked"] - limit)
                                        for d in p["days"].values())
    for table, key in (("laundry_records", "laundry_minutes"),
                       ("public_area_records", "area_minutes")):
        for r in conn.execute(
                "SELECT performer_id, SUM(minutes) AS m FROM %s WHERE "
                "hotel_id=? AND date>=? AND date<=? GROUP BY performer_id"
                % table, (hotel_id, date_from, date_to)):
            p = out.get(r["performer_id"])
            if p is not None:
                p[key] = r["m"] or 0
    result = []
    for p in out.values():
        c = p["cleans"]
        p["avg"] = round(p["minutes"] / c, 1) if c else 0
        p["avg_standard"] = round(p["standard"] / c, 1) if c else 0
        p["efficiency"] = round(100.0 * p["minutes"] / p["standard"]) \
            if p["standard"] and p["minutes"] else 0
        p["within_pct"] = round(100.0 * p["within"] / c) if c else 0
        p["returned_pct"] = round(100.0 * p["returned"] / max(
            c, p["returned"]), 1) if p["returned"] else 0
        p["hours"] = round(p["worked_minutes"] / 60.0, 1)
        p["rooms_per_hour"] = round(c / (p["worked_minutes"] / 60.0), 2) \
            if p["worked_minutes"] >= 30 else 0
        p["overtime_hours"] = round(p["overtime_minutes"] / 60.0, 1)
        p["help_minutes"] = round(p["help_minutes"])
        p["days"] = [p["days"][k] for k in sorted(p["days"])]
        for d in p["days"]:
            d["avg"] = round(d["minutes"] / d["cleans"], 1) \
                if d["cleans"] else 0
            d["avg_standard"] = round(d["standard"] / d["cleans"], 1) \
                if d["cleans"] else 0
            d["hours"] = round(d["worked"] / 60.0, 1)
        result.append(p)
    return result


def team_average(rows):
    active = [r for r in rows if r["cleans"]]
    if not active:
        return {}
    keys = ("cleans", "avg", "efficiency", "within_pct", "returned_pct",
            "rooms_per_hour", "hours")
    return {k: round(sum(r[k] for r in active) / len(active), 1)
            for k in keys}


def team_efficiency_days(conn, hotel_id, date_from, date_to):
    """Per day for the whole housekeeping team: time against the
    standard (actual ÷ standard, %), share of rooms within the standard,
    and rooms per hour worked by housekeepers."""
    days = {}
    for r in conn.execute(
            "SELECT dr.id, dr.date, dr.kind, rm.building FROM day_rooms dr "
            "JOIN rooms rm ON rm.id=dr.room_id WHERE dr.hotel_id=? AND "
            "dr.date>=? AND dr.date<=? AND dr.status IN ('done', "
            "'awaiting_check') AND dr.kind<>'vacant_clean'",
            (hotel_id, date_from, date_to)):
        mins = sum(clock.minutes_between(s["started_at"], s["finished_at"])
                   or 0 for s in conn.execute(
                       "SELECT started_at, finished_at FROM cleaning_sessions"
                       " WHERE day_room_id=? AND finished_at IS NOT NULL",
                       (r["id"],)))
        if not mins:
            continue
        std = services.standard_minutes(conn, hotel_id, r["kind"],
                                        r["building"])
        d = days.setdefault(r["date"], {"rooms": 0, "minutes": 0.0,
                                        "standard": 0.0, "within": 0,
                                        "worked": 0.0})
        d["rooms"] += 1
        d["minutes"] += mins
        d["standard"] += std
        if mins <= std:
            d["within"] += 1
    for s in conn.execute(
            "SELECT s.date, s.started_at, s.ended_at, s.break_minutes FROM "
            "shifts s JOIN accounts a ON a.id=s.account_id WHERE "
            "s.hotel_id=? AND s.date>=? AND s.date<=? AND "
            "a.role='HOUSEKEEPER'", (hotel_id, date_from, date_to)):
        if s["date"] in days:
            days[s["date"]]["worked"] += max(0.0, (clock.minutes_between(
                s["started_at"], s["ended_at"] or services._iso()) or 0)
                - (s["break_minutes"] or 0))
    out = []
    for day in sorted(days):
        d = days[day]
        out.append({
            "date": day, "rooms": d["rooms"],
            "efficiency": round(100.0 * d["minutes"] / d["standard"])
            if d["standard"] else 0,
            "within_pct": round(100.0 * d["within"] / d["rooms"]),
            "rooms_per_hour": round(d["rooms"] / (d["worked"] / 60.0), 2)
            if d["worked"] >= 30 else 0})
    return out


# ------------------------------------------- overall team efficiency

SCORE_PARTS = [
    ("completion", "Rooms ready", "rooms made ready out of all to clean"),
    ("speed", "Speed", "standard minutes ÷ actual minutes (max 100)"),
    ("quality", "Quality", "rooms not sent back by checks"),
    ("on_time", "Ready by check-in", "departures and arrivals ready before "
     "check-in time"),
    ("repairs", "Repairs", "repair tickets of the day closed"),
    ("in_service", "Rooms in service", "rooms not out of order"),
    ("service", "Service given", "stayovers not left behind Do Not Disturb"),
    ("hours", "Hours without overtime", "worked time that is not overtime"),
]


def team_scores(conn, hotel_id, date_from, date_to):
    """One score per day (0-100) for the whole team, made of everything
    that happened: cleaning, speed, quality, check-in readiness, repairs,
    out-of-order rooms, DND service and overtime.  Each part is 0-100;
    the day's score is the average of the parts that had something to
    measure.  Returns (days, totals)."""
    from datetime import date as _d
    rules = conn.execute("SELECT * FROM hotels WHERE id=?",
                         (hotel_id,)).fetchone()
    total_rooms = conn.execute("SELECT COUNT(*) FROM rooms WHERE hotel_id=?",
                               (hotel_id,)).fetchone()[0] or 1
    cur, end = _d.fromisoformat(date_from), _d.fromisoformat(date_to)
    days, totals = [], {"rooms": 0, "ready": 0, "returned": 0,
                        "minutes": 0.0, "standard": 0.0, "dnd_left": 0,
                        "stayovers": 0, "tickets_opened": 0,
                        "tickets_closed": 0, "ooo_room_days": 0,
                        "worked": 0.0, "overtime": 0.0, "late": 0,
                        "due": 0}
    ot_limit = float(rules["ot_daily_hours"] or 0) * 60
    today = clock.hotel_today(conn, hotel_id)
    while cur <= end:
        day = cur.isoformat()
        rows = conn.execute(
            "SELECT dr.*, rm.building FROM day_rooms dr JOIN rooms rm ON "
            "rm.id=dr.room_id WHERE dr.hotel_id=? AND dr.date=? AND "
            "dr.kind<>'vacant_clean'", (hotel_id, day)).fetchall()
        parts = {}
        t = {"rooms": len(rows), "ready": 0, "returned": 0, "minutes": 0.0,
             "standard": 0.0, "dnd_left": 0, "stayovers": 0, "late": 0,
             "due": 0}
        checkin = rules["checkin_time"] or "15:00"
        for r in rows:
            if r["status"] in ("done", "awaiting_check"):
                t["ready"] += 1
                mins = sum(clock.minutes_between(s["started_at"],
                                                 s["finished_at"]) or 0
                           for s in conn.execute(
                               "SELECT started_at, finished_at FROM "
                               "cleaning_sessions WHERE day_room_id=? AND "
                               "helping=0 AND finished_at IS NOT NULL",
                               (r["id"],)))
                if mins:
                    t["minutes"] += mins
                    t["standard"] += services.standard_minutes(
                        conn, hotel_id, r["kind"], r["building"])
            t["returned"] += r["returned_count"] or 0
            if r["kind"] in ("stayover", "stayover_full"):
                t["stayovers"] += 1
                if r["dnd"] and r["status"] == "pending":
                    t["dnd_left"] += 1
            if r["kind"] in ("checkout", "arrival"):
                t["due"] += 1
                fin = clock.local_hm(conn, hotel_id, r["finished_at"]) \
                    if r["finished_at"] else ""
                if r["status"] not in ("done", "awaiting_check") or \
                        (fin and fin > checkin):
                    t["late"] += 1
        if t["rooms"]:
            parts["completion"] = 100.0 * t["ready"] / t["rooms"]
        if t["minutes"]:
            parts["speed"] = min(100.0, 100.0 * t["standard"] / t["minutes"])
        if t["ready"]:
            parts["quality"] = max(0.0, 100.0 - 100.0 * t["returned"]
                                   / max(t["ready"], t["returned"]))
        if t["due"]:
            parts["on_time"] = 100.0 * (t["due"] - t["late"]) / t["due"]
        if t["stayovers"]:
            parts["service"] = 100.0 * (t["stayovers"] - t["dnd_left"]) \
                / t["stayovers"]
        opened = closed = 0
        for tk in conn.execute(
                "SELECT created_at, closed_at FROM tickets WHERE hotel_id=? "
                "AND deleted_at=''", (hotel_id,)):
            if _local_date(conn, hotel_id, tk["created_at"]) == day:
                opened += 1
                if tk["closed_at"] and _local_date(
                        conn, hotel_id, tk["closed_at"]) == day:
                    closed += 1
        if opened:
            parts["repairs"] = 100.0 * closed / opened
        ooo = 0
        for tk in conn.execute(
                "SELECT DISTINCT room_id, created_at, closed_at FROM tickets "
                "WHERE hotel_id=? AND triage='ooo' AND deleted_at='' AND "
                "room_id IS NOT NULL", (hotel_id,)):
            c = _local_date(conn, hotel_id, tk["created_at"])
            x = _local_date(conn, hotel_id, tk["closed_at"]) \
                if tk["closed_at"] else "9999"
            if c <= day <= x:
                ooo += 1
        if t["rooms"] or ooo:
            parts["in_service"] = 100.0 * max(0, total_rooms - ooo) \
                / total_rooms
        worked = over = 0.0
        for s in conn.execute(
                "SELECT started_at, ended_at, break_minutes FROM shifts "
                "WHERE hotel_id=? AND date=?", (hotel_id, day)):
            m = max(0.0, (clock.minutes_between(
                s["started_at"], s["ended_at"] or services._iso()) or 0)
                - (s["break_minutes"] or 0))
            worked += m
            if ot_limit:
                over += max(0.0, m - ot_limit)
        if worked:
            parts["hours"] = 100.0 * (worked - over) / worked
        if day >= today:
            # the day is still running: rooms, check-in readiness, DND and
            # repairs are judged once the day is over, not at noon
            for key in ("completion", "on_time", "service", "repairs"):
                parts.pop(key, None)
        score = round(sum(parts.values()) / len(parts)) if parts else None
        days.append({"date": day, "score": score, "open": day >= today,
                     "parts": {k: round(v) for k, v in parts.items()},
                     "rooms": t["rooms"], "ready": t["ready"],
                     "returned": t["returned"], "dnd_left": t["dnd_left"],
                     "tickets_opened": opened, "tickets_closed": closed,
                     "ooo": ooo, "hours": round(worked / 60.0, 1),
                     "overtime": round(over / 60.0, 1),
                     "late": t["late"], "due": t["due"],
                     "stayovers": t["stayovers"],
                     "minutes": round(t["minutes"]),
                     "standard": round(t["standard"])})
        for k in ("rooms", "ready", "returned", "minutes", "standard",
                  "dnd_left", "stayovers", "late", "due"):
            totals[k] += t[k]
        totals["tickets_opened"] += opened
        totals["tickets_closed"] += closed
        totals["ooo_room_days"] += ooo
        totals["worked"] += worked
        totals["overtime"] += over
        cur += timedelta(days=1)
    scored = [d["score"] for d in days if d["score"] is not None]
    totals["score"] = round(sum(scored) / len(scored)) if scored else None
    part_avg = {}
    for key, _l, _h in SCORE_PARTS:
        vals = [d["parts"][key] for d in days if key in d["parts"]]
        if vals:
            part_avg[key] = round(sum(vals) / len(vals))
    totals["parts"] = part_avg
    return days, totals
