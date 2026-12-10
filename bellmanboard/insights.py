"""More statistics (owner decisions 09.12, items 7 and 8).

Housekeepers: how much of the shift was useful work (cleaning, helping,
laundry, public areas) and how much went between rooms; the longest
pauses of the period; an alert to the supervisors when a pause between
rooms runs past the hotel's limit.

Operations: readiness of rooms, quality, repairs, people and money,
stock use, tomorrow's workload.  Every figure says what it counts; when
the system has no exact moment (e.g. when the guest left) it says which
moment it used instead.
"""
from datetime import date, timedelta

from . import clock, services, stats, staffing, stock
from . import roles as roles_mod

GAP_MIN = 10                 # pauses shorter than this are not listed
DEFAULT_GAP_ALERT = 20       # minutes without a room -> supervisors told


def _mins(a, b):
    return clock.minutes_between(a, b) or 0


def _overlap(a1, a2, b1, b2):
    lo, hi = max(a1, b1), min(a2, b2)
    return _mins(lo, hi) if lo < hi else 0


# ------------------------------------------------------- housekeepers

def efficiency(conn, hotel_id, date_from, date_to, person_id=None):
    """{person_id: {...}} -- per housekeeper: worked, productive, breaks,
    between rooms, useful %, and the pauses (>= GAP_MIN) with rooms."""
    hk_rows = {r["id"]: r for r in stats.housekeeper_stats(
        conn, hotel_id, date_from, date_to, person_id)}
    out = {}
    now = clock.iso()
    rules = conn.execute("SELECT idle_close_hours, shift_hours, "
                         "hours_minus_breaks FROM hotels WHERE id=?",
                         (hotel_id,)).fetchone()
    for pid, r in hk_rows.items():
        out[pid] = {"name": r["name"], "color": r["color"],
                    "worked": r["worked_minutes"], "breaks": 0.0,
                    "clean": 0.0, "other": float(r["laundry_minutes"] or 0)
                    + float(r["area_minutes"] or 0), "gaps": [],
                    "by_kind": r["by_kind"], "avg": r["avg"],
                    "avg_standard": r["avg_standard"],
                    "cleans": r["cleans"]}
    if not out:
        return {}
    for s in conn.execute(
            "SELECT * FROM shifts WHERE hotel_id=? AND date>=? AND date<=?"
            + (" AND account_id=?" if person_id else ""),
            (hotel_id, date_from, date_to) + ((person_id,)
                                              if person_id else ())):
        p = out.get(s["account_id"])
        if p is None:
            continue
        # a shift nobody closed ends where the statistics cap it, not
        # at "now" -- otherwise its breaks and sessions stretch over
        # days the woman never worked
        end = s["ended_at"] or stats.shift_end(rules, s, now)
        p["breaks"] += s["break_minutes"] or 0
        breaks = conn.execute(
            "SELECT started_at, COALESCE(ended_at, ?) AS ended_at FROM "
            "shift_breaks WHERE shift_id=?", (end, s["id"])).fetchall()
        sess = conn.execute(
            "SELECT cs.started_at, COALESCE(cs.finished_at, ?) AS fin, "
            "cs.helping, r.number FROM cleaning_sessions cs JOIN day_rooms "
            "dr ON dr.id=cs.day_room_id JOIN rooms r ON r.id=dr.room_id "
            "WHERE cs.cleaner_id=? AND cs.started_at>=? AND cs.started_at<=? "
            "ORDER BY cs.started_at", (end, s["account_id"], s["started_at"],
                                       end)).fetchall()
        prev_end, prev_room = s["started_at"], None
        for c in sess:
            p["clean"] += _mins(c["started_at"], c["fin"])
            gap = _mins(prev_end, c["started_at"]) - sum(
                _overlap(prev_end, c["started_at"], b["started_at"],
                         b["ended_at"]) for b in breaks)
            if gap >= GAP_MIN and (s["activity"] in ("rooms", "") or
                                   prev_room):
                # the same room again after the gap: the clean was
                # interrupted (a pause inside one room, a check that
                # sent her back), it is not time lost between rooms
                p["gaps"].append({"date": s["date"], "from": prev_end,
                                  "to": c["started_at"], "minutes":
                                  round(gap), "after": prev_room,
                                  "before": c["number"],
                                  "interrupted": bool(prev_room) and
                                  prev_room == c["number"]})
            if c["fin"] > prev_end:
                prev_end, prev_room = c["fin"], c["number"]
    for p in out.values():
        prod = p["clean"] + p["other"]
        p["productive"] = round(prod)
        p["between"] = max(0, round(p["worked"] - prod))
        # too little timed work to judge: "no data" (None), not 0% --
        # with the shift cap in housekeeper_stats the share is real
        # for everyone who actually worked
        p["useful_pct"] = min(100, round(100.0 * prod / p["worked"])) \
            if p["worked"] >= 30 else None
        p["gaps"].sort(key=lambda g: -g["minutes"])
        p["gap_total"] = sum(g["minutes"] for g in p["gaps"]
                             if not g["interrupted"])
        p["interrupted"] = [g for g in p["gaps"] if g["interrupted"]]
        p["worked"] = round(p["worked"])
        p["breaks"] = round(p["breaks"])
    return out


def gap_alert_minutes(conn, hotel_id):
    r = conn.execute("SELECT gap_alert_minutes FROM hotels WHERE id=?",
                     (hotel_id,)).fetchone()
    try:
        return int(r["gap_alert_minutes"])
    except (TypeError, ValueError, IndexError):
        return DEFAULT_GAP_ALERT


def alert_long_pauses(conn):
    """Scheduler: a housekeeper on a rooms shift, not on a break, with no
    room in progress for longer than the hotel's limit -> her supervisors
    get one notification per pause."""
    sent = 0
    now = clock.iso()
    for s in conn.execute(
            "SELECT s.*, a.full_name, h.gap_alert_minutes AS lim FROM shifts "
            "s JOIN accounts a ON a.id=s.account_id JOIN hotels h ON "
            "h.id=s.hotel_id WHERE s.ended_at IS NULL AND s.source='app' AND "
            "s.activity='rooms' AND h.gap_alert_minutes>0").fetchall():
        if conn.execute("SELECT 1 FROM shift_breaks WHERE shift_id=? AND "
                        "ended_at IS NULL", (s["id"],)).fetchone():
            continue
        if conn.execute("SELECT 1 FROM cleaning_sessions WHERE cleaner_id=? "
                        "AND finished_at IS NULL", (s["account_id"],)
                        ).fetchone():
            continue
        last = conn.execute(
            "SELECT cs.finished_at, r.number FROM cleaning_sessions cs JOIN "
            "day_rooms dr ON dr.id=cs.day_room_id JOIN rooms r ON "
            "r.id=dr.room_id WHERE cs.cleaner_id=? AND cs.finished_at>=? "
            "ORDER BY cs.finished_at DESC LIMIT 1",
            (s["account_id"], s["started_at"])).fetchone()
        b = conn.execute("SELECT MAX(ended_at) FROM shift_breaks WHERE "
                         "shift_id=?", (s["id"],)).fetchone()[0]
        since = max(x for x in (s["started_at"], last["finished_at"]
                                if last else None, b) if x)
        if _mins(since, now) < s["lim"] or s["gap_notified_for"] == since:
            continue
        conn.execute("UPDATE shifts SET gap_notified_for=? WHERE id=?",
                     (since, s["id"]))
        text = "%s: no room for %d min (since %s%s)" % (
            s["full_name"], _mins(since, now), clock.local_hm(
                conn, s["hotel_id"], since),
            (", after room %s" % last["number"]) if last else "")
        enabled = services.hotel_enabled_roles(conn, s["hotel_id"])
        for sup in roles_mod.superior_chain("HOUSEKEEPER", enabled):
            people = conn.execute(
                "SELECT id FROM accounts WHERE hotel_id=? AND role=? AND "
                "active=1", (s["hotel_id"], sup)).fetchall()
            for p in people:
                services.notify(conn, s["hotel_id"], p["id"], text,
                                "/stats/housekeepers")
            if people:
                break
        sent += 1
    conn.commit()
    return sent


# ----------------------------------------------------------- operations

def _days(d_from, d_to):
    d, end = date.fromisoformat(d_from), date.fromisoformat(d_to)
    while d <= end:
        yield d.isoformat()
        d += timedelta(days=1)


def readiness(conn, hotel_id, d_from, d_to):
    h = conn.execute("SELECT checkin_time FROM hotels WHERE id=?",
                     (hotel_id,)).fetchone()
    checkin = h["checkin_time"] or "15:00"
    total = ready_in_time = 0
    turn = []
    from_guest = 0
    per_day = []
    for day in _days(d_from, d_to):
        limit = services._local_hm_to_utc(conn, hotel_id, day, checkin)
        n = ok = 0
        for r in conn.execute(
                "SELECT dr.*, rm.number FROM day_rooms dr JOIN rooms rm ON "
                "rm.id=dr.room_id WHERE dr.hotel_id=? AND dr.date=? AND "
                "dr.kind IN ('checkout', 'arrival')", (hotel_id, day)):
            n += 1
            ready = r["checked_at"] or (r["finished_at"] if r["status"] ==
                                        "done" else None)
            if ready and ready <= limit:
                ok += 1
            if ready:
                left = conn.execute(
                    "SELECT MIN(at) FROM day_log WHERE hotel_id=? AND date=? "
                    "AND room_number=? AND action='occupied_off'",
                    (hotel_id, day, r["number"])).fetchone()[0]
                start = left or conn.execute(
                    "SELECT MIN(started_at) FROM cleaning_sessions WHERE "
                    "day_room_id=?", (r["id"],)).fetchone()[0]
                if start and start < ready:
                    turn.append(_mins(start, ready))
                    from_guest += 1 if left else 0
        total += n
        ready_in_time += ok
        if n:
            per_day.append((day[5:], round(100.0 * ok / n)))
    return {"rooms": total, "ready_pct": round(100.0 * ready_in_time / total)
            if total else 0, "not_ready": total - ready_in_time,
            "checkin": checkin, "turn_avg": round(sum(turn) / len(turn))
            if turn else 0, "turn_n": len(turn), "turn_from_guest":
            from_guest, "per_day": per_day}


def quality(conn, hotel_id, d_from, d_to):
    checked = conn.execute(
        "SELECT COUNT(*) AS n, SUM(CASE WHEN returned_count=0 THEN 1 ELSE 0 "
        "END) AS first FROM day_rooms WHERE hotel_id=? AND date>=? AND "
        "date<=? AND (checked_by IS NOT NULL OR returned_count>0)",
        (hotel_id, d_from, d_to)).fetchone()
    start = services._local_hm_to_utc(conn, hotel_id, d_from, "00:00")
    end = services._local_hm_to_utc(conn, hotel_id, (date.fromisoformat(
        d_to) + timedelta(days=1)).isoformat(), "00:00")
    by_team = {}
    fix_hours = []
    for m in conn.execute(
            "SELECT m.*, a.role FROM remarks m LEFT JOIN accounts a ON "
            "a.id=m.assignee_id WHERE m.hotel_id=? AND m.created_at>=? AND "
            "m.created_at<?", (hotel_id, start, end)):
        key = m["team"] or (m["role"] or "")
        by_team[key] = by_team.get(key, 0) + 1
        if m["fixed_at"]:
            fix_hours.append(_mins(m["created_at"], m["fixed_at"]) / 60.0)
    repeat = conn.execute(
        "SELECT r.number, COUNT(*) AS n FROM (SELECT room_id FROM remarks "
        "WHERE hotel_id=? AND created_at>=? AND created_at<? AND room_id IS "
        "NOT NULL UNION ALL SELECT room_id FROM tickets WHERE hotel_id=? AND "
        "created_at>=? AND created_at<? AND room_id IS NOT NULL AND "
        "deleted_at='') x JOIN rooms r ON r.id=x.room_id GROUP BY r.id "
        "HAVING n>=2 ORDER BY n DESC LIMIT 10",
        (hotel_id, start, end, hotel_id, start, end)).fetchall()
    return {"checked": checked["n"] or 0, "first_pass_pct": round(
        100.0 * (checked["first"] or 0) / checked["n"]) if checked["n"]
        else 0, "remarks": sum(by_team.values()), "by_team": by_team,
        "fix_hours": round(sum(fix_hours) / len(fix_hours), 1)
        if fix_hours else 0, "repeat_rooms": [(r["number"], r["n"])
                                              for r in repeat]}


def repairs(conn, hotel_id, d_from, d_to):
    start = services._local_hm_to_utc(conn, hotel_id, d_from, "00:00")
    end = services._local_hm_to_utc(conn, hotel_id, (date.fromisoformat(
        d_to) + timedelta(days=1)).isoformat(), "00:00")
    techs = {}
    pm_n = pm_ok = 0
    for t in conn.execute(
            "SELECT t.*, a.full_name FROM tickets t LEFT JOIN accounts a ON "
            "a.id=COALESCE(t.assignee_id, t.closed_by) WHERE t.hotel_id=? AND "
            "t.closed_at>=? AND t.closed_at<? AND t.deleted_at=''",
            (hotel_id, start, end)):
        h = _mins(t["created_at"], t["closed_at"]) / 60.0
        k = techs.setdefault(t["full_name"] or "—", [0, 0.0])
        k[0] += 1
        k[1] += h
        if t["source"] == "pm":
            pm_n += 1
            pm_ok += 1 if h <= 72 else 0
    nights = sum(len(services.ooo_rooms_on(conn, hotel_id, d))
                 for d in _days(d_from, d_to))
    rate = conn.execute("SELECT avg_room_rate FROM hotels WHERE id=?",
                        (hotel_id,)).fetchone()["avg_room_rate"] or 0
    top = conn.execute(
        "SELECT r.number, COUNT(*) AS n FROM tickets t JOIN rooms r ON "
        "r.id=t.room_id WHERE t.hotel_id=? AND t.created_at>=? AND "
        "t.created_at<? AND t.deleted_at='' GROUP BY r.id ORDER BY n DESC "
        "LIMIT 10", (hotel_id, start, end)).fetchall()
    return {"techs": sorted(((n, c, round(h / c, 1)) for n, (c, h)
                             in techs.items()), key=lambda x: x[2]),
            "ooo_nights": nights, "rate": rate,
            "lost": round(nights * float(rate)), "top_rooms":
            [(r["number"], r["n"]) for r in top], "pm": pm_n,
            "pm_ok_pct": round(100.0 * pm_ok / pm_n) if pm_n else 0}


def people_money(conn, hotel_id, d_from, d_to):
    rows = stats.housekeeper_stats(conn, hotel_id, d_from, d_to)
    hours = sum(r["worked_minutes"] for r in rows) / 60.0
    cleans = sum(r["cleans"] for r in rows)
    rates = {a["id"]: a["hourly_rate"] or 0 for a in conn.execute(
        "SELECT id, hourly_rate FROM accounts WHERE hotel_id=?",
        (hotel_id,))}
    cost = sum(r["worked_minutes"] / 60.0 * rates.get(r["id"], 0)
               for r in rows)
    occupied = conn.execute(
        "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND date>=? AND "
        "date<=? AND status IN ('done', 'awaiting_check') AND kind IN "
        "('checkout', 'stayover', 'stayover_full')",
        (hotel_id, d_from, d_to)).fetchone()[0]
    late = []
    for s in conn.execute(
            "SELECT ss.date, ss.start_time, ss.account_id, a.full_name, "
            "(SELECT MIN(started_at) FROM shifts sh WHERE sh.account_id="
            "ss.account_id AND sh.date=ss.date) AS came FROM scheduled_shifts "
            "ss JOIN accounts a ON a.id=ss.account_id WHERE ss.hotel_id=? AND "
            "ss.date>=? AND ss.date<=?", (hotel_id, d_from, d_to)):
        if not s["came"]:
            continue
        planned = services._local_hm_to_utc(conn, hotel_id, s["date"],
                                            s["start_time"])
        m = _mins(planned, s["came"])
        if m > 10:
            late.append((s["full_name"], s["date"], round(m)))
    today = services.today(conn, hotel_id)
    dnd = conn.execute(
        "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND date>=? AND "
        "date<=? AND date<? AND dnd=1 AND status<>'done'",
        (hotel_id, d_from, d_to, today)).fetchone()[0]
    return {"hours": round(hours, 1), "cleans": cleans,
            "rooms_per_hour": round(cleans / hours, 2) if hours >= 1 else 0,
            "cost": round(cost), "occupied": occupied,
            "cost_per_room": round(cost / occupied, 2) if occupied and cost
            else 0, "overtime": round(sum(r["overtime_minutes"]
                                          for r in rows) / 60.0, 1),
            "late": sorted(late, key=lambda x: -x[2])[:15],
            "dnd_unserved": dnd}


def stock_use(conn, hotel_id, d_from, d_to):
    used = stock.use_per_item(conn, hotel_id, d_from, d_to)
    occupied = conn.execute(
        "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND date>=? AND "
        "date<=? AND status IN ('done', 'awaiting_check') AND kind IN "
        "('checkout', 'stayover', 'stayover_full')",
        (hotel_id, d_from, d_to)).fetchone()[0]
    low = conn.execute("SELECT COUNT(*) FROM supply_items WHERE hotel_id=? "
                       "AND active=1 AND stock<par_level",
                       (hotel_id,)).fetchone()[0]
    return {"occupied": occupied, "low": low, "items": [
        (name, unit, n, round(n / occupied, 2) if occupied else 0)
        for name, unit, n in used.values()][:15]}


def tomorrow(conn, hotel_id):
    day = (date.fromisoformat(services.today(conn, hotel_id))
           + timedelta(days=1)).isoformat()
    return staffing.forecast(conn, hotel_id, day)


def set_room_rate(conn, account, rate):
    services.require_cap(account, "settings.manage")
    try:
        rate = round(float(rate), 2)
    except (TypeError, ValueError):
        raise ValueError("the rate must be a number")
    if not 0 <= rate <= 100000:
        raise ValueError("bad rate")
    conn.execute("UPDATE hotels SET avg_room_rate=? WHERE id=?",
                 (rate, account["hotel_id"]))
    conn.commit()


def set_gap_alert(conn, account, minutes):
    services.require_cap(account, "settings.manage")
    try:
        minutes = int(minutes)
    except (TypeError, ValueError):
        raise ValueError("minutes must be a number")
    if not 0 <= minutes <= 240:
        raise ValueError("between 0 (off) and 240 minutes")
    conn.execute("UPDATE hotels SET gap_alert_minutes=? WHERE id=?",
                 (minutes, account["hotel_id"]))
    conn.commit()
