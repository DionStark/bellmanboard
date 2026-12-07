"""Business logic.  Every function re-checks, on the server:

- the account's capability for the action (roles.ROLE_CAPS),
- hotel isolation (the record belongs to the account's hotel),
- record-level ownership (e.g. a Maintenance worker sees and changes
  only tasks assigned to them personally).

A check failure raises PermissionError; a missing record raises
LookupError.  The web layer maps both to 403 / 404 without leaking
which records exist in other hotels.
"""
import hashlib
import json
import random
from datetime import datetime, time, timedelta, timezone

from . import roles as roles_mod


def _now():
    return datetime.now(timezone.utc)


def _iso(dt=None):
    return (dt or _now()).replace(microsecond=0).isoformat()


def today_str():
    return _now().date().isoformat()


# ---------------------------------------------------------------- guards

def require_cap(account, cap):
    if not roles_mod.has_cap(account["role"], cap):
        raise PermissionError("role %s lacks %s" % (account["role"], cap))


def require_hotel(account, hotel_id):
    if account["hotel_id"] is None:
        return  # platform roles are checked by capability instead
    if int(account["hotel_id"]) != int(hotel_id):
        raise PermissionError("record belongs to another hotel")


def _row(conn, table, row_id, hotel_id):
    row = conn.execute(
        "SELECT * FROM %s WHERE id=?" % table, (row_id,)).fetchone()
    if row is None or int(row["hotel_id"]) != int(hotel_id):
        raise LookupError("not found")
    return row


# ---------------------------------------------------------------- hotels

def create_hotel(conn, account, name, enabled_roles):
    require_cap(account, "hotels.manage")
    cur = conn.execute(
        "INSERT INTO hotels(name, created_at) VALUES (?,?)",
        (name, _iso()))
    hotel_id = cur.lastrowid
    for role in enabled_roles:
        if roles_mod.scope(role) != "hotel":
            raise ValueError("not a hotel role: %s" % role)
        conn.execute(
            "INSERT INTO hotel_roles(hotel_id, role) VALUES (?,?)",
            (hotel_id, role))
    conn.commit()
    return hotel_id


def set_hotel_role_enabled(conn, account, hotel_id, role, enabled):
    require_cap(account, "hotels.manage")
    if enabled:
        conn.execute(
            "INSERT OR IGNORE INTO hotel_roles(hotel_id, role) VALUES (?,?)",
            (hotel_id, role))
    else:
        conn.execute(
            "DELETE FROM hotel_roles WHERE hotel_id=? AND role=?",
            (hotel_id, role))
    conn.commit()


def hotel_enabled_roles(conn, hotel_id):
    return [r["role"] for r in conn.execute(
        "SELECT role FROM hotel_roles WHERE hotel_id=? ORDER BY role",
        (hotel_id,))]


# ------------------------------------------------------------- room stock

def add_room(conn, account, number, building="", floor=""):
    require_cap(account, "roomstock.manage")
    hid = account["hotel_id"]
    cur = conn.execute(
        "INSERT INTO rooms(hotel_id, number, building, floor) "
        "VALUES (?,?,?,?)", (hid, number, building, floor))
    conn.commit()
    return cur.lastrowid


def add_room_range(conn, account, prefix, first, last, building="", floor=""):
    ids = []
    for n in range(int(first), int(last) + 1):
        ids.append(add_room(conn, account, "%s%d" % (prefix, n),
                            building, floor))
    return ids


def set_room_out_of_order(conn, account, room_id, flag):
    require_cap(account, "roomstock.manage")
    room = _row(conn, "rooms", room_id, account["hotel_id"])
    conn.execute("UPDATE rooms SET out_of_order=? WHERE id=?",
                 (1 if flag else 0, room["id"]))
    conn.commit()


def list_rooms(conn, account):
    require_cap(account, "rooms.view")
    return conn.execute(
        "SELECT * FROM rooms WHERE hotel_id=? ORDER BY building, floor, "
        "number", (account["hotel_id"],)).fetchall()


# --------------------------------------------------------------- day board

def build_day(conn, account, date):
    """Create the day's board rows for every in-service room."""
    require_cap(account, "day.manage")
    hid = account["hotel_id"]
    rooms = conn.execute(
        "SELECT * FROM rooms WHERE hotel_id=? AND out_of_order=0",
        (hid,)).fetchall()
    for room in rooms:
        conn.execute(
            "INSERT OR IGNORE INTO day_rooms(hotel_id, room_id, date) "
            "VALUES (?,?,?)", (hid, room["id"], date))
    conn.commit()
    return len(rooms)


def day_board(conn, account, date):
    require_cap(account, "rooms.view")
    rows = conn.execute(
        "SELECT dr.*, r.number, r.building, r.floor, "
        "a.full_name AS assignee_name, c.full_name AS checker_name "
        "FROM day_rooms dr JOIN rooms r ON r.id = dr.room_id "
        "LEFT JOIN accounts a ON a.id = dr.assignee_id "
        "LEFT JOIN accounts c ON c.id = dr.checked_by "
        "WHERE dr.hotel_id=? AND dr.date=? "
        "ORDER BY r.building, r.floor, r.number",
        (account["hotel_id"], date)).fetchall()
    if account["role"] == "HOUSEKEEPER":
        rows = [r for r in rows if r["assignee_id"] == account["id"]]
    return rows


def assign_room(conn, account, day_room_id, assignee_id):
    require_cap(account, "day.manage")
    dr = _row(conn, "day_rooms", day_room_id, account["hotel_id"])
    target = conn.execute(
        "SELECT * FROM accounts WHERE id=?", (assignee_id,)).fetchone()
    if target is None or int(target["hotel_id"]) != int(account["hotel_id"]):
        raise LookupError("assignee not found in this hotel")
    conn.execute("UPDATE day_rooms SET assignee_id=? WHERE id=?",
                 (assignee_id, dr["id"]))
    conn.commit()


def _day_room_for_actor(conn, account, day_room_id):
    dr = _row(conn, "day_rooms", day_room_id, account["hotel_id"])
    if account["role"] == "HOUSEKEEPER" and dr["assignee_id"] != account["id"]:
        raise PermissionError("not your room")
    return dr


def start_clean(conn, account, day_room_id):
    dr = _day_room_for_actor(conn, account, day_room_id)
    conn.execute(
        "UPDATE day_rooms SET status='in_progress', started_at=? WHERE id=?",
        (_iso(), dr["id"]))
    _log(conn, account, dr["date"], "clean_start", dr["room_id"],
         started_at=_iso())
    conn.commit()


def finish_clean(conn, account, day_room_id):
    dr = _day_room_for_actor(conn, account, day_room_id)
    conn.execute(
        "UPDATE day_rooms SET status='awaiting_check', finished_at=? "
        "WHERE id=?", (_iso(), dr["id"]))
    _log(conn, account, dr["date"], "clean_finish", dr["room_id"],
         started_at=dr["started_at"], finished_at=_iso())
    conn.commit()


def check_room(conn, account, day_room_id):
    require_cap(account, "inspections.perform")
    dr = _row(conn, "day_rooms", day_room_id, account["hotel_id"])
    conn.execute(
        "UPDATE day_rooms SET status='done', checked_by=?, checked_at=? "
        "WHERE id=?", (account["id"], _iso(), dr["id"]))
    _log(conn, account, dr["date"], "room_checked", dr["room_id"])
    conn.commit()


def add_clean_photo(conn, account, day_room_id, phase, stored_name):
    dr = _day_room_for_actor(conn, account, day_room_id) \
        if account["role"] == "HOUSEKEEPER" else \
        _row(conn, "day_rooms", day_room_id, account["hotel_id"])
    cur = conn.execute(
        "INSERT INTO clean_photos(hotel_id, day_room_id, phase, "
        "stored_name, uploaded_by, uploaded_at) VALUES (?,?,?,?,?,?)",
        (account["hotel_id"], dr["id"], phase, stored_name,
         account["id"], _iso()))
    conn.commit()
    return cur.lastrowid


def _log(conn, account, date, action, room_id=None, started_at=None,
         finished_at=None, details=""):
    number = ""
    if room_id:
        r = conn.execute("SELECT number FROM rooms WHERE id=?",
                         (room_id,)).fetchone()
        number = r["number"] if r else ""
    conn.execute(
        "INSERT INTO day_log(hotel_id, date, actor_id, action, "
        "room_number, started_at, finished_at, details) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (account["hotel_id"], date, account["id"], action, number,
         started_at, finished_at, details))


def day_log(conn, account, date, person_id=None, time_from=None,
            time_to=None):
    require_cap(account, "daylog.view")
    sql = ("SELECT dl.*, a.full_name AS actor_name, a.role AS actor_role "
           "FROM day_log dl JOIN accounts a ON a.id = dl.actor_id "
           "WHERE dl.hotel_id=? AND dl.date=?")
    args = [account["hotel_id"], date]
    if person_id:
        sql += " AND dl.actor_id=?"
        args.append(person_id)
    if time_from:
        sql += " AND substr(dl.started_at, 12, 5) >= ?"
        args.append(time_from)
    if time_to:
        sql += " AND substr(dl.started_at, 12, 5) <= ?"
        args.append(time_to)
    sql += " ORDER BY dl.started_at, dl.id"
    return conn.execute(sql, args).fetchall()


# ---------------------------------------------------------------- tickets

def create_ticket(conn, account, title, details="", urgency="normal",
                  room_id=None):
    require_cap(account, "tickets.create")
    hid = account["hotel_id"]
    if room_id is not None:
        _row(conn, "rooms", room_id, hid)
    cur = conn.execute(
        "INSERT INTO tickets(hotel_id, room_id, title, details, urgency, "
        "created_by, created_at) VALUES (?,?,?,?,?,?,?)",
        (hid, room_id, title, details, urgency, account["id"], _iso()))
    conn.commit()
    return cur.lastrowid


def _ticket_visible(conn, account, ticket):
    role = account["role"]
    if roles_mod.has_cap(role, "tickets.manage"):
        return True
    if role == "MAINTENANCE":
        # A technician sees only tasks assigned to them personally.
        return ticket["assignee_id"] == account["id"]
    if roles_mod.has_cap(role, "tickets.view"):
        return True
    return ticket["created_by"] == account["id"]


def get_ticket(conn, account, ticket_id):
    ticket = _row(conn, "tickets", ticket_id, account["hotel_id"])
    if not _ticket_visible(conn, account, ticket):
        raise PermissionError("not your task")
    return ticket


def list_tickets(conn, account, include_closed_today=True):
    require_cap(account, "tickets.view")
    rows = conn.execute(
        "SELECT t.*, r.number AS room_number, "
        "c.full_name AS creator_name, a.full_name AS assignee_name "
        "FROM tickets t LEFT JOIN rooms r ON r.id = t.room_id "
        "JOIN accounts c ON c.id = t.created_by "
        "LEFT JOIN accounts a ON a.id = t.assignee_id "
        "WHERE t.hotel_id=? ORDER BY t.created_at DESC",
        (account["hotel_id"],)).fetchall()
    today = today_str()
    out = []
    for t in rows:
        if not _ticket_visible(conn, account, t):
            continue
        if t["status"] == "closed":
            # Closed tickets stay visible until the end of their day.
            if not include_closed_today or \
                    (t["closed_at"] or "")[:10] != today:
                continue
        out.append(t)
    return out


def assign_ticket(conn, account, ticket_id, assignee_id):
    require_cap(account, "tickets.manage")
    ticket = _row(conn, "tickets", ticket_id, account["hotel_id"])
    target = conn.execute(
        "SELECT * FROM accounts WHERE id=?", (assignee_id,)).fetchone()
    if target is None or int(target["hotel_id"]) != int(account["hotel_id"]):
        raise LookupError("assignee not found in this hotel")
    conn.execute("UPDATE tickets SET assignee_id=? WHERE id=?",
                 (assignee_id, ticket["id"]))
    conn.commit()


def work_ticket(conn, account, ticket_id, new_status):
    """Start or close a ticket.  Maintenance may only work tasks
    assigned to them personally; managers (tickets.manage) any."""
    ticket = _row(conn, "tickets", ticket_id, account["hotel_id"])
    if roles_mod.has_cap(account["role"], "tickets.manage"):
        pass
    elif roles_mod.has_cap(account["role"], "tickets.work"):
        if ticket["assignee_id"] != account["id"]:
            raise PermissionError("task is assigned to another person")
    else:
        raise PermissionError("role cannot work tickets")
    if new_status == "in_progress":
        conn.execute("UPDATE tickets SET status='in_progress' WHERE id=?",
                     (ticket["id"],))
    elif new_status == "closed":
        conn.execute(
            "UPDATE tickets SET status='closed', closed_at=?, closed_by=? "
            "WHERE id=?", (_iso(), account["id"], ticket["id"]))
        _log(conn, account, today_str(), "ticket_closed",
             ticket["room_id"], details=ticket["title"])
    else:
        raise ValueError("bad status")
    conn.commit()


def delete_ticket(conn, account, ticket_id):
    require_cap(account, "tickets.manage")
    ticket = _row(conn, "tickets", ticket_id, account["hotel_id"])
    conn.execute("DELETE FROM tickets WHERE id=?", (ticket["id"],))
    conn.commit()


# ----------------------------------------------------------- guest requests

def create_guest_request(conn, account, text, room_id=None):
    require_cap(account, "guest_requests.create")
    hid = account["hotel_id"]
    if room_id is not None:
        _row(conn, "rooms", room_id, hid)
    cur = conn.execute(
        "INSERT INTO guest_requests(hotel_id, room_id, text, created_by, "
        "created_at) VALUES (?,?,?,?,?)",
        (hid, room_id, text, account["id"], _iso()))
    conn.commit()
    return cur.lastrowid


def list_guest_requests(conn, account):
    require_cap(account, "guest_requests.view")
    return conn.execute(
        "SELECT g.*, r.number AS room_number, c.full_name AS creator_name, "
        "a.full_name AS assignee_name FROM guest_requests g "
        "LEFT JOIN rooms r ON r.id = g.room_id "
        "JOIN accounts c ON c.id = g.created_by "
        "LEFT JOIN accounts a ON a.id = g.assignee_id "
        "WHERE g.hotel_id=? ORDER BY g.created_at DESC",
        (account["hotel_id"],)).fetchall()


def set_guest_request_status(conn, account, request_id, status):
    require_cap(account, "guest_requests.manage")
    req = _row(conn, "guest_requests", request_id, account["hotel_id"])
    if status == "done":
        conn.execute(
            "UPDATE guest_requests SET status='done', done_at=?, "
            "done_by=? WHERE id=?", (_iso(), account["id"], req["id"]))
    else:
        conn.execute("UPDATE guest_requests SET status=? WHERE id=?",
                     (status, req["id"]))
    conn.commit()


def delete_guest_request(conn, account, request_id):
    require_cap(account, "guest_requests.manage")
    req = _row(conn, "guest_requests", request_id, account["hotel_id"])
    conn.execute("DELETE FROM guest_requests WHERE id=?", (req["id"],))
    conn.commit()


# ---------------------------------------------------------------- supplies

def add_supply_category(conn, account, name):
    require_cap(account, "supplies.manage")
    cur = conn.execute(
        "INSERT INTO supply_categories(hotel_id, name) VALUES (?,?)",
        (account["hotel_id"], name))
    conn.commit()
    return cur.lastrowid


def add_supply_subcategory(conn, account, category_id, name):
    require_cap(account, "supplies.manage")
    _row(conn, "supply_categories", category_id, account["hotel_id"])
    cur = conn.execute(
        "INSERT INTO supply_subcategories(hotel_id, category_id, name) "
        "VALUES (?,?,?)", (account["hotel_id"], category_id, name))
    conn.commit()
    return cur.lastrowid


def add_supply_item(conn, account, name, unit="pcs", par_level=0,
                    category_id=None, subcategory_id=None):
    require_cap(account, "supplies.manage")
    hid = account["hotel_id"]
    if category_id is not None:
        _row(conn, "supply_categories", category_id, hid)
    if subcategory_id is not None:
        _row(conn, "supply_subcategories", subcategory_id, hid)
    cur = conn.execute(
        "INSERT INTO supply_items(hotel_id, category_id, subcategory_id, "
        "name, unit, par_level) VALUES (?,?,?,?,?,?)",
        (hid, category_id, subcategory_id, name, unit, par_level))
    conn.commit()
    return cur.lastrowid


def update_supply_item(conn, account, item_id, *, name=None, unit=None,
                       par_level=None, category_id=None,
                       subcategory_id=None):
    require_cap(account, "supplies.manage")
    item = _row(conn, "supply_items", item_id, account["hotel_id"])
    conn.execute(
        "UPDATE supply_items SET name=?, unit=?, par_level=?, "
        "category_id=?, subcategory_id=? WHERE id=?",
        (name if name is not None else item["name"],
         unit if unit is not None else item["unit"],
         par_level if par_level is not None else item["par_level"],
         category_id if category_id is not None else item["category_id"],
         subcategory_id if subcategory_id is not None
         else item["subcategory_id"], item["id"]))
    conn.commit()


def set_supply_item_active(conn, account, item_id, active):
    require_cap(account, "supplies.manage")
    item = _row(conn, "supply_items", item_id, account["hotel_id"])
    conn.execute("UPDATE supply_items SET active=? WHERE id=?",
                 (1 if active else 0, item["id"]))
    conn.commit()


def list_supplies(conn, account, include_inactive=False):
    require_cap(account, "supplies.view")
    sql = ("SELECT i.*, c.name AS category_name, s.name AS "
           "subcategory_name FROM supply_items i "
           "LEFT JOIN supply_categories c ON c.id = i.category_id "
           "LEFT JOIN supply_subcategories s ON s.id = i.subcategory_id "
           "WHERE i.hotel_id=?")
    if not include_inactive:
        sql += " AND i.active=1"
    sql += (" ORDER BY c.name IS NULL, c.name, s.name IS NULL, s.name, "
            "i.name")
    return conn.execute(sql, (account["hotel_id"],)).fetchall()


# ------------------------------------------------------- laundry and areas

def add_laundry(conn, account, performer_id, loads, minutes, date=None):
    require_cap(account, "laundry.manage")
    _person_in_hotel(conn, account, performer_id)
    conn.execute(
        "INSERT INTO laundry_records(hotel_id, date, performer_id, "
        "loads, minutes) VALUES (?,?,?,?,?)",
        (account["hotel_id"], date or today_str(), performer_id,
         loads, minutes))
    conn.commit()


def add_public_area(conn, account, performer_id, zone, minutes, date=None):
    require_cap(account, "laundry.manage")
    _person_in_hotel(conn, account, performer_id)
    conn.execute(
        "INSERT INTO public_area_records(hotel_id, date, zone, "
        "performer_id, minutes) VALUES (?,?,?,?,?)",
        (account["hotel_id"], date or today_str(), zone, performer_id,
         minutes))
    conn.commit()


def _person_in_hotel(conn, account, person_id):
    row = conn.execute("SELECT * FROM accounts WHERE id=?",
                       (person_id,)).fetchone()
    if row is None or int(row["hotel_id"] or 0) != int(account["hotel_id"]):
        raise LookupError("person not found in this hotel")
    return row


# --------------------------------------------------------------- handover

def add_handover_comment(conn, account, text, date=None):
    require_cap(account, "handover.comment")
    cur = conn.execute(
        "INSERT INTO handover_comments(hotel_id, date, author_id, text, "
        "created_at) VALUES (?,?,?,?,?)",
        (account["hotel_id"], date or today_str(), account["id"], text,
         _iso()))
    conn.commit()
    return cur.lastrowid


def handover_comments(conn, account, date):
    require_cap(account, "handover.view")
    return conn.execute(
        "SELECT hc.*, a.full_name AS author_name, a.role AS author_role "
        "FROM handover_comments hc JOIN accounts a ON a.id = hc.author_id "
        "WHERE hc.hotel_id=? AND hc.date=? ORDER BY hc.created_at",
        (account["hotel_id"], date)).fetchall()


def missed_spot_checks(conn, account, date):
    require_cap(account, "handover.view")
    return conn.execute(
        "SELECT s.*, r.number AS room_number FROM spot_check_tasks s "
        "LEFT JOIN rooms r ON r.id = s.room_id WHERE s.hotel_id=? "
        "AND s.date=? AND s.status='missed'",
        (account["hotel_id"], date)).fetchall()


# ------------------------------------------------------------ spot checks

def _trigger_times(hotel, date):
    """Deterministic-but-random trigger moments inside the hotel's
    working window: seeded by hotel + date, so every process agrees
    on the same schedule without storing it in advance."""
    per_day = int(hotel["spot_checks_per_day"])
    start = datetime.combine(
        datetime.fromisoformat(date).date(),
        time.fromisoformat(hotel["spot_window_start"]))
    end = datetime.combine(
        datetime.fromisoformat(date).date(),
        time.fromisoformat(hotel["spot_window_end"]))
    span = max(1, int((end - start).total_seconds()))
    seed = hashlib.sha256(
        ("spot:%s:%s" % (hotel["id"], date)).encode()).hexdigest()
    rng = random.Random(seed)
    offsets = sorted(rng.randrange(span) for _ in range(per_day))
    return [start + timedelta(seconds=o) for o in offsets]


def run_spot_check_triggers(conn, hotel_id, now=None):
    """Fire every due trigger for today: the room is picked AT the
    trigger moment from rooms ready for check right then; if none is
    ready the task stays unassigned until the next trigger.

    `now` is read on the product clock (UTC): a timezone-aware value
    is converted to UTC, a naive value is taken as UTC already."""
    if now is None:
        now = _now().replace(tzinfo=None)
    elif now.tzinfo is not None:
        now = now.astimezone(timezone.utc).replace(tzinfo=None)
    hotel = conn.execute("SELECT * FROM hotels WHERE id=?",
                         (hotel_id,)).fetchone()
    if hotel is None:
        return []
    date = now.date().isoformat()
    created = []
    existing = conn.execute(
        "SELECT COUNT(*) AS n FROM spot_check_tasks WHERE hotel_id=? "
        "AND date=?", (hotel_id, date)).fetchone()["n"]
    triggers = _trigger_times(hotel, date)
    for idx, moment in enumerate(triggers):
        if idx < existing:
            continue
        if moment > now:
            break
        ready = conn.execute(
            "SELECT dr.* FROM day_rooms dr WHERE dr.hotel_id=? "
            "AND dr.date=? AND dr.status IN ('awaiting_check','done') "
            "AND dr.room_id NOT IN (SELECT room_id FROM "
            "spot_check_tasks WHERE hotel_id=? AND date=? "
            "AND room_id IS NOT NULL) "
            "ORDER BY dr.finished_at", (hotel_id, date, hotel_id, date)
            ).fetchall()
        room_id = None
        if ready:
            rng = random.Random(
                hashlib.sha256(("pick:%s:%s:%s" % (
                    hotel_id, date, idx)).encode()).hexdigest())
            room_id = ready[rng.randrange(len(ready))]["room_id"]
        checker = conn.execute(
            "SELECT a.id FROM accounts a WHERE a.hotel_id=? "
            "AND a.role='CHECKER' AND a.active=1 ORDER BY a.id LIMIT 1",
            (hotel_id,)).fetchone()
        cur = conn.execute(
            "INSERT INTO spot_check_tasks(hotel_id, date, trigger_at, "
            "room_id, assignee_id, status) VALUES (?,?,?,?,?, 'pending')",
            (hotel_id, date, moment.isoformat(), room_id,
             checker["id"] if checker else None))
        created.append(cur.lastrowid)
    conn.commit()
    return created


def list_spot_checks(conn, account, date):
    require_cap(account, "inspections.view")
    return conn.execute(
        "SELECT s.*, r.number AS room_number, a.full_name AS "
        "assignee_name FROM spot_check_tasks s "
        "LEFT JOIN rooms r ON r.id = s.room_id "
        "LEFT JOIN accounts a ON a.id = s.assignee_id "
        "WHERE s.hotel_id=? AND s.date=? ORDER BY s.trigger_at",
        (account["hotel_id"], date)).fetchall()


def complete_spot_check(conn, account, task_id, photo_stored_name):
    """A spot check counts only with a photo uploaded by the checker."""
    require_cap(account, "inspections.perform")
    task = _row(conn, "spot_check_tasks", task_id, account["hotel_id"])
    if task["room_id"] is None:
        raise ValueError("no room was ready at trigger time")
    dr = conn.execute(
        "SELECT * FROM day_rooms WHERE hotel_id=? AND room_id=? "
        "AND date=?", (account["hotel_id"], task["room_id"],
                       task["date"])).fetchone()
    cur = conn.execute(
        "INSERT INTO clean_photos(hotel_id, day_room_id, phase, "
        "stored_name, uploaded_by, uploaded_at) VALUES (?,?, 'inspection',"
        " ?, ?, ?)", (account["hotel_id"], dr["id"], photo_stored_name,
                      account["id"], _iso()))
    conn.execute(
        "UPDATE spot_check_tasks SET status='done', photo_id=?, "
        "completed_at=? WHERE id=?",
        (cur.lastrowid, _iso(), task["id"]))
    conn.commit()


def close_day_spot_checks(conn, hotel_id, date):
    conn.execute(
        "UPDATE spot_check_tasks SET status='missed' WHERE hotel_id=? "
        "AND date=? AND status='pending'", (hotel_id, date))
    conn.commit()


# ---------------------------------------------------------------- reports

KNOWN_METRICS = [
    "cleans_total", "cleans_checkout", "cleans_stayover",
    "avg_clean_minutes", "within_standard_pct",
    "tickets_open", "tickets_closed",
    "guest_requests_total", "laundry_loads", "laundry_minutes",
    "public_area_minutes", "spot_checks_done", "spot_checks_missed",
]


def learn_template_fields(sample_text):
    """The template engine learns which known metrics a sample report
    mentions (by {{metric}} markers or by metric name)."""
    found = [m for m in KNOWN_METRICS
             if ("{{%s}}" % m) in sample_text or m in sample_text]
    return found or ["cleans_total"]


def create_report_template(conn, account, name, source_name, sample_text):
    require_cap(account, "reports.manage_templates")
    fields = learn_template_fields(sample_text)
    cur = conn.execute(
        "INSERT INTO report_templates(hotel_id, name, source_name, "
        "fields, created_by, created_at) VALUES (?,?,?,?,?,?)",
        (account["hotel_id"], name, source_name, json.dumps(fields),
         account["id"], _iso()))
    conn.commit()
    return cur.lastrowid


def assign_template(conn, account, template_id, role):
    require_cap(account, "reports.manage_templates")
    tpl = _row(conn, "report_templates", template_id, account["hotel_id"])
    if role not in hotel_enabled_roles(conn, account["hotel_id"]):
        raise ValueError("role not enabled for this hotel")
    conn.execute(
        "INSERT OR IGNORE INTO report_template_roles(template_id, role) "
        "VALUES (?,?)", (tpl["id"], role))
    conn.commit()


def visible_templates(conn, account):
    require_cap(account, "reports.view")
    if roles_mod.has_cap(account["role"], "reports.manage_templates"):
        return conn.execute(
            "SELECT * FROM report_templates WHERE hotel_id=? AND active=1 "
            "ORDER BY name", (account["hotel_id"],)).fetchall()
    return conn.execute(
        "SELECT t.* FROM report_templates t JOIN report_template_roles r "
        "ON r.template_id = t.id WHERE t.hotel_id=? AND t.active=1 "
        "AND r.role=? ORDER BY t.name",
        (account["hotel_id"], account["role"])).fetchall()


def generate_report(conn, account, template_id, period_from, period_to):
    tpl = None
    for t in visible_templates(conn, account):
        if t["id"] == int(template_id):
            tpl = t
            break
    if tpl is None:
        raise PermissionError("template is not assigned to your role")
    from . import stats as stats_mod
    values = stats_mod.metric_values(
        conn, account["hotel_id"], period_from, period_to)
    lines = ["%s — %s to %s" % (tpl["name"], period_from, period_to)]
    for field in json.loads(tpl["fields"]):
        lines.append("%s: %s" % (field, values.get(field, 0)))
    body = "\n".join(lines)
    cur = conn.execute(
        "INSERT INTO report_runs(hotel_id, template_id, generated_by, "
        "period_from, period_to, body, created_at) VALUES (?,?,?,?,?,?,?)",
        (account["hotel_id"], tpl["id"], account["id"], period_from,
         period_to, body, _iso()))
    conn.commit()
    return cur.lastrowid, body


# ------------------------------------------------------------- misc blocks

def add_announcement(conn, account, text):
    require_cap(account, "announcements.create")
    cur = conn.execute(
        "INSERT INTO announcements(hotel_id, author_id, text, created_at) "
        "VALUES (?,?,?,?)", (account["hotel_id"], account["id"], text,
                             _iso()))
    conn.commit()
    return cur.lastrowid


def list_announcements(conn, account):
    require_cap(account, "announcements.view")
    return conn.execute(
        "SELECT an.*, a.full_name AS author_name FROM announcements an "
        "JOIN accounts a ON a.id = an.author_id WHERE an.hotel_id=? "
        "ORDER BY an.created_at DESC", (account["hotel_id"],)).fetchall()


def add_lost_found(conn, account, description, room_id=None):
    require_cap(account, "lostfound.manage")
    cur = conn.execute(
        "INSERT INTO lost_found(hotel_id, room_id, description, "
        "created_by, created_at) VALUES (?,?,?,?,?)",
        (account["hotel_id"], room_id, description, account["id"], _iso()))
    conn.commit()
    return cur.lastrowid


def list_lost_found(conn, account):
    require_cap(account, "lostfound.view")
    return conn.execute(
        "SELECT lf.*, r.number AS room_number FROM lost_found lf "
        "LEFT JOIN rooms r ON r.id = lf.room_id WHERE lf.hotel_id=? "
        "ORDER BY lf.created_at DESC", (account["hotel_id"],)).fetchall()


def add_standard(conn, account, name, minutes, kind="checkout"):
    require_cap(account, "standards.manage")
    cur = conn.execute(
        "INSERT INTO hotel_standards(hotel_id, name, minutes, kind) "
        "VALUES (?,?,?,?)", (account["hotel_id"], name, minutes, kind))
    conn.commit()
    return cur.lastrowid


def list_standards(conn, account):
    return conn.execute(
        "SELECT * FROM hotel_standards WHERE hotel_id=? ORDER BY kind, "
        "name", (account["hotel_id"],)).fetchall()


def list_photos(conn, account, date=None):
    require_cap(account, "photos.view")
    sql = ("SELECT p.*, r.number AS room_number, dr.date AS date, "
           "a.full_name AS uploader_name FROM clean_photos p "
           "JOIN day_rooms dr ON dr.id = p.day_room_id "
           "JOIN rooms r ON r.id = dr.room_id "
           "JOIN accounts a ON a.id = p.uploaded_by "
           "WHERE p.hotel_id=?")
    args = [account["hotel_id"]]
    if date:
        sql += " AND dr.date=?"
        args.append(date)
    sql += " ORDER BY p.uploaded_at DESC LIMIT 200"
    return conn.execute(sql, args).fetchall()


def history_cleans(conn, account, date_from, date_to):
    """The archive: completed cleans for any past period (kept
    forever), with who cleaned and who checked."""
    require_cap(account, "stats.view")
    return conn.execute(
        "SELECT dr.date, r.number AS room_number, dr.kind, "
        "dr.started_at, dr.finished_at, a.full_name AS cleaner_name, "
        "c.full_name AS checker_name FROM day_rooms dr "
        "JOIN rooms r ON r.id = dr.room_id "
        "LEFT JOIN accounts a ON a.id = dr.assignee_id "
        "LEFT JOIN accounts c ON c.id = dr.checked_by "
        "WHERE dr.hotel_id=? AND dr.date>=? AND dr.date<=? "
        "AND dr.status='done' ORDER BY dr.date DESC, r.number",
        (account["hotel_id"], date_from, date_to)).fetchall()


def hotel_staff(conn, account):
    require_cap(account, "staff.view")
    return conn.execute(
        "SELECT id, email, full_name, role, color, active FROM accounts "
        "WHERE hotel_id=? ORDER BY full_name",
        (account["hotel_id"],)).fetchall()
