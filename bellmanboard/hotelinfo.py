"""The hotel's card for the owner (owner decision 08.12): contacts, legal
entity, tariff and payment, contract with its file and a reminder, status
with history, notes, a connection checklist that ticks itself, and live
numbers.  Owner only (hotels.manage)."""
import os
from datetime import date, timedelta

from . import clock, mailer, services

STATUSES = (("onboarding", "Connecting"), ("test", "Test"),
            ("pilot", "Pilot"), ("live", "Live"), ("paused", "Paused"),
            ("off", "Switched off"))
STATUS_COLOR = {"onboarding": "gray", "test": "blue", "pilot": "violet",
                "live": "green", "paused": "amber", "off": "red"}
CONTACT_KINDS = (("owner", "Owner"), ("accounting", "Accounting"),
                 ("tech", "Technical contact"))
PREFERRED = (("phone", "Phone call"), ("text", "Text message"),
             ("whatsapp", "WhatsApp"), ("email", "E-mail"))
PAYMENT = (("paid", "Paid"), ("due", "Invoice sent"),
           ("overdue", "Overdue"))
TARIFF_UNITS = (("room_month", "per room a month"),
                ("hotel_month", "per hotel a month"))
CURRENCIES = ("CAD", "USD", "EUR")
REMIND_DAYS = 60
PROFILE_TEXT = {"city": 80, "address": 200, "legal_name": 160, "tax_id": 40,
                "billing_address": 200, "payment_note": 300,
                "contract_no": 60, "contract_terms": 2000}


def _need(account):
    services.require_cap(account, "hotels.manage")


def profile(conn, hotel_id):
    row = conn.execute("SELECT * FROM hotel_profiles WHERE hotel_id=?",
                       (hotel_id,)).fetchone()
    if row is None:
        conn.execute("INSERT OR IGNORE INTO hotel_profiles(hotel_id, "
                     "updated_at) VALUES (?,?)", (hotel_id, clock.iso()))
        conn.commit()
        row = conn.execute("SELECT * FROM hotel_profiles WHERE hotel_id=?",
                           (hotel_id,)).fetchone()
    return row


def contacts(conn, hotel_id):
    return {r["kind"]: r for r in conn.execute(
        "SELECT * FROM hotel_contacts WHERE hotel_id=?", (hotel_id,))}


def _date_or_blank(value):
    value = (value or "").strip()
    if not value:
        return ""
    return services._date(value)


def save_profile(conn, account, hotel_id, form):
    """`form`: dict of field -> text from the card's form."""
    _need(account)
    profile(conn, hotel_id)
    vals = {}
    for key, limit in PROFILE_TEXT.items():
        if key in form:
            vals[key] = (form[key] or "").strip()[:limit]
    if "tariff_amount" in form:
        raw = (form["tariff_amount"] or "").strip().replace(",", ".")
        try:
            amount = float(raw) if raw else None
        except ValueError:
            raise ValueError("the tariff must be a number")
        if amount is not None and not 0 <= amount <= 1000000:
            raise ValueError("bad tariff")
        vals["tariff_amount"] = amount
    if form.get("tariff_unit") in dict(TARIFF_UNITS):
        vals["tariff_unit"] = form["tariff_unit"]
    if form.get("currency") in CURRENCIES:
        vals["currency"] = form["currency"]
    if "payment_status" in form:
        ps = form["payment_status"] or ""
        if ps and ps not in dict(PAYMENT):
            raise ValueError("bad payment status")
        vals["payment_status"] = ps
    for key in ("contract_start", "contract_end"):
        if key in form:
            vals[key] = _date_or_blank(form[key])
    if vals.get("contract_start") and vals.get("contract_end") and \
            vals["contract_end"] < vals["contract_start"]:
        raise ValueError("the contract ends before it starts")
    if "auto_renew" in form:
        vals["auto_renew"] = 1 if form["auto_renew"] in ("1", "on") else 0
    if "training_done" in form:
        vals["training_done"] = 1 if form["training_done"] in ("1", "on") \
            else 0
    if not vals:
        return
    vals["updated_at"] = clock.iso()
    conn.execute("UPDATE hotel_profiles SET %s WHERE hotel_id=?" % ", ".join(
        "%s=?" % k for k in vals), list(vals.values()) + [hotel_id])
    conn.commit()


def save_contact(conn, account, hotel_id, kind, name, phone, email,
                 preferred):
    _need(account)
    if kind not in dict(CONTACT_KINDS):
        raise ValueError("bad contact")
    email = (email or "").strip()[:160]
    if email and "@" not in email:
        raise ValueError("check the e-mail address")
    if preferred and preferred not in dict(PREFERRED):
        preferred = ""
    conn.execute(
        "INSERT INTO hotel_contacts(hotel_id, kind, name, phone, email, "
        "preferred) VALUES (?,?,?,?,?,?) ON CONFLICT(hotel_id, kind) DO "
        "UPDATE SET name=excluded.name, phone=excluded.phone, "
        "email=excluded.email, preferred=excluded.preferred",
        (hotel_id, kind, (name or "").strip()[:120],
         (phone or "").strip()[:40], email, preferred or ""))
    conn.commit()


def set_status(conn, account, hotel_id, status, note=""):
    _need(account)
    if status not in dict(STATUSES):
        raise ValueError("bad status")
    current = profile(conn, hotel_id)["status"]
    if current == status and not note:
        return
    conn.execute("UPDATE hotel_profiles SET status=?, updated_at=? WHERE "
                 "hotel_id=?", (status, clock.iso(), hotel_id))
    conn.execute("INSERT INTO hotel_status_log(hotel_id, status, at, by_id, "
                 "note) VALUES (?,?,?,?,?)", (hotel_id, status, clock.iso(),
                                              account.get("id"),
                                              (note or "").strip()[:300]))
    conn.commit()


def status_log(conn, hotel_id):
    return conn.execute(
        "SELECT l.*, a.full_name FROM hotel_status_log l LEFT JOIN accounts "
        "a ON a.id=l.by_id WHERE l.hotel_id=? ORDER BY l.id DESC LIMIT 30",
        (hotel_id,)).fetchall()


def add_note(conn, account, hotel_id, text):
    _need(account)
    text = (text or "").strip()
    if not text:
        raise ValueError("write the note first")
    conn.execute("INSERT INTO hotel_notes(hotel_id, at, by_id, text) VALUES "
                 "(?,?,?,?)", (hotel_id, clock.iso(), account.get("id"),
                               text[:2000]))
    conn.commit()


def notes(conn, hotel_id, limit=50):
    return conn.execute(
        "SELECT n.*, a.full_name FROM hotel_notes n LEFT JOIN accounts a ON "
        "a.id=n.by_id WHERE n.hotel_id=? ORDER BY n.id DESC LIMIT ?",
        (hotel_id, limit)).fetchall()


def set_contract_file(conn, account, hotel_id, stored_name, storage_dir):
    _need(account)
    old = profile(conn, hotel_id)["contract_file"]
    conn.execute("UPDATE hotel_profiles SET contract_file=?, updated_at=? "
                 "WHERE hotel_id=?", (stored_name, clock.iso(), hotel_id))
    conn.commit()
    if old and old != stored_name:
        try:
            os.unlink(os.path.join(storage_dir, os.path.basename(old)))
        except OSError:
            pass


def days_left(prof):
    end = prof["contract_end"]
    if not end:
        return None
    return (date.fromisoformat(end) - clock.now_utc().date()).days


def checklist(conn, hotel_id):
    """[(label, done, how)] -- ticks itself from what is in the system;
    only the training is ticked by hand."""
    q = conn.execute
    prof = profile(conn, hotel_id)
    rooms = q("SELECT COUNT(*) FROM rooms WHERE hotel_id=?",
              (hotel_id,)).fetchone()[0]
    gm = q("SELECT id FROM accounts WHERE hotel_id=? AND role='GM' AND "
           "active=1 LIMIT 1", (hotel_id,)).fetchone()
    gm_in = gm is not None and q(
        "SELECT 1 FROM sessions WHERE account_id=? LIMIT 1",
        (gm["id"],)).fetchone() is not None or (gm is not None and q(
            "SELECT 1 FROM audit_log WHERE actor_id=? LIMIT 1",
            (gm["id"],)).fetchone() is not None)
    pms = q("SELECT last_status FROM pms_connections WHERE hotel_id=? AND "
            "active=1", (hotel_id,)).fetchone()
    shifts = q("SELECT COUNT(*) FROM shifts WHERE hotel_id=? AND ended_at "
               "IS NOT NULL", (hotel_id,)).fetchone()[0]
    return [
        ("Rooms set up", rooms > 0, "Room stock"),
        ("General Manager invited", gm is not None, "Invite below"),
        ("General Manager signed in", bool(gm_in), "automatic"),
        ("PMS sends data", bool(pms and pms["last_status"] == "ok"),
         "Settings -> PMS"),
        ("First shift completed", shifts > 0, "automatic"),
        ("Contract filled in", bool(prof["contract_end"]), "Contract"),
        ("Staff trained", bool(prof["training_done"]), "tick by hand"),
    ]


def live_numbers(conn, hotel_id):
    q = conn.execute
    week = clock.iso(clock.now_utc() - timedelta(days=7))
    active = q("SELECT COUNT(DISTINCT s.account_id) FROM sessions s JOIN "
               "accounts a ON a.id=s.account_id WHERE a.hotel_id=? AND "
               "(s.last_seen_at>=? OR s.created_at>=?)",
               (hotel_id, week, week)).fetchone()[0]
    last = q("SELECT MAX(CASE WHEN s.last_seen_at<>'' THEN s.last_seen_at "
             "ELSE s.created_at END) FROM sessions s JOIN accounts a ON "
             "a.id=s.account_id WHERE a.hotel_id=?",
             (hotel_id,)).fetchone()[0]
    errors = q("SELECT COUNT(*) FROM error_log WHERE hotel_id=? AND at>=? "
               "AND kind NOT IN ('PermissionError','ValueError','KeyError')",
               (hotel_id, week)).fetchone()[0]
    tickets = q("SELECT COUNT(*) FROM tickets WHERE hotel_id=? AND "
                "status<>'closed' AND deleted_at=''",
                (hotel_id,)).fetchone()[0]
    people = q("SELECT COUNT(*) FROM accounts WHERE hotel_id=? AND active=1",
               (hotel_id,)).fetchone()[0]
    check = q("SELECT level, finished_at, id FROM hotel_checks WHERE "
              "hotel_id=? ORDER BY id DESC LIMIT 1", (hotel_id,)).fetchone()
    return {"active_7d": active, "last_seen": last or "", "errors_7d": errors,
            "tickets_open": tickets, "people": people, "check": check}


def passport(conn, hotel_id):
    q = conn.execute
    h = q("SELECT * FROM hotels WHERE id=?", (hotel_id,)).fetchone()
    rooms = q("SELECT COUNT(*) AS n, COUNT(DISTINCT building||'/'||floor) AS "
              "floors, SUM(out_of_order) AS ooo FROM rooms WHERE hotel_id=?",
              (hotel_id,)).fetchone()
    pms = q("SELECT * FROM pms_connections WHERE hotel_id=?",
            (hotel_id,)).fetchone()
    return {"hotel": h, "rooms": rooms["n"], "floors": rooms["floors"],
            "ooo": rooms["ooo"] or 0, "pms": pms,
            "roles": [r[0] for r in q("SELECT role FROM hotel_roles WHERE "
                                      "hotel_id=? ORDER BY role",
                                      (hotel_id,))]}


def overview(conn):
    """One row per hotel for the list: name, chain, city, status, contract
    days left, payment, rooms, last check."""
    out = []
    checks = {r["hotel_id"]: r["level"] for r in conn.execute(
        "SELECT c.hotel_id, c.level FROM hotel_checks c JOIN (SELECT "
        "hotel_id, MAX(id) AS id FROM hotel_checks GROUP BY hotel_id) m ON "
        "m.id=c.id")}
    for h in conn.execute(
            "SELECT h.id, h.name, h.chain_id, c.name AS chain FROM hotels h "
            "LEFT JOIN chains c ON c.id=h.chain_id ORDER BY h.name"):
        prof = profile(conn, h["id"])
        rooms = conn.execute("SELECT COUNT(*) FROM rooms WHERE hotel_id=?",
                             (h["id"],)).fetchone()[0]
        out.append({"id": h["id"], "name": h["name"], "chain": h["chain"],
                    "chain_id": h["chain_id"], "city": prof["city"],
                    "status": prof["status"], "days_left": days_left(prof),
                    "payment": prof["payment_status"], "rooms": rooms,
                    "check": checks.get(h["id"])})
    return out


def remind_contracts(conn):
    """Scheduler: one e-mail per contract end date, REMIND_DAYS before."""
    sent = 0
    for p in conn.execute(
            "SELECT p.*, h.name FROM hotel_profiles p JOIN hotels h ON "
            "h.id=p.hotel_id WHERE p.contract_end<>'' AND "
            "p.contract_reminded_for<>p.contract_end AND p.status<>'off'"):
        left = days_left(p)
        if left is None or left > REMIND_DAYS:
            continue
        text = ("The contract with %s ends on %s (%d days). %s\n"
                "/admin/hotels/%d" % (
                    p["name"], p["contract_end"], left,
                    "It renews by itself." if p["auto_renew"] else
                    "It does not renew by itself.", p["hotel_id"]))
        for a in conn.execute(
                "SELECT email FROM accounts WHERE hotel_id IS NULL AND "
                "role='OWNER' AND active=1 AND email<>''"):
            mailer.queue(conn, a["email"], "BellmanBoard: contract with %s "
                         "ends %s" % (p["name"], p["contract_end"]), text,
                         kind="ops")
        conn.execute("UPDATE hotel_profiles SET contract_reminded_for=? "
                     "WHERE hotel_id=?", (p["contract_end"], p["hotel_id"]))
        sent += 1
    conn.commit()
    return sent
