"""Guest requests that reach the person who does them (owner, 09.12).

The front desk writes the request and chooses who does it: a department
(housekeeping supervisors, the housekeepers on public areas or laundry,
maintenance, front desk, guest service) or one person of the hotel --
a housekeeper on shift included.

- to Maintenance it becomes a repair ticket; closing the ticket closes
  the request;
- a housekeeper sees it in her app as a task with a Done button;
- everybody else marks it Done on the phone or in the panel.

The assignee (or the department) and their manager are notified; the
writer is told when it is done.  Every request has a deadline (the
hotel's "time to answer", 20 minutes unless the hotel sets another);
when it passes, the managers get one alert.
"""
from datetime import timedelta

from . import clock, remarks, services
from . import roles as roles_mod

TEAM_KEYS = ("housekeeping", "public_areas", "laundry", "maintenance",
             "frontdesk", "guestservice")
DEFAULT_MINUTES = 20


def answer_minutes(conn, hotel_id):
    row = conn.execute("SELECT request_minutes FROM hotels WHERE id=?",
                       (hotel_id,)).fetchone()
    try:
        return max(5, min(24 * 60, int(row["request_minutes"])))
    except (TypeError, ValueError, IndexError):
        return DEFAULT_MINUTES


def set_answer_minutes(conn, account, minutes):
    services.require_cap(account, "settings.manage")
    try:
        minutes = int(minutes)
    except (TypeError, ValueError):
        raise ValueError("minutes must be a number")
    if not 5 <= minutes <= 24 * 60:
        raise ValueError("between 5 minutes and 24 hours")
    conn.execute("UPDATE hotels SET request_minutes=? WHERE id=?",
                 (minutes, account["hotel_id"]))
    conn.commit()


def recipients(conn, account):
    """(teams, people) for the "Send to" list -- this hotel only."""
    hid = account["hotel_id"]
    teams = [("team:%s" % k, remarks.TEAMS[k][0]) for k in TEAM_KEYS
             if remarks._members(conn, hid, k)]
    act = {"rooms": "Rooms", "laundry": "Laundry", "areas": "Public areas"}
    people = [("person:%d" % r["id"], r["full_name"],
               "Housekeeper on shift · %s" % act.get(r["activity"], ""))
              for r in conn.execute(
                  "SELECT a.id, a.full_name, s.activity FROM accounts a JOIN "
                  "shifts s ON s.account_id=a.id AND s.hotel_id=a.hotel_id "
                  "AND s.ended_at IS NULL AND s.source='app' WHERE "
                  "a.hotel_id=? AND a.active=1 AND a.role='HOUSEKEEPER' "
                  "GROUP BY a.id ORDER BY a.full_name", (hid,))]
    people += [("person:%d" % r["id"], r["full_name"],
                roles_mod.title(r["role"])) for r in conn.execute(
                    "SELECT id, full_name, role FROM accounts WHERE "
                    "hotel_id=? AND active=1 AND role<>'HOUSEKEEPER' ORDER BY "
                    "full_name", (hid,))]
    return teams, people


def _audience(conn, g):
    if not g["team"] and not g["assignee_id"]:
        return [], []
    return remarks.audience(conn, g)


def _notify(conn, g, text, skip=(), link=None):
    people, managers = _audience(conn, g)
    seen = set(skip)
    for p in list(people) + list(managers):
        if p["id"] in seen:
            continue
        seen.add(p["id"])
        services.notify(conn, g["hotel_id"], p["id"], text,
                        link or "/m/requests",
                        mail_subject="BellmanBoard: guest request")


def _row(conn, request_id):
    return conn.execute("SELECT * FROM guest_requests WHERE id=?",
                        (int(request_id),)).fetchone()


def _room_label(conn, g):
    n = services._room_number(conn, g["room_id"]) if g["room_id"] else None
    return (" (room %s)" % n) if n else ""


def create(conn, account, text, room_id=None, target=""):
    """Write a request and send it.  Returns its id."""
    target = (target or "").strip()
    if target.startswith("person:"):          # refuse before writing
        services._person(conn, account, target[7:])
    elif target and not (target.startswith("team:") and
                         target[5:] in TEAM_KEYS):
        raise ValueError("choose who does it")
    rid = services.create_guest_request(conn, account, text, room_id)
    hid = account["hotel_id"]
    due = clock.iso(clock.now_utc() + timedelta(
        minutes=answer_minutes(conn, hid)))
    conn.execute("UPDATE guest_requests SET due_at=? WHERE id=?", (due, rid))
    conn.commit()
    if target:
        send_to(conn, account, rid, target)
    return rid


def send_to(conn, account, request_id, target):
    """Choose or change who does it: 'team:<key>' or 'person:<id>'."""
    g = services._row(conn, "guest_requests", request_id,
                      account["hotel_id"])
    if g["created_by"] != account["id"]:
        services.require_cap(account, "guest_requests.manage")
    if g["status"] == "done":
        raise ValueError("this request is already done")
    hid = account["hotel_id"]
    target = (target or "").strip()
    team, person = "", None
    if target.startswith("team:") and target[5:] in TEAM_KEYS:
        team = target[5:]
        if not remarks._members(conn, hid, team):
            raise ValueError("nobody is in this team")
    elif target.startswith("person:"):
        person = services._person(conn, account, target[7:])
        if roles_mod.scope(person["role"]) != "hotel":
            raise ValueError("pick a person of this hotel")
    else:
        raise ValueError("choose who does it")
    to_maint = team == "maintenance" or (person is not None and
                                         person["role"] == "MAINTENANCE")
    ticket_id = g["ticket_id"]
    if to_maint and not ticket_id:
        title = "Guest request: %s" % g["text"][:60]
        acting = dict(account)
        acting["_caps"] = set(roles_mod._caps_of(account)) | {
            "tickets.create"}
        ticket_id = services.create_ticket(
            conn, acting, title, g["text"], "urgent", g["room_id"],
            announce=False)
    if to_maint and person is not None:
        conn.execute("UPDATE tickets SET assignee_id=? WHERE id=?",
                     (person["id"], ticket_id))
    conn.execute(
        "UPDATE guest_requests SET team=?, assignee_id=?, ticket_id=?, "
        "status=CASE WHEN status='new' THEN 'in_progress' ELSE status END "
        "WHERE id=?", (team, person["id"] if person else None,
                       ticket_id if to_maint else g["ticket_id"], g["id"]))
    conn.commit()
    g = _row(conn, g["id"])
    _notify(conn, g, "Guest request%s: %s" % (_room_label(conn, g),
                                               g["text"]),
            skip={account["id"]})
    conn.commit()


def teams_of(conn, account):
    return [t for t in remarks.teams_of(account, conn) if t in TEAM_KEYS]


def can_finish(conn, account, g):
    if g["status"] == "done" or g["hotel_id"] != account["hotel_id"]:
        return False
    return (roles_mod.has_cap(account, "guest_requests.manage") or
            g["assignee_id"] == account["id"] or
            (g["team"] and g["team"] in teams_of(conn, account)))


def finish(conn, account, request_id, note=""):
    g = services._row(conn, "guest_requests", request_id,
                      account["hotel_id"])
    if g["deleted_at"]:
        raise LookupError("not found")
    if g["status"] == "done":
        raise ValueError("this request is already done")
    if not can_finish(conn, account, g):
        raise PermissionError("not your request")
    _close(conn, account, g, note)
    if g["ticket_id"]:
        t = conn.execute("SELECT status FROM tickets WHERE id=?",
                         (g["ticket_id"],)).fetchone()
        if t and t["status"] != "closed" and (
                roles_mod.has_cap(account, "tickets.manage") or
                roles_mod.has_cap(account, "tickets.work")):
            try:
                services.work_ticket(conn, account, g["ticket_id"], "closed")
            except (PermissionError, ValueError):
                pass
    conn.commit()


def _close(conn, account, g, note=""):
    cur = conn.execute(
        "UPDATE guest_requests SET status='done', done_at=?, done_by=?, "
        "done_note=? WHERE id=? AND status<>'done'",
        (clock.iso(), account["id"], (note or "")[:300], g["id"]))
    if cur.rowcount != 1:
        return
    if g["created_by"] != account["id"]:
        services.notify(conn, g["hotel_id"], g["created_by"],
                        "Done by %s: %s%s" % (account["full_name"],
                                              g["text"],
                                              _room_label(conn, g)),
                        "/m/requests")


def on_ticket_closed(conn, account, ticket_id):
    """services.work_ticket: the repair is closed, so is the request."""
    for g in conn.execute("SELECT * FROM guest_requests WHERE ticket_id=? "
                          "AND status<>'done' AND deleted_at=''",
                          (ticket_id,)).fetchall():
        _close(conn, account, g)


def for_housekeeper(conn, account):
    """Open requests a housekeeper does: hers and those of the team of
    what she does now."""
    teams = teams_of(conn, account)
    return conn.execute(
        "SELECT g.*, r.number AS room_number FROM guest_requests g LEFT JOIN "
        "rooms r ON r.id=g.room_id WHERE g.hotel_id=? AND g.status<>'done' "
        "AND g.deleted_at='' AND g.ticket_id IS NULL AND (g.assignee_id=?%s) "
        "ORDER BY g.id" % ((" OR g.team IN (%s)" % ",".join(
            "?" * len(teams))) if teams else ""),
        [account["hotel_id"], account["id"]] + teams).fetchall()


def is_overdue(g):
    return bool(g["status"] != "done" and g["due_at"] and
                g["due_at"] < clock.iso())


def alert_overdue(conn, hotel_id=None):
    """Scheduler: one alert per late request to the managers of whoever
    has it (or the front office managers when nobody has it yet) and to
    the person who wrote it.  `hotel_id` scopes it to one hotel (the
    demo simulation alerts its own late requests inside its
    no-mail-no-push thread, before the scheduler's round)."""
    sent = 0
    now = clock.iso()
    where = " AND hotel_id=?" if hotel_id else ""
    args = (now, hotel_id) if hotel_id else (now,)
    for g in conn.execute(
            "SELECT * FROM guest_requests WHERE status<>'done' AND "
            "deleted_at='' AND due_at IS NOT NULL AND due_at<? AND "
            "alerted_at IS NULL" + where, args).fetchall():
        conn.execute("UPDATE guest_requests SET alerted_at=? WHERE id=?",
                     (now, g["id"]))
        text = "Late guest request%s: %s" % (_room_label(conn, g),
                                              g["text"])
        _people, managers = _audience(conn, g)
        if not managers:
            managers = conn.execute(
                "SELECT id FROM accounts WHERE hotel_id=? AND active=1 AND "
                "role IN ('FOM', 'GSM')", (g["hotel_id"],)).fetchall()
        ids = {m["id"] for m in managers} | {g["created_by"]}
        for pid in ids:
            services.notify(conn, g["hotel_id"], pid, text, "/m/requests",
                            mail_subject="BellmanBoard: late guest request")
        sent += 1
    conn.commit()
    return sent


def to_label(g):
    if g["team"]:
        return remarks.TEAMS[g["team"]][0]
    return None
