"""Core business logic.  Every function re-checks, on the server:

- the account's capability (roles + any active vacation grant),
- hotel isolation (the record belongs to the account's hotel),
- record-level rules (a technician works only tickets assigned to him;
  cleaning moves only along pending -> in_progress -> awaiting_check ->
  done, with a return to pending when an inspection fails).

A check failure raises PermissionError; a missing record raises
LookupError; bad input raises ValueError.  The web layer maps them to
403 / 404 / 400 without revealing records of other hotels.

All dates a person sees are the hotel's local dates (clock module).
"""
import hashlib
import random
import threading
from contextlib import contextmanager
from datetime import date as date_cls, datetime, time, timedelta

from . import auth, clock, roles as roles_mod
from .i18n import _

ROOM_KINDS = ("checkout", "stayover", "stayover_full", "arrival",
              "vacant_clean")
KIND_LABEL = {
    "checkout": "Check-out", "stayover": "Stayover",
    "stayover_full": "Stayover, full service", "arrival": "Arrival",
    "vacant_clean": "Vacant clean",
}
STATUSES = ("pending", "in_progress", "awaiting_check", "done")


def _iso(dt=None):
    return clock.iso(dt)


_external = threading.local()


@contextmanager
def suppress_external():
    """This thread's actions stay inside the app: notifications land
    under the bell, but no e-mail, no Web Push, no webhook and no PMS
    write-back leaves.  The demo simulation (demosim.py) works a whole
    fictitious hotel through these very functions; its people must
    never mail a real server, buzz a real phone or talk to a real PMS.
    Thread-local, so a person using the live server meanwhile is
    untouched."""
    before = getattr(_external, "off", False)
    _external.off = True
    try:
        yield
    finally:
        _external.off = before


def _external_off():
    return bool(getattr(_external, "off", False))


def today(conn, account_or_hotel):
    hid = account_or_hotel if isinstance(account_or_hotel, int) else \
        account_or_hotel["hotel_id"]
    return clock.hotel_today(conn, hid)


def _date(value):
    try:
        return date_cls.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise ValueError("bad date: %s" % value)


def _text(value, limit, field="text", required=True):
    value = (value or "").strip()
    if required and not value:
        raise ValueError("%s is required" % field)
    return value[:limit]


# ---------------------------------------------------------------- guards

def effective_caps(conn, account):
    """Role capabilities plus the vacation grant when this account is
    the hotel's deputy inside an active GM vacation window."""
    caps = set(roles_mod.caps_for(account["role"]))
    if account["hotel_id"] and account["role"] in roles_mod.VACATION_ORDER:
        if vacation_deputy(conn, account["hotel_id"]) == account["role"]:
            caps |= roles_mod.VACATION_CAPS
    return caps


def require_cap(account, cap):
    if not roles_mod.has_cap(account, cap):
        raise PermissionError("role %s lacks %s" % (account["role"], cap))


def require_hotel_account(account):
    if not account["hotel_id"]:
        raise PermissionError("hotel-scoped action")


def _row(conn, table, row_id, hotel_id):
    try:
        row_id = int(row_id)
    except (TypeError, ValueError):
        raise LookupError("not found")
    if not hotel_id:
        raise LookupError("not found")
    row = conn.execute(
        "SELECT * FROM %s WHERE id=?" % table, (row_id,)).fetchone()
    if row is None or row["hotel_id"] is None or \
            int(row["hotel_id"]) != int(hotel_id):
        raise LookupError("not found")
    return row


def _person(conn, account, person_id, roles=None):
    row = _row(conn, "accounts", person_id, account["hotel_id"])
    if not row["active"]:
        raise ValueError("this person is deactivated")
    if roles and row["role"] not in roles:
        raise ValueError("this person cannot take this task")
    return row


def _log(conn, account, date, action, room_id=None, started_at=None,
         finished_at=None, details=""):
    number = ""
    if room_id:
        r = conn.execute("SELECT number FROM rooms WHERE id=?",
                         (room_id,)).fetchone()
        number = r["number"] if r else ""
    conn.execute(
        "INSERT INTO day_log(hotel_id, date, at, actor_id, action, "
        "room_number, started_at, finished_at, details) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (account["hotel_id"], date, _iso(), account["id"], action, number,
         started_at, finished_at, (details or "")[:300]))


def _emit(conn, hotel_id, event, data):
    """Queue an integration event (webhooks); never fails the action."""
    if _external_off():
        return
    try:
        from . import integrations
        integrations.emit(conn, hotel_id, event, data)
    except Exception:  # pragma: no cover - integrations must not block
        pass


def _room_number(conn, room_id):
    r = conn.execute("SELECT number FROM rooms WHERE id=?",
                     (room_id,)).fetchone() if room_id else None
    return r["number"] if r else None


# ---------------------------------------------------------------- hotels

def create_hotel(conn, account, name, enabled_roles, timezone_name=None,
                 planned_rooms=0):
    require_cap(account, "hotels.manage")
    name = _text(name, 120, "hotel name")
    tz_name = timezone_name or clock.DEFAULT_TZ
    if not clock.valid_tz(tz_name):
        raise ValueError("unknown time zone")
    roles = [r for r in enabled_roles if r]
    for role in roles:
        if role not in roles_mod.ROLES or roles_mod.scope(role) != "hotel":
            raise ValueError("not a hotel role: %s" % role)
    if "GM" not in roles:
        roles.append("GM")
    planned = int(planned_rooms or 0)
    if not 0 <= planned <= 20000:
        raise ValueError("bad number of rooms")
    cur = conn.execute(
        "INSERT INTO hotels(name, created_at, timezone, planned_rooms) "
        "VALUES (?,?,?,?)", (name, _iso(), tz_name, planned))
    hotel_id = cur.lastrowid
    for role in roles:
        conn.execute(
            "INSERT OR IGNORE INTO hotel_roles(hotel_id, role) VALUES (?,?)",
            (hotel_id, role))
    conn.commit()
    return hotel_id


def set_hotel_role_enabled(conn, account, hotel_id, role, enabled):
    """Owner toggles a role.  Switching a role off closes its accounts
    at once (their sessions stop resolving)."""
    require_cap(account, "hotels.manage")
    if role not in roles_mod.ROLES or roles_mod.scope(role) != "hotel":
        raise ValueError("not a hotel role")
    if role == "GM" and not enabled:
        raise ValueError("the General Manager role cannot be switched off")
    if conn.execute("SELECT 1 FROM hotels WHERE id=?",
                    (hotel_id,)).fetchone() is None:
        raise LookupError("not found")
    if enabled:
        conn.execute(
            "INSERT OR IGNORE INTO hotel_roles(hotel_id, role) VALUES (?,?)",
            (hotel_id, role))
    else:
        conn.execute("DELETE FROM hotel_roles WHERE hotel_id=? AND role=?",
                     (hotel_id, role))
        for acc in conn.execute(
                "SELECT id FROM accounts WHERE hotel_id=? AND role=?",
                (hotel_id, role)).fetchall():
            conn.execute("DELETE FROM sessions WHERE account_id=?",
                         (acc["id"],))
            auth.bump_security_version(conn, acc["id"])
    conn.commit()


def set_hotel_timezone(conn, account, hotel_id, tz_name):
    if not (roles_mod.has_cap(account, "hotels.manage") or (
            roles_mod.has_cap(account, "settings.manage")
            and account["hotel_id"] == int(hotel_id))):
        raise PermissionError("not allowed")
    if not clock.valid_tz(tz_name):
        raise ValueError("unknown time zone")
    conn.execute("UPDATE hotels SET timezone=? WHERE id=?",
                 (tz_name, hotel_id))
    conn.commit()


def hotel_enabled_roles(conn, hotel_id):
    return [r["role"] for r in conn.execute(
        "SELECT role FROM hotel_roles WHERE hotel_id=? ORDER BY role",
        (hotel_id,))]


def hotel_superiors(conn, hotel_id):
    """This hotel's own reporting lines: {role: superior role} with ''
    for "nobody above".  Roles without a row keep the built-in
    roles.SUPERIOR line (owner remark, 09.12 late: the pyramid is a
    default, the hotel's structure is its own configuration)."""
    return {r["role"]: r["superior_role"] for r in conn.execute(
        "SELECT role, superior_role FROM hotel_superiors WHERE "
        "hotel_id=?", (hotel_id,))}


def set_hotel_superiors(conn, account, hotel_id, mapping):
    """Save reporting lines for one hotel.  `mapping`: role -> '' (back
    to the built-in default), 'none' (nobody above in this hotel) or a
    superior role.  The Owner (hotels.manage) sets any hotel; a hotel
    manager (settings.manage) only his own.  Lines may not run in a
    circle and may only point at roles the hotel has enabled."""
    if roles_mod.has_cap(account, "hotels.manage"):
        pass
    elif roles_mod.has_cap(account, "settings.manage") and \
            account["hotel_id"] == hotel_id:
        pass
    else:
        raise PermissionError("not your hotel")
    if conn.execute("SELECT 1 FROM hotels WHERE id=?",
                    (hotel_id,)).fetchone() is None:
        raise LookupError("not found")
    enabled = set(hotel_enabled_roles(conn, hotel_id))
    merged = dict(roles_mod.SUPERIOR)
    merged.update(hotel_superiors(conn, hotel_id))
    for role, sup in (mapping or {}).items():
        if role not in roles_mod.ROLES or \
                roles_mod.scope(role) != "hotel" or role == "GM":
            raise ValueError("not a hotel role")
        if sup == "":
            merged.pop(role, None)
            merged[role] = roles_mod.SUPERIOR.get(role)
            conn.execute("DELETE FROM hotel_superiors WHERE hotel_id=? "
                         "AND role=?", (hotel_id, role))
            continue
        if sup == "none":
            merged[role] = None
            conn.execute("INSERT OR REPLACE INTO hotel_superiors"
                         "(hotel_id, role, superior_role) VALUES "
                         "(?,?,'')", (hotel_id, role))
            continue
        if sup == role or sup not in enabled:
            raise ValueError("the superior must be another role of "
                             "this hotel")
        merged[role] = sup
        conn.execute("INSERT OR REPLACE INTO hotel_superiors"
                     "(hotel_id, role, superior_role) VALUES (?,?,?)",
                     (hotel_id, role, sup))
    for role in merged:
        seen, cur = set(), merged.get(role)
        while cur:
            if cur in seen:
                conn.rollback()
                raise ValueError("the reporting lines run in a circle")
            seen.add(cur)
            cur = merged.get(cur)
    conn.commit()


def list_hotels(conn, account):
    if not (roles_mod.has_cap(account, "hotels.manage")
            or roles_mod.has_cap(account, "platform.view_hotels")):
        raise PermissionError("platform only")
    return conn.execute("SELECT * FROM hotels ORDER BY name").fetchall()



# ---------------------------------------------------------------- chains
# A chain is only a heading in the owner's hotel list: one owner, several
# hotels.  It opens no data to anybody (a regional manager role, if it
# comes, will be built on top of it later).

def list_chains(conn, account):
    require_cap(account, "hotels.manage")
    return conn.execute(
        "SELECT c.*, (SELECT COUNT(*) FROM hotels h WHERE h.chain_id=c.id) "
        "AS hotels FROM chains c ORDER BY c.name").fetchall()


def save_chain(conn, account, name, owner_name="", owner_contact="",
               note="", chain_id=None):
    require_cap(account, "hotels.manage")
    name = _text(name, 120, "chain name")
    owner_name = (owner_name or "").strip()[:120]
    owner_contact = (owner_contact or "").strip()[:200]
    note = (note or "").strip()[:500]
    clash = conn.execute(
        "SELECT id FROM chains WHERE lower(name)=lower(?) AND id<>?",
        (name, int(chain_id or 0))).fetchone()
    if clash:
        raise ValueError(_("A chain with this name already exists."))
    if chain_id:
        cur = conn.execute(
            "UPDATE chains SET name=?, owner_name=?, owner_contact=?, note=? "
            "WHERE id=?", (name, owner_name, owner_contact, note,
                           int(chain_id)))
        if not cur.rowcount:
            raise LookupError("chain")
        conn.commit()
        return int(chain_id)
    cur = conn.execute(
        "INSERT INTO chains(name, owner_name, owner_contact, note, "
        "created_at) VALUES (?,?,?,?,?)",
        (name, owner_name, owner_contact, note, _iso()))
    conn.commit()
    return cur.lastrowid


def delete_chain(conn, account, chain_id):
    """Removes the heading only: its hotels become independent again."""
    require_cap(account, "hotels.manage")
    row = conn.execute("SELECT * FROM chains WHERE id=?",
                       (int(chain_id),)).fetchone()
    if row is None:
        raise LookupError("chain")
    conn.execute("UPDATE hotels SET chain_id=NULL WHERE chain_id=?",
                 (row["id"],))
    conn.execute("DELETE FROM chains WHERE id=?", (row["id"],))
    conn.commit()
    return row


def set_hotel_chain(conn, account, hotel_id, chain_id):
    require_cap(account, "hotels.manage")
    chain_id = int(chain_id) if chain_id else None
    if chain_id and conn.execute("SELECT 1 FROM chains WHERE id=?",
                                 (chain_id,)).fetchone() is None:
        raise LookupError("chain")
    cur = conn.execute("UPDATE hotels SET chain_id=? WHERE id=?",
                       (chain_id, int(hotel_id)))
    if not cur.rowcount:
        raise LookupError("hotel")
    conn.commit()


# ----------------------------------------------------------------- staff

def hotel_staff(conn, account, include_inactive=True):
    require_cap(account, "staff.view")
    sql = ("SELECT id, email, username, phone, full_name, role, color, "
           "active, "
           "hourly_rate, totp_enabled FROM accounts WHERE hotel_id=?")
    if not include_inactive:
        sql += " AND active=1"
    return conn.execute(sql + " ORDER BY full_name",
                        (account["hotel_id"],)).fetchall()


def people_for_assignment(conn, account, roles):
    """Active people of the hotel in the given roles -- for assignment
    pickers.  Needs only the right to assign, not the staff list."""
    if not (roles_mod.has_cap(account, "rooms.assign")
            or roles_mod.has_cap(account, "tickets.manage")
            or roles_mod.has_cap(account, "guest_requests.manage")
            or roles_mod.has_cap(account, "laundry.manage")):
        raise PermissionError("not allowed")
    marks = ",".join("?" for _ in roles)
    return conn.execute(
        "SELECT id, full_name, role, color FROM accounts WHERE hotel_id=? "
        "AND active=1 AND role IN (%s) ORDER BY full_name" % marks,
        [account["hotel_id"]] + list(roles)).fetchall()


def create_staff(conn, account, *, full_name, role, email="", phone="",
                 password="", hourly_rate=0, username=""):
    """Only the General Manager (staff.manage) creates people.  Everyone
    gets a temporary password that must be changed at first sign-in;
    people without an e-mail (housekeepers, usually) sign in with a
    login name instead."""
    require_cap(account, "staff.manage")
    require_hotel_account(account)
    if role not in roles_mod.assignable_roles(account["role"]):
        raise PermissionError("role cannot be assigned")
    return auth.create_account(
        conn, email=email, full_name=_text(full_name, 120, "name"),
        role=role, password=password or None, hotel_id=account["hotel_id"],
        created_by=account["id"], phone=phone, username=username,
        must_change=True,
        hourly_rate=hourly_rate, color=_person_colour(conn, account))


_PALETTE = ["#2f5aa8", "#177a45", "#a8322a", "#64449b", "#9a6a08",
            "#0f7c8c", "#c2410c", "#4d7c0f", "#be185d", "#1d4ed8"]


def _person_colour(conn, account):
    n = conn.execute("SELECT COUNT(*) AS n FROM accounts WHERE hotel_id=?",
                     (account["hotel_id"],)).fetchone()["n"]
    return _PALETTE[n % len(_PALETTE)]


def _staff_target(conn, account, target_id):
    require_cap(account, "staff.manage")
    target = _row(conn, "accounts", target_id, account["hotel_id"])
    if target["id"] == account["id"]:
        raise ValueError("you cannot change your own account here")
    return target


def change_staff_role(conn, account, target_id, role):
    target = _staff_target(conn, account, target_id)
    if role not in roles_mod.assignable_roles(account["role"]):
        raise PermissionError("role cannot be assigned")
    auth.set_role(conn, target["id"], role, hotel_id=account["hotel_id"])


def set_staff_active(conn, account, target_id, active):
    target = _staff_target(conn, account, target_id)
    auth.set_active(conn, target["id"], active)


def reset_staff_password(conn, account, target_id, temp_password):
    target = _staff_target(conn, account, target_id)
    auth.set_password(conn, target["id"], temp_password, must_change=True)


def update_staff_details(conn, account, target_id, *, phone=None,
                         hourly_rate=None):
    require_cap(account, "staff.manage")
    target = _row(conn, "accounts", target_id, account["hotel_id"])
    if phone is not None:
        conn.execute("UPDATE accounts SET phone=? WHERE id=?",
                     (auth.normalise_phone(phone), target["id"]))
    if hourly_rate is not None:
        rate = float(hourly_rate)
        if rate < 0 or rate > 1000:
            raise ValueError("bad hourly rate")
        conn.execute("UPDATE accounts SET hourly_rate=? WHERE id=?",
                     (rate, target["id"]))
    conn.commit()


# ------------------------------------------------------------- vacation

MAX_VACATION_DAYS = 62


def vacation_deputy(conn, hotel_id, on_date=None):
    on_date = on_date or clock.hotel_today(conn, hotel_id)
    row = conn.execute(
        "SELECT id FROM vacation_windows WHERE hotel_id=? AND "
        "cancelled_at='' AND start_date<=? AND end_date>=?",
        (hotel_id, on_date, on_date)).fetchone()
    if row is None:
        return None
    return roles_mod.vacation_deputy_role(hotel_enabled_roles(conn, hotel_id))


def create_vacation(conn, account, start, end, hotel_id=None):
    """The GM sets his own vacation window; the platform Owner can set
    one for any hotel."""
    if roles_mod.has_cap(account, "hotels.manage") and hotel_id:
        hid = int(hotel_id)
    else:
        require_cap(account, "vacation.manage")
        if account["role"] != "GM":
            raise PermissionError("only the General Manager")
        hid = account["hotel_id"]
    start, end = _date(start), _date(end)
    if end < start:
        raise ValueError("the end is before the start")
    days = (date_cls.fromisoformat(end) - date_cls.fromisoformat(start)).days
    if days + 1 > MAX_VACATION_DAYS:
        raise ValueError("a vacation window is at most %d days"
                         % MAX_VACATION_DAYS)
    if roles_mod.vacation_deputy_role(hotel_enabled_roles(conn, hid)) is None:
        raise ValueError("no deputy role is enabled in this hotel")
    cur = conn.execute(
        "INSERT INTO vacation_windows(hotel_id, start_date, end_date, "
        "created_by, created_at) VALUES (?,?,?,?,?)",
        (hid, start, end, account["id"], _iso()))
    conn.commit()
    return cur.lastrowid


def cancel_vacation(conn, account, window_id):
    row = conn.execute("SELECT * FROM vacation_windows WHERE id=?",
                       (int(window_id),)).fetchone()
    if row is None:
        raise LookupError("not found")
    if not roles_mod.has_cap(account, "hotels.manage"):
        if account["role"] != "GM" or row["hotel_id"] != account["hotel_id"]:
            raise PermissionError("not allowed")
    conn.execute(
        "UPDATE vacation_windows SET cancelled_at=?, cancelled_by=? "
        "WHERE id=?", (_iso(), account["id"], row["id"]))
    conn.commit()


def list_vacations(conn, hotel_id):
    return conn.execute(
        "SELECT * FROM vacation_windows WHERE hotel_id=? ORDER BY "
        "start_date DESC LIMIT 20", (hotel_id,)).fetchall()


# ------------------------------------------------------------ room stock

def _room_hotel(account, hotel_id):
    """Room stock belongs to the platform Owner (any hotel, through
    `hotels.manage`).  A hotel account would need `roomstock.manage`
    for its own hotel; no role holds that cap since 09.12 (evening),
    so in practice only the Owner passes."""
    if hotel_id is not None and roles_mod.has_cap(account, "hotels.manage"):
        return int(hotel_id)
    require_cap(account, "roomstock.manage")
    require_hotel_account(account)
    if hotel_id is not None and int(hotel_id) != account["hotel_id"]:
        raise PermissionError("another hotel")
    return account["hotel_id"]


def _insert_room(conn, hotel_id, number, building, floor, room_type):
    number = _text(number, 20, "room number")
    try:
        cur = conn.execute(
            "INSERT INTO rooms(hotel_id, number, building, floor, "
            "room_type) VALUES (?,?,?,?,?)",
            (hotel_id, number, (building or "").strip()[:40],
             str(floor or "").strip()[:10], (room_type or "")[:40]))
    except Exception:
        raise ValueError("room %s already exists" % number)
    return cur.lastrowid


def add_room(conn, account, number, building="", floor="", room_type="",
             hotel_id=None):
    hid = _room_hotel(account, hotel_id)
    rid = _insert_room(conn, hid, number, building, floor, room_type)
    conn.commit()
    return rid


def add_room_range(conn, account, prefix, first, last, building="",
                   floor="", room_type="", hotel_id=None):
    first, last = int(first), int(last)
    if last < first or last - first > 500:
        raise ValueError("bad range")
    hid = _room_hotel(account, hotel_id)
    ids = []
    for n in range(first, last + 1):
        ids.append(_insert_room(conn, hid, "%s%d" % (prefix or "", n),
                                building, floor, room_type))
    conn.commit()
    return ids


NUMBERING = {
    "floor2": "Floor + two digits (101, 102 … 201)",
    "floor3": "Floor + three digits (1001, 1002 …)",
    "sequential": "Running numbers across floors (1, 2, 3 …)",
}


def plan_room_numbers(building, floor_from, floor_to, per_floor,
                      numbering="floor2", prefix="", start=1):
    """Room numbers for one building: floors floor_from..floor_to with
    per_floor rooms each, numbered by the chosen scheme.  Every hotel
    is different, so nothing about a particular hotel is built in."""
    floor_from, floor_to = int(floor_from), int(floor_to)
    per_floor, start = int(per_floor), int(start or 1)
    if floor_to < floor_from or not 1 <= per_floor <= 300 or \
            floor_to - floor_from > 120 or start < 0:
        raise ValueError("check the floors and rooms per floor")
    if (floor_to - floor_from + 1) * per_floor > 3000:
        raise ValueError("at most 3000 rooms at a time")
    if numbering not in NUMBERING:
        raise ValueError("unknown numbering")
    if numbering == "floor2" and start + per_floor - 1 > 99:
        raise ValueError("two digits allow at most 99 rooms per floor")
    out, running = [], start
    for floor in range(floor_from, floor_to + 1):
        for n in range(start, start + per_floor):
            if numbering == "floor2":
                number = "%d%02d" % (floor, n)
            elif numbering == "floor3":
                number = "%d%03d" % (floor, n)
            else:
                number = str(running)
                running += 1
            out.append(("%s%s" % (prefix or "", number),
                        (building or "").strip(), str(floor)))
    return out


def add_planned_rooms(conn, account, hotel_id, planned, room_type=""):
    hid = _room_hotel(account, hotel_id)
    existing = {r["number"] for r in conn.execute(
        "SELECT number FROM rooms WHERE hotel_id=?", (hid,))}
    clash = [n for n, _b, _f in planned if n in existing]
    if clash:
        raise ValueError("these numbers already exist: %s"
                         % ", ".join(clash[:15]))
    for number, building, floor in planned:
        _insert_room(conn, hid, number, building, floor, room_type)
    conn.commit()
    return len(planned)


def delete_room(conn, account, room_id, hotel_id=None):
    """Remove a room set up by mistake -- only while it was never used
    on a board, in a ticket or elsewhere."""
    hid = _room_hotel(account, hotel_id)
    room = _row(conn, "rooms", room_id, hid)
    try:
        conn.execute("DELETE FROM rooms WHERE id=?", (room["id"],))
        conn.commit()
    except Exception:
        conn.rollback()
        raise ValueError("room %s is already in use and cannot be "
                         "deleted; take it out of order instead"
                         % room["number"])


def room_stock_summary(conn, hotel_id):
    return conn.execute(
        "SELECT building, floor, COUNT(*) AS n, MIN(number) AS first, "
        "MAX(number) AS last, SUM(out_of_order) AS ooo FROM rooms WHERE "
        "hotel_id=? GROUP BY building, floor ORDER BY building, "
        "CAST(floor AS INTEGER), floor", (hotel_id,)).fetchall()


def set_planned_rooms(conn, account, hotel_id, total):
    require_cap(account, "hotels.manage")
    total = int(total or 0)
    if not 0 <= total <= 20000:
        raise ValueError("bad total")
    conn.execute("UPDATE hotels SET planned_rooms=? WHERE id=?",
                 (total, int(hotel_id)))
    conn.commit()


def set_room_out_of_order(conn, account, room_id, flag, hotel_id=None):
    if hotel_id is None:
        require_cap(account, "roomstock.manage")
        hotel_id = account["hotel_id"]
    else:
        hotel_id = _room_hotel(account, hotel_id)
    room = _row(conn, "rooms", room_id, hotel_id)
    conn.execute("UPDATE rooms SET ooo_manual=? WHERE id=?",
                 (1 if flag else 0, room["id"]))
    _sync_room_ooo(conn, room["id"])
    conn.commit()



def hotel_rooms(conn, account, hotel_id):
    hid = _room_hotel(account, hotel_id)
    return conn.execute(
        "SELECT r.*, (SELECT COUNT(*) FROM day_rooms d WHERE d.room_id=r.id)"
        " AS used FROM rooms r WHERE hotel_id=? ORDER BY building, "
        "CAST(floor AS INTEGER), floor, LENGTH(number), number",
        (hid,)).fetchall()


def list_rooms(conn, account):
    require_cap(account, "rooms.view")
    return conn.execute(
        "SELECT * FROM rooms WHERE hotel_id=? ORDER BY building, floor, "
        "number", (account["hotel_id"],)).fetchall()


# ------------------------------------------------------------- day plan

def load_day(conn, account, day, entries, source="manual", replace=False):
    """Load the day's plan.  `entries` = [(room_number, kind, extra)]
    where extra is a dict that may carry occupied/dnd/urgent/note.
    Unknown room numbers are reported back, never created silently."""
    require_cap(account, "day.manage")
    require_hotel_account(account)
    res = _load_day(conn, account["hotel_id"], account, day, entries,
                    source, replace)
    _replan(conn, account["hotel_id"])
    return res


def _pms_writeback(conn, hotel_id, room_id, status):
    """Queue a room status for the hotel's PMS (sent by the scheduler)."""
    if _external_off():
        return
    from . import pms
    pms.queue_status(conn, hotel_id, _room_number(conn, room_id), status)


def _replan(conn, hotel_id):
    """Re-plan housekeepers' queues after the board changed."""
    from . import hk
    hk.rebalance(conn, hotel_id)


def _load_day(conn, hotel_id, actor, day, entries, source, replace):
    day = _date(day)
    rooms = {r["number"]: r for r in conn.execute(
        "SELECT * FROM rooms WHERE hotel_id=?", (hotel_id,))}
    unknown, updated = [], 0
    for number, kind, extra in entries:
        number = str(number).strip()
        if not number:
            continue
        room = rooms.get(number)
        if room is None:
            unknown.append(number)
            continue
        kind = kind if kind in ROOM_KINDS else "checkout"
        extra = extra or {}
        existing = conn.execute(
            "SELECT * FROM day_rooms WHERE hotel_id=? AND room_id=? AND "
            "date=?", (hotel_id, room["id"], day)).fetchone()
        status = "done" if kind == "vacant_clean" else "pending"
        if kind == "stayover" and _linen_due(conn, hotel_id, room["id"],
                                             day):
            kind = "stayover_full"
        not_before = _local_hm_to_utc(conn, hotel_id, day,
                                      extra.get("not_before"))
        if existing is None:
            conn.execute(
                "INSERT INTO day_rooms(hotel_id, room_id, date, kind, status,"
                " source, occupied, dnd, urgent, note, priority, not_before) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (hotel_id, room["id"], day, kind, status, source,
                 1 if extra.get("occupied") else 0,
                 1 if extra.get("dnd") else 0,
                 1 if extra.get("urgent") else 0,
                 (extra.get("note") or "")[:200],
                 1 if extra.get("priority") else 0, not_before))
            updated += 1
        else:
            # Work already started is never overwritten by a re-import;
            # only the guest-facing flags follow the new data.
            if existing["started_at"] is None and \
                    existing["status"] in ("pending", "done") and \
                    (existing["status"] == "pending" or replace):
                conn.execute(
                    "UPDATE day_rooms SET kind=?, status=?, source=? "
                    "WHERE id=?", (kind, status, source, existing["id"]))
                updated += 1
            for flag in ("occupied", "dnd", "urgent"):
                if flag in extra:
                    conn.execute(
                        "UPDATE day_rooms SET %s=? WHERE id=?" % flag,
                        (1 if extra[flag] else 0, existing["id"]))
            if extra.get("note"):
                conn.execute("UPDATE day_rooms SET note=? WHERE id=?",
                             (extra["note"][:200], existing["id"]))
            # what a manager set by hand wins over the PMS
            manual = existing["priority_manual"] or 0
            if "priority" in extra and not manual & 1:
                conn.execute("UPDATE day_rooms SET priority=? WHERE id=?",
                             (1 if extra["priority"] else 0, existing["id"]))
            if "not_before" in extra and not manual & 2:
                conn.execute("UPDATE day_rooms SET not_before=? WHERE id=?",
                             (not_before, existing["id"]))
    if actor is not None:
        _log(conn, actor, day, "day_loaded",
             details="%s: %d rooms" % (source, updated))
    conn.commit()
    return {"updated": updated, "unknown": unknown}


def _local_hm_to_utc(conn, hotel_id, day, hm):
    if not hm:
        return None
    from datetime import datetime
    try:
        local = datetime.fromisoformat("%s %s" % (day, hm))
    except ValueError:
        return None
    return clock.iso(local.replace(tzinfo=clock.hotel_tz(conn, hotel_id)))


def _linen_due(conn, hotel_id, room_id, day):
    """Full service with fresh linen every N-th night of a stay (hotel
    setting, 0 = off) when the PMS does not say so itself.  Nights are
    counted from the room's consecutive stayover days on the board."""
    from datetime import date as _d
    every = conn.execute("SELECT linen_every_nights FROM hotels WHERE id=?",
                         (hotel_id,)).fetchone()[0] or 0
    if every <= 0:
        return False
    nights, cur = 1, _d.fromisoformat(day)
    while nights < 60:
        cur -= timedelta(days=1)
        prev = conn.execute(
            "SELECT kind FROM day_rooms WHERE hotel_id=? AND room_id=? AND "
            "date=?", (hotel_id, room_id, cur.isoformat())).fetchone()
        if prev is None or prev["kind"] not in ("stayover", "stayover_full"):
            break
        nights += 1
    return nights % every == 0


def parse_manual_day(text):
    """Lines like '101 checkout', '102 stayover dnd', '103' (checkout).
    Separators: spaces, commas, semicolons, tabs."""
    entries = []
    aliases = {"co": "checkout", "c/o": "checkout", "checkout": "checkout",
               "departure": "checkout", "so": "stayover",
               "stayover": "stayover", "full": "stayover_full",
               "stayover_full": "stayover_full", "arrival": "arrival",
               "arr": "arrival", "vacant": "vacant_clean",
               "vacant_clean": "vacant_clean", "vc": "vacant_clean"}
    for raw in (text or "").splitlines():
        parts = [p for p in raw.replace(",", " ").replace(";", " ")
                 .replace("\t", " ").split(" ") if p]
        if not parts:
            continue
        kind = "checkout"
        extra = {}
        for p in parts[1:]:
            low = p.lower()
            if low in aliases:
                kind = aliases[low]
            elif low == "dnd":
                extra["dnd"] = True
            elif low in ("occ", "occupied"):
                extra["occupied"] = True
            elif low in ("urgent", "rush"):
                extra["urgent"] = True
        entries.append((parts[0], kind, extra))
    return entries


def add_all_rooms_to_day(conn, account, day, kind="stayover"):
    require_cap(account, "day.manage")
    rooms = conn.execute(
        "SELECT number FROM rooms WHERE hotel_id=? AND out_of_order=0",
        (account["hotel_id"],)).fetchall()
    return load_day(conn, account, day,
                    [(r["number"], kind, {}) for r in rooms])


def day_board(conn, account, day):
    require_cap(account, "rooms.view")
    rows = conn.execute(
        "SELECT dr.*, r.number, r.building, r.floor, r.room_type, "
        "r.grid_x, r.grid_y, r.out_of_order, "
        "a.full_name AS assignee_name, a.color AS assignee_color, "
        "c.full_name AS checker_name, "
        "(SELECT started_at FROM cleaning_sessions cs WHERE "
        " cs.day_room_id = dr.id AND cs.finished_at IS NULL "
        " ORDER BY cs.id DESC LIMIT 1) AS session_started "
        "FROM day_rooms dr JOIN rooms r ON r.id = dr.room_id "
        "LEFT JOIN accounts a ON a.id = dr.assignee_id "
        "LEFT JOIN accounts c ON c.id = dr.checked_by "
        "WHERE dr.hotel_id=? AND dr.date=? "
        "ORDER BY r.building, r.floor, r.number",
        (account["hotel_id"], _date(day))).fetchall()
    return rows


def assign_room(conn, account, day_room_id, assignee_id):
    require_cap(account, "rooms.assign")
    dr = _row(conn, "day_rooms", day_room_id, account["hotel_id"])
    if dr["status"] != "pending":
        raise ValueError("cleaning already started")
    # the write re-checks the state: a housekeeper may have pressed
    # Start between our read and this write (then the move is refused)
    if assignee_id in ("", None, 0, "0"):
        # back to the system: it will plan the room again
        cur = conn.execute("UPDATE day_rooms SET assignee_id=NULL, pinned=0, "
                           "offered=0 WHERE id=? AND status='pending'",
                           (dr["id"],))
    else:
        target = _person(conn, account, assignee_id, ("HOUSEKEEPER",))
        cur = conn.execute("UPDATE day_rooms SET assignee_id=?, pinned=1, "
                           "offered=0 WHERE id=? AND status='pending'",
                           (target["id"], dr["id"]))
    if cur.rowcount != 1:
        conn.rollback()
        raise ValueError("cleaning already started")
    if assignee_id not in ("", None, 0, "0"):
        _log(conn, account, dr["date"], "room_assigned", dr["room_id"],
             details=target["full_name"])
    conn.commit()
    _replan(conn, account["hotel_id"])


def set_room_flag(conn, account, day_room_id, flag, value):
    """DND / Occupied / Urgent flags from the board."""
    dr = _row(conn, "day_rooms", day_room_id, account["hotel_id"])
    if flag == "dnd":
        require_cap(account, "dnd.manage")
    elif flag in ("occupied", "urgent"):
        require_cap(account, "rooms.status")
    else:
        raise ValueError("unknown flag")
    conn.execute("UPDATE day_rooms SET %s=? WHERE id=?" % flag,
                 (1 if value else 0, dr["id"]))
    _log(conn, account, dr["date"], "%s_%s" % (flag, "on" if value
                                                  else "off"), dr["room_id"])
    conn.commit()
    _replan(conn, account["hotel_id"])


def set_room_status_manual(conn, account, day_room_id, status):
    """A manager sets the status by hand (owner, 13.12): 'done' = ready,
    'pending' = to clean again.  An open cleaning is closed; every
    change is in the day log and goes to the PMS like a normal one."""
    require_cap(account, "rooms.status")
    dr = _row(conn, "day_rooms", day_room_id, account["hotel_id"])
    now = _iso()
    if status == "done":
        conn.execute(
            "UPDATE day_rooms SET status='done', finished_at=COALESCE("
            "finished_at, ?), checked_by=?, checked_at=? WHERE id=?",
            (now, account["id"], now, dr["id"]))
        writeback, action = "inspected", "status_set_ready"
    elif status == "pending":
        conn.execute(
            "UPDATE day_rooms SET status='pending', started_at=NULL, "
            "finished_at=NULL, checked_by=NULL, checked_at=NULL, offered=0 "
            "WHERE id=?", (dr["id"],))
        writeback, action = "dirty", "status_set_to_clean"
    else:
        raise ValueError("unknown status")
    conn.execute("UPDATE cleaning_sessions SET finished_at=? WHERE "
                 "day_room_id=? AND finished_at IS NULL", (now, dr["id"]))
    _log(conn, account, dr["date"], action, dr["room_id"],
         details="%s -> %s" % (dr["status"], status))
    _pms_writeback(conn, account["hotel_id"], dr["room_id"], writeback)
    conn.commit()
    _replan(conn, account["hotel_id"])


def set_room_kind(conn, account, day_room_id, kind):
    require_cap(account, "day.manage")
    if kind not in ROOM_KINDS:
        raise ValueError("unknown kind")
    dr = _row(conn, "day_rooms", day_room_id, account["hotel_id"])
    if dr["status"] != "pending":
        raise ValueError("cleaning already started")
    conn.execute("UPDATE day_rooms SET kind=?, status=? WHERE id=?",
                 (kind, "done" if kind == "vacant_clean" else "pending",
                  dr["id"]))
    conn.commit()


# ------------------------------------------------- cleaning state machine

def _transition(dr, allowed_from):
    if dr["status"] not in allowed_from:
        raise ValueError("room is %s; this step is not possible now"
                         % dr["status"].replace("_", " "))


def start_clean(conn, account, day_room_id, expect_assignee=None):
    """expect_assignee: the housekeeper the phone showed the room to; if
    the room was moved to someone else in the meantime, nothing starts."""
    require_cap(account, "rooms.clean")
    dr = _row(conn, "day_rooms", day_room_id, account["hotel_id"])
    _transition(dr, ("pending",))
    if dr["dnd"]:
        raise ValueError("the room is marked Do not disturb")
    owner = dr["assignee_id"] if expect_assignee is None else expect_assignee
    now = _iso()
    cur = conn.execute(
        "UPDATE day_rooms SET status='in_progress', started_at=?, "
        "finished_at=NULL WHERE id=? AND status='pending' AND dnd=0 AND "
        "assignee_id IS ?", (now, dr["id"], owner))
    if cur.rowcount != 1:
        conn.rollback()
        raise ValueError("somebody changed this room a moment ago")
    conn.execute(
        "INSERT INTO cleaning_sessions(hotel_id, day_room_id, cleaner_id, "
        "recorded_by, started_at) VALUES (?,?,?,?,?)",
        (account["hotel_id"], dr["id"], owner, account["id"], now))
    _log(conn, account, dr["date"], "clean_start", dr["room_id"],
         started_at=now)
    _emit(conn, account["hotel_id"], "room.cleaning_started",
          {"room": _room_number(conn, dr["room_id"]), "date": dr["date"]})
    conn.commit()


def finish_clean(conn, account, day_room_id):
    require_cap(account, "rooms.clean")
    dr = _row(conn, "day_rooms", day_room_id, account["hotel_id"])
    _transition(dr, ("in_progress",))
    now = _iso()
    cur = conn.execute(
        "UPDATE day_rooms SET status='awaiting_check', finished_at=? "
        "WHERE id=? AND status='in_progress'", (now, dr["id"]))
    if cur.rowcount != 1:
        raise ValueError("somebody changed this room a moment ago")
    conn.execute(
        "UPDATE cleaning_sessions SET finished_at=? WHERE day_room_id=? "
        "AND finished_at IS NULL", (now, dr["id"]))
    _log(conn, account, dr["date"], "clean_finish", dr["room_id"],
         started_at=dr["started_at"], finished_at=now)
    from . import remarks          # a photo remark sent the room back
    remarks.on_room_finished(conn, account, dr["id"])
    if _pick_for_inspection(conn, account["hotel_id"], dr["date"]):
        conn.execute("UPDATE day_rooms SET inspect_required=1 WHERE id=?",
                     (dr["id"],))
        # The checker is the person the /inspect poller buzzed.  In a
        # hotel without one, housekeeping's own supervisors hear it --
        # not every manager who happens to hold the capability.
        people = [r[0] for r in conn.execute(
            "SELECT id FROM accounts WHERE hotel_id=? AND active=1 AND "
            "role='CHECKER'", (account["hotel_id"],))]
        if not people:
            people = [r[0] for r in conn.execute(
                "SELECT id FROM accounts WHERE hotel_id=? AND active=1 "
                "AND role IN ('HKS','EHK')", (account["hotel_id"],))]
        for person in people:
            if person != account["id"]:
                notify(conn, account["hotel_id"], person,
                       _("Room %s is waiting for a check") %
                       _room_number(conn, dr["room_id"]),
                       "/inspect/%d" % dr["id"])
    else:
        # not picked for a check: the room is ready for sale at once
        conn.execute("UPDATE day_rooms SET status='done', "
                     "inspect_required=0 WHERE id=?", (dr["id"],))
        _emit(conn, account["hotel_id"], "room.ready",
              {"room": _room_number(conn, dr["room_id"]),
               "date": dr["date"]})
        _pms_writeback(conn, account["hotel_id"], dr["room_id"], "clean")
    conn.commit()


_rand = random.random     # replaced in tests


def inspect_percent(conn, hotel_id):
    """Share of cleaned rooms a person must check before sale.  Hotels
    with a Room Checker check every room; without one, a manager checks
    25% unless the hotel sets another share."""
    h = conn.execute("SELECT inspect_percent FROM hotels WHERE id=?",
                     (hotel_id,)).fetchone()
    if h["inspect_percent"] is not None:
        return max(0, min(100, int(h["inspect_percent"])))
    return 100 if "CHECKER" in hotel_enabled_roles(conn, hotel_id) else 25


def _pick_for_inspection(conn, hotel_id, day):
    pct = inspect_percent(conn, hotel_id)
    if pct >= 100:
        return True
    if pct <= 0:
        return False
    row = conn.execute(
        "SELECT COUNT(*) AS n, SUM(inspect_required) AS k FROM day_rooms "
        "WHERE hotel_id=? AND date=? AND status IN ('done', "
        "'awaiting_check')", (hotel_id, day)).fetchone()
    finished, picked = row["n"] or 0, row["k"] or 0
    # random, so nobody can guess which room is checked, but never
    # falling behind the share for the day
    if picked < int(finished * pct / 100.0):
        return True
    return _rand() < pct / 100.0


def add_inspection_photo(conn, account, day_room_id, stored_name,
                         content_type, client_id=None):
    require_cap(account, "inspections.perform")
    dr = _row(conn, "day_rooms", day_room_id, account["hotel_id"])
    if dr["status"] != "awaiting_check":
        raise ValueError("this room is not waiting for a check")
    try:
        conn.execute(
            "INSERT INTO clean_photos(hotel_id, day_room_id, phase, "
            "stored_name, content_type, uploaded_by, uploaded_at, attempt, "
            "client_id) VALUES (?,?,'inspection',?,?,?,?,?,?)",
            (account["hotel_id"], dr["id"], stored_name, content_type,
             account["id"], _iso(), dr["returned_count"], client_id))
    except Exception:
        if client_id:                     # the phone sent it twice
            conn.rollback()
            return False
        raise
    conn.commit()
    return True


def inspection_photos(conn, day_room_id):
    return conn.execute(
        "SELECT * FROM clean_photos WHERE day_room_id=? AND phase="
        "'inspection' AND attempt=(SELECT returned_count FROM day_rooms "
        "WHERE id=?) ORDER BY id", (day_room_id, day_room_id)).fetchall()


def check_room(conn, account, day_room_id, passed=True, note=""):
    require_cap(account, "inspections.perform")
    dr = _row(conn, "day_rooms", day_room_id, account["hotel_id"])
    _transition(dr, ("awaiting_check",))
    if not inspection_photos(conn, dr["id"]):
        raise ValueError("take at least one photo of the check")
    if passed:
        conn.execute(
            "UPDATE day_rooms SET status='done', checked_by=?, checked_at=? "
            "WHERE id=? AND status='awaiting_check'",
            (account["id"], _iso(), dr["id"]))
        _log(conn, account, dr["date"], "room_checked", dr["room_id"])
        _emit(conn, account["hotel_id"], "room.ready",
              {"room": _room_number(conn, dr["room_id"]),
               "date": dr["date"]})
        _pms_writeback(conn, account["hotel_id"], dr["room_id"],
                       "inspected")
    else:
        conn.execute(
            "UPDATE day_rooms SET status='pending', started_at=NULL, "
            "finished_at=NULL, returned_count=returned_count+1, "
            # back to the same housekeeper, first in her queue
            "priority=1, pinned=CASE WHEN assignee_id IS NULL THEN 0 "
            "ELSE 1 END, offered=0 "
            "WHERE id=? AND status='awaiting_check'", (dr["id"],))
        _log(conn, account, dr["date"], "room_returned", dr["room_id"],
             details=note)
        _pms_writeback(conn, account["hotel_id"], dr["room_id"], "dirty")
    conn.commit()
    if not passed:
        _replan(conn, account["hotel_id"])


# ---------------------------------------------------------------- photos

ALLOWED_IMAGES = {b"\xff\xd8\xff": ("image/jpeg", ".jpg"),
                  b"\x89PNG\r\n\x1a\n": ("image/png", ".png")}
MAX_PHOTO_BYTES = 10 * 1024 * 1024


def sniff_image(data):
    if len(data) > MAX_PHOTO_BYTES:
        raise ValueError("the photo is larger than 10 MB")
    for magic, kind in ALLOWED_IMAGES.items():
        if data.startswith(magic):
            return kind
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ("image/webp", ".webp")
    raise ValueError("only JPEG, PNG or WebP photos are accepted")


PHOTO_KEEP_DAYS = 7       # owner, 08.12: cleaning photos kept 7 days


def purge_old_photos(conn, storage_dir, days=PHOTO_KEEP_DAYS):
    """Delete cleaning, inspection and problem photos older than `days`
    (files and rows).  Lost & found photos stay with their item."""
    import os
    cutoff = clock.iso(clock.now_utc() - timedelta(days=days))
    gone = 0
    for table in ("clean_photos", "ticket_photos"):
        rows = conn.execute("SELECT id, stored_name FROM %s WHERE "
                            "uploaded_at<?" % table, (cutoff,)).fetchall()
        for r in rows:
            path = os.path.join(storage_dir, os.path.basename(
                r["stored_name"]))
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            gone += 1
        if rows:
            if table == "clean_photos":
                conn.execute("UPDATE spot_check_tasks SET photo_id=NULL "
                             "WHERE photo_id IN (SELECT id FROM clean_photos "
                             "WHERE uploaded_at<?)", (cutoff,))
            conn.execute("DELETE FROM %s WHERE uploaded_at<?" % table,
                         (cutoff,))
    # remark photos: only once the remark is fixed (an open remark keeps
    # its photo, or nobody could see what to fix)
    rows = conn.execute(
        "SELECT p.id, p.stored_name FROM remark_photos p JOIN remarks m ON "
        "m.id=p.remark_id WHERE p.uploaded_at<? AND m.status='fixed' AND "
        "m.fixed_at<?", (cutoff, cutoff)).fetchall()
    for r in rows:
        try:
            os.remove(os.path.join(storage_dir, os.path.basename(
                r["stored_name"])))
        except FileNotFoundError:
            pass
        conn.execute("DELETE FROM remark_photos WHERE id=?", (r["id"],))
        gone += 1
    conn.execute("DELETE FROM upload_receipts WHERE created_at<?", (cutoff,))
    conn.commit()
    return gone


def add_clean_photo(conn, account, day_room_id, phase, stored_name,
                    content_type, client_id=None):
    require_cap(account, "photos.upload")
    if phase not in ("before", "after", "inspection"):
        raise ValueError("bad phase")
    dr = _row(conn, "day_rooms", day_room_id, account["hotel_id"])
    cur = conn.execute(
        "INSERT INTO clean_photos(hotel_id, day_room_id, phase, "
        "stored_name, content_type, uploaded_by, uploaded_at, attempt, "
        "client_id) VALUES (?,?,?,?,?,?,?,?,?)",
        (account["hotel_id"], dr["id"], phase, stored_name, content_type,
         account["id"], _iso(), dr["returned_count"], client_id))
    conn.commit()
    return cur.lastrowid


def get_photo(conn, account, photo_id):
    require_cap(account, "photos.view")
    return _row(conn, "clean_photos", photo_id, account["hotel_id"])



PHOTO_KINDS = ("before", "after", "inspection", "repair", "found")


def photo_feed(conn, account, date_from, date_to, kind="", room="",
               person=None, newest=True, limit=60, offset=0):
    """Every photo of the hotel in one list, sorted by the moment it was
    taken: cleaning (before/after), room checks, repairs and Lost & Found.
    Dates are hotel-local; returns (rows, total).  Each row: source, id,
    kind, at (UTC), room, who, what."""
    require_cap(account, "photos.view")
    hid = account["hotel_id"]
    start = _local_hm_to_utc(conn, hid, _date(date_from), "00:00")
    from datetime import date as _d, timedelta as _td
    end = _local_hm_to_utc(conn, hid, (_d.fromisoformat(_date(date_to))
                                        + _td(days=1)).isoformat(), "00:00")
    parts, args = [], []
    if kind in ("", "before", "after", "inspection"):
        q = ("SELECT 'clean' AS source, p.id, p.phase AS kind, p.uploaded_at "
             "AS at, r.number AS room, a.full_name AS who, a.id AS who_id, "
             "dr.kind AS what FROM clean_photos p JOIN day_rooms dr ON "
             "dr.id=p.day_room_id JOIN rooms r ON r.id=dr.room_id JOIN "
             "accounts a ON a.id=p.uploaded_by WHERE p.hotel_id=? AND "
             "p.uploaded_at>=? AND p.uploaded_at<?")
        a = [hid, start, end]
        if kind:
            q += " AND p.phase=?"
            a.append(kind)
        parts.append(q)
        args += a
    if kind in ("", "repair") and roles_mod.has_cap(account, "tickets.view"):
        parts.append(
            "SELECT 'ticket' AS source, p.id, 'repair' AS kind, p.uploaded_at AS at, "
            "COALESCE(r.number, '') AS room, a.full_name AS who, a.id AS "
            "who_id, t.title AS what FROM "
            "ticket_photos p JOIN tickets t ON t.id=p.ticket_id LEFT JOIN "
            "rooms r ON r.id=t.room_id JOIN accounts a ON a.id=p.uploaded_by "
            "WHERE p.hotel_id=? AND p.uploaded_at>=? AND p.uploaded_at<?")
        args += [hid, start, end]
    if kind in ("", "found") and roles_mod.has_cap(account,
                                                   "lostfound.view"):
        parts.append(
            "SELECT 'found' AS source, p.id, 'found' AS kind, p.uploaded_at AS at, "
            "COALESCE(r.number, '') AS room, a.full_name AS who, a.id AS "
            "who_id, l.description AS what FROM "
            "lostfound_photos p JOIN lost_found l ON l.id=p.item_id LEFT JOIN "
            "rooms r ON r.id=l.room_id JOIN accounts a ON a.id=p.uploaded_by "
            "WHERE p.hotel_id=? AND p.uploaded_at>=? AND p.uploaded_at<?")
        args += [hid, start, end]
    if not parts:
        return [], 0
    sql = "SELECT * FROM (%s) WHERE 1=1" % " UNION ALL ".join(parts)
    if room:
        sql += " AND room=?"
        args.append(str(room).strip()[:20])
    if person:
        sql += " AND who_id=?"
        args.append(int(person))
    total = conn.execute("SELECT COUNT(*) FROM (%s)" % sql,
                         args).fetchone()[0]
    sql += " ORDER BY at %s, id %s LIMIT ? OFFSET ?" % (
        ("DESC",) * 2 if newest else ("ASC",) * 2)
    rows = conn.execute(sql, args + [int(limit), int(offset)]).fetchall()
    return rows, total


def photo_file_row(conn, account, source, photo_id):
    """The stored file of one photo from the feed, with the same rights."""
    table = {"clean": ("clean_photos", "photos.view"),
             "ticket": ("ticket_photos", "tickets.view"),
             "found": ("lostfound_photos", "lostfound.view")}.get(source)
    if table is None:
        raise LookupError("photo")
    require_cap(account, table[1])
    row = conn.execute("SELECT * FROM %s WHERE id=? AND hotel_id=?"
                       % table[0], (int(photo_id),
                                    account["hotel_id"])).fetchone()
    if row is None:
        raise LookupError("photo")
    return row


# --------------------------------------------------------------- day log

def day_log(conn, account, day, person_id=None, time_from=None,
            time_to=None):
    """Journal of a hotel-day; time filters are hotel-local HH:MM."""
    require_cap(account, "daylog.view")
    sql = ("SELECT dl.*, a.full_name AS actor_name, a.role AS actor_role "
           "FROM day_log dl JOIN accounts a ON a.id = dl.actor_id "
           "WHERE dl.hotel_id=? AND dl.date=?")
    args = [account["hotel_id"], _date(day)]
    if person_id:
        sql += " AND dl.actor_id=?"
        args.append(int(person_id))
    rows = conn.execute(sql + " ORDER BY dl.at, dl.id", args).fetchall()
    out = []
    for r in rows:
        hm = clock.local_hm(conn, account["hotel_id"], r["at"]
                            or r["started_at"])
        if time_from and hm and hm < time_from:
            continue
        if time_to and hm and hm > time_to:
            continue
        out.append((hm, r))
    return out


# --------------------------------------------------------------- tickets

def create_ticket(conn, account, title, details="", urgency="normal",
                  room_id=None, source="manual", announce=True):
    require_cap(account, "tickets.create")
    require_hotel_account(account)
    if urgency not in ("low", "normal", "urgent"):
        urgency = "normal"
    if room_id:
        _row(conn, "rooms", room_id, account["hotel_id"])
    cur = conn.execute(
        "INSERT INTO tickets(hotel_id, room_id, title, details, urgency, "
        "source, created_by, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (account["hotel_id"], int(room_id) if room_id else None,
         _text(title, 200, "title"), (details or "")[:2000], urgency,
         source, account["id"], _iso()))
    _log(conn, account, today(conn, account), "ticket_created",
         int(room_id) if room_id else None, details=title[:100])
    _emit(conn, account["hotel_id"], "ticket.created",
          {"id": cur.lastrowid, "title": title[:200], "urgency": urgency,
           "room": _room_number(conn, int(room_id) if room_id else None)})
    if announce and urgency == "urgent":
        # The /fix poller always buzzed for this; now it is a real
        # notification too, so a closed phone hears the same event.
        # Guest requests announce themselves to their own audience.
        _notify_maintenance(conn, account["hotel_id"],
                            _("Urgent repair: %s") % title[:200],
                            "/fix/%d" % cur.lastrowid,
                            skip=account["id"])
    conn.commit()
    return cur.lastrowid


def _notify_maintenance(conn, hotel_id, text, link, skip=None,
                        assignee_id=None):
    if assignee_id:
        people = [assignee_id]
    else:
        people = [r[0] for r in conn.execute(
            "SELECT id FROM accounts WHERE hotel_id=? AND "
            "role='MAINTENANCE' AND active=1", (hotel_id,))]
    for person in people:
        if person != skip:
            notify(conn, hotel_id, person, text, link)


def _ticket_visible(account, ticket):
    if ticket["deleted_at"]:
        return False
    if roles_mod.has_cap(account, "tickets.manage"):
        return True
    if roles_mod.has_cap(account, "tickets.work") and \
            not roles_mod.has_cap(account, "tickets.manage"):
        # his own tickets, and the ones nobody has taken yet
        return ticket["assignee_id"] in (account["id"], None)
    if roles_mod.has_cap(account, "tickets.view"):
        return True
    return ticket["created_by"] == account["id"]


def get_ticket(conn, account, ticket_id):
    ticket = _row(conn, "tickets", ticket_id, account["hotel_id"])
    if not _ticket_visible(account, ticket):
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
        "WHERE t.hotel_id=? AND t.deleted_at='' ORDER BY "
        "CASE t.triage WHEN 'ooo' THEN 0 WHEN 'urgent' THEN 1 ELSE 2 END, "
        "t.created_at DESC", (account["hotel_id"],)).fetchall()
    day = today(conn, account)
    out = []
    for t in rows:
        if not _ticket_visible(account, t):
            continue
        if t["status"] == "closed":
            closed_local = clock.to_local(conn, account["hotel_id"],
                                          t["closed_at"])
            if not include_closed_today or closed_local is None or \
                    closed_local.date().isoformat() != day:
                continue
        out.append(t)
    return out


def room_tickets(conn, account, room_id, closed_days=7):
    """Tickets for one room card (owner, 10.12): every open ticket this
    account may already see, then the last week of closed ones.

    Record visibility is exactly the ticket list's rule.  In particular,
    a technician sees his own and unassigned work, not a colleague's;
    opening a room must never widen anybody's rights.
    """
    if not roles_mod.has_cap(account, "tickets.view"):
        return []
    room = _row(conn, "rooms", room_id, account["hotel_id"])
    rows = conn.execute(
        "SELECT t.*, r.number AS room_number, "
        "c.full_name AS creator_name, a.full_name AS assignee_name, "
        "x.full_name AS closed_by_name "
        "FROM tickets t JOIN rooms r ON r.id=t.room_id "
        "JOIN accounts c ON c.id=t.created_by "
        "LEFT JOIN accounts a ON a.id=t.assignee_id "
        "LEFT JOIN accounts x ON x.id=t.closed_by "
        "WHERE t.hotel_id=? AND t.room_id=? AND t.deleted_at='' "
        "ORDER BY CASE WHEN t.status='closed' THEN 1 ELSE 0 END, "
        "CASE t.triage WHEN 'ooo' THEN 0 WHEN 'urgent' THEN 1 "
        "WHEN 'deferred' THEN 3 ELSE 2 END, "
        "CASE t.urgency WHEN 'urgent' THEN 0 WHEN 'normal' THEN 1 "
        "ELSE 2 END, COALESCE(t.closed_at, t.created_at) DESC, t.id DESC",
        (account["hotel_id"], room["id"])).fetchall()
    cutoff = date_cls.fromisoformat(today(conn, account)) - timedelta(
        days=max(1, int(closed_days)) - 1)
    out = []
    for ticket in rows:
        if not _ticket_visible(account, ticket):
            continue
        if ticket["status"] == "closed":
            closed = clock.to_local(conn, account["hotel_id"],
                                    ticket["closed_at"])
            if closed is None or closed.date() < cutoff:
                continue
        out.append(ticket)
    return out


def ticket_notes(conn, account, ticket):
    """Real notes attached to a ticket, without inventing a comment
    thread the product does not have.

    A ticket's own ``details`` is its description.  Photo remarks and
    guest requests can also carry the words that created it and a note
    written when the work was finished; exact text already present in
    the description is not repeated.  Returns ``(kind, text, who, at)``.
    """
    if not roles_mod.has_cap(account, "tickets.view") or \
            ticket["hotel_id"] != account["hotel_id"] or \
            not _ticket_visible(account, ticket):
        return []
    details = ticket["details"] or ""
    notes = []
    for r in conn.execute(
            "SELECT m.text, m.fix_note, m.created_at, m.fixed_at, "
            "c.full_name AS creator_name, f.full_name AS fixer_name "
            "FROM remarks m JOIN accounts c ON c.id=m.created_by "
            "LEFT JOIN accounts f ON f.id=m.fixed_by "
            "WHERE m.hotel_id=? AND m.ticket_id=? ORDER BY m.id",
            (account["hotel_id"], ticket["id"])):
        if r["text"] and r["text"] not in details:
            notes.append(("remark", r["text"], r["creator_name"],
                          r["created_at"]))
        if r["fix_note"] and r["fix_note"] not in details:
            notes.append(("fixed", r["fix_note"],
                          r["fixer_name"] or "", r["fixed_at"]))
    for g in conn.execute(
            "SELECT g.text, g.done_note, g.created_at, g.done_at, "
            "c.full_name AS creator_name, d.full_name AS done_by_name "
            "FROM guest_requests g JOIN accounts c ON c.id=g.created_by "
            "LEFT JOIN accounts d ON d.id=g.done_by "
            "WHERE g.hotel_id=? AND g.ticket_id=? AND g.deleted_at='' "
            "ORDER BY g.id", (account["hotel_id"], ticket["id"])):
        if g["text"] and g["text"] not in details:
            notes.append(("guest", g["text"], g["creator_name"],
                          g["created_at"]))
        if g["done_note"] and g["done_note"] not in details:
            notes.append(("fixed", g["done_note"],
                          g["done_by_name"] or "", g["done_at"]))
    return notes


def assign_ticket(conn, account, ticket_id, assignee_id):
    require_cap(account, "tickets.manage")
    ticket = _row(conn, "tickets", ticket_id, account["hotel_id"])
    target = _person(conn, account, assignee_id, ("MAINTENANCE",))
    conn.execute("UPDATE tickets SET assignee_id=? WHERE id=?",
                 (target["id"], ticket["id"]))
    if ticket["assignee_id"] != target["id"] and \
            ticket["status"] != "closed":
        notify(conn, account["hotel_id"], target["id"],
               _("Repair ticket for you: %s") % ticket["title"],
               "/fix/%d" % ticket["id"])
    conn.commit()


def claim_ticket(conn, account, ticket_id):
    """Maintenance takes a ticket nobody has taken yet."""
    require_cap(account, "tickets.work")
    ticket = _row(conn, "tickets", ticket_id, account["hotel_id"])
    if ticket["deleted_at"] or ticket["status"] == "closed":
        raise LookupError("not found")
    cur = conn.execute("UPDATE tickets SET assignee_id=?, taken_at=? "
                       "WHERE id=? AND assignee_id IS NULL",
                       (account["id"], _iso(), ticket["id"]))
    if not cur.rowcount:
        raise ValueError("somebody has already taken this ticket")
    _log(conn, account, today(conn, account), "ticket_taken",
         ticket["room_id"], details=ticket["title"])
    conn.commit()


def open_fix_shift(conn, account):
    return conn.execute(
        "SELECT * FROM shifts WHERE hotel_id=? AND account_id=? AND "
        "activity='repairs' AND ended_at IS NULL ORDER BY id DESC",
        (account["hotel_id"], account["id"])).fetchone()


def start_fix_shift(conn, account):
    """Start Shift on /fix (item 10): a repairs shift row, the same
    shifts table the housekeepers use, activity 'repairs'."""
    require_cap(account, "tickets.work")
    require_hotel_account(account)
    if open_fix_shift(conn, account):
        raise ValueError(_("your shift has already started"))
    conn.execute(
        "INSERT INTO shifts(hotel_id, account_id, date, started_at, "
        "activity, source, recorded_by) VALUES (?,?,?,?,'repairs',"
        "'app',?)", (account["hotel_id"], account["id"],
                     today(conn, account), _iso(), account["id"]))
    _log(conn, account, today(conn, account), "shift_start", None,
         details="repairs")
    conn.commit()


def end_fix_shift(conn, account):
    require_cap(account, "tickets.work")
    require_hotel_account(account)
    shift = open_fix_shift(conn, account)
    if shift is None:
        raise ValueError(_("your shift is not running"))
    conn.execute("UPDATE shifts SET ended_at=? WHERE id=?",
                 (_iso(), shift["id"]))
    _log(conn, account, today(conn, account), "shift_end", None,
         details="repairs")
    conn.commit()


def triage_ticket(conn, account, ticket_id, triage):
    """OOO takes the room out of order until the ticket is closed."""
    require_cap(account, "tickets.manage")
    if triage not in ("", "ooo", "urgent", "deferred"):
        raise ValueError("bad triage")
    ticket = _row(conn, "tickets", ticket_id, account["hotel_id"])
    conn.execute("UPDATE tickets SET triage=? WHERE id=?",
                 (triage, ticket["id"]))
    if ticket["room_id"]:
        _sync_room_ooo(conn, ticket["room_id"])
    _log(conn, account, today(conn, account), "ticket_triage",
         ticket["room_id"], details=triage or "cleared")
    if triage in ("urgent", "ooo") and ticket["triage"] != triage and \
            ticket["status"] != "closed":
        _notify_maintenance(conn, account["hotel_id"],
                            _("Urgent repair: %s") % ticket["title"],
                            "/fix/%d" % ticket["id"], skip=account["id"],
                            assignee_id=ticket["assignee_id"])
    conn.commit()


def _sync_room_ooo(conn, room_id, at=None):
    """A room is out of order while it has an open OOO ticket or was put
    out by hand.  Every change opens or closes a row in room_ooo_periods,
    the history the statistics count from."""
    room = conn.execute("SELECT * FROM rooms WHERE id=?",
                        (room_id,)).fetchone()
    if room is None:
        return
    open_ooo = conn.execute(
        "SELECT 1 FROM tickets WHERE room_id=? AND triage='ooo' AND "
        "status<>'closed' AND deleted_at='' LIMIT 1", (room_id,)).fetchone()
    flag = 1 if (open_ooo or room["ooo_manual"]) else 0
    at = at or _iso()
    period = conn.execute(
        "SELECT id FROM room_ooo_periods WHERE room_id=? AND ended_at IS "
        "NULL ORDER BY id DESC LIMIT 1", (room_id,)).fetchone()
    if flag and period is None:
        conn.execute("INSERT INTO room_ooo_periods(hotel_id, room_id, "
                     "started_at) VALUES (?,?,?)",
                     (room["hotel_id"], room_id, at))
    elif not flag and period is not None:
        conn.execute("UPDATE room_ooo_periods SET ended_at=? WHERE id=?",
                     (at, period["id"]))
    if room["out_of_order"] != flag:
        conn.execute("UPDATE rooms SET out_of_order=? WHERE id=?",
                     (flag, room_id))
        _emit(conn, room["hotel_id"], "room.out_of_order",
              {"room": room["number"], "out_of_order": bool(flag)})


def ooo_rooms_on(conn, hotel_id, day):
    """Room ids that were out of order at any moment of a hotel-local
    day, each room once."""
    from datetime import date as _d, timedelta as _td
    start = _local_hm_to_utc(conn, hotel_id, day, "00:00")
    end = _local_hm_to_utc(conn, hotel_id, (_d.fromisoformat(day)
                                             + _td(days=1)).isoformat(),
                           "00:00")
    return {r[0] for r in conn.execute(
        "SELECT DISTINCT room_id FROM room_ooo_periods WHERE hotel_id=? AND "
        "started_at<? AND (ended_at IS NULL OR ended_at>?) AND room_id IN "
        "(SELECT id FROM rooms WHERE hotel_id=?)",
        (hotel_id, end, start, hotel_id))}


def work_ticket(conn, account, ticket_id, new_status):
    """Start or close.  Maintenance works only tasks assigned to him
    personally; managers (tickets.manage) any."""
    ticket = _row(conn, "tickets", ticket_id, account["hotel_id"])
    if ticket["deleted_at"]:
        raise LookupError("not found")
    if roles_mod.has_cap(account, "tickets.manage"):
        pass
    elif roles_mod.has_cap(account, "tickets.work"):
        if ticket["assignee_id"] != account["id"]:
            raise PermissionError("task is assigned to another person")
    else:
        raise PermissionError("role cannot work tickets")
    if new_status == "in_progress":
        if ticket["status"] != "open":
            raise ValueError("the ticket is not open")
        conn.execute("UPDATE tickets SET status='in_progress', started_at=? "
                     "WHERE id=?", (_iso(), ticket["id"]))
    elif new_status == "closed":
        if ticket["status"] == "closed":
            raise ValueError("the ticket is already closed")
        conn.execute(
            "UPDATE tickets SET status='closed', closed_at=?, closed_by=? "
            "WHERE id=?", (_iso(), account["id"], ticket["id"]))
        if ticket["room_id"]:
            _sync_room_ooo(conn, ticket["room_id"])
        conn.execute(
            "UPDATE pm_schedules SET open_ticket_id=NULL, last_done=?, "
            "next_due=date(?, '+' || interval_days || ' days') "
            "WHERE open_ticket_id=?",
            (today(conn, account), today(conn, account), ticket["id"]))
        _log(conn, account, today(conn, account), "ticket_closed",
             ticket["room_id"], details=ticket["title"])
        from . import guestreq, remarks
        remarks.on_ticket_closed(conn, account, ticket["id"])
        guestreq.on_ticket_closed(conn, account, ticket["id"])
        _emit(conn, account["hotel_id"], "ticket.closed",
              {"id": ticket["id"],
               "room": _room_number(conn, ticket["room_id"])})
    else:
        raise ValueError("bad status")
    conn.commit()


def delete_ticket(conn, account, ticket_id):
    """Soft delete: the record stays for the audit trail."""
    require_cap(account, "tickets.manage")
    ticket = _row(conn, "tickets", ticket_id, account["hotel_id"])
    conn.execute("UPDATE tickets SET deleted_at=?, deleted_by=? WHERE id=?",
                 (_iso(), account["id"], ticket["id"]))
    if ticket["room_id"]:
        _sync_room_ooo(conn, ticket["room_id"])
    conn.commit()


# ----------------------------------------------------------- guest requests

def create_guest_request(conn, account, text, room_id=None):
    require_cap(account, "guest_requests.create")
    require_hotel_account(account)
    if room_id:
        _row(conn, "rooms", room_id, account["hotel_id"])
    cur = conn.execute(
        "INSERT INTO guest_requests(hotel_id, room_id, text, created_by, "
        "created_at) VALUES (?,?,?,?,?)",
        (account["hotel_id"], int(room_id) if room_id else None,
         _text(text, 1000), account["id"], _iso()))
    conn.commit()
    return cur.lastrowid


def list_guest_requests(conn, account, show_done=False):
    require_cap(account, "guest_requests.view")
    sql = ("SELECT g.*, r.number AS room_number, c.full_name AS "
           "creator_name, a.full_name AS assignee_name FROM guest_requests g "
           "LEFT JOIN rooms r ON r.id = g.room_id "
           "JOIN accounts c ON c.id = g.created_by "
           "LEFT JOIN accounts a ON a.id = g.assignee_id "
           "WHERE g.hotel_id=? AND g.deleted_at=''")
    if not show_done:
        sql += " AND g.status<>'done'"
    return conn.execute(sql + " ORDER BY g.created_at DESC LIMIT 300",
                        (account["hotel_id"],)).fetchall()


def set_guest_request_status(conn, account, request_id, status):
    require_cap(account, "guest_requests.manage")
    if status not in ("new", "in_progress", "done"):
        raise ValueError("bad status")
    req = _row(conn, "guest_requests", request_id, account["hotel_id"])
    if status == "done":
        conn.execute(
            "UPDATE guest_requests SET status='done', done_at=?, done_by=? "
            "WHERE id=?", (_iso(), account["id"], req["id"]))
    else:
        conn.execute("UPDATE guest_requests SET status=? WHERE id=?",
                     (status, req["id"]))
    conn.commit()


def assign_guest_request(conn, account, request_id, assignee_id):
    require_cap(account, "guest_requests.manage")
    req = _row(conn, "guest_requests", request_id, account["hotel_id"])
    target = _person(conn, account, assignee_id)
    if target["role"] in roles_mod.NO_PANEL:
        raise ValueError("pick a person with panel access")
    conn.execute(
        "UPDATE guest_requests SET assignee_id=?, status=CASE WHEN "
        "status='new' THEN 'in_progress' ELSE status END WHERE id=?",
        (target["id"], req["id"]))
    conn.commit()


def delete_guest_request(conn, account, request_id):
    require_cap(account, "guest_requests.manage")
    req = _row(conn, "guest_requests", request_id, account["hotel_id"])
    conn.execute("UPDATE guest_requests SET deleted_at=?, deleted_by=? "
                 "WHERE id=?", (_iso(), account["id"], req["id"]))
    conn.commit()


# --------------------------------------------------------------- supplies

def add_supply_category(conn, account, name):
    require_cap(account, "supplies.manage")
    cur = conn.execute(
        "INSERT INTO supply_categories(hotel_id, name) VALUES (?,?)",
        (account["hotel_id"], _text(name, 80, "name")))
    conn.commit()
    return cur.lastrowid


def add_supply_subcategory(conn, account, category_id, name):
    require_cap(account, "supplies.manage")
    _row(conn, "supply_categories", category_id, account["hotel_id"])
    cur = conn.execute(
        "INSERT INTO supply_subcategories(hotel_id, category_id, name) "
        "VALUES (?,?,?)", (account["hotel_id"], int(category_id),
                           _text(name, 80, "name")))
    conn.commit()
    return cur.lastrowid


def _check_subcategory(conn, account, category_id, subcategory_id):
    if subcategory_id:
        sub = _row(conn, "supply_subcategories", subcategory_id,
                   account["hotel_id"])
        if category_id and int(sub["category_id"]) != int(category_id):
            raise ValueError("subcategory belongs to another category")
    if category_id:
        _row(conn, "supply_categories", category_id, account["hotel_id"])


def add_supply_item(conn, account, name, unit="pcs", par_level=0,
                    category_id=None, subcategory_id=None, stock=0):
    require_cap(account, "supplies.manage")
    _check_subcategory(conn, account, category_id, subcategory_id)
    par, stock = int(par_level or 0), int(stock or 0)
    if par < 0 or stock < 0:
        raise ValueError("negative quantity")
    cur = conn.execute(
        "INSERT INTO supply_items(hotel_id, category_id, subcategory_id, "
        "name, unit, par_level, stock) VALUES (?,?,?,?,?,?,?)",
        (account["hotel_id"], int(category_id) if category_id else None,
         int(subcategory_id) if subcategory_id else None,
         _text(name, 80, "name"), (unit or "pcs")[:12], par, stock))
    conn.commit()
    return cur.lastrowid


def update_supply_item(conn, account, item_id, *, name=None, unit=None,
                       par_level=None, category_id=None,
                       subcategory_id=None):
    require_cap(account, "supplies.manage")
    item = _row(conn, "supply_items", item_id, account["hotel_id"])
    _check_subcategory(conn, account, category_id, subcategory_id)
    conn.execute(
        "UPDATE supply_items SET name=?, unit=?, par_level=?, "
        "category_id=?, subcategory_id=? WHERE id=?",
        (_text(name, 80) if name else item["name"],
         unit[:12] if unit else item["unit"],
         max(0, int(par_level)) if par_level not in (None, "")
         else item["par_level"],
         int(category_id) if category_id else item["category_id"],
         int(subcategory_id) if subcategory_id else item["subcategory_id"],
         item["id"]))
    conn.commit()


def set_supply_item_active(conn, account, item_id, active):
    require_cap(account, "supplies.manage")
    item = _row(conn, "supply_items", item_id, account["hotel_id"])
    conn.execute("UPDATE supply_items SET active=? WHERE id=?",
                 (1 if active else 0, item["id"]))
    conn.commit()


def move_stock(conn, account, item_id, delta, reason):
    """Restock (+), use (-) or adjust.  Stock never goes below zero."""
    require_cap(account, "supplies.stock")
    if reason not in ("restock", "use", "adjust", "order", "count",
                      "issue"):
        raise ValueError("bad reason")
    delta = int(delta)
    if delta == 0 or abs(delta) > 100000:
        raise ValueError("bad quantity")
    item = _row(conn, "supply_items", item_id, account["hotel_id"])
    if item["stock"] + delta < 0:
        raise ValueError("not enough in stock")
    conn.execute("UPDATE supply_items SET stock=stock+? WHERE id=?",
                 (delta, item["id"]))
    conn.execute(
        "INSERT INTO supply_movements(hotel_id, item_id, delta, reason, "
        "actor_id, at) VALUES (?,?,?,?,?,?)",
        (account["hotel_id"], item["id"], delta, reason, account["id"],
         _iso()))
    conn.commit()
    from . import stock          # below par: the stock team is told once
    stock.check_low(conn, account["hotel_id"], item["id"])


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


# ----------------------------------------------------- laundry and areas

def add_laundry(conn, account, performer_id, loads, minutes, day=None,
                item=""):
    require_cap(account, "laundry.manage")
    person = _person(conn, account, performer_id)
    loads, minutes = int(loads), int(minutes)
    if loads < 0 or minutes < 0 or minutes > 1440:
        raise ValueError("bad numbers")
    conn.execute(
        "INSERT INTO laundry_records(hotel_id, date, performer_id, item, "
        "loads, minutes, recorded_by) VALUES (?,?,?,?,?,?,?)",
        (account["hotel_id"], _date(day or today(conn, account)),
         person["id"], (item or "")[:60], loads, minutes, account["id"]))
    conn.commit()


def add_public_area(conn, account, performer_id, zone, minutes, day=None):
    require_cap(account, "laundry.manage")
    person = _person(conn, account, performer_id)
    minutes = int(minutes)
    if minutes < 0 or minutes > 1440:
        raise ValueError("bad minutes")
    conn.execute(
        "INSERT INTO public_area_records(hotel_id, date, zone, "
        "performer_id, minutes, recorded_by) VALUES (?,?,?,?,?,?)",
        (account["hotel_id"], _date(day or today(conn, account)),
         _text(zone, 60, "zone"), person["id"], minutes, account["id"]))
    conn.commit()


def day_laundry(conn, account, day):
    require_cap(account, "laundry.view")
    return conn.execute(
        "SELECT l.*, a.full_name FROM laundry_records l JOIN accounts a "
        "ON a.id=l.performer_id WHERE l.hotel_id=? AND l.date=? "
        "ORDER BY l.id", (account["hotel_id"], _date(day))).fetchall()


def day_areas(conn, account, day):
    require_cap(account, "laundry.view")
    return conn.execute(
        "SELECT p.*, a.full_name FROM public_area_records p JOIN accounts a "
        "ON a.id=p.performer_id WHERE p.hotel_id=? AND p.date=? "
        "ORDER BY p.id", (account["hotel_id"], _date(day))).fetchall()


# --------------------------------------------------------------- handover

HANDOVER_TOPICS = ("general", "guests", "rooms", "maintenance", "staff",
                   "security")
HANDOVER_TOPIC_LABEL = {
    "general": "General", "guests": "Guests", "rooms": "Rooms",
    "maintenance": "Maintenance", "staff": "Staff",
    "security": "Security and cash", "night_audit": "Night audit"}


def add_handover_comment(conn, account, text, day=None, category="general",
                         important=False, room_id=None, follow_up=False):
    require_cap(account, "handover.comment")
    if category not in HANDOVER_TOPICS:
        category = "general"
    if room_id in ("", "0", 0):
        room_id = None
    if room_id is not None:
        room_id = _row(conn, "rooms", room_id, account["hotel_id"])["id"]
    cur = conn.execute(
        "INSERT INTO handover_comments(hotel_id, date, author_id, text, "
        "created_at, category, important, room_id, follow_up) VALUES "
        "(?,?,?,?,?,?,?,?,?)",
        (account["hotel_id"], _date(day or today(conn, account)),
         account["id"], _text(text, 2000), _iso(), category,
         1 if important else 0, room_id, 1 if follow_up else 0))
    conn.commit()
    return cur.lastrowid


def resolve_handover_note(conn, account, note_id, note=""):
    """The next shift closes a follow-up: who and when stay on it."""
    require_cap(account, "handover.comment")
    row = _row(conn, "handover_comments", note_id, account["hotel_id"])
    if not row["follow_up"] or row["resolved_at"]:
        raise ValueError(_("This note is already done."))
    conn.execute(
        "UPDATE handover_comments SET resolved_by=?, resolved_at=?, "
        "resolved_note=? WHERE id=?",
        (account["id"], _iso(), _text(note, 500, required=False) if note
         else "", row["id"]))
    conn.commit()


_NOTE_SQL = (
    "SELECT hc.*, a.full_name AS author_name, a.role AS author_role, "
    "r.number AS room_number, rb.full_name AS resolver_name FROM "
    "handover_comments hc JOIN accounts a ON a.id = hc.author_id LEFT JOIN "
    "rooms r ON r.id = hc.room_id LEFT JOIN accounts rb ON rb.id = "
    "hc.resolved_by ")


def handover_comments(conn, account, day):
    require_cap(account, "handover.view")
    return conn.execute(
        _NOTE_SQL + "WHERE hc.hotel_id=? AND hc.date=? ORDER BY "
        "hc.created_at DESC", (account["hotel_id"], _date(day))).fetchall()


def handover_follow_ups(conn, account, day):
    """Follow-ups still open on `day`, the older ones carried over."""
    require_cap(account, "handover.view")
    return conn.execute(
        _NOTE_SQL + "WHERE hc.hotel_id=? AND hc.follow_up=1 AND "
        "hc.resolved_at='' AND hc.date<=? ORDER BY hc.important DESC, "
        "hc.created_at", (account["hotel_id"], _date(day))).fetchall()


def handover_sign(conn, account, day, kind, summary=""):
    """'handed': I hand my shift over; 'received': I have read it."""
    require_cap(account, "handover.view")
    if kind not in ("handed", "received"):
        raise ValueError("kind")
    conn.execute(
        "INSERT INTO handover_signoffs(hotel_id, date, account_id, kind, "
        "summary, created_at) VALUES (?,?,?,?,?,?)",
        (account["hotel_id"], _date(day), account["id"], kind,
         summary[:500], _iso()))
    conn.commit()


def handover_signoffs(conn, account, day):
    require_cap(account, "handover.view")
    return conn.execute(
        "SELECT s.*, a.full_name, a.role FROM handover_signoffs s JOIN "
        "accounts a ON a.id=s.account_id WHERE s.hotel_id=? AND s.date=? "
        "ORDER BY s.created_at", (account["hotel_id"], _date(day))
    ).fetchall()


def handover_open_items(conn, account, day):
    """Open obligations of the day for the next shift (filled in by the
    system, not typed)."""
    require_cap(account, "handover.view")
    hid = account["hotel_id"]
    day = _date(day)
    return {
        "rooms_open": conn.execute(
            "SELECT dr.id, r.number, dr.status, dr.kind, dr.dnd, dr.urgent, "
            "dr.priority, r.out_of_order, a.full_name AS assignee_name FROM "
            "day_rooms dr JOIN rooms r ON r.id=dr.room_id LEFT JOIN "
            "accounts a ON a.id=dr.assignee_id WHERE dr.hotel_id=? AND "
            "dr.date=? AND dr.status<>'done' ORDER BY r.number",
            (hid, day)).fetchall(),
        "tickets_open": conn.execute(
            "SELECT t.id, t.title, r.number AS room_number, t.status, "
            "t.triage, t.urgency, a.full_name AS assignee_name FROM tickets "
            "t LEFT JOIN rooms r ON r.id=t.room_id LEFT JOIN accounts a ON "
            "a.id=t.assignee_id WHERE t.hotel_id=? AND t.status<>'closed' "
            "AND t.deleted_at='' ORDER BY t.urgency='urgent' DESC, "
            "t.created_at", (hid,)).fetchall(),
        "requests_open": conn.execute(
            "SELECT g.id, g.text, r.number AS room_number, g.status, "
            "g.due_at, a.full_name AS assignee_name FROM guest_requests g "
            "LEFT JOIN rooms r ON r.id=g.room_id LEFT JOIN accounts a ON "
            "a.id=g.assignee_id WHERE g.hotel_id=? AND g.status<>'done' AND "
            "g.deleted_at='' ORDER BY g.due_at IS NULL, g.due_at",
            (hid,)).fetchall(),
        "missed_checks": missed_spot_checks(conn, account, day),
        "now": _iso(),
    }


# ------------------------------------------------------------ spot checks

def _trigger_times(hotel, day):
    """Random-but-reproducible trigger moments inside the hotel's local
    working window (seeded by hotel + date)."""
    per_day = max(0, min(10, int(hotel["spot_checks_per_day"])))
    tzinfo = clock.tz(hotel["timezone"])
    d = date_cls.fromisoformat(day)
    start = datetime.combine(d, time.fromisoformat(
        hotel["spot_window_start"]), tzinfo)
    end = datetime.combine(d, time.fromisoformat(
        hotel["spot_window_end"]), tzinfo)
    span = max(1, int((end - start).total_seconds()))
    rng = random.Random(hashlib.sha256(
        ("spot:%s:%s" % (hotel["id"], day)).encode()).hexdigest())
    return sorted(start + timedelta(seconds=rng.randrange(span))
                  for _ in range(per_day))


def _ready_room(conn, hotel_id, day, salt):
    ready = conn.execute(
        "SELECT dr.room_id FROM day_rooms dr WHERE dr.hotel_id=? AND "
        "dr.date=? AND dr.status IN ('awaiting_check','done') AND "
        "dr.kind<>'vacant_clean' AND dr.room_id NOT IN (SELECT room_id "
        "FROM spot_check_tasks WHERE hotel_id=? AND date=? AND room_id IS "
        "NOT NULL) ORDER BY dr.room_id", (hotel_id, day, hotel_id, day)
    ).fetchall()
    if not ready:
        return None
    rng = random.Random(hashlib.sha256(salt.encode()).hexdigest())
    return ready[rng.randrange(len(ready))]["room_id"]


def run_spot_check_triggers(conn, hotel_id, now=None):
    """Fire every due trigger of the hotel's current local day.  The
    room is picked at trigger time from rooms ready right then; a task
    that found no ready room picks one up on a later run.  Checkers
    take turns."""
    hotel = conn.execute("SELECT * FROM hotels WHERE id=?",
                         (hotel_id,)).fetchone()
    if hotel is None:
        return []
    now = (now or clock.now_utc()).astimezone(clock.tz(hotel["timezone"]))
    day = now.date().isoformat()
    existing = conn.execute(
        "SELECT COUNT(*) AS n FROM spot_check_tasks WHERE hotel_id=? AND "
        "date=?", (hotel_id, day)).fetchone()["n"]
    checkers = [r["id"] for r in conn.execute(
        "SELECT id FROM accounts WHERE hotel_id=? AND role='CHECKER' AND "
        "active=1 ORDER BY id", (hotel_id,))]
    created = []
    for idx, moment in enumerate(_trigger_times(hotel, day)):
        if idx < existing:
            continue
        if moment > now:
            break
        room_id = _ready_room(conn, hotel_id, day,
                              "pick:%s:%s:%s" % (hotel_id, day, idx))
        assignee = checkers[idx % len(checkers)] if checkers else None
        cur = conn.execute(
            "INSERT INTO spot_check_tasks(hotel_id, date, trigger_at, "
            "room_id, assignee_id, status) VALUES (?,?,?,?,?,'pending')",
            (hotel_id, day, clock.iso(moment), room_id, assignee))
        created.append(cur.lastrowid)
    for task in conn.execute(
            "SELECT id FROM spot_check_tasks WHERE hotel_id=? AND date=? "
            "AND status='pending' AND room_id IS NULL", (hotel_id, day)
    ).fetchall():
        room_id = _ready_room(conn, hotel_id, day, "late:%s" % task["id"])
        if room_id:
            conn.execute("UPDATE spot_check_tasks SET room_id=? WHERE id=?",
                         (room_id, task["id"]))
    conn.commit()
    return created


def close_day_spot_checks(conn, hotel_id, day):
    """Unfinished checks of a past day become MISSED (shown on Room
    Inspections and in the Handover)."""
    cur = conn.execute(
        "UPDATE spot_check_tasks SET status='missed' WHERE hotel_id=? AND "
        "date<=? AND status='pending'", (hotel_id, day))
    conn.commit()
    return cur.rowcount


def list_spot_checks(conn, account, day):
    require_cap(account, "inspections.view")
    return conn.execute(
        "SELECT s.*, r.number AS room_number, a.full_name AS "
        "assignee_name FROM spot_check_tasks s "
        "LEFT JOIN rooms r ON r.id = s.room_id "
        "LEFT JOIN accounts a ON a.id = s.assignee_id "
        "WHERE s.hotel_id=? AND s.date=? ORDER BY s.trigger_at",
        (account["hotel_id"], _date(day))).fetchall()


def missed_spot_checks(conn, account, day):
    return conn.execute(
        "SELECT s.*, r.number AS room_number FROM spot_check_tasks s "
        "LEFT JOIN rooms r ON r.id = s.room_id WHERE s.hotel_id=? "
        "AND s.date=? AND s.status='missed'",
        (account["hotel_id"], _date(day))).fetchall()


def complete_spot_check(conn, account, task_id, photo_stored_name,
                        content_type):
    """A spot check counts only with a photo uploaded by the checker."""
    require_cap(account, "inspections.perform")
    task = _row(conn, "spot_check_tasks", task_id, account["hotel_id"])
    if task["status"] != "pending":
        raise ValueError("this check is already %s" % task["status"])
    if task["room_id"] is None:
        raise ValueError("no room was ready yet")
    if not photo_stored_name:
        raise ValueError("a photo is required")
    dr = conn.execute(
        "SELECT * FROM day_rooms WHERE hotel_id=? AND room_id=? AND date=?",
        (account["hotel_id"], task["room_id"], task["date"])).fetchone()
    cur = conn.execute(
        "INSERT INTO clean_photos(hotel_id, day_room_id, phase, "
        "stored_name, content_type, uploaded_by, uploaded_at) "
        "VALUES (?,?, 'inspection', ?, ?, ?, ?)",
        (account["hotel_id"], dr["id"], photo_stored_name, content_type,
         account["id"], _iso()))
    conn.execute(
        "UPDATE spot_check_tasks SET status='done', photo_id=?, "
        "completed_at=?, completed_by=? WHERE id=?",
        (cur.lastrowid, _iso(), account["id"], task["id"]))
    conn.commit()


# -------------------------------------------------------------- standards

def add_standard(conn, account, name, minutes, kind="checkout",
                 building=""):
    require_cap(account, "standards.manage")
    if kind not in ROOM_KINDS:
        raise ValueError("unknown kind")
    minutes = int(minutes)
    if not 1 <= minutes <= 600:
        raise ValueError("minutes must be 1-600")
    cur = conn.execute(
        "INSERT INTO hotel_standards(hotel_id, name, minutes, kind, "
        "building) VALUES (?,?,?,?,?)",
        (account["hotel_id"], _text(name, 80, "name"), minutes, kind,
         (building or "")[:40]))
    conn.commit()
    return cur.lastrowid


def update_standard(conn, account, standard_id, minutes=None, active=None):
    require_cap(account, "standards.manage")
    row = _row(conn, "hotel_standards", standard_id, account["hotel_id"])
    if minutes not in (None, ""):
        minutes = int(minutes)
        if not 1 <= minutes <= 600:
            raise ValueError("minutes must be 1-600")
        conn.execute("UPDATE hotel_standards SET minutes=? WHERE id=?",
                     (minutes, row["id"]))
    if active is not None:
        conn.execute("UPDATE hotel_standards SET active=? WHERE id=?",
                     (1 if active else 0, row["id"]))
    conn.commit()


def list_standards(conn, account):
    return conn.execute(
        "SELECT * FROM hotel_standards WHERE hotel_id=? ORDER BY kind, "
        "building, name", (account["hotel_id"],)).fetchall()


DEFAULT_STANDARDS = {"checkout": 30, "stayover": 15, "stayover_full": 30,
                     "arrival": 10, "vacant_clean": 10}


def standard_minutes(conn, hotel_id, kind, building=""):
    """The active standard for the kind: a building-specific row wins
    over a hotel-wide one; among equals the most recently added."""
    row = conn.execute(
        "SELECT minutes FROM hotel_standards WHERE hotel_id=? AND kind=? "
        "AND active=1 AND building IN (?, '') ORDER BY building='' , id "
        "DESC LIMIT 1", (hotel_id, kind, building or "")).fetchone()
    return row["minutes"] if row else DEFAULT_STANDARDS.get(kind, 30)


# ---------------------------------------------------------- announcements

def add_announcement(conn, account, text, audience="all"):
    require_cap(account, "announcements.create")
    if audience != "all" and audience not in roles_mod.ROLES:
        raise ValueError("bad audience")
    cur = conn.execute(
        "INSERT INTO announcements(hotel_id, author_id, audience, text, "
        "created_at) VALUES (?,?,?,?,?)",
        (account["hotel_id"], account["id"], audience, _text(text, 2000),
         _iso()))
    conn.commit()
    return cur.lastrowid


def list_announcements(conn, account):
    require_cap(account, "announcements.view")
    return conn.execute(
        "SELECT an.*, a.full_name AS author_name, "
        "(SELECT COUNT(*) FROM announcement_acks k WHERE "
        " k.announcement_id=an.id) AS acks, "
        "(SELECT 1 FROM announcement_acks k WHERE k.announcement_id=an.id "
        " AND k.account_id=?) AS mine "
        "FROM announcements an JOIN accounts a ON a.id = an.author_id "
        "WHERE an.hotel_id=? AND (an.audience='all' OR an.audience=? OR "
        "an.author_id=?) ORDER BY an.created_at DESC LIMIT 100",
        (account["id"], account["hotel_id"], account["role"],
         account["id"])).fetchall()


def ack_announcement(conn, account, announcement_id):
    require_cap(account, "announcements.view")
    row = _row(conn, "announcements", announcement_id, account["hotel_id"])
    conn.execute(
        "INSERT OR IGNORE INTO announcement_acks(announcement_id, "
        "account_id, acked_at) VALUES (?,?,?)",
        (row["id"], account["id"], _iso()))
    conn.commit()


# ---------------------------------------------------------- lost & found

def add_lost_found(conn, account, description, room_id=None):
    require_cap(account, "lostfound.manage")
    if room_id:
        _row(conn, "rooms", room_id, account["hotel_id"])
    cur = conn.execute(
        "INSERT INTO lost_found(hotel_id, room_id, description, "
        "created_by, created_at) VALUES (?,?,?,?,?)",
        (account["hotel_id"], int(room_id) if room_id else None,
         _text(description, 500, "description"), account["id"], _iso()))
    conn.commit()
    return cur.lastrowid


def set_lost_found_status(conn, account, item_id, status, note=""):
    require_cap(account, "lostfound.manage")
    if status not in ("stored", "returned", "disposed"):
        raise ValueError("bad status")
    row = _row(conn, "lost_found", item_id, account["hotel_id"])
    conn.execute(
        "UPDATE lost_found SET status=?, note=?, updated_by=?, updated_at=? "
        "WHERE id=?", (status, (note or "")[:300], account["id"], _iso(),
                       row["id"]))
    conn.commit()


def list_lost_found(conn, account, query=""):
    require_cap(account, "lostfound.view")
    sql = ("SELECT lf.*, r.number AS room_number FROM lost_found lf "
           "LEFT JOIN rooms r ON r.id = lf.room_id WHERE lf.hotel_id=?")
    args = [account["hotel_id"]]
    if query:
        sql += " AND (lf.description LIKE ? ESCAPE '\\' OR r.number=?)"
        safe = query.replace("\\", "\\\\").replace("%", "\\%") \
            .replace("_", "\\_")
        args += ["%" + safe[:60] + "%", query[:20]]
    return conn.execute(sql + " ORDER BY lf.created_at DESC LIMIT 300",
                        args).fetchall()


# ---------------------------------------------------------------- history

def history_cleans(conn, account, date_from, date_to):
    """The archive: completed cleans for any past period (kept
    forever), with who cleaned and who checked."""
    require_cap(account, "history.view")
    return conn.execute(
        "SELECT dr.date, r.number AS room_number, dr.kind, "
        "a.full_name AS cleaner_name, c.full_name AS checker_name, "
        "dr.returned_count FROM day_rooms dr "
        "JOIN rooms r ON r.id = dr.room_id "
        "LEFT JOIN accounts a ON a.id = dr.assignee_id "
        "LEFT JOIN accounts c ON c.id = dr.checked_by "
        "WHERE dr.hotel_id=? AND dr.date>=? AND dr.date<=? "
        "AND dr.status='done' AND dr.kind<>'vacant_clean' "
        "ORDER BY dr.date DESC, r.number LIMIT 5000",
        (account["hotel_id"], _date(date_from), _date(date_to))).fetchall()


# ----------------------------------------------------------------- alerts

def day_alerts(conn, account, day):
    """The day's event feed (derived from the journal and the board).
    Roles without timers get no times in the feed."""
    require_cap(account, "alerts.view")
    show_time = roles_mod.sees_timers(account)
    out = []
    for hm, r in day_log(conn, dict(account, _caps=set(
            roles_mod._caps_of(account)) | {"daylog.view"}), day):
        out.append({"time": hm if show_time else "",
                    "text": "%s — %s %s" % (r["actor_name"],
                                            r["action"].replace("_", " "),
                                            r["room_number"])})
    return list(reversed(out))[:100]



# ------------------------------------------------- remove a hotel entirely

# Tables that hang off accounts or other rows without their own hotel_id.
_HOTEL_CHILDREN = (
    ("sessions", "account_id IN (SELECT id FROM accounts WHERE hotel_id=?)"),
    ("account_security",
     "account_id IN (SELECT id FROM accounts WHERE hotel_id=?)"),
    ("login_challenges",
     "account_id IN (SELECT id FROM accounts WHERE hotel_id=?)"),
    ("password_resets",
     "account_id IN (SELECT id FROM accounts WHERE hotel_id=?)"),
    ("announcement_acks", "announcement_id IN (SELECT id FROM "
     "announcements WHERE hotel_id=?) OR account_id IN (SELECT id FROM "
     "accounts WHERE hotel_id=?)"),
    ("report_template_roles", "template_id IN (SELECT id FROM "
     "report_templates WHERE hotel_id=?)"),
    ("report_reads", "run_id IN (SELECT id FROM report_runs WHERE "
     "hotel_id=?) OR account_id IN (SELECT id FROM accounts WHERE "
     "hotel_id=?)"),
)


def hotel_footprint(conn, hotel_id):
    """Row counts per table for one hotel -- shown before deletion."""
    out = {}
    for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE "
                             "type='table' ORDER BY name"):
        cols = {r[1] for r in conn.execute("PRAGMA table_info(%s)" % t)}
        if "hotel_id" in cols:
            n = conn.execute("SELECT COUNT(*) FROM %s WHERE hotel_id=?" % t,
                             (hotel_id,)).fetchone()[0]
            if n:
                out[t] = n
    return out


def delete_hotel(conn, account, hotel_id, confirm_name):
    """Erase a hotel and everything recorded for it (accounts, rooms,
    boards, photos, reports, logs).  Owner only; the exact hotel name
    must be typed.  Returns the stored file names (photos, reports) so
    the caller can move them out of storage."""
    require_cap(account, "hotels.manage")
    hotel = conn.execute("SELECT * FROM hotels WHERE id=?",
                         (int(hotel_id),)).fetchone()
    if not hotel:
        raise LookupError("hotel")
    if (confirm_name or "").strip() != hotel["name"]:
        raise ValueError("type the hotel name exactly to confirm")
    hid = hotel["id"]
    files = [r[0] for r in conn.execute(
        "SELECT stored_name FROM clean_photos WHERE hotel_id=? UNION ALL "
        "SELECT stored_name FROM remark_photos WHERE hotel_id=? UNION ALL "
        "SELECT stored_name FROM report_runs WHERE hotel_id=? AND "
        "stored_name<>''", (hid, hid, hid))]
    tables = [t for (t,) in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")
        if "hotel_id" in {r[1] for r in conn.execute(
            "PRAGMA table_info(%s)" % t)}]
    if conn.in_transaction:
        conn.commit()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("PRAGMA defer_foreign_keys = ON")
        for table, where in _HOTEL_CHILDREN:
            conn.execute("DELETE FROM %s WHERE %s" % (table, where),
                         (hid,) * where.count("?"))
        conn.execute("UPDATE accounts SET created_by=NULL WHERE created_by "
                     "IN (SELECT id FROM accounts WHERE hotel_id=?) AND "
                     "(hotel_id IS NULL OR hotel_id<>?)", (hid, hid))
        for t in tables:
            conn.execute("DELETE FROM %s WHERE hotel_id=?" % t, (hid,))
        conn.execute("DELETE FROM hotels WHERE id=?", (hid,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return files


# ------------------------------------------------------- notifications

def notify(conn, hotel_id, account_id, text, link="", mail_subject=None):
    """A message for one person: shown in the phone app and under the
    bell in the panel, pushed empty to that person's devices (the
    service worker reads the text back from here), and also e-mailed
    when the caller asks.  This is the one notification point: a new
    event that should reach a closed phone calls this, never Web Push
    directly."""
    cur = conn.execute(
        "INSERT INTO notifications(hotel_id, account_id, text, link, "
        "created_at) VALUES (?,?,?,?,?)",
        (hotel_id, account_id, text[:300], link[:200], _iso()))
    if _external_off():
        return cur.lastrowid        # the bell only (suppress_external)
    from . import webpush
    webpush.queue_notification(conn, hotel_id, account_id, cur.lastrowid)
    if mail_subject:
        row = conn.execute("SELECT email FROM accounts WHERE id=?",
                           (account_id,)).fetchone()
        if row and row["email"]:
            from . import mailer
            mailer.queue(conn, row["email"], mail_subject[:150], text[:2000],
                         kind="notice", hotel_id=hotel_id)
    return cur.lastrowid


def unread_notifications(conn, account):
    return conn.execute(
        "SELECT * FROM notifications WHERE account_id=? AND read_at IS NULL "
        "ORDER BY id DESC LIMIT 20", (account["id"],)).fetchall()


def my_notifications(conn, account, limit=50):
    return conn.execute(
        "SELECT * FROM notifications WHERE account_id=? ORDER BY id DESC "
        "LIMIT ?", (account["id"], limit)).fetchall()


def mark_notifications_read(conn, account, note_id=None):
    if note_id:
        conn.execute("UPDATE notifications SET read_at=? WHERE id=? AND "
                     "account_id=? AND read_at IS NULL",
                     (_iso(), int(note_id), account["id"]))
    else:
        conn.execute("UPDATE notifications SET read_at=? WHERE account_id=? "
                     "AND read_at IS NULL", (_iso(), account["id"]))
    conn.commit()
