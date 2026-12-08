"""Timesheet and payroll -- General Manager only (payroll.view).

Shifts are recorded per person (start, end, unpaid break).  Pay for a
period = paid hours x the person's hourly rate.  Times are entered and
shown in the hotel's local time; stored in UTC.
"""
from datetime import datetime

from . import clock, services


def _local_to_utc(conn, hotel_id, day, hm):
    try:
        local = datetime.fromisoformat("%s %s" % (day, hm))
    except ValueError:
        raise ValueError("bad time: %s" % hm)
    return clock.iso(local.replace(tzinfo=clock.hotel_tz(conn, hotel_id)))


def add_shift(conn, account, person_id, day, start_hm, end_hm,
              break_minutes=0):
    services.require_cap(account, "payroll.view")
    person = services._row(conn, "accounts", person_id, account["hotel_id"])
    day = services._date(day)
    start = _local_to_utc(conn, account["hotel_id"], day, start_hm)
    end = _local_to_utc(conn, account["hotel_id"], day, end_hm) \
        if end_hm else None
    if end and end <= start:
        # A night shift ends the next day.
        from datetime import timedelta
        end = clock.iso(datetime.fromisoformat(end) + timedelta(days=1))
    brk = int(break_minutes or 0)
    if not 0 <= brk <= 240:
        raise ValueError("break must be 0-240 minutes")
    cur = conn.execute(
        "INSERT INTO shifts(hotel_id, account_id, date, started_at, "
        "ended_at, break_minutes, recorded_by) VALUES (?,?,?,?,?,?,?)",
        (account["hotel_id"], person["id"], day, start, end, brk,
         account["id"]))
    conn.commit()
    return cur.lastrowid


def delete_shift(conn, account, shift_id):
    services.require_cap(account, "payroll.view")
    row = services._row(conn, "shifts", shift_id, account["hotel_id"])
    conn.execute("DELETE FROM shifts WHERE id=?", (row["id"],))
    conn.commit()


def timesheet(conn, account, date_from, date_to):
    services.require_cap(account, "payroll.view")
    date_from, date_to = services._date(date_from), services._date(date_to)
    rows = conn.execute(
        "SELECT s.*, a.full_name, a.role, a.hourly_rate FROM shifts s JOIN "
        "accounts a ON a.id=s.account_id WHERE s.hotel_id=? AND s.date>=? "
        "AND s.date<=? ORDER BY a.full_name, s.date",
        (account["hotel_id"], date_from, date_to)).fetchall()
    people = {}
    lines = []
    for r in rows:
        minutes = clock.minutes_between(r["started_at"], r["ended_at"])
        paid = max(0.0, (minutes or 0) - r["break_minutes"])
        hours = round(paid / 60.0, 2)
        lines.append({"id": r["id"], "name": r["full_name"],
                      "date": r["date"],
                      "start": clock.local_hm(conn, account["hotel_id"],
                                              r["started_at"]),
                      "end": clock.local_hm(conn, account["hotel_id"],
                                            r["ended_at"]),
                      "break": r["break_minutes"], "hours": hours,
                      "open": r["ended_at"] is None})
        p = people.setdefault(r["account_id"], {
            "name": r["full_name"], "role": r["role"],
            "rate": r["hourly_rate"], "hours": 0.0, "shifts": 0})
        p["hours"] += hours
        p["shifts"] += 1
    for p in people.values():
        p["hours"] = round(p["hours"], 2)
        p["pay"] = round(p["hours"] * (p["rate"] or 0), 2)
    return lines, sorted(people.values(), key=lambda p: p["name"])
