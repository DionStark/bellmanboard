"""Statistics: per-employee numbers, team productivity, report metrics.

Only for accounts holding `stats.view` (GM, AGM, OM, RDM and a vacation
deputy); the per-employee page needs `stats.person` (GM, AGM, OM).
History is kept forever; every query takes a free date range of
hotel-local dates.  Cleaning time comes from cleaning_sessions, so
re-cleans and help are counted, not overwritten.
"""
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
