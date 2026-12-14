"""Statistics: per-employee numbers, team productivity, report metrics.

Only for accounts holding `stats.view` (GM, AGM, OM, RDM and a vacation
deputy); the per-employee page needs `stats.person` (GM, AGM, OM).
History is kept forever; every query takes a free date range of
hotel-local dates.  Cleaning time comes from cleaning_sessions, so
re-cleans and help are counted, not overwritten.
"""
from datetime import timedelta

from . import clock, services



def _local_date(conn, hotel_id, stamp):
    dt = clock.to_local(conn, hotel_id, stamp)
    return dt.date().isoformat() if dt else ""


def shift_end(rules, shift, now=None):
    """The moment a shift stops counting in statistics.  A closed shift
    ends when it ended.  A shift nobody closed stops where the hotel's
    own idle rule (hk.close_idle_shifts) would have closed it -- at the
    last recorded activity, once the idle-close time has passed; with
    no activity stamp, or the idle rule off, it counts at most the
    planned shift length.  A shift still running with recent activity
    counts up to now.  Without this, one forgotten End Shift quietly
    adds hundreds of hours to a month and rooms-per-hour collapses."""
    now = now or clock.iso()
    if shift["ended_at"]:
        return shift["ended_at"]
    start = shift["started_at"]
    last = shift["last_activity"] or ""
    idle = float(rules["idle_close_hours"] or 0)
    if last and idle > 0 and (clock.minutes_between(last, now) or 0) \
            >= idle * 60:
        return last
    if not last or idle <= 0:
        hours = float(rules["shift_hours"] or 0) or 8
        from datetime import datetime
        end = (datetime.fromisoformat(start)
               + timedelta(hours=hours)).isoformat()
        return min(now, end)
    return now


def worked_minutes(rules, conn, shift, now=None):
    """Minutes a shift counts in statistics, breaks taken off (for an
    open shift the breaks recorded so far, up to its capped end)."""
    now = now or clock.iso()
    end = shift_end(rules, shift, now)
    mins = clock.minutes_between(shift["started_at"], end) or 0
    if shift["ended_at"]:
        brk = shift["break_minutes"] or 0
    elif rules["hours_minus_breaks"]:
        brk = sum(clock.minutes_between(b["started_at"],
                                        b["ended_at"] or end) or 0
                  for b in conn.execute(
                      "SELECT started_at, ended_at FROM shift_breaks "
                      "WHERE shift_id=?", (shift["id"],)))
    else:
        brk = 0
    return max(0.0, mins - brk)


def room_cleans(conn, hotel_id, date_from, date_to):
    """One row per room-day that was cleaned (done or waiting for its
    check) -- the unit every cleaning figure counts.  minutes = the main
    housekeeper's cleaning time on it (all her sessions, so a pause is
    left out and a re-clean after a failed check is added); help_minutes
    = time others spent helping on it (shown apart, never as a clean)."""
    out = []
    for r in conn.execute(
            "SELECT dr.id, dr.date, dr.kind, dr.status, dr.assignee_id, "
            "dr.returned_count, rm.number, rm.building FROM day_rooms dr "
            "JOIN rooms rm ON rm.id=dr.room_id WHERE dr.hotel_id=? AND "
            "dr.date>=? AND dr.date<=? AND dr.status IN ('done', "
            "'awaiting_check') AND dr.kind<>'vacant_clean'",
            (hotel_id, date_from, date_to)):
        main = helpm = 0.0
        sessions = 0
        for cs in conn.execute(
                "SELECT cleaner_id, helping, started_at, finished_at FROM "
                "cleaning_sessions WHERE day_room_id=? AND finished_at IS "
                "NOT NULL", (r["id"],)):
            mins = clock.minutes_between(cs["started_at"],
                                         cs["finished_at"]) or 0
            if cs["helping"]:
                helpm += mins
            else:
                main += mins
                sessions += 1
        out.append({"id": r["id"], "date": r["date"], "kind": r["kind"],
                    "status": r["status"], "assignee_id": r["assignee_id"],
                    "number": r["number"], "building": r["building"],
                    "returned": r["returned_count"] or 0,
                    "minutes": main, "help_minutes": helpm,
                    "timed": sessions > 0,
                    "standard": services.standard_minutes(
                        conn, hotel_id, r["kind"], r["building"])})
    return out


def _help_sessions(conn, hotel_id, date_from, date_to):
    return conn.execute(
        "SELECT cs.cleaner_id, cs.started_at, cs.finished_at FROM "
        "cleaning_sessions cs JOIN day_rooms dr ON dr.id=cs.day_room_id "
        "WHERE cs.hotel_id=? AND cs.helping=1 AND dr.date>=? AND dr.date<=? "
        "AND cs.finished_at IS NOT NULL", (hotel_id, date_from,
                                           date_to)).fetchall()


def metric_values(conn, hotel_id, date_from, date_to):
    cleans = room_cleans(conn, hotel_id, date_from, date_to)
    timed = [c for c in cleans if c["timed"]]
    within = sum(1 for c in timed if c["minutes"] <= c["standard"])
    kinds = {}
    for c in cleans:
        kinds[c["kind"]] = kinds.get(c["kind"], 0) + 1
    help_minutes = sum(clock.minutes_between(h["started_at"],
                                             h["finished_at"]) or 0
                       for h in _help_sessions(conn, hotel_id, date_from,
                                               date_to))
    # the hotel-local window of the period, as UTC stamps: a state
    # "open" means open at the END of the period, never "open right now"
    # (a report for last week must not change when a ticket closes today)
    from datetime import date as _d
    win_from = services._local_hm_to_utc(conn, hotel_id, date_from, "00:00")
    win_to = services._local_hm_to_utc(
        conn, hotel_id, (_d.fromisoformat(date_to)
                         + timedelta(days=1)).isoformat(), "00:00")
    tickets = conn.execute(
        "SELECT created_at, closed_at, status FROM tickets WHERE hotel_id=? "
        "AND deleted_at=''", (hotel_id,)).fetchall()
    opened = closed = still_open = 0
    for t in tickets:
        if win_from <= t["created_at"] < win_to:
            opened += 1
        if t["closed_at"] and win_from <= t["closed_at"] < win_to:
            closed += 1
        if t["created_at"] < win_to and (not t["closed_at"]
                                         or t["closed_at"] >= win_to):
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
        "occurred_at>=? AND occurred_at<?",
        (hotel_id, win_from, win_to)).fetchone()["n"]
    minibar = conn.execute(
        "SELECT COALESCE(SUM(m.quantity*i.price),0) AS total FROM "
        "minibar_records m JOIN minibar_items i ON i.id=m.item_id WHERE "
        "m.hotel_id=? AND m.date>=? AND m.date<=?",
        (hotel_id, date_from, date_to)).fetchone()["total"]
    return {
        "cleans_total": len(cleans),
        "rooms_ready": sum(1 for c in cleans if c["status"] == "done"),
        "help_minutes": round(help_minutes),
        "cleans_checkout": kinds.get("checkout", 0),
        "cleans_stayover": kinds.get("stayover", 0)
        + kinds.get("stayover_full", 0),
        "cleans_arrival": kinds.get("arrival", 0),
        "cleaning_sessions": len(timed),
        # no timed cleans in the period: the honest answer is "no
        # data" (None), not an average of 0.0 minutes
        "avg_clean_minutes": round(sum(c["minutes"] for c in timed)
                                   / len(timed), 1) if timed else None,
        "within_standard_pct": round(100.0 * within / len(timed), 1)
        if timed else None,
        "over_standard": len(timed) - within,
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
        **_department_metrics(conn, hotel_id, date_from, date_to,
                              win_from, win_to),
    }


def _department_metrics(conn, hotel_id, date_from, date_to, start, end):
    """The rest of the template catalogue (10.12): every department a
    GM writes a template for -- front desk, guest service, checks,
    maintenance, stock, the night.  Same rules as the department
    reports: a state is the state at the END of the period (below par
    is counted back through the movements, an open ticket closed
    later was open then), quantities of different units are never
    added, and nothing is invented -- a hotel without the data reads
    an honest zero of things that did not happen."""
    def one(sql, args):
        return conn.execute(sql, args).fetchone()[0] or 0

    reqs = conn.execute(
        "SELECT created_at, done_at, due_at FROM guest_requests WHERE "
        "hotel_id=? AND deleted_at='' AND created_at<?",
        (hotel_id, end)).fetchall()
    done = sum(1 for g in reqs
               if g["done_at"] and start <= g["done_at"] < end)
    # late in the period: the deadline fell inside it and the request
    # was not done by then (done after it, or not done by the end)
    late = sum(1 for g in reqs if g["due_at"]
               and start <= g["due_at"] < end
               and (not g["done_at"] or g["done_at"] > g["due_at"]))
    open_reqs = sum(1 for g in reqs
                    if not g["done_at"] or g["done_at"] >= end)
    inc = conn.execute(
        "SELECT occurred_at, resolved_at FROM incidents WHERE hotel_id=? "
        "AND occurred_at<?", (hotel_id, end)).fetchall()
    tickets = conn.execute(
        "SELECT created_at, closed_at, urgency, triage, source FROM "
        "tickets WHERE hotel_id=? AND deleted_at='' AND created_at<?",
        (hotel_id, end)).fetchall()
    open_then = [t for t in tickets
                 if not t["closed_at"] or t["closed_at"] >= end]
    below = 0
    for i in conn.execute("SELECT id, stock, par_level FROM supply_items "
                          "WHERE hotel_id=? AND active=1", (hotel_id,)):
        later = one("SELECT COALESCE(SUM(delta),0) FROM "
                    "supply_movements WHERE item_id=? AND at>=?",
                    (i["id"], end))
        if i["par_level"] and i["stock"] - later < i["par_level"]:
            below += 1
    orders = conn.execute(
        "SELECT created_at, sent_at, received_at, status FROM "
        "supply_orders WHERE hotel_id=? AND created_at<?",
        (hotel_id, end)).fetchall()
    floor = conn.execute(
        "SELECT created_at, done_at FROM supply_requests WHERE hotel_id=? "
        "AND created_at<?", (hotel_id, end)).fetchall()
    last = date_to
    total = one("SELECT COUNT(*) FROM rooms WHERE hotel_id=?", (hotel_id,))
    ooo = one("SELECT COUNT(DISTINCT room_id) FROM room_ooo_periods WHERE "
              "hotel_id=? AND started_at<? AND (ended_at IS NULL OR "
              "ended_at>=?)", (hotel_id, end, end))
    occupied = one(
        "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND date=? AND "
        "(occupied=1 OR kind IN ('stayover', 'stayover_full'))",
        (hotel_id, last))
    kinds = {r[0]: r[1] for r in conn.execute(
        "SELECT kind, COUNT(*) FROM day_rooms WHERE hotel_id=? AND date>=? "
        "AND date<=? GROUP BY kind", (hotel_id, date_from, date_to))}
    eod = {
        "rooms_total": total,
        "rooms_occupied_end": occupied,
        "occupancy_pct_end": round(100.0 * occupied / (total - ooo), 1)
        if total - ooo > 0 else None,
        "rooms_vacant_clean_end": one(
            "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND date=? AND "
            "status='done' AND occupied=0 AND kind NOT IN ('stayover', "
            "'stayover_full')", (hotel_id, last)),
        "rooms_dirty_end": one(
            "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND date=? AND "
            "status<>'done'", (hotel_id, last)),
        "rooms_departures": kinds.get("checkout", 0),
        "rooms_arrivals": kinds.get("arrival", 0),
        "rooms_stayovers": kinds.get("stayover", 0)
        + kinds.get("stayover_full", 0),
        "staff_on_duty": one(
            "SELECT COUNT(DISTINCT account_id) FROM shifts WHERE hotel_id=? "
            "AND date>=? AND date<=?", (hotel_id, date_from, date_to)),
    }
    return {
        **eod,
        "rooms_checked": one(
            "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND "
            "checked_at>=? AND checked_at<?", (hotel_id, start, end)),
        "dnd_rooms": one(
            "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND dnd=1 "
            "AND date>=? AND date<=?", (hotel_id, date_from, date_to)),
        "shifts_worked": one(
            "SELECT COUNT(*) FROM shifts WHERE hotel_id=? AND date>=? "
            "AND date<=?", (hotel_id, date_from, date_to)),
        "guest_requests_done": done,
        "guest_requests_late": late,
        "guest_requests_open_end": open_reqs,
        "incidents_resolved": sum(
            1 for i in inc
            if i["resolved_at"] and start <= i["resolved_at"] < end),
        "incidents_open_end": sum(
            1 for i in inc
            if not i["resolved_at"] or i["resolved_at"] >= end),
        "tickets_urgent_open_end": sum(
            1 for t in open_then
            if t["urgency"] == "urgent" or t["triage"] in ("urgent", "ooo")),
        "pm_tickets_closed": sum(
            1 for t in tickets if t["source"] == "pm" and t["closed_at"]
            and start <= t["closed_at"] < end),
        "rooms_out_of_order_end": one(
            "SELECT COUNT(DISTINCT room_id) FROM room_ooo_periods WHERE "
            "hotel_id=? AND started_at<? AND (ended_at IS NULL OR "
            "ended_at>=?)", (hotel_id, end, end)),
        "stock_movements": one(
            "SELECT COUNT(*) FROM supply_movements WHERE hotel_id=? AND "
            "at>=? AND at<?", (hotel_id, start, end)),
        "stock_below_par_end": below,
        "orders_open_end": sum(
            1 for o in orders if o["status"] != "cancelled"
            and (not o["received_at"] or o["received_at"] >= end)),
        "orders_received": sum(
            1 for o in orders if o["received_at"]
            and start <= o["received_at"] < end),
        "floor_requests_open_end": sum(
            1 for r in floor
            if not r["done_at"] or r["done_at"] >= end),
        "lost_found_new": one(
            "SELECT COUNT(*) FROM lost_found WHERE hotel_id=? AND "
            "created_at>=? AND created_at<?", (hotel_id, start, end)),
        "rounds_done": one(
            "SELECT COUNT(*) FROM round_runs WHERE hotel_id=? AND "
            "performed_at>=? AND performed_at<?", (hotel_id, start, end)),
        "remarks_open_end": one(
            "SELECT COUNT(*) FROM remarks WHERE hotel_id=? AND "
            "created_at<? AND (fixed_at IS NULL OR fixed_at='' OR "
            "fixed_at>=?)", (hotel_id, end, end)),
        "night_audit_problems": one(
            "SELECT COUNT(*) FROM night_audit_marks m JOIN night_audits a "
            "ON a.id=m.audit_id WHERE a.hotel_id=? AND m.state='issue' AND "
            "a.business_date>=? AND a.business_date<=?",
            (hotel_id, date_from, date_to)),
        "night_audits_closed": one(
            "SELECT COUNT(*) FROM night_audits WHERE hotel_id=? AND "
            "closed_at IS NOT NULL AND business_date>=? AND "
            "business_date<=?", (hotel_id, date_from, date_to)),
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
    "tickets_open_now": "Repair tickets open at the end",
    "guest_requests_total": "Guest requests",
    "laundry_loads": "Laundry loads",
    "laundry_minutes": "Laundry minutes",
    "public_area_minutes": "Public areas, minutes",
    "spot_checks_done": "Spot checks done",
    "spot_checks_missed": "Spot checks missed",
    "incidents": "Incidents",
    "minibar_revenue": "Minibar revenue",
    "rooms_ready": "Rooms ready",
    "help_minutes": "Help on rooms, minutes",
    "rooms_checked": "Rooms checked",
    "dnd_rooms": "Do not disturb rooms",
    "shifts_worked": "Shifts worked",
    "guest_requests_done": "Guest requests done",
    "guest_requests_late": "Guest requests late",
    "guest_requests_open_end": "Guest requests open at the end",
    "incidents_resolved": "Incidents resolved",
    "incidents_open_end": "Incidents open at the end",
    "tickets_urgent_open_end": "Urgent repairs open at the end",
    "pm_tickets_closed": "Planned maintenance done",
    "rooms_out_of_order_end": "Rooms out of order at the end",
    "stock_movements": "Stock movements",
    "stock_below_par_end": "Items below par at the end",
    "orders_open_end": "Orders open at the end",
    "orders_received": "Orders received",
    "floor_requests_open_end": "Floor requests open at the end",
    "lost_found_new": "Lost and found, new items",
    "rounds_done": "Rounds done",
    "remarks_open_end": "Photo remarks open at the end",
    "night_audit_problems": "Night audit problems",
    "night_audits_closed": "Night audits closed",
    # end-of-day figures of the front office and housekeeping (13.12):
    # the lines every End of Day / House Status report carries
    "rooms_total": "Rooms in the hotel",
    "rooms_occupied_end": "Rooms occupied (in house) at the end",
    "occupancy_pct_end": "Occupancy at the end, %",
    "rooms_vacant_clean_end": "Vacant and clean at the end",
    "rooms_dirty_end": "Not cleaned (dirty) at the end",
    "rooms_departures": "Departures (check-out rooms)",
    "rooms_arrivals": "Arrivals",
    "rooms_stayovers": "Stayovers",
    "staff_on_duty": "People who worked a shift",
}


def per_person(conn, hotel_id, date_from, date_to):
    """One row per cleaner: cleans, hours, average, within-standard
    share, help sessions, laundry and public-area minutes."""
    people = {}

    def person(pid, name, color):
        return people.setdefault(pid, {
            "id": pid, "name": name, "color": color, "cleans": 0,
            "minutes": 0.0, "within": 0, "timed": 0, "helping": 0,
            "help_minutes": 0.0,
            "laundry_minutes": 0, "laundry_loads": 0, "area_minutes": 0})

    names = {a["id"]: a for a in conn.execute(
        "SELECT id, full_name, color FROM accounts WHERE hotel_id=?",
        (hotel_id,))}
    for c in room_cleans(conn, hotel_id, date_from, date_to):
        a = names.get(c["assignee_id"])
        if a is None:
            continue
        p = person(a["id"], a["full_name"], a["color"])
        p["cleans"] += 1
        if c["timed"]:
            p["minutes"] += c["minutes"]
            p["timed"] += 1
            if c["minutes"] <= c["standard"]:
                p["within"] += 1
    for h in _help_sessions(conn, hotel_id, date_from, date_to):
        a = names.get(h["cleaner_id"])
        if a is None:
            continue
        p = person(a["id"], a["full_name"], a["color"])
        p["helping"] += 1
        p["help_minutes"] = p.get("help_minutes", 0) + (
            clock.minutes_between(h["started_at"], h["finished_at"]) or 0)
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
        p["avg"] = round(p["minutes"] / p["timed"], 1) if p["timed"] \
            else None
        p["within_pct"] = round(100.0 * p["within"] / p["timed"], 1) \
            if p["timed"] else None
        p["hours"] = round(p["minutes"] / 60.0, 1)
    return sorted(people.values(), key=lambda p: p["name"] or "")


def person_days(conn, hotel_id, person_id, date_from, date_to):
    """Day-by-day line for one employee (the personal statistics page)."""
    rows = {}
    for c in room_cleans(conn, hotel_id, date_from, date_to):
        if c["assignee_id"] != person_id:
            continue
        d = rows.setdefault(c["date"], {"date": c["date"], "cleans": 0,
                                        "minutes": 0.0, "within": 0,
                                        "timed": 0})
        d["cleans"] += 1
        d["minutes"] += c["minutes"]
        if c["timed"]:
            d["timed"] += 1
            if c["minutes"] <= c["standard"]:
                d["within"] += 1
    out = []
    for day in sorted(rows):
        d = rows[day]
        d["avg"] = round(d["minutes"] / d["timed"], 1) if d["timed"] \
            else None
        out.append(d)
    return out


def team_productivity(conn, hotel_id, date_from, date_to):
    """Rooms per cleaning hour for the whole team, per day: cleaned
    rooms ÷ hours of cleaning work (main housekeepers and helpers)."""
    by_day = {}
    for c in room_cleans(conn, hotel_id, date_from, date_to):
        d = by_day.setdefault(c["date"], {"date": c["date"], "cleans": 0,
                                          "minutes": 0.0})
        d["cleans"] += 1
        d["minutes"] += c["minutes"] + c["help_minutes"]
    out = []
    for day in sorted(by_day):
        d = by_day[day]
        hours = d["minutes"] / 60.0
        out.append({"date": day, "cleans": d["cleans"],
                    "minutes": d["minutes"],
                    "rooms_per_hour": round(d["cleans"] / hours, 2)
                    if hours else 0})
    return out


# ------------------------------------------------------------ by room

def room_stats(conn, hotel_id, date_from, date_to):
    """Per room for the period: how often it was cleaned, how long it
    took (the main housekeeper's minutes, pauses excluded, re-cleans
    included; help is not added), how often a
    check sent it back, DND and guests-still-in events and repair
    tickets.  Rooms with no activity are left out."""
    rooms = {r["id"]: {"id": r["id"], "number": r["number"],
                       "floor": r["floor"] or "", "building":
                       r["building"] or "", "cleans": 0, "minutes": 0.0,
                       "standard": 0.0, "timed": 0, "timed_standard": 0.0,
                       "returns": 0, "dnd": 0,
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
        cleaned = d["status"] in ("done", "awaiting_check") and \
            d["kind"] != "vacant_clean"
        if cleaned:
            r["cleans"] += 1
            r["standard"] += services.standard_minutes(
                conn, hotel_id, d["kind"], d["building"])
            key = {"checkout": "checkouts", "arrival": "arrivals"}.get(
                d["kind"], "stayovers")
            r[key] += 1
        timed = False
        for s in conn.execute(
                "SELECT started_at, finished_at FROM cleaning_sessions "
                "WHERE day_room_id=? AND finished_at IS NOT NULL AND "
                "helping=0", (d["id"],)):
            timed = True
            r["minutes"] += clock.minutes_between(s["started_at"],
                                                  s["finished_at"]) or 0
        if cleaned and timed:
            r["timed"] += 1
            r["timed_standard"] += services.standard_minutes(
                conn, hotel_id, d["kind"], d["building"])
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
        # averages run over the cleans that carry times; a room cleaned
        # without a single timed session has no average, not 0.0
        r["avg"] = round(r["minutes"] / r["timed"], 1) if r["timed"] \
            else None
        r["avg_standard"] = round(r["timed_standard"] / r["timed"], 1) \
            if r["timed"] else None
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
    rules = conn.execute("SELECT ot_daily_hours, idle_close_hours, "
                         "shift_hours, hours_minus_breaks FROM hotels "
                         "WHERE id=?", (hotel_id,)).fetchone()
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
            "standard": 0.0, "timed": 0, "timed_standard": 0.0,
            "within": 0, "returned": 0, "dnd": 0,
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
                                        "timed": 0, "timed_standard": 0.0,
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
        sess = conn.execute(
            "SELECT started_at, finished_at FROM cleaning_sessions"
            " WHERE day_room_id=? AND cleaner_id=? AND helping=0 "
            "AND finished_at IS NOT NULL", (r["id"], p["id"])).fetchall()
        mins = sum(clock.minutes_between(s["started_at"], s["finished_at"])
                   or 0 for s in sess)
        # a room can be marked cleaned with no timed session of hers at
        # all (finished from the panel, timed by a helper, session left
        # open): it still counts as a clean, but it must not drag her
        # average and within-standard share to 0.0 -- averages run over
        # the timed cleans only, and with none the answer is "no data"
        timed = len(sess) > 0
        p["cleans"] += 1
        p["minutes"] += mins
        p["standard"] += std
        if timed:
            p["timed"] += 1
            p["timed_standard"] += std
            if mins <= std:
                p["within"] += 1
        k = p["by_kind"].setdefault(r["kind"], [0, 0.0, 0.0, 0, 0.0])
        k[0] += 1
        k[1] += mins
        k[2] += std
        if timed:
            k[3] += 1
            k[4] += std
        d = day(p, r["date"])
        d["cleans"] += 1
        d["minutes"] += mins
        d["standard"] += std
        if timed:
            d["timed"] += 1
            d["timed_standard"] += std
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
        mins = worked_minutes(rules, conn, s)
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
        t = p["timed"]
        p["avg"] = round(p["minutes"] / t, 1) if t else None
        p["avg_standard"] = round(p["timed_standard"] / t, 1) if t \
            else None
        p["efficiency"] = round(100.0 * p["minutes"]
                                / p["timed_standard"]) \
            if t and p["timed_standard"] else None
        p["within_pct"] = round(100.0 * p["within"] / t) if t else None
        p["returned_pct"] = round(100.0 * p["returned"] / max(
            c, p["returned"]), 1) if p["returned"] else 0
        p["hours"] = round(p["worked_minutes"] / 60.0, 1)
        p["rooms_per_hour"] = round(c / (p["worked_minutes"] / 60.0), 2) \
            if p["worked_minutes"] >= 30 else 0
        p["overtime_hours"] = round(p["overtime_minutes"] / 60.0, 1)
        p["help_minutes"] = round(p["help_minutes"])
        p["days"] = [p["days"][k] for k in sorted(p["days"])]
        for d in p["days"]:
            d["avg"] = round(d["minutes"] / d["timed"], 1) \
                if d["timed"] else None
            d["avg_standard"] = round(d["timed_standard"] / d["timed"], 1) \
                if d["timed"] else None
            d["hours"] = round(d["worked"] / 60.0, 1)
        result.append(p)
    return result


def team_average(rows):
    active = [r for r in rows if r["cleans"]]
    if not active:
        return {}
    keys = ("cleans", "avg", "efficiency", "within_pct", "returned_pct",
            "rooms_per_hour", "hours")
    out = {}
    for k in keys:
        vals = [r[k] for r in active if r.get(k) is not None]
        out[k] = round(sum(vals) / len(vals), 1) if vals else 0
    return out


# ------------------------------------------- overall team efficiency

SCORE_PARTS = [
    ("completion", "Rooms cleaned", "rooms cleaned (ready or waiting for "
     "their check) out of all rooms to clean"),
    ("speed", "Speed", "standard minutes ÷ minutes worked on the rooms, "
     "help included (max 100)"),
    ("quality", "Quality", "cleaned rooms not sent back by a check"),
    ("on_time", "Ready by check-in", "departures and arrivals ready (checked "
     "when a check is needed) before check-in time"),
    ("repairs", "Repairs", "repair tickets opened that day and closed the "
     "same day"),
    ("in_service", "Rooms in service", "rooms not out of order (each room "
     "once)"),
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
    days, totals = [], {"rooms": 0, "cleaned": 0, "ready": 0,
                        "returned": 0, "minutes": 0.0, "help": 0.0,
                        "standard": 0.0, "dnd_left": 0,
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
        t = {"rooms": len(rows), "cleaned": 0, "ready": 0, "returned": 0,
             "minutes": 0.0, "help": 0.0, "standard": 0.0, "dnd_left": 0,
             "stayovers": 0, "late": 0, "due": 0}
        checkin = rules["checkin_time"] or "15:00"
        deadline = services._local_hm_to_utc(conn, hotel_id, day, checkin)
        for r in rows:
            if r["status"] in ("done", "awaiting_check"):
                t["cleaned"] += 1
                if r["status"] == "done":
                    t["ready"] += 1
                main = helpm = 0.0
                for cs in conn.execute(
                        "SELECT helping, started_at, finished_at FROM "
                        "cleaning_sessions WHERE day_room_id=? AND "
                        "finished_at IS NOT NULL", (r["id"],)):
                    mins = clock.minutes_between(cs["started_at"],
                                                 cs["finished_at"]) or 0
                    if cs["helping"]:
                        helpm += mins
                    else:
                        main += mins
                if main:
                    t["minutes"] += main
                    t["help"] += helpm
                    t["standard"] += services.standard_minutes(
                        conn, hotel_id, r["kind"], r["building"])
            t["returned"] += r["returned_count"] or 0
            if r["kind"] in ("stayover", "stayover_full"):
                t["stayovers"] += 1
                if r["dnd"] and r["status"] == "pending":
                    t["dnd_left"] += 1
            if r["kind"] in ("checkout", "arrival"):
                t["due"] += 1
                # ready for the guest = checked (when a check was needed)
                # or finished, before the hotel's check-in time
                ready_at = (r["checked_at"] or r["finished_at"]) \
                    if r["status"] == "done" else None
                if not ready_at or (deadline and ready_at > deadline):
                    t["late"] += 1
        if t["rooms"]:
            parts["completion"] = 100.0 * t["cleaned"] / t["rooms"]
        if t["minutes"]:
            parts["speed"] = min(100.0, 100.0 * t["standard"]
                                 / (t["minutes"] + t["help"]))
        if t["cleaned"]:
            parts["quality"] = max(0.0, 100.0 - 100.0 * t["returned"]
                                   / max(t["cleaned"], t["returned"]))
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
        ooo = len(services.ooo_rooms_on(conn, hotel_id, day))
        if t["rooms"] or ooo:
            parts["in_service"] = 100.0 * max(0, total_rooms - ooo) \
                / total_rooms
        worked = over = 0.0
        for s in conn.execute(
                "SELECT * FROM shifts WHERE hotel_id=? AND date=?",
                (hotel_id, day)):
            m = worked_minutes(rules, conn, s)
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
                     "rooms": t["rooms"], "cleaned": t["cleaned"],
                     "ready": t["ready"], "help": round(t["help"]),
                     "returned": t["returned"], "dnd_left": t["dnd_left"],
                     "tickets_opened": opened, "tickets_closed": closed,
                     "ooo": ooo, "hours": round(worked / 60.0, 1),
                     "overtime": round(over / 60.0, 1),
                     "late": t["late"], "due": t["due"],
                     "stayovers": t["stayovers"],
                     "minutes": round(t["minutes"]),
                     "standard": round(t["standard"])})
        for k in ("rooms", "cleaned", "ready", "returned", "minutes",
                  "help", "standard", "dnd_left", "stayovers", "late",
                  "due"):
            totals[k] += t[k]
        totals["tickets_opened"] += opened
        totals["tickets_closed"] += closed
        totals["ooo_room_days"] += ooo
        totals["worked"] += worked
        totals["overtime"] += over
        cur += timedelta(days=1)
    # the period's score is the average of finished days; today (still
    # running) counts only when the period is today alone
    closed_days = [d for d in days if not d["open"]] or days
    scored = [d["score"] for d in closed_days if d["score"] is not None]
    totals["score"] = round(sum(scored) / len(scored)) if scored else None
    part_avg = {}
    for key, _l, _h in SCORE_PARTS:
        vals = [d["parts"][key] for d in closed_days if key in d["parts"]]
        if vals:
            part_avg[key] = round(sum(vals) / len(vals))
    totals["parts"] = part_avg
    return days, totals
