"""Automatic daily reports (owner, 10.12).

"Reports must be gathered by themselves from the data that piled up
during the day and sent up the hierarchy and to this group" -- every
hotel role except the housekeeper, on the phone and on the desktop.
A template the GM assigns to roles fills itself in the same cycle.

One mechanism, no second path:

- Six department reports (housekeeping, front office, maintenance,
  stock, inspections, night audit), built for a PERIOD -- a day is
  the ordinary case, a manual run may take up to 366 days.  Only real
  numbers: a state is the state at the END of the period, an average
  is over measured rows only and carries its n, no data is None or an
  honest empty report, never a ghost zero dressed as a fact.
- The cycle runs every minute (scheduler job `report_schedules`).
  A closed night audit builds its business date; without an audit the
  day matures at the hotel's fallback time the NEXT morning (06:00
  unless the hotel sets another).  An audit closed after the fallback
  rebuilds the same day in the same runs.  The last 31 days catch up
  a few cycles per tick; a normal day is built even when it is empty.
- The audience is computed, never hard-coded: the department's
  enabled participants, the reporting chains of the anchor and the
  participants in this hotel's own constructor, the enabled GM
  contour and the GM's vacation deputy.
- History backfills itself: up to 90 past days, never before the
  hotel existed, only days that hold data, in small chunks, without
  a notification per day and without an unread pile.

The GM's 23:30 daily summary (day_reports, /reports/daily) is a
different thing and is not touched or shown to the line roles.
"""
import json
from datetime import date as date_cls, timedelta

from . import clock, i18n, reports, services, stats, stock as stock_mod
from . import roles as roles_mod
from .i18n import _

# anchor = the role the department reports from; participants receive
# it themselves.  The chains above them come from the hotel's own
# reporting constructor (roles.superior_chain), so in the default
# pyramid the Rooms Division Manager is in every rooms chain already.
DEPARTMENTS = {
    "housekeeping": {
        "label": "Housekeeping", "title": "Housekeeping report",
        "anchor": "HKS", "participants": ("HKS", "EHK"),
        "detail_cap": "rooms.view"},
    "front_office": {
        "label": "Front office", "title": "Front office report",
        "anchor": "FOS", "participants": ("FOS", "GSS", "GSM", "FOM"),
        "detail_cap": "guest_requests.view"},
    "maintenance": {
        "label": "Maintenance", "title": "Maintenance report",
        "anchor": "MAINTENANCE", "participants": ("MAINTENANCE",),
        "detail_cap": "tickets.view"},
    "stock": {
        "label": "Stock", "title": "Stock report",
        "anchor": "STOREKEEPER", "participants": ("STOREKEEPER", "EHK"),
        "detail_cap": "supplies.view"},
    "inspections": {
        "label": "Inspections", "title": "Inspections report",
        "anchor": "CHECKER",
        "participants": ("CHECKER", "HKS", "EHK", "FOM"),
        "detail_cap": "inspections.view"},
    "night_audit": {
        "label": "Night audit", "title": "Night audit report",
        "anchor": "NIGHT_AUDITOR",
        "participants": ("NIGHT_AUDITOR", "FOS", "FOM"),
        "detail_cap": "nightaudit.view"},
}

STATUS_LABEL = {"pending": "Pending", "in_progress": "In progress",
                "awaiting_check": "Awaiting check", "done": "Ready"}
LIST_CAP = 1000
CATCHUP_DAYS = 31
CYCLES_PER_TICK = 7
BACKFILL_DAYS = 90
BACKFILL_PER_TICK = 10
PHOTOS_NOTE = "Photos are kept 7 days, so an older period has no " \
              "photo count."


def _d(text):
    return date_cls.fromisoformat(text)


def _window(conn, hotel_id, period_from, period_to):
    return (services._local_hm_to_utc(conn, hotel_id, period_from,
                                      "00:00"),
            services._local_hm_to_utc(
                conn, hotel_id,
                (_d(period_to) + timedelta(days=1)).isoformat(), "00:00"))


def _row(cells, owner=None, assignee=None):
    return {"cells": list(cells), "owner_id": owner,
            "assignee_id": assignee}


class _Ctx:
    """One department snapshot being built."""

    def __init__(self, conn, hotel_id, period_from, period_to):
        self.conn, self.hid = conn, hotel_id
        self.frm, self.to = period_from, period_to
        self.start, self.end = _window(conn, hotel_id, period_from,
                                       period_to)
        self.kpis, self.lists, self.notes = [], [], []
        self.people = {}
        self.names = {r["id"]: r["full_name"] for r in conn.execute(
            "SELECT id, full_name FROM accounts WHERE hotel_id=?",
            (hotel_id,))}

    def name(self, account_id):
        return self.names.get(account_id, "") if account_id else ""

    def q(self, sql, args=()):
        return self.conn.execute(sql, args).fetchall()

    def one(self, sql, args=()):
        row = self.conn.execute(sql, args).fetchone()
        return row[0] if row and row[0] is not None else 0

    def kpi(self, key, label, value, scope="dept", n=None):
        item = {"key": key, "label": label, "value": value,
                "scope": scope}
        if n is not None:
            item["n"] = n
        self.kpis.append(item)

    def lst(self, key, title, columns, rows, scope="detail"):
        self.lists.append({
            "key": key, "title": title, "scope": scope,
            "columns": list(columns), "total": len(rows),
            "truncated": len(rows) > LIST_CAP, "rows": rows[:LIST_CAP]})

    def note(self, text):
        if text not in self.notes:
            self.notes.append(text)

    def photos(self, phases):
        """Cleaning photos of the period, or None when the period
        reaches past the 7 days photos are kept -- a purged count
        shown as 0 would be a lie."""
        cutoff = clock.iso(clock.now_utc()
                           - timedelta(days=services.PHOTO_KEEP_DAYS))
        if self.start < cutoff:
            self.note(PHOTOS_NOTE)
            return None
        marks = ",".join("?" * len(phases))
        return self.one(
            "SELECT COUNT(*) FROM clean_photos p JOIN day_rooms dr ON "
            "dr.id=p.day_room_id WHERE p.hotel_id=? AND dr.date>=? AND "
            "dr.date<=? AND p.phase IN (%s)" % marks,
            (self.hid, self.frm, self.to) + tuple(phases))

    def snapshot(self, department, empty):
        return {"version": 1, "department": department,
                "from": self.frm, "to": self.to, "empty": bool(empty),
                "kpis": self.kpis, "lists": self.lists,
                "people": self.people, "notes": self.notes}


def _avg(values, digits=1):
    values = [v for v in values if v is not None]
    return (round(sum(values) / len(values), digits) if values else None,
            len(values))


def _people(ctx, columns, rows):
    """columns: [(label, scope)]; rows: [(account_id, cells)]."""
    ctx.people = {
        "columns": [{"label": label, "scope": scope}
                    for label, scope in columns],
        "rows": [{"id": pid, "name": ctx.name(pid), "cells": list(cells)}
                 for pid, cells in rows if pid]}


# ------------------------------------------------------------ departments

def _housekeeping(ctx):
    rooms = ctx.q(
        "SELECT dr.*, r.number FROM day_rooms dr JOIN rooms r ON "
        "r.id=dr.room_id WHERE dr.hotel_id=? AND dr.date>=? AND dr.date<=? "
        "ORDER BY dr.date, r.number", (ctx.hid, ctx.frm, ctx.to))
    work = [r for r in rooms if r["kind"] != "vacant_clean"]
    cleaned = [r for r in work
               if r["status"] in ("done", "awaiting_check")]
    dnd = [r for r in work if r["dnd"] and r["status"] == "pending"
           and r["kind"].startswith("stayover")]
    guests_in = ctx.one(
        "SELECT COUNT(*) FROM day_log WHERE hotel_id=? AND date>=? AND "
        "date<=? AND action='guests_in'", (ctx.hid, ctx.frm, ctx.to))
    laundry = ctx.conn.execute(
        "SELECT COUNT(*) AS n, COALESCE(SUM(loads),0) AS loads, "
        "COALESCE(SUM(minutes),0) AS minutes FROM laundry_records "
        "WHERE hotel_id=? AND date>=? AND date<=?",
        (ctx.hid, ctx.frm, ctx.to)).fetchone()
    areas = ctx.conn.execute(
        "SELECT COUNT(*) AS n, COALESCE(SUM(minutes),0) AS minutes FROM "
        "public_area_records WHERE hotel_id=? AND date>=? AND date<=? "
        "AND status='done'", (ctx.hid, ctx.frm, ctx.to)).fetchone()
    shifts = ctx.q(
        "SELECT s.account_id FROM shifts s JOIN accounts a ON "
        "a.id=s.account_id WHERE s.hotel_id=? AND s.date>=? AND s.date<=? "
        "AND a.role='HOUSEKEEPER'", (ctx.hid, ctx.frm, ctx.to))
    ctx.kpi("planned", "Rooms planned", len(work))
    ctx.kpi("cleaned", "Rooms cleaned", len(cleaned))
    ctx.kpi("ready", "Ready", sum(1 for r in work
                                  if r["status"] == "done"))
    ctx.kpi("awaiting_check", "Waiting for a check",
            sum(1 for r in work if r["status"] == "awaiting_check"))
    ctx.kpi("in_progress", "In progress",
            sum(1 for r in work if r["status"] == "in_progress"))
    ctx.kpi("pending", "Not touched",
            sum(1 for r in work if r["status"] == "pending"))
    ctx.kpi("vacant_clean", "Vacant clean", len(rooms) - len(work))
    ctx.kpi("dnd", "DND / service refused", len(dnd))
    ctx.kpi("guests_in", "Guests still in", guests_in)
    ctx.kpi("returned", "Rooms sent back",
            sum(r["returned_count"] or 0 for r in work))
    ctx.kpi("checked", "Checked and ready",
            sum(1 for r in work if r["status"] == "done"
                and r["checked_by"]))
    ctx.kpi("photos_before", "Photos before", ctx.photos(("before",)))
    ctx.kpi("photos_after", "Photos after", ctx.photos(("after",)))
    ctx.kpi("laundry_loads", "Laundry loads", laundry["loads"])
    ctx.kpi("public_areas", "Public areas done", areas["n"])
    ctx.kpi("hk_shifts", "Housekeeper shifts", len(shifts))
    cleans = stats.room_cleans(ctx.conn, ctx.hid, ctx.frm, ctx.to)
    timed = [c for c in cleans if c["timed"]]
    avg, n = _avg([c["minutes"] for c in timed])
    ctx.kpi("avg_clean_minutes", "Average clean, minutes", avg,
            "timers", n)
    ctx.kpi("within_standard_pct", "Within standard, %",
            round(100.0 * sum(1 for c in timed
                              if c["minutes"] <= c["standard"]) / n, 1)
            if n else None, "timers", n)
    ctx.kpi("laundry_minutes", "Laundry minutes", laundry["minutes"],
            "timers")
    ctx.kpi("public_area_minutes", "Public areas, minutes",
            areas["minutes"], "timers")
    by_kind = []
    for kind in ("checkout", "stayover", "stayover_full", "arrival"):
        rows = [r for r in work if r["kind"] == kind]
        if rows:
            by_kind.append(_row([
                services.KIND_LABEL.get(kind, kind), len(rows),
                sum(1 for r in rows
                    if r["status"] in ("done", "awaiting_check")),
                sum(1 for r in rows if r["status"] == "done")]))
    ctx.lst("by_kind", "By room type",
            ["Type", "Planned", "Cleaned", "Ready"], by_kind, "dept")
    people = {}
    for r in work:
        if r["assignee_id"]:
            p = people.setdefault(r["assignee_id"],
                                  {"planned": 0, "cleaned": 0, "ready": 0,
                                   "returned": 0, "shifts": 0})
            p["planned"] += 1
            p["cleaned"] += r["status"] in ("done", "awaiting_check")
            p["ready"] += r["status"] == "done"
            p["returned"] += r["returned_count"] or 0
    for s in shifts:
        people.setdefault(s["account_id"],
                          {"planned": 0, "cleaned": 0, "ready": 0,
                           "returned": 0, "shifts": 0})["shifts"] += 1
    mins = {}
    for c in timed:
        if c["assignee_id"]:
            mins.setdefault(c["assignee_id"], []).append(c["minutes"])
    _people(ctx, [("Planned", "dept"), ("Cleaned", "dept"),
                  ("Ready", "dept"), ("Sent back", "dept"),
                  ("Shifts", "dept"), ("Average clean, minutes", "timers")],
            [(pid, [p["planned"], p["cleaned"], p["ready"], p["returned"],
                    p["shifts"], _avg(mins.get(pid, []))[0]])
             for pid, p in sorted(people.items(),
                                  key=lambda kv: ctx.name(kv[0]))])
    cols = ["Date", "Room", "Type", "Status", "Assigned to"]
    ctx.lst("not_ready", "Not ready", cols, [
        _row([r["date"], r["number"],
              services.KIND_LABEL.get(r["kind"], r["kind"]),
              STATUS_LABEL.get(r["status"], r["status"]),
              ctx.name(r["assignee_id"])], assignee=r["assignee_id"])
        for r in work if r["status"] != "done"])
    ctx.lst("dnd_rooms", "DND rooms", cols, [
        _row([r["date"], r["number"],
              services.KIND_LABEL.get(r["kind"], r["kind"]),
              STATUS_LABEL.get(r["status"], r["status"]),
              ctx.name(r["assignee_id"])], assignee=r["assignee_id"])
        for r in dnd])
    ctx.lst("returned_rooms", "Rooms sent back",
            ["Date", "Room", "Times sent back", "Status", "Assigned to"],
            [_row([r["date"], r["number"], r["returned_count"],
                   STATUS_LABEL.get(r["status"], r["status"]),
                   ctx.name(r["assignee_id"])],
                  assignee=r["assignee_id"])
             for r in work if r["returned_count"]])
    return not (rooms or laundry["n"] or areas["n"] or shifts
                or guests_in)


def _front_office(ctx):
    from . import remarks as remarks_mod
    board = {r["kind"]: r["n"] for r in ctx.q(
        "SELECT kind, COUNT(*) AS n FROM day_rooms WHERE hotel_id=? AND "
        "date>=? AND date<=? GROUP BY kind", (ctx.hid, ctx.frm, ctx.to))}
    ctx.kpi("arrivals", "Arrivals on the board", board.get("arrival", 0))
    ctx.kpi("checkouts", "Check-outs on the board",
            board.get("checkout", 0))
    ctx.kpi("stayovers", "Stayovers on the board",
            board.get("stayover", 0) + board.get("stayover_full", 0))
    ctx.kpi("vacant", "Vacant clean on the board",
            board.get("vacant_clean", 0))
    ctx.note("The board is the day as it was loaded; real check-ins and "
             "check-outs are not recorded in BellmanBoard.")
    reqs = ctx.q(
        "SELECT g.*, r.number AS room FROM guest_requests g LEFT JOIN "
        "rooms r ON r.id=g.room_id WHERE g.hotel_id=? AND g.deleted_at='' "
        "AND g.created_at<? ORDER BY g.created_at", (ctx.hid, ctx.end))
    created = [g for g in reqs if ctx.start <= g["created_at"] < ctx.end]
    done = [g for g in reqs if g["done_at"]
            and ctx.start <= g["done_at"] < ctx.end]
    open_end = [g for g in reqs
                if not g["done_at"] or g["done_at"] >= ctx.end]
    ctx.kpi("requests_created", "Guest requests made", len(created))
    ctx.kpi("requests_done", "Guest requests done", len(done))
    ctx.kpi("requests_open", "Guest requests open at the end",
            len(open_end))
    ctx.kpi("requests_overdue", "Open past the deadline",
            sum(1 for g in open_end if g["due_at"]
                and g["due_at"] < ctx.end))
    ctx.kpi("requests_late", "Done late",
            sum(1 for g in done if g["due_at"]
                and g["done_at"] > g["due_at"]))
    ctx.kpi("requests_unassigned", "Open with nobody on it",
            sum(1 for g in open_end
                if not g["assignee_id"] and not g["team"]))
    teams = {}
    for g in created:
        teams.setdefault(g["team"] or "", [0, 0])[0] += 1
    for g in done:
        teams.setdefault(g["team"] or "", [0, 0])[1] += 1
    ctx.lst("requests_by_team", "Guest requests by team",
            ["Team", "Made", "Done"],
            [_row([remarks_mod.TEAMS.get(k, ("One person",))[0]
                   if k else "One person", v[0], v[1]])
             for k, v in sorted(teams.items())], "dept")
    incidents = ctx.q(
        "SELECT i.*, r.number AS room FROM incidents i LEFT JOIN rooms r "
        "ON r.id=i.room_id WHERE i.hotel_id=? AND i.occurred_at>=? AND "
        "i.occurred_at<? ORDER BY i.occurred_at",
        (ctx.hid, ctx.start, ctx.end))
    ctx.kpi("incidents", "Incidents", len(incidents))
    for sev in ("high", "medium", "low"):
        ctx.kpi("incidents_" + sev, "Incidents, %s" % sev,
                sum(1 for i in incidents if i["severity"] == sev))
    lost = ctx.one(
        "SELECT COUNT(*) FROM lost_found WHERE hotel_id=? AND "
        "created_at>=? AND created_at<?", (ctx.hid, ctx.start, ctx.end))
    ctx.kpi("lost_found", "Lost & found handed in", lost)
    rounds = ctx.q(
        "SELECT results FROM round_runs WHERE hotel_id=? AND "
        "performed_at>=? AND performed_at<?",
        (ctx.hid, ctx.start, ctx.end))
    problems = 0
    for r in rounds:
        try:
            problems += sum(1 for v in json.loads(r["results"]).values()
                            if v == "issue")
        except (ValueError, AttributeError):
            pass
    ctx.kpi("rounds", "Rounds done", len(rounds))
    ctx.kpi("round_problems", "Problems found on rounds", problems)
    ctx.lst("open_requests", "Guest requests open at the end",
            ["Room", "Request", "Team", "Assigned to"],
            [_row([g["room"] or "", g["text"],
                   remarks_mod.TEAMS.get(g["team"], ("",))[0]
                   if g["team"] else "", ctx.name(g["assignee_id"])],
                  owner=g["created_by"], assignee=g["assignee_id"])
             for g in open_end])
    ctx.lst("incident_list", "Incidents",
            ["Room", "Severity", "Category", "What happened", "Status"],
            [_row([i["room"] or i["location"], i["severity"].title(),
                   i["category"], i["description"],
                   i["status"].title()], owner=i["reported_by"])
             for i in incidents])
    return not (board or created or done or open_end or incidents
                or lost or rounds)


def _maintenance(ctx):
    tickets = ctx.q(
        "SELECT t.*, r.number AS room FROM tickets t LEFT JOIN rooms r "
        "ON r.id=t.room_id WHERE t.hotel_id=? AND t.deleted_at='' AND "
        "t.created_at<? ORDER BY t.created_at", (ctx.hid, ctx.end))
    opened = [t for t in tickets
              if ctx.start <= t["created_at"] < ctx.end]
    closed = [t for t in tickets if t["closed_at"]
              and ctx.start <= t["closed_at"] < ctx.end]
    open_end = [t for t in tickets
                if not t["closed_at"] or t["closed_at"] >= ctx.end]
    ctx.kpi("opened", "Repair tickets opened", len(opened))
    ctx.kpi("closed", "Repair tickets closed", len(closed))
    ctx.kpi("open_end", "Repair tickets open at the end", len(open_end))
    ctx.kpi("in_progress", "In progress at the end",
            sum(1 for t in open_end if t["started_at"]
                and t["started_at"] < ctx.end))
    ctx.kpi("unassigned", "Open with nobody on it",
            sum(1 for t in open_end if not t["assignee_id"]))
    ctx.kpi("pm_opened", "Planned maintenance opened",
            sum(1 for t in opened if t["source"] == "pm"))
    ctx.kpi("pm_open", "Planned maintenance open at the end",
            sum(1 for t in open_end if t["source"] == "pm"))
    ctx.kpi("deferred", "Deferred at the end",
            sum(1 for t in open_end if t["triage"] == "deferred"))
    ctx.kpi("urgent", "Urgent at the end",
            sum(1 for t in open_end if t["urgency"] == "urgent"
                or t["triage"] == "urgent"))
    ctx.kpi("ooo_tickets", "Out-of-order tickets at the end",
            sum(1 for t in open_end if t["triage"] == "ooo"))
    ooo = ctx.q(
        "SELECT p.*, r.number FROM room_ooo_periods p JOIN rooms r ON "
        "r.id=p.room_id WHERE p.hotel_id=? AND p.started_at<? AND "
        "(p.ended_at IS NULL OR p.ended_at>?) ORDER BY r.number",
        (ctx.hid, ctx.end, ctx.start))
    ooo_end = [p for p in ooo
               if not p["ended_at"] or p["ended_at"] >= ctx.end]
    ctx.kpi("ooo_rooms", "Rooms out of sale in the period",
            len({p["room_id"] for p in ooo}))
    ctx.kpi("ooo_rooms_end", "Rooms out of sale at the end",
            len({p["room_id"] for p in ooo_end}))
    taken = [clock.minutes_between(t["created_at"], t["taken_at"]) / 60.0
             for t in tickets if t["taken_at"]
             and ctx.start <= t["taken_at"] < ctx.end
             and clock.minutes_between(t["created_at"], t["taken_at"])
             is not None]
    avg, n = _avg(taken)
    ctx.kpi("avg_take_hours", "Average time to take, hours", avg,
            "timers", n)
    fix = [clock.minutes_between(t["created_at"], t["closed_at"]) / 60.0
           for t in closed
           if clock.minutes_between(t["created_at"], t["closed_at"])
           is not None]
    avg, n = _avg(fix)
    ctx.kpi("avg_close_hours", "Average time to close, hours", avg,
            "timers", n)
    people = {}
    for t in closed:
        pid = t["assignee_id"] or t["closed_by"]
        if pid:
            p = people.setdefault(pid, {"closed": 0, "open": 0,
                                        "hours": []})
            p["closed"] += 1
            mins = clock.minutes_between(t["created_at"], t["closed_at"])
            if mins is not None:
                p["hours"].append(mins / 60.0)
    for t in open_end:
        if t["assignee_id"]:
            people.setdefault(t["assignee_id"],
                              {"closed": 0, "open": 0,
                               "hours": []})["open"] += 1
    _people(ctx, [("Closed", "dept"), ("Open at the end", "dept"),
                  ("Average time to close, hours", "timers")],
            [(pid, [p["closed"], p["open"], _avg(p["hours"])[0]])
             for pid, p in sorted(people.items(),
                                  key=lambda kv: ctx.name(kv[0]))])
    cols = ["Room", "Ticket", "Urgency", "Triage", "Assigned to",
            "Opened"]
    ctx.lst("open_tickets", "Repair tickets open at the end", cols, [
        _row([t["room"] or "", t["title"], t["urgency"].title(),
              t["triage"] or "", ctx.name(t["assignee_id"]),
              t["created_at"][:10]], assignee=t["assignee_id"])
        for t in open_end])
    ctx.lst("closed_tickets", "Repair tickets closed", cols, [
        _row([t["room"] or "", t["title"], t["urgency"].title(),
              t["triage"] or "", ctx.name(t["assignee_id"]
                                         or t["closed_by"]),
              t["created_at"][:10]],
             assignee=t["assignee_id"] or t["closed_by"])
        for t in closed])
    ctx.lst("ooo_list", "Rooms out of sale at the end", ["Room"],
            [_row([p["number"]]) for p in ooo_end])
    return not (opened or closed or open_end or ooo)


def _stock(ctx):
    moves = ctx.q(
        "SELECT reason, COUNT(*) AS n, COUNT(DISTINCT item_id) AS items "
        "FROM supply_movements WHERE hotel_id=? AND at>=? AND at<? "
        "GROUP BY reason ORDER BY reason", (ctx.hid, ctx.start, ctx.end))
    ctx.kpi("movements", "Stock movements", sum(m["n"] for m in moves))
    ctx.lst("movements_by_reason", "Movements by reason",
            ["Reason", "Movements", "Items"],
            [_row([m["reason"], m["n"], m["items"]]) for m in moves],
            "dept")
    ctx.note("Quantities of different units are never added together; "
             "movements are counted as lines and items.")
    used = stock_mod.use_per_item(ctx.conn, ctx.hid, ctx.frm, ctx.to)
    ctx.lst("used", "Used in the period", ["Item", "Used", "Unit"],
            [_row([name, qty, unit])
             for name, unit, qty in sorted(used.values())])
    # below par AT THE END of the period: today's stock with every
    # later movement taken back off
    below = []
    for i in ctx.q("SELECT * FROM supply_items WHERE hotel_id=? AND "
                   "active=1 ORDER BY name", (ctx.hid,)):
        later = ctx.one(
            "SELECT COALESCE(SUM(delta),0) FROM supply_movements WHERE "
            "item_id=? AND at>=?", (i["id"], ctx.end))
        then = i["stock"] - later
        if i["par_level"] and then < i["par_level"]:
            below.append((i, then))
    ctx.kpi("below_par", "Items below par at the end", len(below))
    ctx.note("Below par at the end is counted back from today's stock "
             "through the movements; an item created or re-parred "
             "later is seen with today's par level.")
    ctx.lst("below_par_list", "Below par at the end",
            ["Item", "In stock then", "Par level", "Unit"],
            [_row([i["name"], then, i["par_level"], i["unit"]])
             for i, then in below])
    orders = ctx.q("SELECT * FROM supply_orders WHERE hotel_id=? AND "
                   "created_at<?", (ctx.hid, ctx.end))
    ctx.kpi("orders_created", "Orders made",
            sum(1 for o in orders
                if ctx.start <= o["created_at"] < ctx.end))
    ctx.kpi("orders_sent", "Orders sent",
            sum(1 for o in orders if o["sent_at"]
                and ctx.start <= o["sent_at"] < ctx.end))
    ctx.kpi("orders_received", "Orders received",
            sum(1 for o in orders if o["received_at"]
                and ctx.start <= o["received_at"] < ctx.end))
    ctx.kpi("orders_open", "Orders open at the end",
            sum(1 for o in orders if o["status"] != "cancelled"
                and (not o["received_at"]
                     or o["received_at"] >= ctx.end)))
    reqs = ctx.q("SELECT * FROM supply_requests WHERE hotel_id=? AND "
                 "created_at<?", (ctx.hid, ctx.end))
    ctx.kpi("floor_requests", "Floor requests made",
            sum(1 for r in reqs
                if ctx.start <= r["created_at"] < ctx.end))
    ctx.kpi("floor_requests_done", "Floor requests done",
            sum(1 for r in reqs if r["done_at"]
                and ctx.start <= r["done_at"] < ctx.end))
    ctx.kpi("floor_requests_open", "Floor requests open at the end",
            sum(1 for r in reqs
                if not r["done_at"] or r["done_at"] >= ctx.end))
    counts = ctx.q(
        "SELECT * FROM stock_counts WHERE hotel_id=? AND closed_at>=? "
        "AND closed_at<?", (ctx.hid, ctx.start, ctx.end))
    ctx.kpi("stock_counts", "Stock counts closed", len(counts))
    ctx.kpi("count_differences", "Count differences booked",
            ctx.one("SELECT COUNT(*) FROM supply_movements WHERE "
                    "hotel_id=? AND reason='count' AND at>=? AND at<?",
                    (ctx.hid, ctx.start, ctx.end)))
    return not (moves or orders or reqs or counts or below)


def _inspections(ctx):
    rooms = ctx.q(
        "SELECT dr.*, r.number FROM day_rooms dr JOIN rooms r ON "
        "r.id=dr.room_id WHERE dr.hotel_id=? AND dr.date>=? AND dr.date<=? "
        "ORDER BY dr.date, r.number", (ctx.hid, ctx.frm, ctx.to))
    required = [r for r in rooms if r["inspect_required"]]
    waiting = [r for r in rooms if r["status"] == "awaiting_check"]
    log = ctx.q(
        "SELECT actor_id, action, COUNT(*) AS n FROM day_log WHERE "
        "hotel_id=? AND date>=? AND date<=? AND action IN "
        "('room_checked', 'room_returned') GROUP BY actor_id, action",
        (ctx.hid, ctx.frm, ctx.to))
    passed = sum(r["n"] for r in log if r["action"] == "room_checked")
    returned = sum(r["n"] for r in log if r["action"] == "room_returned")
    # the same definition as insights.quality: a room counts as
    # checked when somebody checked it or sent it back; first time =
    # never sent back
    checked = [r for r in rooms
               if r["checked_by"] or r["returned_count"]]
    first = sum(1 for r in checked if not r["returned_count"])
    ctx.kpi("inspect_required", "Rooms picked for a check", len(required))
    ctx.kpi("awaiting", "Waiting for a check", len(waiting))
    ctx.kpi("passed", "Checks passed", passed)
    ctx.kpi("returned", "Rooms sent back", returned)
    ctx.kpi("checked_rooms", "Rooms checked", len(checked))
    ctx.kpi("first_pass_pct", "Passed first time, %",
            round(100.0 * first / len(checked), 1) if checked else None,
            "dept", len(checked))
    spots = ctx.q(
        "SELECT s.*, r.number AS room FROM spot_check_tasks s LEFT JOIN "
        "rooms r ON r.id=s.room_id WHERE s.hotel_id=? AND s.date>=? AND "
        "s.date<=? ORDER BY s.date, s.trigger_at",
        (ctx.hid, ctx.frm, ctx.to))
    for state, label in (("done", "Spot checks done"),
                         ("missed", "Spot checks missed"),
                         ("pending", "Spot checks still open")):
        ctx.kpi("spot_" + state, label,
                sum(1 for s in spots if s["status"] == state))
    ctx.kpi("photos_inspection", "Inspection photos",
            ctx.photos(("inspection",)))
    people = {}
    for r in log:
        p = people.setdefault(r["actor_id"],
                              {"passed": 0, "returned": 0, "spots": 0})
        p["passed" if r["action"] == "room_checked"
          else "returned"] += r["n"]
    for s in spots:
        if s["status"] == "done" and s["completed_by"]:
            people.setdefault(s["completed_by"],
                              {"passed": 0, "returned": 0,
                               "spots": 0})["spots"] += 1
    _people(ctx, [("Checks passed", "dept"), ("Rooms sent back", "dept"),
                  ("Spot checks done", "dept")],
            [(pid, [p["passed"], p["returned"], p["spots"]])
             for pid, p in sorted(people.items(),
                                  key=lambda kv: ctx.name(kv[0]))])
    ctx.lst("waiting_rooms", "Waiting for a check",
            ["Date", "Room", "Type", "Assigned to"],
            [_row([r["date"], r["number"],
                   services.KIND_LABEL.get(r["kind"], r["kind"]),
                   ctx.name(r["assignee_id"])],
                  assignee=r["assignee_id"]) for r in waiting])
    ctx.lst("missed_spots", "Spot checks missed", ["Date", "Room"],
            [_row([s["date"], s["room"] or ""],
                  assignee=s["assignee_id"])
             for s in spots if s["status"] == "missed"])
    return not (required or waiting or log or spots or checked)


def _night_audit(ctx):
    days = (_d(ctx.to) - _d(ctx.frm)).days + 1
    audits = ctx.q(
        "SELECT * FROM night_audits WHERE hotel_id=? AND "
        "business_date>=? AND business_date<=? ORDER BY business_date",
        (ctx.hid, ctx.frm, ctx.to))
    # read directly, never nightaudit.items(): that seeds the default
    # checklist and commits, which a builder inside a transaction must
    # not do
    active = ctx.q("SELECT * FROM night_audit_items WHERE hotel_id=? AND "
                   "active=1 ORDER BY position, id", (ctx.hid,))
    items = {r["id"]: r["name"] for r in ctx.q(
        "SELECT id, name FROM night_audit_items WHERE hotel_id=?",
        (ctx.hid,))}
    closed = [a for a in audits if a["closed_at"]]
    ctx.kpi("days", "Days in the period", days)
    ctx.kpi("closed", "Audits closed", len(closed))
    ctx.kpi("started", "Audits started, not closed",
            len(audits) - len(closed))
    ctx.kpi("not_started", "Audits not started", days - len(audits))
    totals = {"done": 0, "issue": 0, "skipped": 0}
    unmarked, problems, skipped, lines = 0, [], [], []
    for a in audits:
        marks = ctx.q("SELECT * FROM night_audit_marks WHERE audit_id=?",
                      (a["id"],))
        for m in marks:
            totals[m["state"]] = totals.get(m["state"], 0) + 1
            if m["state"] == "issue":
                problems.append(_row(
                    [a["business_date"], items.get(m["item_id"], ""),
                     m["note"], ctx.name(m["marked_by"])],
                    owner=m["marked_by"]))
            elif m["state"] == "skipped":
                skipped.append(_row(
                    [a["business_date"], items.get(m["item_id"], ""),
                     m["note"]], owner=m["marked_by"]))
        if not a["closed_at"]:
            # a closed audit is read by its marks only: a point added
            # to the checklist later was never "left unmarked" that
            # night
            done_ids = {m["item_id"] for m in marks}
            unmarked += sum(1 for i in active if i["id"] not in done_ids)
        lines.append(_row(
            [a["business_date"],
             "Closed" if a["closed_at"] else "Started",
             ctx.name(a["started_by"]), ctx.name(a["closed_by"]),
             a["note"]], owner=a["closed_by"] or a["started_by"]))
    ctx.kpi("points_done", "Points done", totals["done"])
    ctx.kpi("points_issue", "Problems", totals["issue"])
    ctx.kpi("points_skipped", "Points not needed", totals["skipped"])
    ctx.kpi("points_unmarked", "Points left unmarked", unmarked)
    ctx.lst("audits", "Audits",
            ["Date", "Status", "Started by", "Closed by",
             "Night auditor's note"], lines)
    ctx.lst("problems", "Problems", ["Date", "Point", "Note", "Who"],
            problems)
    ctx.lst("skipped", "Not needed tonight", ["Date", "Point", "Note"],
            skipped)
    return not audits


BUILDERS = {"housekeeping": _housekeeping, "front_office": _front_office,
            "maintenance": _maintenance, "stock": _stock,
            "inspections": _inspections, "night_audit": _night_audit}


def build_snapshot(conn, hotel_id, department, period_from, period_to):
    ctx = _Ctx(conn, hotel_id, period_from, period_to)
    empty = BUILDERS[department](ctx)
    return ctx.snapshot(department, empty)


def department_audience(conn, hotel_id, department):
    dept = DEPARTMENTS[department]
    return reports.audience_roles(conn, hotel_id, dept["participants"],
                                  dept["anchor"])


# ------------------------------------------------------------- the cycle

def _template_slots(tpl, assigned, day, trigger, created_local):
    """(slot_key, from, to) this template owes the cycle of `day`: a
    daily run when roles are assigned or the schedule says daily,
    PLUS its weekly run on a Sunday and its monthly run on the last
    day of the month."""
    d = _d(day)
    out = []
    if assigned or tpl["schedule"] == "daily":
        out.append(("tpl:daily:%d:%s" % (tpl["id"], day), day, day))
    if tpl["schedule"] == "weekly" and d.weekday() == 6:
        monday = d - timedelta(days=6)
        out.append(("tpl:weekly:%d:%s" % (tpl["id"], monday.isoformat()),
                    monday.isoformat(), day))
    if tpl["schedule"] == "monthly" and \
            (d + timedelta(days=1)).month != d.month:
        out.append(("tpl:monthly:%d:%s" % (tpl["id"], day[:7]),
                    day[:8] + "01", day))
    if trigger == "backfill":
        out = [s for s in out if s[1] >= created_local]
    return out


def _old_slot_key(slot_key, period_from, period_to):
    kind = slot_key.split(":")[1]
    if kind == "daily":
        return (_d(period_to) + timedelta(days=1)).isoformat()
    if kind == "weekly":
        return "w" + (_d(period_from) + timedelta(days=7)).isoformat()
    return "m" + (_d(period_to) + timedelta(days=1)).isoformat()


def _template_run(conn, hotel_id, tpl, slot, period_from, period_to,
                  trigger, storage_dir):
    """One automatic template run: filled as the system
    (generated_by NULL, so a deactivated creator stops nothing),
    delivered to the assigned roles, everybody above them and the GM
    contour.  Returns (run_id, roles, added)."""
    existing = conn.execute(
        "SELECT id, stored_name FROM report_runs WHERE hotel_id=? AND "
        "slot_key=?", (hotel_id, slot)).fetchone()
    if existing is None and \
            tpl["schedule_slot"] == _old_slot_key(slot, period_from,
                                                  period_to):
        # the old scheduler already made this period's run: adopt it
        # into the slot instead of building a duplicate beside it
        old = conn.execute(
            "SELECT id, stored_name FROM report_runs WHERE hotel_id=? "
            "AND template_id=? AND period_from=? AND period_to=? AND "
            "slot_key='' ORDER BY id DESC LIMIT 1",
            (hotel_id, tpl["id"], period_from, period_to)).fetchone()
        if old:
            conn.execute("UPDATE report_runs SET slot_key=? WHERE id=?",
                         (slot, old["id"]))
            existing = old
    data = reports.template_snapshot(conn, hotel_id, tpl, period_from,
                                     period_to)
    stored = reports.write_template_file(
        conn, hotel_id, tpl, period_from, period_to, data, storage_dir,
        stored_name=existing["stored_name"] if existing else "",
        made_by="Generated by BellmanBoard, %s UTC"
                % clock.iso()[:16].replace("T", " "))
    run_id, _created = reports.upsert_run(
        conn, hotel_id, slot, kind="template", period_from=period_from,
        period_to=period_to, data=data, title=tpl["name"],
        trigger=trigger, template_id=tpl["id"], generated_by=None,
        stored_name=stored)
    assigned = reports.template_roles(conn, tpl["id"])
    roles = reports.audience_roles(conn, hotel_id, assigned)
    added = reports.deliver_run(conn, hotel_id, run_id, roles)
    return run_id, roles, added


def _digest(conn, hotel_id, day, entries, mode):
    """One notification per person per cycle, in the person's own
    language, through services.notify (bell + push, no mail).  A
    rebuild that adds no role does not disturb anybody; the audit
    landing after the fallback sends one 'updated' digest."""
    if mode is None:
        return 0
    per_role = {}
    for run_id, title, standard, roles, added in entries:
        tell = roles if mode in ("new", "updated") else added
        for role in tell:
            per_role.setdefault(role, []).append((run_id, title,
                                                  standard))
    if not per_role:
        return 0
    sent = 0
    for person in conn.execute(
            "SELECT id, role, lang FROM accounts WHERE hotel_id=? AND "
            "active=1", (hotel_id,)):
        mine = per_role.get(person["role"])
        if not mine:
            continue
        lang = person["lang"] or "en"
        titles = ", ".join(i18n.t(lang, t) if standard else t
                           for _id, t, standard in mine)
        text = i18n.t(lang, "Reports for %s were updated: %s"
                      if mode == "updated"
                      else "Reports for %s are ready: %s") % (day, titles)
        services.notify(conn, hotel_id, person["id"], text,
                        "/m/reports?date=%s" % day)
        sent += 1
    for role, mine in per_role.items():
        for run_id, _t, _s in mine:
            conn.execute(
                "UPDATE report_deliveries SET notified_at=? WHERE "
                "run_id=? AND to_role=?", (clock.iso(), run_id, role))
    return sent


def build_day(conn, hotel_id, day, storage_dir, trigger="fallback",
              audit_id=None, notify=True):
    """One whole cycle for one hotel day, one transaction: the six
    department reports, every template the day owes, the report_days
    line and the digest.  An error rolls the lot back; the slots make
    the next tick's retry safe."""
    day = services._date(day)
    if day < clock.hotel_today(conn, hotel_id):
        # a past day's unfinished spot checks are missed before they
        # are reported (this commits, so it goes before the cycle)
        services.close_day_spot_checks(conn, hotel_id, day)
    existed = conn.execute(
        "SELECT status FROM report_days WHERE hotel_id=? AND date=?",
        (hotel_id, day)).fetchone()
    built_before = bool(existed and existed["status"] == "built")
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    try:
        entries = []
        for key, dept in DEPARTMENTS.items():
            data = build_snapshot(conn, hotel_id, key, day, day)
            run_id, _c = reports.upsert_run(
                conn, hotel_id, "std:daily:%s:%s" % (key, day),
                kind="standard", period_from=day, period_to=day,
                data=data, title=dept["title"], department=key,
                author_role=dept["anchor"], trigger=trigger)
            roles = department_audience(conn, hotel_id, key)
            added = reports.deliver_run(conn, hotel_id, run_id, roles)
            entries.append((run_id, dept["label"], True, roles, added))
        if storage_dir:
            for tpl in conn.execute(
                    "SELECT * FROM report_templates WHERE hotel_id=? AND "
                    "active=1 AND deleted_at='' ORDER BY id",
                    (hotel_id,)).fetchall():
                assigned = reports.template_roles(conn, tpl["id"])
                if not assigned and not tpl["schedule"]:
                    continue
                created = clock.to_local(conn, hotel_id,
                                         tpl["created_at"])
                created_local = created.date().isoformat() \
                    if created else day
                for slot, frm, to in _template_slots(
                        tpl, assigned, day, trigger, created_local):
                    run_id, roles, added = _template_run(
                        conn, hotel_id, tpl, slot, frm, to, trigger,
                        storage_dir)
                    entries.append((run_id, tpl["name"], False, roles,
                                    added))
        conn.execute(
            "INSERT INTO report_days(hotel_id, date, status, trigger, "
            "audit_id, built_at) VALUES (?,?, 'built', ?, ?, ?) "
            "ON CONFLICT(hotel_id, date) DO UPDATE SET status='built', "
            "trigger=excluded.trigger, audit_id=COALESCE("
            "excluded.audit_id, report_days.audit_id), "
            "built_at=excluded.built_at, revision=revision+1",
            (hotel_id, day, trigger, audit_id, clock.iso()))
        if not notify or trigger == "backfill":
            mode = None
        elif not built_before:
            mode = "new"
        elif trigger == "night_audit":
            mode = "updated"
        else:
            mode = "new_roles"
        _digest(conn, hotel_id, day, entries, mode)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return True


def day_has_data(conn, hotel_id, day):
    """Did anything happen in the hotel that day?  The stock catalogue
    by itself is not data."""
    start, end = _window(conn, hotel_id, day, day)
    by_date = (("day_rooms", "date"), ("day_log", "date"),
               ("night_audits", "business_date"),
               ("spot_check_tasks", "date"), ("laundry_records", "date"),
               ("public_area_records", "date"), ("shifts", "date"))
    for table, col in by_date:
        if conn.execute("SELECT 1 FROM %s WHERE hotel_id=? AND %s=? "
                        "LIMIT 1" % (table, col),
                        (hotel_id, day)).fetchone():
            return True
    by_window = (
        ("tickets", ("created_at", "closed_at")),
        ("guest_requests", ("created_at", "done_at")),
        ("supply_movements", ("at",)),
        ("supply_orders", ("created_at", "sent_at", "received_at")),
        ("supply_requests", ("created_at", "done_at")),
        ("incidents", ("occurred_at",)),
        ("lost_found", ("created_at",)),
        ("round_runs", ("performed_at",)),
        ("stock_counts", ("started_at", "closed_at")),
        ("room_ooo_periods", ("started_at", "ended_at")))
    for table, cols in by_window:
        where = " OR ".join("(%s>=? AND %s<?)" % (c, c) for c in cols)
        args = [hotel_id]
        for _c in cols:
            args += [start, end]
        if conn.execute("SELECT 1 FROM %s WHERE hotel_id=? AND (%s) "
                        "LIMIT 1" % (table, where), args).fetchone():
            return True
    return False


def _hotel_created(conn, hotel):
    local = clock.to_local(conn, hotel["id"], hotel["created_at"])
    return local.date() if local else _d(clock.hotel_today(conn,
                                                           hotel["id"]))


def _mature_latest(conn, hotel):
    """The newest day the fallback may build: yesterday once the
    hotel's fallback time has come this morning, else the day
    before."""
    now = clock.hotel_now(conn, hotel["id"])
    fallback = (hotel["report_fallback_time"] or "06:00")[:5]
    if now.strftime("%H:%M") >= fallback:
        return now.date() - timedelta(days=1)
    return now.date() - timedelta(days=2)


def _template_catchup(conn, hotel_id, latest, created, storage_dir):
    """The freshest finished weekly / monthly slot of a scheduled
    template, when the day cycle that owed it ran before the template
    or its schedule existed.  Cheap: one slot check per template."""
    if not storage_dir:
        return 0
    made = 0
    for tpl in conn.execute(
            "SELECT * FROM report_templates WHERE hotel_id=? AND active=1 "
            "AND deleted_at='' AND schedule IN ('weekly', 'monthly')",
            (hotel_id,)).fetchall():
        if tpl["schedule"] == "weekly":
            sunday = latest - timedelta(days=(latest.weekday() + 1) % 7)
            monday = sunday - timedelta(days=6)
            slot = "tpl:weekly:%d:%s" % (tpl["id"], monday.isoformat())
            frm, to = monday.isoformat(), sunday.isoformat()
        else:
            last = latest.replace(day=1) - timedelta(days=1) \
                if (latest + timedelta(days=1)).month == latest.month \
                else latest
            slot = "tpl:monthly:%d:%s" % (tpl["id"],
                                          last.isoformat()[:7])
            frm, to = last.replace(day=1).isoformat(), last.isoformat()
        if _d(to) < created or conn.execute(
                "SELECT 1 FROM report_runs WHERE hotel_id=? AND "
                "slot_key=?", (hotel_id, slot)).fetchone():
            continue
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        try:
            run_id, roles, added = _template_run(
                conn, hotel_id, tpl, slot, frm, to, "fallback",
                storage_dir)
            _digest(conn, hotel_id, to,
                    [(run_id, tpl["name"], False, roles, added)], "new")
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        made += 1
    return made


def _backfill(conn, hotel, storage_dir, today, created):
    hotel_id = hotel["id"]
    if hotel["reports_backfilled_at"]:
        return 0
    end = today - timedelta(days=1)
    start = max(created, today - timedelta(days=BACKFILL_DAYS))
    through = hotel["reports_backfilled_through"]
    cur = max(start, _d(through) + timedelta(days=1)) if through \
        else start
    built = 0
    processed = 0
    while cur <= end and processed < BACKFILL_PER_TICK:
        day = cur.isoformat()
        have = conn.execute(
            "SELECT 1 FROM report_days WHERE hotel_id=? AND date=?",
            (hotel_id, day)).fetchone()
        if not have:
            if day_has_data(conn, hotel_id, day):
                build_day(conn, hotel_id, day, storage_dir,
                          trigger="backfill", notify=False)
                built += 1
            else:
                conn.execute(
                    "INSERT OR IGNORE INTO report_days(hotel_id, date, "
                    "status, trigger, built_at) VALUES (?,?,"
                    "'skipped_empty','backfill',?)",
                    (hotel_id, day, clock.iso()))
        conn.execute("UPDATE hotels SET reports_backfilled_through=? "
                     "WHERE id=?", (day, hotel_id))
        conn.commit()
        cur += timedelta(days=1)
        processed += 1
    if cur > end:
        conn.execute("UPDATE hotels SET reports_backfilled_at=? WHERE "
                     "id=?", (clock.iso(), hotel_id))
        days = conn.execute(
            "SELECT COUNT(*) FROM report_days WHERE hotel_id=? AND "
            "trigger='backfill' AND status='built'",
            (hotel_id,)).fetchone()[0]
        if days:
            enabled = set(services.hotel_enabled_roles(conn, hotel_id))
            for person in conn.execute(
                    "SELECT id, role, lang FROM accounts WHERE hotel_id=? "
                    "AND active=1", (hotel_id,)):
                if person["role"] in reports.GM_CONTOUR and \
                        person["role"] in enabled:
                    services.notify(
                        conn, hotel_id, person["id"],
                        i18n.t(person["lang"] or "en",
                               "The report archive is built: %d days "
                               "of history.") % days,
                        "/m/reports")
        conn.commit()
    return built


def _hotel_due(conn, hotel, storage_dir):
    hotel_id = hotel["id"]
    today = clock.hotel_now(conn, hotel_id).date()
    created = _hotel_created(conn, hotel)
    budget = CYCLES_PER_TICK
    cycles = 0
    # a closed night audit builds its business date -- also when the
    # fallback already built the day before the audit closed
    for audit in conn.execute(
            "SELECT n.* FROM night_audits n LEFT JOIN report_days d ON "
            "d.hotel_id=n.hotel_id AND d.date=n.business_date WHERE "
            "n.hotel_id=? AND n.closed_at IS NOT NULL AND "
            "n.business_date>=? AND n.business_date<=? AND "
            "(d.date IS NULL OR d.status<>'built' OR "
            "d.built_at<n.closed_at) ORDER BY n.business_date",
            (hotel_id,
             (today - timedelta(days=CATCHUP_DAYS)).isoformat(),
             today.isoformat())).fetchall():
        if budget <= 0:
            break
        build_day(conn, hotel_id, audit["business_date"], storage_dir,
                  trigger="night_audit", audit_id=audit["id"])
        budget -= 1
        cycles += 1
    latest = _mature_latest(conn, hotel)
    cur = max(created, latest - timedelta(days=CATCHUP_DAYS - 1))
    while cur <= latest and budget > 0:
        have = conn.execute(
            "SELECT status FROM report_days WHERE hotel_id=? AND date=?",
            (hotel_id, cur.isoformat())).fetchone()
        if not have or have["status"] != "built":
            build_day(conn, hotel_id, cur.isoformat(), storage_dir,
                      trigger="fallback")
            budget -= 1
            cycles += 1
        cur += timedelta(days=1)
    cycles += _template_catchup(conn, hotel_id, latest, created,
                                 storage_dir)
    cycles += _backfill(conn, hotel, storage_dir, today, created)
    return cycles


def run_due_reports(conn, storage_dir):
    """The scheduler job (every minute): audits, the morning fallback
    with its catch-up, fresh weekly/monthly template slots and the
    history backfill, hotel by hotel.  One hotel's failure does not
    stop the others; it is raised at the end so the job journal shows
    it, and the slots make the retry safe."""
    total, errors = 0, []
    for hotel in conn.execute("SELECT * FROM hotels ORDER BY id"
                              ).fetchall():
        try:
            total += _hotel_due(conn, hotel, storage_dir)
        except Exception as exc:            # noqa: BLE001 - re-raised
            conn.rollback()
            errors.append(exc)
    if errors:
        raise errors[0]
    return total


# ------------------------------------------------------- manual actions

def manual_standard(conn, account, department, period_from, period_to):
    """A department report for a free period, made by a person of that
    department's audience: no slot, no automatic deliveries -- Send
    up the pyramid still works on it."""
    services.require_cap(account, "reports.archive")
    services.require_hotel_account(account)
    if department not in DEPARTMENTS:
        raise ValueError("unknown department")
    if account["role"] not in department_audience(
            conn, account["hotel_id"], department) and \
            not roles_mod.has_cap(account, "reports.manage_templates"):
        raise PermissionError("not your department")
    period_from = services._date(period_from)
    period_to = services._date(period_to)
    if period_to < period_from:
        raise ValueError("the end is before the start")
    if (_d(period_to) - _d(period_from)).days + 1 > 366:
        raise ValueError("a report period is at most 366 days")
    if period_to > clock.hotel_today(conn, account["hotel_id"]):
        raise ValueError("the period is in the future")
    data = build_snapshot(conn, account["hotel_id"], department,
                          period_from, period_to)
    run_id, _c = reports.upsert_run(
        conn, account["hotel_id"], "", kind="standard",
        period_from=period_from, period_to=period_to, data=data,
        title=DEPARTMENTS[department]["title"], department=department,
        author_role=account["role"], trigger="manual",
        generated_by=account["id"])
    conn.commit()
    return run_id


def rebuild_day(conn, account, day, storage_dir):
    services.require_cap(account, "reports.manage_templates")
    services.require_hotel_account(account)
    day = services._date(day)
    if day > clock.hotel_today(conn, account["hotel_id"]):
        raise ValueError("the day is in the future")
    return build_day(conn, account["hotel_id"], day, storage_dir,
                     trigger="rebuild")


# ------------------------------------------------------------------ xlsx

def _shown(value):
    if value is None:
        return _(reports.NO_DATA)
    if isinstance(value, str):
        return _(value)
    return value


def standard_rows(run, data):
    """The filtered snapshot as spreadsheet rows, made on the fly --
    a standard report has no stored file, so a download can never
    carry what the reader may not see."""
    rows = [[_(reports.run_title(run))],
            ["%s — %s" % (run["period_from"], run["period_to"])], []]
    if data.get("empty"):
        rows.append([_("Nothing was recorded in this period.")])
    for kpi in data.get("kpis", []):
        line = [_(kpi["label"]), _shown(kpi["value"])]
        if kpi.get("n") is not None:
            line.append("n=%d" % kpi["n"])
        rows.append(line)
    people = data.get("people") or {}
    if people.get("rows"):
        rows += [[], [_("By person")],
                 [_("Person")] + [_(c["label"])
                                  for c in people["columns"]]]
        rows += [[r["name"]] + [_shown(c) for c in r["cells"]]
                 for r in people["rows"]]
    for lst in data.get("lists", []):
        if not lst["rows"]:
            continue
        rows += [[], [_(lst["title"])],
                 [_(c) for c in lst["columns"]]]
        rows += [[_shown(c) for c in r["cells"]] for r in lst["rows"]]
        if lst.get("truncated"):
            rows.append([_("Showing %d of %d.") % (len(lst["rows"]),
                                                   lst["total"])])
    for note in data.get("notes", []):
        rows += [[], [_(note)]]
    return rows
