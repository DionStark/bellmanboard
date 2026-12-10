"""Night audit (owner decision 09.12).

The Night Auditor (or the FOM / front desk supervisor when the hotel has
no night auditor) closes the hotel day point by point: each point is
marked Done, Problem (with a note) or Not needed tonight.  Closing the
audit writes a summary, every problem and the auditor's note into the
morning's shift handover and tells the auditor's manager.

The audit belongs to a business date -- the day being closed.  Before
noon hotel time that is yesterday (an audit at 02:00 closes yesterday),
after noon it is today.  Everything is kept in the database, so a
restart, a reload or midnight in the middle of the audit change nothing.
"""
from datetime import date as date_cls, timedelta

from . import clock, services
from . import roles as roles_mod

DEFAULT_ITEMS = (
    "Every arrival is checked in or marked as a no-show",
    "Every due departure is checked out or extended",
    "Room and tax charges are posted",
    "Cash and card payments balance with the shift report",
    "Room status matches the PMS (occupied, vacant, out of order)",
    "Open guest requests are handled or passed on",
    "Open repair tickets and out-of-order rooms are reviewed",
    "Night round is done",
    "End of day is run in the PMS and the reports are kept",
    "Arrivals list for the morning is ready",
)
STATES = ("done", "issue", "skipped")


def business_date(conn, hotel_id):
    local = clock.to_local(conn, hotel_id, clock.iso())
    day = local.date()
    if local.hour < 12:
        day = day - timedelta(days=1)
    return day.isoformat()


def items(conn, hotel_id, active_only=True):
    """The hotel's checklist; a hotel that has none gets the default."""
    if not conn.execute("SELECT 1 FROM night_audit_items WHERE hotel_id=? "
                        "LIMIT 1", (hotel_id,)).fetchone():
        for pos, name in enumerate(DEFAULT_ITEMS):
            conn.execute("INSERT INTO night_audit_items(hotel_id, name, "
                         "position) VALUES (?,?,?)", (hotel_id, name, pos))
        conn.commit()
    return conn.execute(
        "SELECT * FROM night_audit_items WHERE hotel_id=?"
        + (" AND active=1" if active_only else "")
        + " ORDER BY position, id", (hotel_id,)).fetchall()


def add_item(conn, account, name):
    services.require_cap(account, "settings.manage")
    hid = account["hotel_id"]
    items(conn, hid, False)
    pos = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM "
                       "night_audit_items WHERE hotel_id=?",
                       (hid,)).fetchone()[0]
    conn.execute("INSERT INTO night_audit_items(hotel_id, name, position) "
                 "VALUES (?,?,?)", (hid, services._text(name, 200, "name"),
                                    pos))
    conn.commit()


def set_item_active(conn, account, item_id, active):
    services.require_cap(account, "settings.manage")
    it = services._row(conn, "night_audit_items", item_id,
                       account["hotel_id"])
    conn.execute("UPDATE night_audit_items SET active=? WHERE id=?",
                 (1 if active else 0, it["id"]))
    conn.commit()


def current(conn, account):
    services.require_cap(account, "nightaudit.view")
    services.require_hotel_account(account)
    return conn.execute(
        "SELECT n.*, a.full_name AS starter, c.full_name AS closer FROM "
        "night_audits n JOIN accounts a ON a.id=n.started_by LEFT JOIN "
        "accounts c ON c.id=n.closed_by WHERE n.hotel_id=? AND "
        "n.business_date=?", (account["hotel_id"],
                              business_date(conn, account["hotel_id"]))
    ).fetchone()


def start(conn, account):
    services.require_cap(account, "nightaudit.perform")
    services.require_hotel_account(account)
    hid = account["hotel_id"]
    items(conn, hid)
    conn.execute(
        "INSERT OR IGNORE INTO night_audits(hotel_id, business_date, "
        "started_by, started_at) VALUES (?,?,?,?)",
        (hid, business_date(conn, hid), account["id"], clock.iso()))
    conn.commit()
    return current(conn, account)


def marks(conn, audit_id):
    return {m["item_id"]: m for m in conn.execute(
        "SELECT m.*, a.full_name AS who FROM night_audit_marks m JOIN "
        "accounts a ON a.id=m.marked_by WHERE m.audit_id=?", (audit_id,))}


def _open_audit(conn, account):
    services.require_cap(account, "nightaudit.perform")
    audit = current(conn, account) or start(conn, account)
    if audit["closed_at"]:
        raise ValueError("tonight's audit is already closed")
    return audit


def mark(conn, account, item_id, state, note=""):
    if state not in STATES:
        raise ValueError("bad mark")
    audit = _open_audit(conn, account)
    it = services._row(conn, "night_audit_items", item_id,
                       account["hotel_id"])
    note = (note or "").strip()[:300]
    if state == "issue" and not note:
        raise ValueError("write what the problem is")
    conn.execute(
        "INSERT INTO night_audit_marks(hotel_id, audit_id, item_id, state, "
        "note, marked_by, marked_at) VALUES (?,?,?,?,?,?,?) "
        "ON CONFLICT(audit_id, item_id) DO UPDATE SET state=excluded.state,"
        " note=excluded.note, marked_by=excluded.marked_by, "
        "marked_at=excluded.marked_at",
        (account["hotel_id"], audit["id"], it["id"], state, note,
         account["id"], clock.iso()))
    conn.commit()


def unmark(conn, account, item_id):
    audit = _open_audit(conn, account)
    conn.execute("DELETE FROM night_audit_marks WHERE audit_id=? AND "
                 "item_id=?", (audit["id"], int(item_id)))
    conn.commit()


def progress(conn, account):
    """(audit or None, [(item, mark or None)], done count)."""
    hid = account["hotel_id"]
    audit = current(conn, account)
    its = items(conn, hid)
    got = marks(conn, audit["id"]) if audit else {}
    rows = [(it, got.get(it["id"])) for it in its]
    return audit, rows, sum(1 for _it, m in rows if m)


def close(conn, account, note=""):
    audit = _open_audit(conn, account)
    _a, rows, done = progress(conn, account)
    left = [it["name"] for it, m in rows if m is None]
    if left:
        raise ValueError("mark every point first (%d left)" % len(left))
    note = (note or "").strip()[:1000]
    now = clock.iso()
    cur = conn.execute(
        "UPDATE night_audits SET closed_at=?, closed_by=?, note=? WHERE "
        "id=? AND closed_at IS NULL", (now, account["id"], note,
                                       audit["id"]))
    if cur.rowcount != 1:
        raise ValueError("tonight's audit is already closed")
    issues = [(it, m) for it, m in rows if m["state"] == "issue"]
    skipped = [it for it, m in rows if m["state"] == "skipped"]
    morning = (date_cls.fromisoformat(audit["business_date"])
               + timedelta(days=1)).isoformat()
    lines = ["Night audit for %s closed by %s: %d of %d points done%s." % (
        audit["business_date"], account["full_name"],
        done - len(issues) - len(skipped), len(rows),
        (", %d problems" % len(issues)) if issues else "")]
    for it, m in issues:
        lines.append("Problem: %s -- %s" % (it["name"], m["note"]))
    if skipped:
        lines.append("Not done tonight: %s" % "; ".join(
            it["name"] for it in skipped))
    if note:
        lines.append("Night auditor's note: %s" % note)
    conn.execute(
        "INSERT INTO handover_comments(hotel_id, date, author_id, text, "
        "created_at) VALUES (?,?,?,?,?)",
        (account["hotel_id"], morning, account["id"],
         "\n".join(lines)[:2000], now))
    services._log(conn, account, audit["business_date"],
                  "night_audit_closed", details=lines[0][:300])
    enabled = services.hotel_enabled_roles(conn, account["hotel_id"])
    for sup in roles_mod.superior_chain(
            "NIGHT_AUDITOR", enabled,
            services.hotel_superiors(conn, account["hotel_id"])):
        people = conn.execute(
            "SELECT id FROM accounts WHERE hotel_id=? AND role=? AND "
            "active=1 AND id<>?", (account["hotel_id"], sup,
                                   account["id"])).fetchall()
        for p in people:
            services.notify(conn, account["hotel_id"], p["id"], lines[0],
                            "/night-audit")
        if people:
            break
    conn.commit()
    return morning


def history(conn, account, limit=30):
    services.require_cap(account, "nightaudit.view")
    return conn.execute(
        "SELECT n.*, a.full_name AS starter, c.full_name AS closer, "
        "(SELECT COUNT(*) FROM night_audit_marks m WHERE m.audit_id=n.id "
        "AND m.state='issue') AS issues FROM night_audits n JOIN accounts a "
        "ON a.id=n.started_by LEFT JOIN accounts c ON c.id=n.closed_by "
        "WHERE n.hotel_id=? ORDER BY n.business_date DESC LIMIT ?",
        (account["hotel_id"], int(limit))).fetchall()
