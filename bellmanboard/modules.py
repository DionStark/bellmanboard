"""Always-on operational modules: preventive maintenance, incidents,
rounds and minibar (owner decision 07.12: always enabled; CapEx and
guest messaging are not part of the product)."""
import json

from . import clock, services


# ------------------------------------------------ preventive maintenance

def add_asset(conn, account, name, location="", room_id=None):
    services.require_cap(account, "pm.manage")
    services.require_hotel_account(account)
    if room_id:
        services._row(conn, "rooms", room_id, account["hotel_id"])
    cur = conn.execute(
        "INSERT INTO pm_assets(hotel_id, name, location, room_id) "
        "VALUES (?,?,?,?)",
        (account["hotel_id"], services._text(name, 100, "name"),
         (location or "")[:100], int(room_id) if room_id else None))
    conn.commit()
    return cur.lastrowid


def add_schedule(conn, account, asset_id, task, interval_days,
                 first_due=None):
    services.require_cap(account, "pm.manage")
    asset = services._row(conn, "pm_assets", asset_id, account["hotel_id"])
    interval = int(interval_days)
    if not 1 <= interval <= 3650:
        raise ValueError("interval must be 1-3650 days")
    due = services._date(first_due or services.today(conn, account))
    cur = conn.execute(
        "INSERT INTO pm_schedules(hotel_id, asset_id, task, interval_days, "
        "next_due) VALUES (?,?,?,?,?)",
        (account["hotel_id"], asset["id"],
         services._text(task, 200, "task"), interval, due))
    conn.commit()
    return cur.lastrowid


def set_schedule_active(conn, account, schedule_id, active):
    services.require_cap(account, "pm.manage")
    row = services._row(conn, "pm_schedules", schedule_id,
                        account["hotel_id"])
    conn.execute("UPDATE pm_schedules SET active=? WHERE id=?",
                 (1 if active else 0, row["id"]))
    conn.commit()


def list_schedules(conn, account):
    services.require_cap(account, "pm.view")
    return conn.execute(
        "SELECT s.*, a.name AS asset_name, a.location, r.number AS "
        "room_number, t.status AS ticket_status FROM pm_schedules s "
        "JOIN pm_assets a ON a.id=s.asset_id LEFT JOIN rooms r ON "
        "r.id=a.room_id LEFT JOIN tickets t ON t.id=s.open_ticket_id "
        "WHERE s.hotel_id=? ORDER BY s.active DESC, s.next_due",
        (account["hotel_id"],)).fetchall()


def list_assets(conn, account):
    services.require_cap(account, "pm.view")
    return conn.execute(
        "SELECT * FROM pm_assets WHERE hotel_id=? ORDER BY name",
        (account["hotel_id"],)).fetchall()


def generate_due_tickets(conn, hotel_id):
    """Scheduler: every due schedule without an open ticket gets one.
    Closing the ticket moves next_due forward (services.work_ticket)."""
    today = clock.hotel_today(conn, hotel_id)
    gm = conn.execute(
        "SELECT * FROM accounts WHERE hotel_id=? AND role='GM' AND active=1 "
        "ORDER BY id LIMIT 1", (hotel_id,)).fetchone()
    if gm is None:
        return 0
    n = 0
    for s in conn.execute(
            "SELECT s.*, a.name AS asset_name, a.room_id FROM pm_schedules s "
            "JOIN pm_assets a ON a.id=s.asset_id WHERE s.hotel_id=? AND "
            "s.active=1 AND s.next_due<=? AND s.open_ticket_id IS NULL",
            (hotel_id, today)).fetchall():
        cur = conn.execute(
            "INSERT INTO tickets(hotel_id, room_id, title, details, urgency, "
            "source, created_by, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (hotel_id, s["room_id"],
             "Planned: %s — %s" % (s["asset_name"], s["task"]),
             "Preventive maintenance due %s (every %d days)"
             % (s["next_due"], s["interval_days"]), "normal", "pm",
             gm["id"], clock.iso()))
        conn.execute("UPDATE pm_schedules SET open_ticket_id=? WHERE id=?",
                     (cur.lastrowid, s["id"]))
        n += 1
    conn.commit()
    return n


# -------------------------------------------------------------- incidents

INCIDENT_CATEGORIES = ("safety", "security", "guest", "property",
                       "equipment", "noise", "other")


def add_incident(conn, account, description, category="other",
                 severity="low", room_id=None, location="",
                 action_taken="", occurred_at=None):
    services.require_cap(account, "incidents.manage")
    services.require_hotel_account(account)
    if category not in INCIDENT_CATEGORIES:
        category = "other"
    if severity not in ("low", "medium", "high"):
        severity = "low"
    if room_id:
        services._row(conn, "rooms", room_id, account["hotel_id"])
    cur = conn.execute(
        "INSERT INTO incidents(hotel_id, occurred_at, category, severity, "
        "room_id, location, description, action_taken, reported_by) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (account["hotel_id"], occurred_at or clock.iso(), category, severity,
         int(room_id) if room_id else None, (location or "")[:100],
         services._text(description, 2000, "description"),
         (action_taken or "")[:2000], account["id"]))
    conn.commit()
    return cur.lastrowid


def resolve_incident(conn, account, incident_id, action_taken=""):
    services.require_cap(account, "incidents.manage")
    row = services._row(conn, "incidents", incident_id, account["hotel_id"])
    conn.execute(
        "UPDATE incidents SET status='resolved', resolved_by=?, "
        "resolved_at=?, action_taken=CASE WHEN ?<>'' THEN ? ELSE "
        "action_taken END WHERE id=?",
        (account["id"], clock.iso(), action_taken or "",
         (action_taken or "")[:2000], row["id"]))
    conn.commit()


def list_incidents(conn, account, open_only=False):
    services.require_cap(account, "incidents.view")
    sql = ("SELECT i.*, r.number AS room_number, a.full_name AS reporter "
           "FROM incidents i LEFT JOIN rooms r ON r.id=i.room_id JOIN "
           "accounts a ON a.id=i.reported_by WHERE i.hotel_id=?")
    if open_only:
        sql += " AND i.status='open'"
    return conn.execute(sql + " ORDER BY i.occurred_at DESC LIMIT 300",
                        (account["hotel_id"],)).fetchall()


# ----------------------------------------------------------------- rounds

def save_route(conn, account, name, checkpoints_text):
    services.require_cap(account, "rounds.manage")
    points = [p.strip()[:80] for p in (checkpoints_text or "").splitlines()
              if p.strip()][:50]
    if not points:
        raise ValueError("add at least one checkpoint")
    cur = conn.execute(
        "INSERT INTO round_routes(hotel_id, name, checkpoints) VALUES "
        "(?,?,?)", (account["hotel_id"], services._text(name, 80, "name"),
                    json.dumps(points)))
    conn.commit()
    return cur.lastrowid


def set_route_active(conn, account, route_id, active):
    services.require_cap(account, "rounds.manage")
    row = services._row(conn, "round_routes", route_id, account["hotel_id"])
    conn.execute("UPDATE round_routes SET active=? WHERE id=?",
                 (1 if active else 0, row["id"]))
    conn.commit()


def list_routes(conn, account, active_only=True):
    services.require_cap(account, "rounds.view")
    sql = "SELECT * FROM round_routes WHERE hotel_id=?"
    if active_only:
        sql += " AND active=1"
    return conn.execute(sql + " ORDER BY name",
                        (account["hotel_id"],)).fetchall()


def record_round(conn, account, route_id, results, note=""):
    """`results`: checkpoint -> 'ok' | 'issue'.  Every checkpoint of the
    route must be answered."""
    services.require_cap(account, "rounds.perform")
    route = services._row(conn, "round_routes", route_id,
                          account["hotel_id"])
    points = json.loads(route["checkpoints"])
    clean = {}
    for p in points:
        value = results.get(p)
        if value not in ("ok", "issue"):
            raise ValueError("answer every checkpoint")
        clean[p] = value
    cur = conn.execute(
        "INSERT INTO round_runs(hotel_id, route_id, performed_by, "
        "performed_at, results, note) VALUES (?,?,?,?,?,?)",
        (account["hotel_id"], route["id"], account["id"], clock.iso(),
         json.dumps(clean), (note or "")[:1000]))
    conn.commit()
    return cur.lastrowid


def list_round_runs(conn, account, limit=50):
    services.require_cap(account, "rounds.view")
    return conn.execute(
        "SELECT rr.*, r.name AS route_name, a.full_name AS performer FROM "
        "round_runs rr JOIN round_routes r ON r.id=rr.route_id JOIN accounts "
        "a ON a.id=rr.performed_by WHERE rr.hotel_id=? ORDER BY "
        "rr.performed_at DESC LIMIT ?",
        (account["hotel_id"], int(limit))).fetchall()


# ---------------------------------------------------------------- minibar

def add_minibar_item(conn, account, name, price):
    services.require_cap(account, "minibar.manage")
    price = round(float(price), 2)
    if price < 0 or price > 10000:
        raise ValueError("bad price")
    cur = conn.execute(
        "INSERT INTO minibar_items(hotel_id, name, price) VALUES (?,?,?)",
        (account["hotel_id"], services._text(name, 80, "name"), price))
    conn.commit()
    return cur.lastrowid


def set_minibar_item_active(conn, account, item_id, active):
    services.require_cap(account, "minibar.manage")
    row = services._row(conn, "minibar_items", item_id, account["hotel_id"])
    conn.execute("UPDATE minibar_items SET active=? WHERE id=?",
                 (1 if active else 0, row["id"]))
    conn.commit()


def list_minibar_items(conn, account, active_only=True):
    services.require_cap(account, "minibar.view")
    sql = "SELECT * FROM minibar_items WHERE hotel_id=?"
    if active_only:
        sql += " AND active=1"
    return conn.execute(sql + " ORDER BY name",
                        (account["hotel_id"],)).fetchall()


def record_minibar(conn, account, room_id, item_id, quantity, day=None):
    """Consumption found in a room (recorded by housekeeping or the
    checker)."""
    if not (services.roles_mod.has_cap(account, "minibar.manage")
            or services.roles_mod.has_cap(account, "inspections.perform")):
        raise PermissionError("not allowed")
    room = services._row(conn, "rooms", room_id, account["hotel_id"])
    item = services._row(conn, "minibar_items", item_id,
                         account["hotel_id"])
    qty = int(quantity)
    if not 1 <= qty <= 50:
        raise ValueError("quantity must be 1-50")
    conn.execute(
        "INSERT INTO minibar_records(hotel_id, room_id, date, item_id, "
        "quantity, recorded_by, recorded_at) VALUES (?,?,?,?,?,?,?)",
        (account["hotel_id"], room["id"],
         services._date(day or services.today(conn, account)), item["id"],
         qty, account["id"], clock.iso()))
    conn.commit()


def minibar_day(conn, account, day):
    services.require_cap(account, "minibar.view")
    return conn.execute(
        "SELECT m.*, r.number AS room_number, i.name AS item_name, i.price, "
        "a.full_name AS recorder FROM minibar_records m JOIN rooms r ON "
        "r.id=m.room_id JOIN minibar_items i ON i.id=m.item_id JOIN accounts "
        "a ON a.id=m.recorded_by WHERE m.hotel_id=? AND m.date=? ORDER BY "
        "r.number", (account["hotel_id"], services._date(day))).fetchall()

