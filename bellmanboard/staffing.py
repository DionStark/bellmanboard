"""How many housekeepers tomorrow, and who.

The system recommends; the GM approves.  Rooms for the day come from the
PMS when it already sent that day, otherwise from the last seven days
(marked as an estimate).  Work = standard minutes of every room to
clean; one housekeeper gives `productive_hours` of cleaning per shift.
Suggestions put first the people with the fewest hours this week --
housekeepers for rooms, and any other role (FOM included) the GM wants
to add to the shift."""
import json
from datetime import date, timedelta
from math import ceil

from . import clock, services
from .i18n import _


def _minutes_for_day(conn, hotel_id, day):
    rows = conn.execute(
        "SELECT dr.kind, r.building FROM day_rooms dr JOIN rooms r ON "
        "r.id=dr.room_id WHERE dr.hotel_id=? AND dr.date=? AND "
        "dr.kind<>'vacant_clean' AND r.out_of_order=0", (hotel_id, day)
    ).fetchall()
    return len(rows), sum(services.standard_minutes(conn, hotel_id,
                                                    r["kind"], r["building"])
                          for r in rows)


def forecast(conn, hotel_id, day):
    rooms, minutes = _minutes_for_day(conn, hotel_id, day)
    source = "pms"
    if not rooms:
        source = "estimate"
        d = date.fromisoformat(day)
        seen = []
        for i in range(1, 8):
            n, m = _minutes_for_day(conn, hotel_id,
                                    (d - timedelta(days=i)).isoformat())
            if n:
                seen.append((n, m))
        if seen:
            rooms = round(sum(n for n, _m in seen) / len(seen))
            minutes = sum(m for _n, m in seen) / len(seen)
    h = conn.execute("SELECT productive_hours, shift_hours FROM hotels "
                     "WHERE id=?", (hotel_id,)).fetchone()
    per_person = max(1.0, float(h["productive_hours"] or 7)) * 60
    return {"day": day, "rooms": rooms, "minutes": int(round(minutes)),
            "needed": int(ceil(minutes / per_person)) if minutes else 0,
            "source": source, "per_person_hours": h["productive_hours"],
            "shift_hours": h["shift_hours"]}


def week_hours_all(conn, hotel_id, today=None):
    today = today or clock.hotel_now(conn, hotel_id).date()
    monday = (today - timedelta(days=today.weekday())).isoformat()
    out = {}
    for s in conn.execute(
            "SELECT account_id, started_at, ended_at, break_minutes FROM "
            "shifts WHERE hotel_id=? AND date>=?", (hotel_id, monday)):
        mins = (clock.minutes_between(s["started_at"], s["ended_at"]
                                      or services._iso()) or 0) \
            - (s["break_minutes"] or 0)
        out[s["account_id"]] = out.get(s["account_id"], 0) + max(0, mins)
    return {k: round(v / 60.0, 1) for k, v in out.items()}


def candidates(conn, account, day):
    """(housekeepers, others): rows with id, name, role, hours this week,
    scheduled for `day`; each list sorted fewest hours first."""
    services.require_cap(account, "staffing.approve")
    hid = account["hotel_id"]
    hours = week_hours_all(conn, hid)
    planned = {r["account_id"]: r["start_time"] for r in conn.execute(
        "SELECT account_id, start_time FROM scheduled_shifts WHERE "
        "hotel_id=? AND date=?", (hid, day))}
    hk, others = [], []
    for p in conn.execute("SELECT id, full_name, role FROM accounts WHERE "
                          "hotel_id=? AND active=1 ORDER BY full_name",
                          (hid,)):
        row = {"id": p["id"], "name": p["full_name"], "role": p["role"],
               "hours": hours.get(p["id"], 0.0),
               "planned": planned.get(p["id"])}
        (hk if p["role"] == "HOUSEKEEPER" else others).append(row)
    hk.sort(key=lambda r: (r["hours"], r["name"]))
    others.sort(key=lambda r: (r["role"], r["hours"], r["name"]))
    return hk, others


def approve(conn, account, day, people, start_time):
    """The GM's decision for `day`: exactly these people are scheduled."""
    services.require_cap(account, "staffing.approve")
    services.require_hotel_account(account)
    hid = account["hotel_id"]
    day = services._date(day)
    st = (start_time or "08:00").strip()
    try:
        h, m = (int(x) for x in st.split(":"))
        assert 0 <= h < 24 and 0 <= m < 60
    except (ValueError, AssertionError):
        raise ValueError(_("bad time: %s") % st)
    before = {r["account_id"]: r["start_time"] for r in conn.execute(
        "SELECT account_id, start_time FROM scheduled_shifts WHERE "
        "hotel_id=? AND date=?", (hid, day))}
    ids = set()
    for pid in people:
        p = conn.execute("SELECT id FROM accounts WHERE id=? AND hotel_id=? "
                         "AND active=1", (int(pid), hid)).fetchone()
        if p is None:
            raise PermissionError("another hotel")
        ids.add(p["id"])
    conn.execute("DELETE FROM scheduled_shifts WHERE hotel_id=? AND date=?",
                 (hid, day))
    now = services._iso()
    for pid in sorted(ids):
        conn.execute("INSERT INTO scheduled_shifts(hotel_id, date, "
                     "account_id, start_time, created_by, created_at) VALUES "
                     "(?,?,?,?,?,?)", (hid, day, pid, "%02d:%02d" % (h, m),
                                       account["id"], now))
    services._log(conn, account, day, "staffing_approved", None,
                  details="%d people" % len(ids))
    when = "%02d:%02d" % (h, m)
    for pid in ids:
        if before.get(pid) == when:
            continue                       # nothing changed for this person
        text = (_("You are on shift on %s from %s.") % (day, when)
                if pid not in before else
                _("Your shift on %s now starts at %s.") % (day, when))
        services.notify(conn, hid, pid, text, "/hk",
                        mail_subject=_("BellmanBoard: your shift on %s")
                        % day)
    for pid in set(before) - ids:
        services.notify(conn, hid, pid,
                        _("Your shift on %s was cancelled.") % day, "/hk",
                        mail_subject=_("BellmanBoard: your shift on %s")
                        % day)
    conn.commit()
    return len(ids)


def my_next_shift(conn, account):
    """(date, start time) of the person's next approved shift, today
    included, or None."""
    today = clock.hotel_now(conn, account["hotel_id"]).date().isoformat()
    r = conn.execute("SELECT date, start_time FROM scheduled_shifts WHERE "
                     "account_id=? AND hotel_id=? AND date>=? ORDER BY date "
                     "LIMIT 1", (account["id"], account["hotel_id"],
                                 today)).fetchone()
    return (r["date"], r["start_time"]) if r else None


# ---------------------------------------------------------- day summary

def day_summary(conn, account, day):
    """Everything the GM wants to see at the end of a day, in one place."""
    services.require_cap(account, "reports.view")
    hid = account["hotel_id"]
    rows = conn.execute(
        "SELECT dr.*, r.number, a.full_name, a.color FROM day_rooms dr JOIN "
        "rooms r ON r.id=dr.room_id LEFT JOIN accounts a ON "
        "a.id=dr.assignee_id WHERE dr.hotel_id=? AND dr.date=?",
        (hid, day)).fetchall()
    work = [r for r in rows if r["kind"] != "vacant_clean"]
    done = [r for r in work if r["status"] == "done"]
    waiting_check = [r for r in work if r["status"] == "awaiting_check"]
    not_ready = [r for r in work if r["status"] in ("pending",
                                                    "in_progress")]
    refused = [r for r in work if r["dnd"] and r["status"] == "pending"
               and r["kind"] in ("stayover", "stayover_full")]
    per = {}
    for r in work:
        if r["status"] in ("done", "awaiting_check") and r["full_name"]:
            p = per.setdefault(r["full_name"], [0, r["color"]])
            p[0] += 1
    log = {e["action"]: e["n"] for e in conn.execute(
        "SELECT action, COUNT(*) AS n FROM day_log WHERE hotel_id=? AND "
        "date=? GROUP BY action", (hid, day))}
    auto = conn.execute(
        "SELECT a.full_name FROM shifts s JOIN accounts a ON "
        "a.id=s.account_id WHERE s.hotel_id=? AND s.date=? AND "
        "s.auto_closed=1", (hid, day)).fetchall()
    h = conn.execute("SELECT ot_daily_hours FROM hotels WHERE id=?",
                     (hid,)).fetchone()
    overtime = []
    for s in conn.execute(
            "SELECT a.full_name, s.started_at, s.ended_at, s.break_minutes "
            "FROM shifts s JOIN accounts a ON a.id=s.account_id WHERE "
            "s.hotel_id=? AND s.date=?", (hid, day)):
        mins = (clock.minutes_between(s["started_at"], s["ended_at"] or
                                      services._iso()) or 0) \
            - (s["break_minutes"] or 0)
        if h["ot_daily_hours"] and mins > h["ot_daily_hours"] * 60:
            overtime.append((s["full_name"], round(mins / 60.0, 1)))
    tickets_open = conn.execute(
        "SELECT COUNT(*) FROM tickets WHERE hotel_id=? AND deleted_at='' AND "
        "status<>'closed'", (hid,)).fetchone()[0]
    ooo_ids = services.ooo_rooms_on(conn, hid, day)
    total_rooms = conn.execute("SELECT COUNT(*) FROM rooms WHERE hotel_id=?",
                               (hid,)).fetchone()[0]
    ooo = sorted(conn.execute("SELECT number FROM rooms WHERE id=?", (i,))
                 .fetchone()[0] for i in ooo_ids)
    return {
        "ooo": ooo, "total_rooms": total_rooms,
        "in_service_pct": round(100.0 * (total_rooms - len(ooo))
                                / total_rooms) if total_rooms else None,
        "day": day, "rooms": len(work), "done": len(done),
        "waiting_check": [r["number"] for r in waiting_check],
        "not_ready": [r["number"] for r in not_ready],
        "refused": [r["number"] for r in refused],
        "guests_in": log.get("guests_in", 0),
        "returned": log.get("room_returned", 0),
        "checked": log.get("room_checked", 0),
        "tickets_closed": log.get("ticket_closed", 0),
        "tickets_open": tickets_open,
        "auto_closed": [a["full_name"] for a in auto],
        "overtime": overtime,
        "per_person": sorted(((n, c, col) for n, (c, col) in per.items()),
                             key=lambda x: -x[1]),
    }


# ------------------------------------------- end-of-day summary to GM

def _system_reader(conn, hotel_id):
    """Read-only identity for the scheduler to build a hotel's summary."""
    return {"id": None, "hotel_id": hotel_id, "role": "GM",
            "_caps": {"reports.view"}}


def deliver_day_report(conn, hotel_id, day, sender=None):
    """Make (or refresh) the hotel's summary for `day` and tell its GM(s):
    a notification under the bell, and an e-mail with the link.  One row
    per hotel and day; a second call updates it and counts the sending."""
    reader = sender if sender is not None else _system_reader(conn,
                                                               hotel_id)
    data = day_summary(conn, reader, day)
    now = services._iso()
    row = conn.execute("SELECT id FROM day_reports WHERE hotel_id=? AND "
                       "date=?", (hotel_id, day)).fetchone()
    payload = json.dumps(data)
    sid = sender["id"] if sender is not None else None
    if row:
        conn.execute("UPDATE day_reports SET data=?, sent_by=?, sent_at=?, "
                     "times_sent=times_sent+1 WHERE id=?",
                     (payload, sid, now, row["id"]))
    else:
        conn.execute("INSERT INTO day_reports(hotel_id, date, data, "
                     "created_at, sent_by, sent_at) VALUES (?,?,?,?,?,?)",
                     (hotel_id, day, payload, now, sid, now))
    who = sender["full_name"] if sender is not None else _("automatically")
    text = _("Daily summary for %s: %d of %d rooms ready, %d not ready, "
             "%d repairs open (%s).") % (
        day, data["done"], data["rooms"],
        len(data["not_ready"]) + len(data["waiting_check"]),
        data["tickets_open"], who)
    for gm in conn.execute("SELECT id FROM accounts WHERE hotel_id=? AND "
                           "role='GM' AND active=1", (hotel_id,)):
        if sender is not None and gm["id"] == sender["id"]:
            continue
        services.notify(conn, hotel_id, gm["id"], text,
                        "/reports/daily?date=%s" % day,
                        mail_subject=_("BellmanBoard: daily summary %s")
                        % day)
    conn.commit()
    return data


def run_day_reports(conn):
    """Scheduler: at each hotel's day_report_time make today's summary;
    catch up yesterday's if the server was off at that time."""
    from datetime import date as _date, timedelta as _td
    made = 0
    for h in conn.execute("SELECT id, day_report_time FROM hotels"):
        now = clock.hotel_now(conn, h["id"])
        today = now.date().isoformat()
        yesterday = (now.date() - _td(days=1)).isoformat()
        due = [yesterday]
        if now.strftime("%H:%M") >= (h["day_report_time"] or "23:30"):
            due.append(today)
        for day in due:
            if conn.execute("SELECT 1 FROM day_reports WHERE hotel_id=? AND "
                            "date=?", (h["id"], day)).fetchone():
                continue
            if not conn.execute("SELECT 1 FROM day_rooms WHERE hotel_id=? "
                                "AND date=? LIMIT 1", (h["id"], day)
                                ).fetchone():
                continue                     # no board that day: nothing
            deliver_day_report(conn, h["id"], day)
            made += 1
    _ = _date
    return made


def report_for_day(conn, account, day):
    """What the daily page and its xlsx show: the snapshot saved when the
    summary was sent for this hotel and day, else live figures.  Reading
    never writes; only deliver_day_report() (an explicit send) refreshes
    the snapshot."""
    row = conn.execute("SELECT data FROM day_reports WHERE hotel_id=? AND "
                       "date=?", (account["hotel_id"], day)).fetchone()
    if row is None or not row["data"]:
        return day_summary(conn, account, day)
    data = json.loads(row["data"])
    # JSON keeps pairs as lists; the page formats them as tuples
    data["overtime"] = [tuple(o) for o in data.get("overtime", [])]
    data["per_person"] = [tuple(p) for p in data.get("per_person", [])]
    return data


def day_report_row(conn, hotel_id, day):
    return conn.execute(
        "SELECT dr.*, a.full_name AS sender FROM day_reports dr LEFT JOIN "
        "accounts a ON a.id=dr.sent_by WHERE dr.hotel_id=? AND dr.date=?",
        (hotel_id, day)).fetchone()
