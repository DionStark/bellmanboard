"""Photo remarks (owner decision 09.12).

A manager walking the hotel sees something wrong, takes a photo, writes
a comment and sends it to a person on shift or to a team.  The remark is
a task with control:

- to Maintenance (the team or one technician) it becomes a repair ticket
  with the photo; closing the ticket (with a photo of the repair) fixes
  the remark;
- to a housekeeper with a room, the room goes back into HER list, first
  ("redo"); finishing the room again fixes the remark;
- to anybody else (or a housekeeper without a room) it is a task the
  person marks fixed with a photo.

The assignee and the assignee's manager get a notification with the
comment and a link to the photo; the sender and the managers see the
status.  People of another hotel are never offered and never accepted.
"""
import os
import secrets
import shutil

from . import clock, hk, services
from . import roles as roles_mod

# Departments a remark can go to (owner, 09.12: "anything, for any
# department").  key -> (title, roles that belong to it, housekeepers on
# shift doing this activity also belong, role whose manager is told)
TEAMS = {
    "maintenance": ("Maintenance", ("MAINTENANCE",), None, "MAINTENANCE"),
    "housekeeping": ("Housekeeping", ("EHK", "HKS"), None, "HKS"),
    "public_areas": ("Public areas", (), "areas", "HOUSEKEEPER"),
    "laundry": ("Laundry", (), "laundry", "HOUSEKEEPER"),
    "stock": ("Stock and supplies", ("STOREKEEPER", "EHK", "RDM"), None,
              "STOREKEEPER"),
    "frontdesk": ("Front desk", ("FOM", "FOS", "NIGHT_AUDITOR"), None,
                  "FOS"),
    "guestservice": ("Guest service", ("GSM", "GSS"), None, "GSS"),
    "management": ("Management", ("GM", "AGM", "OM"), None, "OM"),
}

# Places that are not rooms; public-area zones come from the hotel's
# own list (Housekeeping set-up).  Anything else: "Other place" + text.
PLACES = (("laundry", "Laundry"), ("storage", "Storage / stock room"),
          ("back", "Back of house"), ("kitchen", "Kitchen / restaurant"),
          ("outside", "Outside / parking"), ("other", "Other place"))


def _iso():
    return clock.iso()


def _activity_now(conn, account):
    s = conn.execute(
        "SELECT activity FROM shifts WHERE account_id=? AND hotel_id=? AND "
        "ended_at IS NULL AND source='app' ORDER BY id DESC LIMIT 1",
        (account["id"], account["hotel_id"])).fetchone()
    return s["activity"] if s else None


def teams_of(account, conn=None):
    out = [k for k, t in TEAMS.items() if account["role"] in t[1]]
    if conn is not None and account["role"] == "HOUSEKEEPER":
        act = _activity_now(conn, account)
        out += [k for k, t in TEAMS.items() if act and t[2] == act]
    return out


def _members(conn, hotel_id, team):
    _title, rl, activity, _lead = TEAMS[team]
    rows = list(conn.execute(
        "SELECT * FROM accounts WHERE hotel_id=? AND active=1 AND role IN "
        "(%s) ORDER BY full_name" % ",".join("?" * len(rl)),
        (hotel_id,) + tuple(rl))) if rl else []
    if activity:
        rows += list(conn.execute(
            "SELECT a.* FROM accounts a JOIN shifts s ON s.account_id=a.id "
            "AND s.hotel_id=a.hotel_id AND s.ended_at IS NULL AND "
            "s.source='app' AND s.activity=? WHERE a.hotel_id=? AND "
            "a.active=1 AND a.role='HOUSEKEEPER' GROUP BY a.id ORDER BY "
            "a.full_name", (activity, hotel_id)))
    return rows


def places(conn, hotel_id):
    """[(value, label, group)] for the "Where" list (rooms apart)."""
    zones = [("zone:%d" % z["id"], z["name"], "Public areas")
             for z in conn.execute(
                 "SELECT id, name FROM hk_tasks WHERE hotel_id=? AND "
                 "kind='area' AND active=1 ORDER BY position, id",
                 (hotel_id,))]
    return zones + [("place:%s" % k, label, "Other places")
                    for k, label in PLACES]


def resolve_where(conn, hotel_id, where, detail=""):
    """'room:<id>' | 'zone:<id>' | 'place:<key>' (+ free text) ->
    (room_id or None, place text)."""
    where = (where or "").strip()
    detail = (detail or "").strip()[:300]
    room_id, place = None, ""
    if where.startswith("room:"):
        room_id = services._row(conn, "rooms", where[5:], hotel_id)["id"]
    elif where.startswith("zone:"):
        z = services._row(conn, "hk_tasks", where[5:], hotel_id)
        if z["kind"] != "area":
            raise LookupError("not found")
        place = z["name"]
    elif where.startswith("place:"):
        label = dict(PLACES).get(where[6:])
        if label is None:
            raise ValueError("unknown place")
        place = "" if where[6:] == "other" else label
    elif where:
        raise ValueError("unknown place")
    if detail:
        place = ("%s · %s" % (place, detail)) if place else detail
    return room_id, place[:400]


def recipients(conn, account):
    """What the "Send to" list offers: teams that have people, then
    housekeepers on shift now, then everybody else active in this hotel
    (never the sender, never another hotel, never platform accounts)."""
    services.require_cap(account, "remarks.send")
    hid = account["hotel_id"]
    teams = [("team:%s" % k, t[0]) for k, t in TEAMS.items()
             if _members(conn, hid, k)]
    on_shift = conn.execute(
        "SELECT a.id, a.full_name, s.activity FROM accounts a JOIN shifts s ON "
        "s.account_id=a.id AND s.hotel_id=a.hotel_id AND s.ended_at IS NULL "
        "AND s.source='app' WHERE a.hotel_id=? AND "
        "a.active=1 AND a.role='HOUSEKEEPER' GROUP BY a.id ORDER BY "
        "a.full_name", (hid,)).fetchall()
    others = conn.execute(
        "SELECT id, full_name, role FROM accounts WHERE hotel_id=? AND "
        "active=1 AND role<>'HOUSEKEEPER' AND id<>? ORDER BY full_name",
        (hid, account["id"])).fetchall()
    act = {"rooms": "Rooms", "laundry": "Laundry", "areas": "Public areas"}
    people = [("person:%d" % r["id"], r["full_name"],
               "Housekeeper on shift · %s" % act.get(r["activity"], ""))
              for r in on_shift]
    people += [("person:%d" % r["id"], r["full_name"],
                roles_mod.title(r["role"])) for r in others]
    return teams, people


def _managers(conn, hotel_id, role, exclude=()):
    """Active people of the nearest enabled superior role."""
    enabled = services.hotel_enabled_roles(conn, hotel_id)
    for sup in roles_mod.superior_chain(
            role, enabled, services.hotel_superiors(conn, hotel_id)):
        rows = [r for r in conn.execute(
            "SELECT * FROM accounts WHERE hotel_id=? AND role=? AND "
            "active=1", (hotel_id, sup)) if r["id"] not in exclude]
        if rows:
            return rows
    return []


def _copy_file(storage_dir, stored_name):
    src = os.path.join(storage_dir, os.path.basename(stored_name))
    ext = os.path.splitext(stored_name)[1]
    new = "%s%s" % (secrets.token_hex(16), ext)
    shutil.copyfile(src, os.path.join(storage_dir, new))
    return new


def _who(conn, account_id):
    r = conn.execute("SELECT full_name FROM accounts WHERE id=?",
                     (account_id,)).fetchone()
    return r["full_name"] if r else ""


def audience(conn, remark):
    """(assignees, managers) to notify about a remark."""
    hid = remark["hotel_id"]
    if remark["team"]:
        people = _members(conn, hid, remark["team"])
        lead = TEAMS[remark["team"]][3]
    else:
        p = conn.execute("SELECT * FROM accounts WHERE id=?",
                         (remark["assignee_id"],)).fetchone()
        people = [p] if p else []
        lead = p["role"] if p else None
    ids = {p["id"] for p in people}
    managers = _managers(conn, hid, lead, exclude=ids) if lead else []
    return people, managers


def _notify_all(conn, remark, text, skip=()):
    people, managers = audience(conn, remark)
    seen = set(skip)
    for p in list(people) + list(managers):
        if p["id"] in seen:
            continue
        seen.add(p["id"])
        services.notify(conn, remark["hotel_id"], p["id"], text,
                        "/m/remarks/%d" % remark["id"],
                        mail_subject="BellmanBoard: photo remark")


def create(conn, account, storage_dir, text, photo, target, room_id=None,
           client_id=None, place=""):
    """photo: (stored_name, content_type).  target: 'team:<key>' or
    'person:<id>'.  room_id or place (a public area, the laundry, the
    stock room, anything) says where.  Returns the remark id."""
    services.require_cap(account, "remarks.send")
    services.require_hotel_account(account)
    hid = account["hotel_id"]
    if client_id:
        old = conn.execute("SELECT id FROM remarks WHERE created_by=? AND "
                           "client_id=?", (account["id"], client_id)
                           ).fetchone()
        if old:
            return old["id"]           # the phone sent it twice
    if not photo or not photo[0]:
        raise ValueError("take a photo first")
    text = services._text(text, 500, "comment")
    room = None
    if room_id not in (None, "", "0", 0):
        room = services._row(conn, "rooms", room_id, hid)
    team, person = "", None
    target = (target or "").strip()
    if target.startswith("team:") and target[5:] in TEAMS:
        team = target[5:]
        if not _members(conn, hid, team):
            raise ValueError("nobody is in this team")
    elif target.startswith("person:"):
        person = services._person(conn, account, target[7:])
        if person["id"] == account["id"]:
            raise ValueError("send the remark to somebody else")
        if roles_mod.scope(person["role"]) != "hotel":
            raise ValueError("pick a person of this hotel")
    else:
        raise ValueError("choose who gets the remark")

    to_maintenance = team == "maintenance" or (
        person is not None and person["role"] == "MAINTENANCE")
    day_room = None
    if person is not None and person["role"] == "HOUSEKEEPER" and room:
        day_room = conn.execute(
            "SELECT * FROM day_rooms WHERE hotel_id=? AND room_id=? AND "
            "date=?", (hid, room["id"], services.today(conn, account))
        ).fetchone()
        if day_room is not None and day_room["status"] == "in_progress" \
                and day_room["assignee_id"] != person["id"]:
            raise ValueError("another housekeeper is cleaning this room now")

    cur = conn.execute(
        "INSERT INTO remarks(hotel_id, created_by, created_at, text, "
        "room_id, place, team, assignee_id, client_id) VALUES "
        "(?,?,?,?,?,?,?,?,?)",
        (hid, account["id"], _iso(), text, room["id"] if room else None,
         "" if room else (place or "")[:400], team,
         person["id"] if person else None, client_id))
    rid = cur.lastrowid
    conn.execute(
        "INSERT INTO remark_photos(hotel_id, remark_id, phase, stored_name, "
        "content_type, uploaded_by, uploaded_at) VALUES (?,?,'remark',?,?,"
        "?,?)", (hid, rid, photo[0], photo[1], account["id"], _iso()))

    if to_maintenance:
        # the ticket gets its own copy of the photo: the 7-day photo rule
        # of tickets must not take the remark's photo away
        conn.commit()
        title = text[:80]
        details = "%s%s\n(Photo remark by %s)" % (
            text, ("\nWhere: %s" % place) if place and not room else "",
            account["full_name"])
        tid = services.create_ticket(conn, account, title, details, "normal",
                                     room["id"] if room else None)
        if person is not None:
            conn.execute("UPDATE tickets SET assignee_id=? WHERE id=?",
                         (person["id"], tid))
        conn.execute(
            "INSERT INTO ticket_photos(hotel_id, ticket_id, phase, "
            "stored_name, content_type, uploaded_by, uploaded_at) VALUES "
            "(?,?,'problem',?,?,?,?)", (hid, tid, _copy_file(
                storage_dir, photo[0]), photo[1], account["id"], _iso()))
        conn.execute("UPDATE remarks SET ticket_id=? WHERE id=?", (tid, rid))
    elif day_room is not None:
        _send_back(conn, account, day_room, person)
        conn.execute("UPDATE remarks SET day_room_id=? WHERE id=?",
                     (day_room["id"], rid))
    services._log(conn, account, services.today(conn, account),
                  "remark_sent", room["id"] if room else None,
                  details=text[:200])
    conn.commit()
    remark = get_row(conn, rid)
    where = (" (room %s)" % room["number"]) if room else (
        (" (%s)" % place) if place else "")
    _notify_all(conn, remark, "Photo remark from %s%s: %s"
                % (account["full_name"], where, text),
                skip={account["id"]})
    conn.commit()
    if day_room is not None:
        hk.rebalance(conn, hid)
    return rid


def _send_back(conn, account, dr, person):
    """The room goes first into the housekeeper's list."""
    if dr["status"] in ("done", "awaiting_check"):
        conn.execute(
            "UPDATE day_rooms SET status='pending', started_at=NULL, "
            "finished_at=NULL, returned_count=returned_count+1, priority=1, "
            "pinned=1, assignee_id=?, offered=0, queue_pos=NULL, "
            "inspect_required=0 WHERE id=?", (person["id"], dr["id"]))
        services._log(conn, account, dr["date"], "room_returned",
                      dr["room_id"], details="photo remark")
        services._pms_writeback(conn, account["hotel_id"], dr["room_id"],
                                "dirty")
    elif dr["status"] == "pending":
        conn.execute("UPDATE day_rooms SET priority=1, pinned=1, "
                     "assignee_id=?, offered=0, queue_pos=NULL WHERE id=?",
                     (person["id"], dr["id"]))
    # in progress by her: she is in the room, the remark just joins it


def get_row(conn, remark_id):
    return conn.execute("SELECT * FROM remarks WHERE id=?",
                        (int(remark_id),)).fetchone()


def _is_manager(account):
    return roles_mod.has_cap(account, "remarks.send")


def can_see(account, remark, conn=None):
    if remark is None or remark["hotel_id"] != account["hotel_id"]:
        return False
    return (remark["created_by"] == account["id"] or
            remark["assignee_id"] == account["id"] or
            remark["team"] in teams_of(account, conn) or
            _is_manager(account))


def can_fix(account, remark, conn=None):
    if remark["status"] != "open":
        return False
    if remark["ticket_id"]:
        return roles_mod.has_cap(account, "tickets.manage") or \
            remark["assignee_id"] == account["id"] or (
                remark["team"] == "maintenance" and
                account["role"] == "MAINTENANCE")
    return remark["assignee_id"] == account["id"] or \
        remark["team"] in teams_of(account, conn)


def get(conn, account, remark_id):
    services.require_hotel_account(account)
    try:
        r = get_row(conn, remark_id)
    except (TypeError, ValueError):
        raise LookupError("not found")
    if not can_see(account, r, conn):
        raise LookupError("not found")
    return r


def detail(conn, remark):
    """Joined fields for screens."""
    return conn.execute(
        "SELECT m.*, r.number AS room_number, c.full_name AS sender, "
        "c.role AS sender_role, a.full_name AS assignee, f.full_name AS "
        "fixer, t.status AS ticket_status FROM remarks m "
        "LEFT JOIN rooms r ON r.id=m.room_id JOIN accounts c ON "
        "c.id=m.created_by LEFT JOIN accounts a ON a.id=m.assignee_id LEFT "
        "JOIN accounts f ON f.id=m.fixed_by LEFT JOIN tickets t ON "
        "t.id=m.ticket_id WHERE m.id=?", (remark["id"],)).fetchone()


def photos(conn, remark):
    """[(source, id, phase)] -- the remark's photos, then the proof of
    the fix: own photos, the ticket's repair photo, or the housekeeper's
    'after' photos of the room cleaned again."""
    out = [("remark", p["id"], p["phase"]) for p in conn.execute(
        "SELECT id, phase FROM remark_photos WHERE remark_id=? ORDER BY id",
        (remark["id"],))]
    if remark["ticket_id"]:
        out += [("ticket", p["id"], "fixed") for p in conn.execute(
            "SELECT id FROM ticket_photos WHERE ticket_id=? AND phase="
            "'done' ORDER BY id", (remark["ticket_id"],))]
    if remark["day_room_id"]:
        out += [("clean", p["id"], "fixed") for p in conn.execute(
            "SELECT id FROM clean_photos WHERE day_room_id=? AND phase="
            "'after' AND uploaded_at>=? ORDER BY id",
            (remark["day_room_id"], remark["created_at"]))]
    return out


def photo_row(conn, account, photo_id):
    p = conn.execute("SELECT * FROM remark_photos WHERE id=?",
                     (int(photo_id),)).fetchone()
    if p is None:
        raise LookupError("not found")
    get(conn, account, p["remark_id"])
    return p


def listing(conn, account, box="mine", limit=100):
    """box: mine (to me or my team) | sent | all (managers) | open."""
    services.require_hotel_account(account)
    hid = account["hotel_id"]
    base = ("SELECT m.*, r.number AS room_number, c.full_name AS sender, "
            "a.full_name AS assignee FROM remarks m LEFT JOIN rooms r ON "
            "r.id=m.room_id JOIN accounts c ON c.id=m.created_by LEFT JOIN "
            "accounts a ON a.id=m.assignee_id WHERE m.hotel_id=?")
    args = [hid]
    if box == "sent":
        base += " AND m.created_by=?"
        args.append(account["id"])
    elif box == "all":
        if not _is_manager(account):
            raise PermissionError("managers only")
    else:
        teams = teams_of(account, conn)
        base += " AND (m.assignee_id=?%s)" % (
            " OR m.team IN (%s)" % ",".join("?" * len(teams))
            if teams else "")
        args += [account["id"]] + teams
    base += (" ORDER BY CASE m.status WHEN 'open' THEN 0 ELSE 1 END, "
             "m.id DESC LIMIT ?")
    args.append(int(limit))
    return conn.execute(base, args).fetchall()


def open_count(conn, account):
    return sum(1 for r in listing(conn, account, "mine", 200)
               if r["status"] == "open")


def open_for_housekeeper(conn, account):
    """Open remarks for a housekeeper that are not a room in her list
    (those she marks fixed with a photo in her app): her own, and those
    sent to the team of what she does now (public areas, laundry)."""
    teams = [t for t in teams_of(account, conn)]
    return conn.execute(
        "SELECT m.*, r.number AS room_number, c.full_name AS sender FROM "
        "remarks m LEFT JOIN rooms r ON r.id=m.room_id JOIN accounts c ON "
        "c.id=m.created_by WHERE m.hotel_id=? AND (m.assignee_id=?%s) AND "
        "m.status='open' AND m.day_room_id IS NULL AND m.ticket_id IS NULL "
        "ORDER BY m.id" % ((" OR m.team IN (%s)" % ",".join(
            "?" * len(teams))) if teams else ""),
        [account["hotel_id"], account["id"]] + teams).fetchall()


def for_day_room(conn, day_room_id):
    return conn.execute(
        "SELECT * FROM remarks WHERE day_room_id=? AND status='open' ORDER "
        "BY id", (day_room_id,)).fetchall()


def _mark_fixed(conn, account, remark, note=""):
    cur = conn.execute(
        "UPDATE remarks SET status='fixed', fixed_at=?, fixed_by=?, "
        "fix_note=? WHERE id=? AND status='open'",
        (_iso(), account["id"], (note or "")[:300], remark["id"]))
    if cur.rowcount != 1:
        return False
    services._log(conn, account, services.today(conn, account),
                  "remark_fixed", remark["room_id"],
                  details=remark["text"][:200])
    text = "Fixed by %s: %s" % (account["full_name"], remark["text"])
    services.notify(conn, remark["hotel_id"], remark["created_by"], text,
                    "/m/remarks/%d" % remark["id"],
                    mail_subject="BellmanBoard: remark fixed")
    _people, managers = audience(conn, remark)
    for m in managers:
        if m["id"] not in (remark["created_by"], account["id"]):
            services.notify(conn, remark["hotel_id"], m["id"], text,
                            "/m/remarks/%d" % remark["id"])
    return True


def fix(conn, account, remark_id, photo, note=""):
    """The assignee (or a team member) marks the remark fixed with a
    photo.  A ticket remark closes its ticket too."""
    remark = get(conn, account, remark_id)
    if remark["status"] != "open":
        raise ValueError("this remark is already fixed")
    if not can_fix(account, remark, conn):
        raise PermissionError("not your remark")
    if not photo or not photo[0]:
        raise ValueError("take a photo of the fix")
    conn.execute(
        "INSERT INTO remark_photos(hotel_id, remark_id, phase, stored_name, "
        "content_type, uploaded_by, uploaded_at) VALUES (?,?,'fixed',?,?,?,"
        "?)", (remark["hotel_id"], remark["id"], photo[0], photo[1],
               account["id"], _iso()))
    if remark["ticket_id"]:
        t = conn.execute("SELECT status, assignee_id FROM tickets WHERE "
                         "id=?", (remark["ticket_id"],)).fetchone()
        if t and t["status"] != "closed":
            conn.commit()
            if t["assignee_id"] is None and \
                    not roles_mod.has_cap(account, "tickets.manage"):
                services.claim_ticket(conn, account, remark["ticket_id"])
            # closing the ticket fixes the remark (on_ticket_closed)
            services.work_ticket(conn, account, remark["ticket_id"],
                                 "closed")
    _mark_fixed(conn, account, get_row(conn, remark["id"]), note)
    if note:
        conn.execute("UPDATE remarks SET fix_note=? WHERE id=?",
                     (note[:300], remark["id"]))
    conn.commit()


# ------------------------------------------------- hooks from services

def on_ticket_closed(conn, account, ticket_id):
    """Called by services.work_ticket inside its transaction."""
    for r in conn.execute("SELECT * FROM remarks WHERE ticket_id=? AND "
                          "status='open'", (ticket_id,)).fetchall():
        _mark_fixed(conn, account, r)


def on_room_finished(conn, account, day_room_id):
    """Called by services.finish_clean: the housekeeper cleaned the room
    again; her 'after' photos are the proof."""
    for r in for_day_room(conn, day_room_id):
        _mark_fixed(conn, account, r)


def needs_repair_photo(conn, ticket_id):
    return conn.execute("SELECT 1 FROM remarks WHERE ticket_id=? AND "
                        "status='open'", (ticket_id,)).fetchone() is not None
