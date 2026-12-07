"""Statistics: per-employee numbers, team productivity, standards.

Statistics live only in the Statistics section and only for the roles
that hold the `stats.view` capability (GM / OM / AGM / RDM).  History
is kept forever: every query takes an explicit free date range and no
code path deletes historical rows by age.
"""
from datetime import datetime

from . import services


def _minutes(start, end):
    if not start or not end:
        return None
    try:
        a = datetime.fromisoformat(start)
        b = datetime.fromisoformat(end)
    except ValueError:
        return None
    return max(0.0, (b - a).total_seconds() / 60.0)


def _standard_minutes(conn, hotel_id, kind):
    row = conn.execute(
        "SELECT minutes FROM hotel_standards WHERE hotel_id=? AND "
        "kind=? ORDER BY id LIMIT 1", (hotel_id, kind)).fetchone()
    return row["minutes"] if row else (30 if kind == "checkout" else 15)


def period_cleans(conn, hotel_id, date_from, date_to):
    return conn.execute(
        "SELECT dr.*, r.number, a.full_name AS assignee_name, "
        "a.color AS assignee_color FROM day_rooms dr "
        "JOIN rooms r ON r.id = dr.room_id "
        "LEFT JOIN accounts a ON a.id = dr.assignee_id "
        "WHERE dr.hotel_id=? AND dr.date>=? AND dr.date<=? "
        "AND dr.status IN ('done','awaiting_check')",
        (hotel_id, date_from, date_to)).fetchall()


def metric_values(conn, hotel_id, date_from, date_to):
    cleans = period_cleans(conn, hotel_id, date_from, date_to)
    durations = []
    within = 0
    for c in cleans:
        mins = _minutes(c["started_at"], c["finished_at"])
        if mins is None:
            continue
        durations.append(mins)
        if mins <= _standard_minutes(conn, hotel_id, c["kind"]):
            within += 1
    tickets = conn.execute(
        "SELECT status, COUNT(*) AS n FROM tickets WHERE hotel_id=? "
        "AND substr(created_at,1,10)>=? AND substr(created_at,1,10)<=? "
        "GROUP BY status", (hotel_id, date_from, date_to)).fetchall()
    tmap = {r["status"]: r["n"] for r in tickets}
    laundry = conn.execute(
        "SELECT COALESCE(SUM(loads),0) AS loads, "
        "COALESCE(SUM(minutes),0) AS minutes FROM laundry_records "
        "WHERE hotel_id=? AND date>=? AND date<=?",
        (hotel_id, date_from, date_to)).fetchone()
    areas = conn.execute(
        "SELECT COALESCE(SUM(minutes),0) AS minutes FROM "
        "public_area_records WHERE hotel_id=? AND date>=? AND date<=?",
        (hotel_id, date_from, date_to)).fetchone()
    spots = conn.execute(
        "SELECT status, COUNT(*) AS n FROM spot_check_tasks "
        "WHERE hotel_id=? AND date>=? AND date<=? GROUP BY status",
        (hotel_id, date_from, date_to)).fetchall()
    smap = {r["status"]: r["n"] for r in spots}
    greq = conn.execute(
        "SELECT COUNT(*) AS n FROM guest_requests WHERE hotel_id=? "
        "AND substr(created_at,1,10)>=? AND substr(created_at,1,10)<=?",
        (hotel_id, date_from, date_to)).fetchone()["n"]
    return {
        "cleans_total": len(cleans),
        "cleans_checkout": sum(1 for c in cleans
                               if c["kind"] == "checkout"),
        "cleans_stayover": sum(1 for c in cleans
                               if c["kind"] == "stayover"),
        "avg_clean_minutes": round(sum(durations) / len(durations), 1)
        if durations else 0,
        "within_standard_pct": round(100.0 * within / len(durations), 1)
        if durations else 0,
        "over_standard": len(durations) - within,
        "tickets_open": tmap.get("open", 0) + tmap.get("in_progress", 0),
        "tickets_closed": tmap.get("closed", 0),
        "guest_requests_total": greq,
        "laundry_loads": laundry["loads"],
        "laundry_minutes": laundry["minutes"],
        "public_area_minutes": areas["minutes"],
        "spot_checks_done": smap.get("done", 0),
        "spot_checks_missed": smap.get("missed", 0),
    }


def per_person(conn, hotel_id, date_from, date_to):
    """One row per housekeeper with cleans, hours, average time,
    within-standard share, laundry and public-area minutes."""
    cleans = period_cleans(conn, hotel_id, date_from, date_to)
    people = {}
    for c in cleans:
        if not c["assignee_id"]:
            continue
        p = people.setdefault(c["assignee_id"], {
            "id": c["assignee_id"], "name": c["assignee_name"],
            "color": c["assignee_color"], "cleans": 0, "minutes": 0.0,
            "within": 0, "timed": 0, "laundry_minutes": 0,
            "laundry_loads": 0, "area_minutes": 0,
        })
        p["cleans"] += 1
        mins = _minutes(c["started_at"], c["finished_at"])
        if mins is not None:
            p["minutes"] += mins
            p["timed"] += 1
            if mins <= _standard_minutes(conn, hotel_id, c["kind"]):
                p["within"] += 1
    for row in conn.execute(
            "SELECT performer_id, SUM(loads) AS loads, SUM(minutes) AS "
            "minutes FROM laundry_records WHERE hotel_id=? AND date>=? "
            "AND date<=? GROUP BY performer_id",
            (hotel_id, date_from, date_to)):
        p = people.get(row["performer_id"])
        if p is None:
            acc = conn.execute(
                "SELECT full_name, color FROM accounts WHERE id=?",
                (row["performer_id"],)).fetchone()
            if acc is None:
                continue
            p = people[row["performer_id"]] = {
                "id": row["performer_id"], "name": acc["full_name"],
                "color": acc["color"], "cleans": 0, "minutes": 0.0,
                "within": 0, "timed": 0, "laundry_minutes": 0,
                "laundry_loads": 0, "area_minutes": 0}
        p["laundry_loads"] = row["loads"] or 0
        p["laundry_minutes"] = row["minutes"] or 0
    for row in conn.execute(
            "SELECT performer_id, SUM(minutes) AS minutes FROM "
            "public_area_records WHERE hotel_id=? AND date>=? AND "
            "date<=? GROUP BY performer_id",
            (hotel_id, date_from, date_to)):
        p = people.get(row["performer_id"])
        if p is not None:
            p["area_minutes"] = row["minutes"] or 0
    return sorted(people.values(), key=lambda p: p["name"] or "")


def team_productivity(conn, hotel_id, date_from, date_to):
    """Rooms per hour for the whole team, per day (line chart data)."""
    rows = conn.execute(
        "SELECT date, started_at, finished_at FROM day_rooms "
        "WHERE hotel_id=? AND date>=? AND date<=? AND status IN "
        "('done','awaiting_check') ORDER BY date",
        (hotel_id, date_from, date_to)).fetchall()
    by_day = {}
    for r in rows:
        mins = _minutes(r["started_at"], r["finished_at"])
        d = by_day.setdefault(r["date"], {"date": r["date"],
                                          "cleans": 0, "minutes": 0.0})
        d["cleans"] += 1
        if mins:
            d["minutes"] += mins
    out = []
    for date in sorted(by_day):
        d = by_day[date]
        hours = d["minutes"] / 60.0
        out.append({
            "date": date, "cleans": d["cleans"],
            "rooms_per_hour": round(d["cleans"] / hours, 2) if hours else 0,
        })
    return out
