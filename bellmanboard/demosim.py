"""The test hotel lives: a seeded month and a running day (owner,
10.12: "seed a test month for everybody, so the desktop and the phone
show live data, people on shift, who is doing what -- an imitation of
a working day must run, and everybody must have reports").

One engine for both.  A day is a deterministic plan (the board, the
crew, the staff shifts, the fixed department events -- stored in
demo_sim_days the first time the day is touched) plus the housekeeping
and checking flows, which advance from the database state itself:
who is in which room since when, what is waiting for a check.  Living
a day up to a moment means applying, in time order, everything due by
then and nothing after it -- through the app's own service calls
(hk, services, guestreq, stock, modules, remarks, nightaudit), each
at its own moment on this thread's clock (clock.at).  The month is
thirty days lived to their end; the live day is today lived up to
now, one scheduler tick at a time.  Fixed events carry a marker
(demo_sim_events) and the flows are state transitions, so a repeated
tick, a restarted seed or a server that slept through the morning all
land in the same place without a duplicate.

The guard is the point.  There is no demo flag in the schema, so the
simulation touches exactly one hotel: the id must be named AND the
hotel must be called, letter for letter, "Audit Test Hotel".  The
live day additionally needs its demo_sim row switched on; every other
hotel is a no-op in the scheduler, row or no row.  Accounts,
passwords, roles and rooms are read from the database and never
changed; nobody is invented -- a role without an account is reported,
not filled.  Nothing leaves the app: the whole simulation runs under
services.suppress_external (the bell, never mail, push, webhooks or
a PMS), and its own late guest requests are alerted inside that
thread before the scheduler's round can mail them.

tools/simulate_month.py was the ancestor (the board, the queues, the
checks, the tickets of the November history); this is that day grown
to every department and made resumable, so the old tool stays a QA
instrument for a database copy and this one is the test hotel's life.
"""
import hashlib
import json
import os
import random
import struct
import zlib
from datetime import date as date_cls, datetime, timedelta

from . import clock, guestreq, hk, modules, nightaudit, remarks, reports
from . import services, staffing, stock
from . import roles as roles_mod

TEST_HOTEL_NAME = "Audit Test Hotel"
# owner, 12.12: five demo hotels on one server to see how the platform
# carries a small chain.  Still names, letter for letter -- never a
# pattern, so a real hotel can never match by accident.
DEMO_HOTEL_NAMES = (TEST_HOTEL_NAME, "Demo Harbour Inn",
                    "Demo Grand Central", "Demo Lakeside Resort",
                    "Demo Airport Suites", "Demo Old Town Boutique")
SIM_VERSION = 2          # 12.12: crew from the work, shifts end with it
PHOTO_KEEP_DAYS = services.PHOTO_KEEP_DAYS

# Roles the day staffs by hand (housekeepers and technicians run their
# own app shifts).  role -> (start, end) local, end past midnight for
# the night; the plan jitters them per person and day.
STAFF_HOURS = {
    "GM": ("09:00", "17:30"), "AGM": ("08:30", "17:00"),
    "OM": ("07:30", "16:00"), "RDM": ("08:00", "16:30"),
    "FOM": ("07:00", "15:30"), "EHK": ("07:30", "16:00"),
    "HKS": ("07:45", "16:15"), "FOS": ("07:00", "15:00"),
    "GSM": ("09:00", "17:00"), "GSS": ("11:00", "19:30"),
    "CHECKER": ("08:30", "16:30"), "STOREKEEPER": ("08:00", "16:00"),
    "NIGHT_AUDITOR": ("23:00", "07:00"),
}
# Managers rest in rotation; the one-person line roles of a test hotel
# work (a hotel with one checker still has its rooms checked).
ROTATING_OFF = ("GM", "AGM", "OM", "RDM", "GSM", "STOREKEEPER")

TICKET_TITLES = ("Leaking tap", "Broken lamp", "AC not cooling",
                 "TV remote missing", "Clogged drain", "Door lock battery",
                 "No hot water", "Curtain rail loose", "Safe will not open",
                 "Window latch broken", "Shower head dripping",
                 "Flickering light", "Kettle not working",
                 "Bathroom fan noisy", "Loose toilet seat")
OOO_TITLES = ("Burst pipe under the bath", "Heating down in the room",
              "Broken window, glass ordered", "Door frame damaged")
REQUEST_TEXTS = ("Extra towels please", "Two more pillows",
                 "Iron and ironing board", "Kettle for the room",
                 "Extra blanket", "Coffee capsules restock",
                 "Baby cot please", "Late check-out asked at the desk",
                 "Taxi for the airport", "Ice bucket",
                 "Phone charger to borrow", "Extra hangers",
                 "Room too warm, please look", "Water bottles x2")
INCIDENTS = (("noise", "low", "Noise complaint from the corridor, "
              "guests asked to keep it down"),
             ("guest", "low", "Guest slipped by the entrance, no injury, "
              "wet floor sign put out"),
             ("property", "medium", "Scuffed wall by the lift, "
              "photographed for maintenance"),
             ("security", "low", "Side door found propped open on the "
              "round, closed and checked"),
             ("equipment", "medium", "Lift stopped between floors for "
              "ten minutes, service called"),
             ("safety", "low", "Fire door on the second floor was "
              "blocked by a trolley, cleared"))
FOUND = ("Black phone charger", "Paperback novel", "Child's plush rabbit",
         "Sunglasses in a case", "Umbrella, dark blue", "Silver earring",
         "Notebook with a red cover", "Gloves, leather", "Water bottle")
ANNOUNCEMENTS = (
    "Full house this weekend: check-outs first, arrivals from 15:00. "
    "Thank you everybody.",
    "The new linen delivery lands on Tuesday -- old stock to the "
    "laundry cage, please.",
    "Reminder: photos before and after on every check-out, the "
    "checker cannot pass a room without them.",
    "A group of forty arrives on Friday evening. Front desk and "
    "guest service, please plan the keys in advance.",
    "Lost and found is cleared on the first Monday of the month -- "
    "tag everything with the room and the date.",
    "Thank you for the weekend: every room was ready before check-in.")
HANDOVER_LINES = (
    "Quiet shift. Two late check-outs tomorrow, both noted on the board.",
    "Group arriving late afternoon; keys are ready at the desk.",
    "One room still out of order, maintenance has the part ordered.",
    "A guest in a stayover asked for no service tomorrow morning.",
    "Deliveries are in the stock room, the order list is updated.",
    "Busy check-in, everybody in by 19:00. Nothing open for the night.")
REMARK_TEXTS = ("Dust on the top of the wardrobe", "Mirror streaks in "
                "the bathroom", "Coffee station not restocked",
                "Scuff marks by the door", "Curtain hem coming down",
                "Lobby table needs a wipe", "Lift buttons sticky",
                "Trolley left in the corridor")
AUDIT_PROBLEMS = ("One card payment posted twice, reversed and noted",
                  "A no-show was still open, marked and charged",
                  "Cash short by a few dollars, recount agreed with "
                  "the evening shift",
                  "Two rooms showed dirty in the PMS but were ready, "
                  "status corrected")


class SimRefused(ValueError):
    """The guard said no: not the test hotel, or not switched on."""


# ------------------------------------------------------------------ guard
def guard(conn, hotel_id):
    """The one hotel the simulation may touch.  The id alone is never
    enough: the name must be the test hotel's, letter for letter."""
    hotel = conn.execute("SELECT * FROM hotels WHERE id=?",
                         (int(hotel_id),)).fetchone()
    if hotel is None:
        raise SimRefused("no hotel with id %s" % hotel_id)
    if hotel["name"] not in DEMO_HOTEL_NAMES:
        raise SimRefused(
            "refusing: hotel %d is %r, not one of %s -- the simulation "
            "only ever touches the demo hotels"
            % (hotel["id"], hotel["name"], ", ".join(DEMO_HOTEL_NAMES)))
    return hotel


def state(conn, hotel_id):
    return conn.execute("SELECT * FROM demo_sim WHERE hotel_id=?",
                        (hotel_id,)).fetchone()


def set_enabled(conn, hotel_id, enabled):
    guard(conn, hotel_id)
    row = state(conn, hotel_id)
    if row is None:
        raise SimRefused("the test hotel is not seeded yet "
                         "(tools/demo_hotel.py seed first)")
    conn.execute("UPDATE demo_sim SET enabled=?, updated_at=? WHERE "
                 "hotel_id=?", (1 if enabled else 0, clock.iso(), hotel_id))
    conn.commit()
    return bool(enabled)


# ----------------------------------------------------------------- people
def _acct(conn, account_id):
    row = conn.execute("SELECT * FROM accounts WHERE id=?",
                       (account_id,)).fetchone()
    if row is None:
        return None
    row = dict(row)
    row["_caps"] = services.effective_caps(conn, row)
    return row


def roster(conn, hotel_id):
    """{role: [account, ...]} of the hotel's active people, by id --
    read from the database, never a name in the code."""
    out = {}
    for r in conn.execute(
            "SELECT id, role FROM accounts WHERE hotel_id=? AND active=1 "
            "ORDER BY id", (hotel_id,)):
        out.setdefault(r["role"], []).append(_acct(conn, r["id"]))
    return out


def missing_roles(conn, hotel_id):
    """Enabled hotel roles nobody holds: reported, never invented."""
    have = set(roster(conn, hotel_id))
    return [r for r in services.hotel_enabled_roles(conn, hotel_id)
            if r not in have]


# ------------------------------------------------------------- determinism
def _rng(*parts):
    seed = hashlib.sha256("|".join(str(p) for p in parts).encode())
    return random.Random(int(seed.hexdigest()[:16], 16))


def _chance(p, *parts):
    return _rng(*parts).random() < p


def _pick(seq, *parts):
    return seq[_rng(*parts).randrange(len(seq))] if seq else None


# ------------------------------------------------------------------ photos
_PNG_CACHE = {}


def _png(palette):
    """A small honest picture of a room, stdlib only: wall, window,
    bed, floor -- the colours turn with the palette, so a photo feed
    does not look like one image copied.  (The November simulator
    wrote a JPEG header and padding; those never rendered.)"""
    if palette in _PNG_CACHE:
        return _PNG_CACHE[palette]
    rng = random.Random(palette)
    wall = tuple(rng.randint(185, 225) for _ in range(3))
    accent = (rng.randint(40, 90), rng.randint(60, 110),
              rng.randint(110, 160))
    linen = (245, 243, 238)
    floor = (150, 118, 92)
    sky = (168, 200, 228)
    w, h = 320, 200
    rows = []
    for y in range(h):
        row = bytearray()
        for x in range(w):
            if y > 158:
                c = floor
            elif 28 < x < 128 and 24 < y < 108:
                c = sky if (x % 50 and y % 42) else (240, 240, 240)
            elif 150 < x < 300 and 96 < y < 162:
                c = linen if y > 112 else accent
            elif 150 < x < 300 and 70 < y <= 96:
                c = accent
            elif 250 < x < 292 and 26 < y < 62:
                c = (210, 180, 120)
            else:
                shade = 1.0 - (y / h) * 0.08
                c = tuple(int(v * shade) for v in wall)
            row += bytes(c)
        rows.append(b"\x00" + bytes(row))

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(b"".join(rows), 6))
           + chunk(b"IEND", b""))
    _PNG_CACHE[palette] = png
    return png


def photo(storage, tag):
    """(stored_name, content_type) of the deterministic demo photo."""
    digest = hashlib.sha1(tag.encode()).hexdigest()
    name = "demo-%s.png" % digest[:24]
    path = os.path.join(storage, name)
    if not os.path.exists(path):
        os.makedirs(storage, exist_ok=True)
        tmp = "%s.tmp%d" % (path, os.getpid())
        with open(tmp, "wb") as fh:
            fh.write(_png(int(digest[:2], 16) % 24))
        os.replace(tmp, path)
    return name, "image/png"


# --------------------------------------------------------------- inventory
OPERATIONAL = (
    "day_rooms", "cleaning_sessions", "clean_photos", "hk_help",
    "shifts", "shift_breaks", "shift_edits", "scheduled_shifts",
    "training_days", "hk_day_plan", "hk_task_marks", "tickets",
    "ticket_photos", "guest_requests", "incidents", "round_runs",
    "minibar_records", "laundry_records", "public_area_records",
    "spot_check_tasks", "day_log", "handover_comments", "announcements",
    "lost_found", "lostfound_photos", "remarks", "remark_photos",
    "night_audits", "night_audit_marks", "supply_movements",
    "supply_orders", "supply_order_lines", "stock_counts",
    "stock_count_lines", "supply_requests", "room_ooo_periods",
    "report_runs", "report_deliveries", "report_days", "day_reports",
    "notifications", "demo_sim_days", "demo_sim_events")


def inventory(conn, hotel_id):
    hotel = guard(conn, hotel_id)
    counts = {t: conn.execute("SELECT COUNT(*) FROM %s WHERE hotel_id=?"
                              % t, (hotel_id,)).fetchone()[0]
              for t in OPERATIONAL}
    span = conn.execute(
        "SELECT MIN(date), MAX(date), COUNT(DISTINCT date) FROM day_rooms "
        "WHERE hotel_id=?", (hotel_id,)).fetchone()
    by_day = [(r["date"], r["n"]) for r in conn.execute(
        "SELECT date, COUNT(*) AS n FROM day_rooms WHERE hotel_id=? "
        "GROUP BY date ORDER BY date", (hotel_id,))]
    people = roster(conn, hotel_id)
    return {
        "hotel": {"id": hotel["id"], "name": hotel["name"],
                  "timezone": hotel["timezone"]},
        "rooms": conn.execute("SELECT COUNT(*) FROM rooms WHERE hotel_id=?",
                              (hotel_id,)).fetchone()[0],
        "people": {r: len(v) for r, v in sorted(people.items())},
        "missing_roles": missing_roles(conn, hotel_id),
        "board_days": {"from": span[0], "to": span[1], "days": span[2]},
        "board_by_day": by_day,
        "counts": counts,
        "templates": [r["name"] for r in conn.execute(
            "SELECT name FROM report_templates WHERE hotel_id=? AND "
            "deleted_at='' ORDER BY id", (hotel_id,))],
        "state": dict(state(conn, hotel_id)) if state(conn, hotel_id)
        else None,
        # a live PMS sync would fight the simulated board, and live
        # webhooks would hear about fictitious rooms: the dry run
        # says so before anybody switches the day on
        "pms_connections": conn.execute(
            "SELECT COUNT(*) FROM pms_connections WHERE hotel_id=?",
            (hotel_id,)).fetchone()[0],
        "webhooks": conn.execute(
            "SELECT COUNT(*) FROM webhooks WHERE hotel_id=? AND active=1",
            (hotel_id,)).fetchone()[0],
    }


# ------------------------------------------------------- the catalogue
# Configuration, not history: what a hotel is set up with once.  The
# seed keeps whatever the test hotel already has and only fills a
# shelf that is empty, through the same service calls a manager uses.
_SUPPLIES = (("Bath towels", "pcs", 120), ("Hand towels", "pcs", 120),
             ("Bed linen sets", "sets", 60), ("Shampoo", "pcs", 200),
             ("Shower gel", "pcs", 200), ("Toilet paper", "rolls", 240),
             ("Coffee capsules", "pcs", 300), ("Cleaning spray", "btl", 24),
             ("Bin liners", "rolls", 40), ("Gloves", "boxes", 20))
_MINIBAR = (("Mineral water", 4.0), ("Cola", 5.0), ("Orange juice", 5.5),
            ("Chocolate bar", 4.5), ("Salted nuts", 6.0),
            ("Local beer", 8.0))
_LAUNDRY = ("Sheets and duvet covers", "Towels", "Pillowcases",
            "Bath mats and cloths")
_AREAS = ("Lobby", "Reception and entrance", "Lift landings",
          "Breakfast room", "Guest toilets", "Stairwells")
_ROUTES = (("Evening round", ("Lobby", "Side door", "Parking",
                              "Lift landings", "Breakfast room")),
           ("Night round", ("Reception", "Side door", "Fire doors",
                            "Boiler room", "Parking")))
_PM = (("Boiler", "Basement", "Check pressure and the burner", 14),
       ("Lift", "Main building", "Test the alarm and the doors", 30),
       ("Air handling", "Roof", "Clean the filters", 21),
       ("Fire panel", "Reception", "Weekly test of one zone", 7),
       ("Water softener", "Basement", "Salt level and regeneration", 10))


def _person(people, *role_keys):
    for role in role_keys:
        if people.get(role):
            return people[role][0]
    return None


def ensure_catalogue(conn, hotel_id, first_day):
    """Fill only what is missing; returns what was added, by shelf."""
    people = roster(conn, hotel_id)
    gm = _person(people, "GM", "AGM", "OM", "RDM", "FOM", "EHK")
    if gm is None:
        raise SimRefused("the test hotel has no manager account at all")
    added = {}
    store = _person(people, "STOREKEEPER", "EHK") or gm
    have = {r["name"] for r in conn.execute(
        "SELECT name FROM supply_items WHERE hotel_id=? AND active=1",
        (hotel_id,))}
    if len(have) < 8:
        suppliers = [r["id"] for r in conn.execute(
            "SELECT id FROM suppliers WHERE hotel_id=? ORDER BY id",
            (hotel_id,))]
        while len(suppliers) < 2:
            suppliers.append(stock.save_supplier(
                conn, store, ("Hotel Supplies Co", "Linen and More")
                [len(suppliers)]))
        n = 0
        for i, (name, unit, par) in enumerate(_SUPPLIES):
            if name in have:
                continue
            iid = services.add_supply_item(
                conn, store, name, unit, par, stock=int(par * 1.3))
            stock.set_item_supplier(conn, store, iid,
                                    suppliers[i % len(suppliers)])
            n += 1
        added["supply_items"] = n
    have = {r["name"] for r in conn.execute(
        "SELECT name FROM minibar_items WHERE hotel_id=? AND active=1",
        (hotel_id,))}
    if len(have) < 4:
        added["minibar_items"] = sum(
            1 for name, price in _MINIBAR if name not in have
            and modules.add_minibar_item(conn, gm, name, price))
    ehk = _person(people, "EHK", "RDM") or gm
    for kind, names in (("laundry", _LAUNDRY), ("area", _AREAS)):
        if not hk.tasks(conn, hotel_id, kind):
            for name in names:
                hk.add_task(conn, ehk, kind, name)
            added[kind + "_tasks"] = len(names)
    if not conn.execute("SELECT 1 FROM round_routes WHERE hotel_id=? AND "
                        "active=1", (hotel_id,)).fetchone():
        for name, points in _ROUTES:
            modules.save_route(conn, gm, name, "\n".join(points))
        added["round_routes"] = len(_ROUTES)
    if not conn.execute("SELECT 1 FROM pm_schedules WHERE hotel_id=? AND "
                        "active=1", (hotel_id,)).fetchone():
        tech = _person(people, "MAINTENANCE") or gm
        base = date_cls.fromisoformat(first_day)
        for i, (name, where, task, every) in enumerate(_PM):
            asset = modules.add_asset(conn, tech, name, where)
            modules.add_schedule(
                conn, tech, asset, task, every,
                (base + timedelta(days=2 + i * 3)).isoformat())
        added["pm_schedules"] = len(_PM)
    nightaudit.items(conn, hotel_id)      # the default checklist
    return added


# ------------------------------------------------------------ the rebuild
def _wipe_operational(conn, hotel_id, storage):
    """Erase the test hotel's operational history, and only it.

    A clean rebuild, not a merge (the choice the task left open): the
    November history was housekeeping and tickets alone, with photos
    that never rendered, and topping it up department by department
    would fight its boards (one row per room and day), its spot-check
    counters, its open tickets and its stock for a month that still
    reads as two hotels stitched.  What stays: accounts, passwords,
    roles and the pyramid, rooms, standards, the catalogues (stock
    items and suppliers, minibar, laundry and area lists, round
    routes, PM assets and schedules, the night checklist), templates
    a person made, settings, vacations, the PMS connection.  Stock
    levels go back to a full shelf and rooms out of order, because
    the history that moved them is gone.  The caller backs the
    database up first; the files of the erased rows go with them,
    unless another hotel's row names the same file."""
    files = set()
    for table in ("clean_photos", "ticket_photos", "lostfound_photos",
                  "remark_photos", "report_runs"):
        files |= {r[0] for r in conn.execute(
            "SELECT stored_name FROM %s WHERE hotel_id=? AND "
            "stored_name<>''" % table, (hotel_id,))}
        files -= {r[0] for r in conn.execute(
            "SELECT stored_name FROM %s WHERE hotel_id<>?" % table,
            (hotel_id,))}
    if conn.in_transaction:
        conn.commit()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("PRAGMA defer_foreign_keys = ON")
        conn.execute("DELETE FROM report_reads WHERE run_id IN (SELECT "
                     "id FROM report_runs WHERE hotel_id=?)", (hotel_id,))
        conn.execute("DELETE FROM announcement_acks WHERE announcement_id "
                     "IN (SELECT id FROM announcements WHERE hotel_id=?)",
                     (hotel_id,))
        conn.execute("DELETE FROM push_outbox WHERE hotel_id=?",
                     (hotel_id,))
        conn.execute("DELETE FROM pms_outbox WHERE hotel_id=?", (hotel_id,))
        for table in OPERATIONAL:
            conn.execute("DELETE FROM %s WHERE hotel_id=?" % table,
                         (hotel_id,))
        conn.execute("UPDATE rooms SET out_of_order=0, ooo_manual=0 WHERE "
                     "hotel_id=?", (hotel_id,))
        conn.execute("UPDATE pm_schedules SET open_ticket_id=NULL WHERE "
                     "hotel_id=?", (hotel_id,))
        conn.execute("UPDATE supply_items SET stock=CAST(par_level*1.3 "
                     "AS INTEGER), low_alerted=0 WHERE hotel_id=? AND "
                     "par_level>0", (hotel_id,))
        conn.execute("UPDATE hotels SET reports_backfilled_through='', "
                     "reports_backfilled_at='' WHERE id=?", (hotel_id,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    gone = 0
    for name in files:
        try:
            os.remove(os.path.join(storage, os.path.basename(name)))
            gone += 1
        except (FileNotFoundError, OSError):
            pass
    return gone


# ---------------------------------------------------------------- the plan
def _hm(minutes):
    return "%02d:%02d" % (minutes // 60 % 24, minutes % 60)


def _minutes(hm):
    h, m = map(int, hm.split(":"))
    return h * 60 + m


def _consume_minute(starts, minutes):
    """When the rooms crew, starting at their staggered starts, could
    have worked through `minutes` standard minutes between them.  A
    housekeeper is counted a little faster than a real clean plus the
    walk to the next room, so work paced against this curve is in
    front of her, never behind her."""
    at, left = starts[0], float(minutes)
    while True:
        hands = sum(1 for st in starts if st <= at)
        later = [st for st in starts if st > at]
        rate = .95 * hands
        if not later or left <= (later[0] - at) * rate:
            return at + left / rate
        left -= (later[0] - at) * rate
        at = later[0]


def _paced_releases(conn, hotel_id, day, board, crew):
    """When each room of the board comes free, as {number: "HH:MM" or
    None}: the morning the owner came to see, paced against the crew
    that cleans it.  The first version freed check-outs and stayovers
    at uniform random times until half past eleven and noon, and the
    live check of 10.12 found exactly what that makes: the rooms that
    were free at dawn done by quarter past nine, then an hour of
    nobody in a room while nine rooms waited for their random minute.

    Guests still leave through the morning, not all at half past
    seven -- arrivals and the VIP rooms first, then the check-outs,
    then the stayovers whose guests go out -- but the departures are
    spread by the work itself: a room comes free a little before the
    crew could have cleaned everything in front of it, with its own
    jitter, a check-out never after check-out time and a stayover
    never after one.  So while the board has work the queue has a
    room, the cleans keep the hotel's own standards, and the day
    ends when the work honestly ends: the late check-out, the DND
    doors lifted at two and a room sent back by the checker are the
    afternoon, not a staged trickle."""
    rng = _rng("demo-pacing", SIM_VERSION, hotel_id, day)
    starts = sorted(c["start"] for c in crew
                    if c["activity"] == "rooms") or [7 * 60 + 45]
    groups = {"arrival": 1, "checkout": 2, "stayover": 3,
              "stayover_full": 3}
    latest = {"arrival": 10 * 60, "checkout": 11 * 60 + 20,
              "stayover": 13 * 60, "stayover_full": 13 * 60}
    order = []
    for number, kind, extra in board:
        if kind not in groups or (extra.get("note") or "").startswith(
                "Late check-out"):
            continue            # vacant, or the one late check-out
        order.append((0 if extra.get("priority") else groups[kind],
                      rng.random(), number, kind))
    order.sort()
    # about a third of the board is free before the first housekeeper
    # comes in: vacant dirty rooms and the early departures (12.12 --
    # without it the first hour of every shift was a wait)
    dawn = int(len(order) * .3 + .5)
    out, done = {}, 0
    for k, (_group, _roll, number, kind) in enumerate(order):
        free = _consume_minute(starts, done) - 45 + rng.randint(-8, 8)
        done += services.standard_minutes(conn, hotel_id, kind)
        free = min(free, latest[kind])
        out[number] = None if k < dawn or free <= starts[0] + 15 \
            else _hm(int(free))
    return out


def _build_plan(conn, hotel_id, day):
    """The deterministic shape of one day: the board the PMS would
    send, who works and when, and the fixed department events.  The
    same date always builds the same plan from the same roster; the
    plan is stored on first touch, so a roster change at noon does
    not rewrite the morning."""
    d = date_cls.fromisoformat(day)
    ordinal = d.toordinal()
    rng = _rng("demo-plan", SIM_VERSION, hotel_id, day)
    people = roster(conn, hotel_id)
    rooms = conn.execute("SELECT id, number FROM rooms WHERE hotel_id=? "
                         "ORDER BY id", (hotel_id,)).fetchall()
    # a believable city hotel: 70-80 % in the week, 85-95 % at the
    # weekend (Friday and Saturday nights fill it)
    occupancy = {0: .73, 1: .72, 2: .75, 3: .78, 4: .86, 5: .91,
                 6: .80}[d.weekday()] + rng.uniform(-.03, .03)
    board, work = [], 0
    vip = set(rng.sample([r["number"] for r in rooms],
                         min(2, len(rooms)))) if rng.random() < .6 else set()
    for r in rooms:
        roll = rng.random()
        if roll < occupancy:
            kind = "checkout" if rng.random() < .46 else "stayover"
        elif rng.random() < .38:
            kind = "arrival"
        else:
            kind = "vacant_clean"
        extra = {"occupied": kind in ("checkout", "stayover")}
        if r["number"] in vip and kind != "vacant_clean":
            extra["priority"] = True
            extra["note"] = "VIP arrival, flowers and a card"
        if kind == "checkout" and rng.random() < .08:
            extra["not_before"] = "13:00"
            extra["note"] = "Late check-out 13:00"
        # every other room's minute comes from _paced_releases below,
        # once the crew that cleans the board is known
        board.append([r["number"], kind, extra])
        if kind != "vacant_clean":
            work += services.standard_minutes(conn, hotel_id, kind)
    # the housekeeping crew: enough hands for the board, in rotation,
    # so everybody works most days and rests some
    hks = people.get("HOUSEKEEPER", [])
    crew = []
    if hks:
        # hands for the work, not for the roster (12.12): one rooms
        # housekeeper per ~400 standard minutes -- thirteen to fifteen
        # rooms, a real day's load -- and laundry and the public areas
        # get their own person only in a house with six or more
        # the last two housekeepers of a big house are its laundry and
        # public-area attendants, every day but their day off; the rest
        # clean rooms in rotation -- so a room attendant's month has no
        # zero-room days that were really laundry days
        specialists = hks[-2:] if len(hks) >= 6 else []
        room_pool = [h for h in hks if h not in specialists]
        rooms_hands = min(len(room_pool), max(1, -(-int(work) // 400))) \
            if work else 0
        order = sorted(range(len(room_pool)),
                       key=lambda i: (i - ordinal) % len(room_pool))
        chosen = [room_pool[i] for i in order[:rooms_hands]]
        activities = ["rooms"] * rooms_hands
        for who, activity, off in zip(specialists, ("laundry", "areas"),
                                      (0, 3)):
            if ordinal % 7 != off:
                chosen.append(who)
                activities.append(activity)
        # a real house staggers its rooms shifts the way the guests
        # leave: one housekeeper early for the rooms already free,
        # the rest through the morning as the check-outs come
        room_hands = activities.count("rooms")
        room_at = 0
        for i, (who, activity) in enumerate(zip(chosen, activities)):
            if activity == "rooms":
                spread = (75 // (room_hands - 1) if room_hands > 1
                          else 0)
                start = 7 * 60 + 30 + room_at * spread \
                    + rng.randint(0, 10)
                room_at += 1
            elif activity == "laundry":
                start = 8 * 60 + rng.randint(0, 15)
            else:
                start = 7 * 60 + 55 + rng.randint(0, 15)
            crew.append({"id": who["id"], "activity": activity,
                         "start": start,
                         # the latest a shift may run; a rooms shift
                         # ends 15-30 minutes after its last room
                         "end": 16 * 60 + 30 if activity == "rooms"
                         else max(16 * 60 + 20 + rng.randint(0, 10),
                                  start + 7 * 60),
                         "break": min(start + 240, 12 * 60 + 45)
                         + (i % 3) * 15 + rng.randint(0, 15)})
    for number, free in _paced_releases(conn, hotel_id, day, board,
                                        crew).items():
        for entry in board:
            if entry[0] == number and free:
                entry[2]["not_before"] = free
    techs = []
    for i, who in enumerate(people.get("MAINTENANCE", [])):
        if d.weekday() >= 5 and len(people["MAINTENANCE"]) > 1 and \
                (ordinal + i) % 2:
            continue                      # one technician a weekend day
        techs.append({"id": who["id"],
                      "start": (8 * 60 if i % 2 == 0 else 9 * 60 + 30)
                      + rng.randint(0, 15),
                      "end": (16 * 60 + 30 if i % 2 == 0 else 18 * 60)
                      + rng.randint(0, 20)})
    staff = []
    for role, (start_hm, end_hm) in STAFF_HOURS.items():
        for i, who in enumerate(people.get(role, [])):
            if role in ROTATING_OFF and \
                    (ordinal + sum(map(ord, role)) + i) % 7 == 6:
                continue
            if role == "GM" and d.weekday() == 6:
                continue                  # the GM's Sunday
            if role == "STOREKEEPER" and d.weekday() == 6:
                continue
            start = _minutes(start_hm) + rng.randint(-10, 20)
            end = _minutes(end_hm) + rng.randint(-10, 25)
            if end <= start:
                end += 1440               # the night shift
            if role == "OM" and ordinal % 3 == 2:
                start, end = 13 * 60, 21 * 60 + 30   # the evening manager
            if role == "FOS" and ordinal % 2:
                start, end = 14 * 60 + 30, 22 * 60 + 30
            staff.append({"id": who["id"], "role": role,
                          "start": start, "end": end})
    events = [(6 * 60 + 30, "open"), (7 * 60 + 10, "handover_morning"),
              (8 * 60 + 15, "announcement"), (8 * 60 + 40, "stock_morning"),
              (9 * 60 + 5, "tickets_morning"), (10 * 60 + 10, "urgent"),
              (11 * 60, "tickets_work:1"), (11 * 60 + 20, "stock_orders"),
              (11 * 60 + 50, "remark"), (12 * 60 + 30, "spot:1"),
              (13 * 60 + 40, "lostfound"), (14 * 60, "dnd_lift"),
              (14 * 60 + 20, "minibar"), (14 * 60 + 30, "tickets_work:2"),
              (15 * 60 + 30, "laundry_record"),
              (16 * 60 + 10, "remark_fix"), (16 * 60 + 40, "spot:2"),
              (16 * 60 + 50, "staffing_tomorrow"),
              (17 * 60, "tickets_work:3"), (17 * 60 + 20, "incident"),
              (18 * 60 + 30, "round_evening"),
              (18 * 60 + 50, "handover_evening"),
              (23 * 60 + 30, "day_summary"),
              (1440 + 70, "round_night"), (1440 + 140, "audit")]
    if d.weekday() == 2:
        events.append((15 * 60, "stock_count"))
    for k, at in enumerate((8 * 60 + 20, 10 * 60 + 40, 13 * 60 + 15,
                            15 * 60 + 50, 18 * 60 + 20, 20 * 60 + 40)):
        events.append((at + rng.randint(-15, 15), "requests:%d" % k))
    for c in crew:
        events.append((c["start"], "hk_start:%d" % c["id"]))
    for t in techs:
        events.append((t["start"], "tech_start:%d" % t["id"]))
        events.append((t["end"], "tech_end:%d" % t["id"]))
    for s in staff:
        events.append((s["start"], "staff_start:%d" % s["id"]))
        events.append((s["end"], "staff_end:%d" % s["id"]))
    return {"date": day, "board": board, "crew": crew, "techs": techs,
            "staff": staff,
            "events": sorted([list(e) for e in events])}


def plan_for(conn, hotel_id, day):
    row = conn.execute("SELECT plan FROM demo_sim_days WHERE hotel_id=? "
                       "AND date=?", (hotel_id, day)).fetchone()
    if row:
        return json.loads(row["plan"])
    plan = _build_plan(conn, hotel_id, day)
    conn.execute("INSERT OR IGNORE INTO demo_sim_days(hotel_id, date, "
                 "plan) VALUES (?,?,?)",
                 (hotel_id, day, json.dumps(plan)))
    conn.commit()
    row = conn.execute("SELECT plan FROM demo_sim_days WHERE hotel_id=? "
                       "AND date=?", (hotel_id, day)).fetchone()
    return json.loads(row["plan"]) if row else plan


# ----------------------------------------------------------------- a day
class _Day:
    """One business day being lived.  `moment(minutes)` is the hotel
    -local time of the plan; minutes past 1440 are the night that
    closes the day.  Every handler runs at its own moment."""

    def __init__(self, conn, hotel_id, storage, day):
        self.conn, self.hid, self.storage, self.day = \
            conn, hotel_id, storage, day
        self.tz = clock.hotel_tz(conn, hotel_id)
        self.plan = plan_for(conn, hotel_id, day)
        self.people = roster(conn, hotel_id)
        self.by_id = {a["id"]: a for v in self.people.values() for a in v}
        d = date_cls.fromisoformat(day)
        self.midnight = datetime(d.year, d.month, d.day, tzinfo=self.tz)

    def moment(self, minutes):
        return self.midnight + timedelta(minutes=minutes)

    def rng(self, *parts):
        return _rng("demo-day", SIM_VERSION, self.hid, self.day, *parts)

    def person(self, *role_keys):
        return _person(self.people, *role_keys)

    def actor(self, minutes, *role_keys):
        """Somebody of these roles who is actually on shift then, else
        the first of them (a test hotel has one person a role)."""
        on = {s["id"] for s in self.plan["staff"]
              if s["start"] <= minutes < s["end"]}
        for role in role_keys:
            for a in self.people.get(role, []):
                if a["id"] in on:
                    return a
        return self.person(*role_keys)

    def mark(self, key, at):
        self.conn.execute(
            "INSERT OR IGNORE INTO demo_sim_events(hotel_id, date, "
            "event_key, done_at) VALUES (?,?,?,?)",
            (self.hid, self.day, key, clock.iso(at)))
        self.conn.commit()

    def marked(self):
        return {r[0] for r in self.conn.execute(
            "SELECT event_key FROM demo_sim_events WHERE hotel_id=? AND "
            "date=?", (self.hid, self.day))}

    def sim_ids(self, prefix):
        """Rows the simulation itself made, any day: it closes and
        works its own requests and tickets, never a person's test."""
        out = []
        for r in self.conn.execute(
                "SELECT event_key FROM demo_sim_events WHERE hotel_id=? "
                "AND event_key LIKE ?", (self.hid, prefix + ":%")):
            try:
                out.append(int(r[0].split(":", 1)[1]))
            except ValueError:
                pass
        return out

    def board(self):
        return [dict(r) for r in self.conn.execute(
            "SELECT dr.*, r.number, r.out_of_order FROM day_rooms dr JOIN "
            "rooms r ON r.id=dr.room_id WHERE dr.hotel_id=? AND dr.date=? "
            "ORDER BY dr.id", (self.hid, self.day))]

    # ------------------------------------------------------------ pacing
    def _free_rooms(self, at):
        """Pending rooms the queue could really give out at `at`: the
        guests have left, no DND card, no hold, not out of order.
        Who gets which is still hk.rebalance's business, never this
        module's."""
        stamp = clock.iso(at)
        return [r for r in self.board()
                if r["status"] == "pending" and not r["dnd"]
                and not r["out_of_order"]
                and r["kind"] != "vacant_clean"
                and not (r["not_before"] and r["not_before"] > stamp)
                and not (r["parked"] and (r["hold_until"] is None
                                          or r["hold_until"] > stamp))]

    def _repaced(self, at):
        """A day planned before the paced departures, brought onto
        them once -- including the day already running when the fix
        lands, whose housekeepers would otherwise stand in front of
        its old random minutes until tomorrow.  Only the simulation's
        own still-pending gated rooms move, and only earlier: a room
        a manager set a time on by hand, a DND door, a parked room,
        the late check-out and anything started or done stay exactly
        as they are."""
        if "pacing:2" in self.marked():
            return
        rows = self.board()
        if not rows:
            return
        releases = _paced_releases(self.conn, self.hid, self.day,
                                   self.plan["board"],
                                   self.plan["crew"])
        for r in rows:
            if r["status"] != "pending" or not r["not_before"] or \
                    r["dnd"] or r["parked"] or \
                    (r["priority_manual"] or 0) & 2 or \
                    r["number"] not in releases:
                continue
            free = releases[r["number"]]
            stamp = services._local_hm_to_utc(self.conn, self.hid,
                                              self.day, free)
            if stamp is None or stamp < r["not_before"]:
                self.conn.execute(
                    "UPDATE day_rooms SET not_before=? WHERE id=? AND "
                    "status='pending'", (stamp, r["id"]))
        self.conn.commit()
        self.mark("pacing:2", at)

    def _pickup(self, limit):
        """The end of a daytime tick: a rooms housekeeper who is on
        shift, not on a break and not in a room, with work the queue
        can really give out, goes to it now instead of at her next
        idle poll a few minutes after the owner looked.  The product
        still decides the room (hk.rebalance, hk.current inside
        _hk_step), her break still comes first when it is time, and
        a housekeeper who has only just pressed something is walking
        to the next room, not standing idle.  Night and evening are
        not picked up: a day that is over stays over."""
        minutes = int((limit - self.midnight).total_seconds() // 60)
        if not 7 * 60 <= minutes <= 17 * 60:
            return 0
        steps = 0
        for c in self.plan["crew"]:
            if c["activity"] != "rooms" or not self._free_rooms(limit):
                continue
            who = self.by_id.get(c["id"])
            shift = hk.open_shift(self.conn, who) if who else None
            if shift is None or shift["date"] != self.day or \
                    hk.open_break(self.conn, shift) or \
                    hk.open_work(self.conn, who):
                continue
            last = datetime.fromisoformat(shift["last_activity"]
                                          or shift["started_at"])
            if limit - last < timedelta(minutes=2):
                continue
            with clock.at(limit):
                self._hk_step(c, minutes)
            steps += 1
        return steps

    # ------------------------------------------------------ fixed events
    def ev_open(self, minutes):
        conn = self.conn
        ooo = {r["number"] for r in conn.execute(
            "SELECT number FROM rooms WHERE hotel_id=? AND out_of_order=1",
            (self.hid,))}
        entries = [(n, k, e) for n, k, e in self.plan["board"]
                   if n not in ooo]
        fom = self.person("FOM", "RDM", "GM", "EHK")
        services._load_day(conn, self.hid, fom, self.day, entries,
                           "pms", False)
        self._repaced(self.moment(minutes))
        modules.generate_due_tickets(conn, self.hid)

    def ev_staff_start(self, minutes, who_id):
        who = self.by_id.get(who_id)
        if who is None:
            return
        self.conn.execute(
            "INSERT INTO shifts(hotel_id, account_id, date, started_at, "
            "recorded_by, source) VALUES (?,?,?,?,?,'manual')",
            (self.hid, who_id, self.day, clock.iso(), who_id))
        self.conn.commit()

    def ev_staff_end(self, minutes, who_id):
        row = self.conn.execute(
            "SELECT id, started_at FROM shifts WHERE hotel_id=? AND "
            "account_id=? AND date=? AND ended_at IS NULL AND "
            "source='manual' ORDER BY id DESC",
            (self.hid, who_id, self.day)).fetchone()
        if row is None:
            return
        worked = clock.minutes_between(row["started_at"], clock.iso()) or 0
        self.conn.execute(
            "UPDATE shifts SET ended_at=?, break_minutes=? WHERE id=?",
            (clock.iso(), 30 if worked > 360 else 0, row["id"]))
        self.conn.commit()

    def ev_hk_start(self, minutes, who_id):
        who = self.by_id.get(who_id)
        plan = next((c for c in self.plan["crew"] if c["id"] == who_id),
                    None)
        if who is None or plan is None or hk.open_shift(self.conn, who):
            return
        hk.start_shift(self.conn, who, plan["activity"])
        hk.touch(self.conn, who)

    def ev_tech_start(self, minutes, who_id):
        who = self.by_id.get(who_id)
        if who is not None and not services.open_fix_shift(self.conn, who):
            services.start_fix_shift(self.conn, who)
            hk.touch(self.conn, who)

    def ev_tech_end(self, minutes, who_id):
        who = self.by_id.get(who_id)
        if who is not None and services.open_fix_shift(self.conn, who):
            services.end_fix_shift(self.conn, who)

    def ev_handover_morning(self, minutes):
        if not _chance(.6, "handover-am", self.hid, self.day):
            return
        who = self.actor(minutes, "FOM", "FOS", "RDM")
        if who:
            services.add_handover_comment(
                self.conn, who,
                _pick(HANDOVER_LINES, "ho-am", self.hid, self.day),
                self.day)

    def ev_handover_evening(self, minutes):
        who = self.actor(minutes, "FOS", "FOM", "EHK")
        if who:
            services.add_handover_comment(
                self.conn, who,
                _pick(HANDOVER_LINES, "ho-pm", self.hid, self.day),
                self.day)

    def ev_announcement(self, minutes):
        rng = self.rng("announcement")
        if rng.random() > .38:
            return
        who = self.actor(minutes, "GM", "EHK", "FOM", "GSM")
        if who is None:
            return
        aid = services.add_announcement(
            self.conn, who, rng.choice(ANNOUNCEMENTS))
        for a in list(self.by_id.values()):
            if a["id"] != who["id"] and rng.random() < .55 and \
                    roles_mod.has_cap(a, "announcements.view"):
                services.ack_announcement(self.conn, a, aid)

    def ev_urgent(self, minutes):
        rng = self.rng("urgent")
        pending = [r for r in self.board()
                   if r["status"] == "pending" and not r["dnd"]
                   and r["kind"] in ("checkout", "arrival")]
        # urgent means a guest is coming for a room that can be
        # cleaned now, not one whose guests have not left yet
        free = {r["id"] for r in self._free_rooms(self.moment(minutes))}
        pending = [r for r in pending if r["id"] in free] or pending
        who = self.actor(minutes, "FOM", "FOS", "RDM", "EHK")
        if not pending or who is None or rng.random() > .85:
            return
        room = rng.choice(pending)
        services.set_room_flag(self.conn, who, room["id"], "urgent", True)

    def ev_dnd_lift(self, minutes):
        who = self.actor(minutes, "HKS", "EHK", "FOM")
        if who is None:
            return
        for r in self.board():
            if r["dnd"] and r["status"] == "pending" and _chance(
                    .65, "dnd-lift", self.hid, self.day, r["id"]):
                services.set_room_flag(self.conn, who, r["id"], "dnd",
                                       False)

    # ---------------------------------------------------------- tickets
    def ev_tickets_morning(self, minutes):
        conn, rng = self.conn, self.rng("tickets")
        manager = self.actor(minutes, "FOM", "EHK", "RDM", "GM")
        made = []
        for k in range(rng.randint(1, 3)):
            title = rng.choice(TICKET_TITLES)
            crew = [self.by_id[c["id"]] for c in self.plan["crew"]
                    if c["id"] in self.by_id
                    and hk.open_shift(conn, self.by_id[c["id"]])]
            tid = None
            if crew and rng.random() < .6:
                who = rng.choice(crew)
                room = conn.execute(
                    "SELECT id FROM day_rooms WHERE hotel_id=? AND date=? "
                    "AND assignee_id=? AND status='in_progress'",
                    (self.hid, self.day, who["id"])).fetchone()
                try:
                    tid = hk.report_problem(
                        conn, who, title,
                        photo(self.storage, "ticket-%s-%d"
                              % (self.day, k)),
                        room["id"] if room else None)
                except (ValueError, PermissionError):
                    tid = None
            if tid is None and manager is not None:
                rooms = self.board()
                tid = services.create_ticket(
                    conn, manager, title, "Reported at the desk.",
                    "urgent" if rng.random() < .25 else "normal",
                    rng.choice(rooms)["room_id"] if rooms else None)
            if tid:
                made.append(tid)
        # a room out of order now and then: a vacant one, for days
        if _chance(.16, "ooo", self.hid, self.day) and manager is not None:
            vacant = [r for r in self.board()
                      if r["kind"] == "vacant_clean" and not r["out_of_order"]]
            if vacant:
                room = rng.choice(vacant)
                tid = services.create_ticket(
                    conn, manager, rng.choice(OOO_TITLES),
                    "Room out of order until the repair is done.",
                    "urgent", room["room_id"])
                services.triage_ticket(conn, manager, tid, "ooo")
                made.append(tid)
        for tid in made:
            self.mark("ticket:%d" % tid, clock.now_utc())
            row = conn.execute("SELECT triage FROM tickets WHERE id=?",
                               (tid,)).fetchone()
            if manager is not None and not row["triage"]:
                roll = rng.random()
                if roll < .25:
                    services.triage_ticket(conn, manager, tid, "urgent")
                elif roll < .4:
                    services.triage_ticket(conn, manager, tid, "deferred")
        self._assign_tickets(manager)

    def _assign_tickets(self, manager):
        techs = [self.by_id[t["id"]] for t in self.plan["techs"]
                 if t["id"] in self.by_id] or self.people.get(
                     "MAINTENANCE", [])
        if manager is None or not techs:
            return
        mine = set(self.sim_ids("ticket"))
        rows = self.conn.execute(
            "SELECT id, source FROM tickets WHERE hotel_id=? AND "
            "status<>'closed' AND assignee_id IS NULL AND deleted_at='' "
            "ORDER BY id", (self.hid,)).fetchall()
        for i, r in enumerate(rows):
            if r["id"] in mine or r["source"] == "pm":
                services.assign_ticket(self.conn, manager, r["id"],
                                       techs[i % len(techs)]["id"])

    def ev_tickets_work(self, minutes, which=1):
        conn, rng = self.conn, self.rng("tickets-work", which)
        self._assign_tickets(self.actor(minutes, "FOM", "EHK", "RDM",
                                        "GM"))
        mine = set(self.sim_ids("ticket"))
        now = clock.now_utc()
        for t in conn.execute(
                "SELECT * FROM tickets WHERE hotel_id=? AND "
                "status<>'closed' AND deleted_at='' ORDER BY id",
                (self.hid,)).fetchall():
            if t["id"] not in mine and t["source"] != "pm":
                continue
            tech = self.by_id.get(t["assignee_id"])
            if tech is None:
                continue
            on = services.open_fix_shift(conn, tech)
            if not on:
                continue
            hk.touch(conn, tech)
            age_days = (now - datetime.fromisoformat(
                t["created_at"])).total_seconds() / 86400
            try:
                if t["status"] == "open":
                    services.work_ticket(conn, tech, t["id"],
                                         "in_progress")
                elif t["triage"] == "ooo" and age_days < 2:
                    continue              # the part is still on its way
                elif t["triage"] == "deferred" and age_days < 1.5:
                    continue
                elif rng.random() < .42:
                    services.work_ticket(conn, tech, t["id"], "closed")
            except (ValueError, PermissionError, LookupError):
                pass

    # ---------------------------------------------------- guest requests
    def ev_requests(self, minutes, which=0):
        conn, rng = self.conn, self.rng("requests", which)
        writer = self.actor(minutes, "FOS", "GSS", "GSM", "FOM",
                            "NIGHT_AUDITOR")
        if writer is None:
            return
        rooms = [r for r in self.board() if r["occupied"]] or self.board()
        targets = []
        for role in ("HKS", "GSS", "GSM", "FOS", "CHECKER"):
            targets += [a for a in self.people.get(role, [])
                        if a["id"] != writer["id"]]
        crew = [self.by_id[c["id"]] for c in self.plan["crew"]
                if c["id"] in self.by_id
                and hk.open_shift(conn, self.by_id[c["id"]])]
        targets += crew[:2]
        for _ in range(rng.randint(1, 2)):
            text = rng.choice(REQUEST_TEXTS)
            room = rng.choice(rooms) if rooms else None
            target = rng.choice(targets) if targets else None
            try:
                rid = guestreq.create(
                    conn, writer, text,
                    room["room_id"] if room else None,
                    "person:%d" % target["id"] if target else "")
            except (ValueError, PermissionError, LookupError):
                continue
            self.mark("greq:%d" % rid, clock.now_utc())

    # ------------------------------------------------------------- stock
    def _store(self, minutes):
        return self.actor(minutes, "STOREKEEPER", "EHK", "RDM", "GM")

    def ev_stock_morning(self, minutes):
        conn, rng = self.conn, self.rng("stock-am")
        who = self._store(minutes)
        if who is None:
            return
        items = conn.execute(
            "SELECT * FROM supply_items WHERE hotel_id=? AND active=1 "
            "ORDER BY id", (self.hid,)).fetchall()
        for item in rng.sample(items, min(len(items), rng.randint(3, 6))):
            use = min(item["stock"], max(1, int(item["par_level"] * .10)
                                         + rng.randint(0, 4)))
            if use:
                stock.move(conn, who, item["id"], -use, "use")
        if rng.random() < .65 and items:
            asker = self.actor(minutes, "HKS", "EHK") or who
            item = rng.choice(items)
            rid = stock.request(conn, asker, "Running low on the floor",
                                item["id"], rng.randint(4, 16),
                                "Housekeeping store")
            self.mark("sreq:%d" % rid, clock.now_utc())

    def ev_stock_orders(self, minutes):
        conn, rng = self.conn, self.rng("stock-orders")
        who = self._store(minutes)
        if who is None:
            return
        mine = set(self.sim_ids("sreq"))
        for r in conn.execute(
                "SELECT id FROM supply_requests WHERE hotel_id=? AND "
                "status='open' ORDER BY id", (self.hid,)).fetchall():
            if r["id"] in mine and rng.random() < .85:
                try:
                    stock.finish_request(conn, who, r["id"], issue=True)
                except ValueError:
                    stock.finish_request(conn, who, r["id"])
        now = clock.now_utc()
        for o in conn.execute(
                "SELECT * FROM supply_orders WHERE hotel_id=? AND "
                "status IN ('draft','sent') ORDER BY id",
                (self.hid,)).fetchall():
            sent = o["sent_at"] and datetime.fromisoformat(o["sent_at"])
            if o["status"] == "sent" and sent and \
                    (now - sent).total_seconds() > 86400:
                stock.set_order_status(conn, who, o["id"], "received")
            elif o["status"] == "draft":
                stock.set_order_status(conn, who, o["id"], "sent")
        # the purchase list becomes orders twice a week, not at every
        # dip under par
        if date_cls.fromisoformat(self.day).weekday() in (0, 3):
            for oid in stock.orders_from_list(conn, who):
                stock.set_order_status(conn, who, oid, "sent")

    def ev_stock_count(self, minutes):
        conn, rng = self.conn, self.rng("stock-count")
        who = self._store(minutes)
        if who is None:
            return
        cid = stock.start_count(conn, who)
        values = {}
        for r in stock.count_lines(conn, who, cid):
            counted = r["stock"]
            if rng.random() < .25:
                counted = max(0, counted + rng.choice((-3, -2, -1, 1, 2)))
            values[r["item_id"]] = counted
        stock.save_counts(conn, who, cid, values)
        stock.close_count(conn, who, cid)

    # ------------------------------------------------- the smaller shelves
    def ev_minibar(self, minutes):
        conn, rng = self.conn, self.rng("minibar")
        who = self.actor(minutes, "CHECKER", "EHK", "GM")
        items = conn.execute(
            "SELECT id FROM minibar_items WHERE hotel_id=? AND active=1",
            (self.hid,)).fetchall()
        rooms = [r for r in self.board()
                 if r["kind"] in ("checkout", "stayover", "stayover_full")]
        if who is None or not items or not rooms:
            return
        for room in rng.sample(rooms, min(len(rooms),
                                          rng.randint(2, 6))):
            modules.record_minibar(conn, who, room["room_id"],
                                   rng.choice(items)["id"],
                                   rng.randint(1, 3), self.day)

    def ev_lostfound(self, minutes):
        conn, rng = self.conn, self.rng("lostfound")
        who = self.actor(minutes, "FOS", "GSS", "GSM", "FOM")
        if who is None:
            return
        if rng.random() < .7:
            rooms = [r for r in self.board() if r["kind"] == "checkout"]
            services.add_lost_found(
                conn, who, rng.choice(FOUND),
                rng.choice(rooms)["room_id"] if rooms else None)
        old = conn.execute(
            "SELECT id FROM lost_found WHERE hotel_id=? AND "
            "status='stored' AND created_at<? ORDER BY id",
            (self.hid, clock.iso(clock.now_utc()
                                 - timedelta(days=3)))).fetchall()
        if old and rng.random() < .6:
            services.set_lost_found_status(
                conn, who, rng.choice(old)["id"], "returned",
                "Guest called, posted to them")

    def ev_remark(self, minutes):
        conn, rng = self.conn, self.rng("remark")
        if rng.random() > .75:
            return
        who = self.actor(minutes, "EHK", "RDM", "GM", "OM", "HKS")
        targets = [a for role in ("HKS", "GSS", "EHK")
                   for a in self.people.get(role, [])
                   if who and a["id"] != who["id"]]
        if who is None or not targets:
            return
        rooms = self.board()
        room = rng.choice(rooms) if rooms and rng.random() < .6 else None
        rid = remarks.create(
            conn, who, self.storage, rng.choice(REMARK_TEXTS),
            photo(self.storage, "remark-%s" % self.day),
            "person:%d" % rng.choice(targets)["id"],
            room["room_id"] if room else None,
            place="" if room else "Lobby")
        self.mark("remark:%d" % rid, clock.now_utc())

    def ev_remark_fix(self, minutes):
        conn, rng = self.conn, self.rng("remark-fix")
        mine = set(self.sim_ids("remark"))
        for r in conn.execute(
                "SELECT * FROM remarks WHERE hotel_id=? AND status='open' "
                "ORDER BY id", (self.hid,)).fetchall():
            if r["id"] not in mine or rng.random() > .8:
                continue
            who = self.by_id.get(r["assignee_id"])
            if who is None:
                continue
            try:
                remarks.fix(conn, who, r["id"],
                            photo(self.storage, "remark-fix-%d" % r["id"]),
                            "Done, checked twice")
            except (ValueError, PermissionError, LookupError):
                pass

    def ev_incident(self, minutes):
        conn, rng = self.conn, self.rng("incident")
        who = self.actor(minutes, "GSS", "GSM", "FOS", "FOM")
        if who is None:
            return
        if rng.random() < .45:
            category, severity, text = rng.choice(INCIDENTS)
            iid = modules.add_incident(conn, who, text, category,
                                       severity)
            self.mark("incident:%d" % iid, clock.now_utc())
        mine = set(self.sim_ids("incident"))
        for r in conn.execute(
                "SELECT id FROM incidents WHERE hotel_id=? AND "
                "status='open' AND occurred_at<? ORDER BY id",
                (self.hid, clock.iso(clock.now_utc()
                                     - timedelta(hours=6)))).fetchall():
            if r["id"] in mine and rng.random() < .8:
                modules.resolve_incident(conn, who, r["id"],
                                         "Handled and closed with the "
                                         "duty manager")

    def _round(self, minutes, which, *role_keys):
        conn, rng = self.conn, self.rng("round", which)
        who = self.actor(minutes, *role_keys)
        routes = conn.execute(
            "SELECT * FROM round_routes WHERE hotel_id=? AND active=1 "
            "ORDER BY id", (self.hid,)).fetchall()
        if who is None or not routes:
            return
        route = next((r for r in routes
                      if which.split("_")[0] in r["name"].lower()),
                     routes[0])
        points = json.loads(route["checkpoints"])
        results = {p: "issue" if rng.random() < .08 else "ok"
                   for p in points}
        try:
            modules.record_round(
                conn, who, route["id"], results,
                "One point to look at in the morning"
                if "issue" in results.values() else "All quiet")
        except (ValueError, PermissionError):
            pass

    def ev_round_evening(self, minutes):
        self._round(minutes, "evening", "FOS", "FOM", "HKS", "EHK")

    def ev_round_night(self, minutes):
        self._round(minutes, "night", "NIGHT_AUDITOR", "FOS", "FOM")

    def ev_spot(self, minutes, which=1):
        conn = self.conn
        services.run_spot_check_triggers(conn, self.hid)
        who = self.actor(minutes, "CHECKER", "HKS", "EHK")
        if who is None:
            return
        for t in conn.execute(
                "SELECT * FROM spot_check_tasks WHERE hotel_id=? AND "
                "date=? AND status='pending' AND room_id IS NOT NULL",
                (self.hid, self.day)).fetchall():
            if _chance(.88, "spot-done", self.hid, self.day, t["id"]):
                try:
                    services.complete_spot_check(
                        conn, self.by_id.get(t["assignee_id"], who),
                        t["id"],
                        *photo(self.storage, "spot-%d" % t["id"]))
                except (ValueError, PermissionError, LookupError):
                    pass

    def ev_laundry_record(self, minutes):
        conn, rng = self.conn, self.rng("laundry")
        who = self.actor(minutes, "EHK", "RDM", "GM")
        hands = [c for c in self.plan["crew"]
                 if c["activity"] == "laundry"] or self.plan["crew"][-1:]
        if who is None or not hands:
            return
        services.add_laundry(conn, who, hands[0]["id"], rng.randint(6, 14),
                             rng.randint(240, 420), self.day,
                             "Day's wash")

    def ev_staffing_tomorrow(self, minutes):
        gm = self.person("GM", "AGM", "OM")
        if gm is None or not roles_mod.has_cap(gm, "staffing.approve"):
            return
        tomorrow = (date_cls.fromisoformat(self.day)
                    + timedelta(days=1)).isoformat()
        plan = plan_for(self.conn, self.hid, tomorrow)
        people = [c["id"] for c in plan["crew"]] + \
            [t["id"] for t in plan["techs"]]
        if people:
            staffing.approve(self.conn, gm, tomorrow, people, "08:00")

    def ev_day_summary(self, minutes):
        if self.conn.execute("SELECT 1 FROM day_rooms WHERE hotel_id=? "
                             "AND date=?", (self.hid, self.day)).fetchone():
            staffing.deliver_day_report(self.conn, self.hid, self.day)

    def ev_audit(self, minutes):
        """02:20: the night auditor closes the business day point by
        point.  The reports cycle builds the day from this by itself
        (the seed calls the same cycle in backfill mode)."""
        conn, rng = self.conn, self.rng("audit")
        who = self.person("NIGHT_AUDITOR", "FOS", "FOM")
        if who is None:
            return
        if conn.execute("SELECT closed_at FROM night_audits WHERE "
                        "hotel_id=? AND business_date=?",
                        (self.hid, self.day)).fetchone():
            row = conn.execute("SELECT closed_at FROM night_audits WHERE "
                               "hotel_id=? AND business_date=?",
                               (self.hid, self.day)).fetchone()
            if row["closed_at"]:
                return
        nightaudit.start(conn, who)
        items = nightaudit.items(conn, self.hid)
        problem = rng.randrange(len(items)) if rng.random() < .45 else -1
        skipped = rng.randrange(len(items)) if rng.random() < .2 else -1
        for i, item in enumerate(items):
            if i == problem:
                nightaudit.mark(conn, who, item["id"], "issue",
                                rng.choice(AUDIT_PROBLEMS))
            elif i == skipped:
                nightaudit.mark(conn, who, item["id"], "skipped")
            else:
                nightaudit.mark(conn, who, item["id"], "done")
        nightaudit.close(conn, who,
                         "Quiet night." if problem < 0 else
                         "One problem noted for the morning.")

    # ------------------------------------------------------------ flows
    # The queues themselves decide who cleans what (hk.rebalance, the
    # iron rule); the simulation only presses the buttons a person
    # would press, at the moment her work is due.  A clean takes the
    # hotel's standard for the kind, turned by her own steady speed
    # and the room's luck, so times differ by type and by person and
    # some rooms honestly run over.
    def _clean_minutes(self, who_id, room):
        standard = services.standard_minutes(self.conn, self.hid,
                                              room["kind"])
        # most cleans inside the standard (80-90 %), a few over it
        speed = .80 + _rng("demo-speed", self.hid, who_id).random() * .14
        luck = .86 + _rng("demo-clean", self.hid, self.day, room["id"],
                          room["returned_count"]).random() * .34
        minutes = standard * speed * luck
        if room["returned_count"]:
            minutes *= .45                # a re-clean is a touch-up
        return max(6.0, minutes)

    def _hk_due(self, c):
        conn = self.conn
        who = self.by_id.get(c["id"])
        if who is None:
            return None
        shift = hk.open_shift(conn, who)
        if shift is None or shift["date"] != self.day:
            return None
        br = hk.open_break(conn, shift)
        if br:
            return (datetime.fromisoformat(br["started_at"])
                    + timedelta(minutes=30), "hk", c["id"])
        session = conn.execute(
            "SELECT s.*, dr.kind, dr.returned_count, dr.id AS dr_id FROM "
            "cleaning_sessions s JOIN day_rooms dr ON dr.id=s.day_room_id "
            "WHERE s.cleaner_id=? AND s.finished_at IS NULL AND dr.date=? "
            "ORDER BY s.id DESC", (c["id"], self.day)).fetchone()
        if session:
            room = {"id": session["dr_id"], "kind": session["kind"],
                    "returned_count": session["returned_count"]}
            worked = sum(
                clock.minutes_between(s["started_at"], s["finished_at"])
                or 0 for s in conn.execute(
                    "SELECT started_at, finished_at FROM "
                    "cleaning_sessions WHERE day_room_id=? AND "
                    "cleaner_id=? AND helping=0 AND finished_at IS NOT "
                    "NULL", (session["dr_id"], c["id"])))
            left = 16 if session["helping"] else max(
                6.0, self._clean_minutes(c["id"], room) - worked)
            return (datetime.fromisoformat(session["started_at"])
                    + timedelta(minutes=left), "hk", c["id"])
        area = conn.execute(
            "SELECT m.* FROM hk_task_marks m WHERE m.hotel_id=? AND "
            "m.account_id=? AND m.date=? AND m.done_at IS NULL",
            (self.hid, c["id"], self.day)).fetchone()
        if area:
            return (datetime.fromisoformat(area["started_at"])
                    + timedelta(minutes=24 + _rng(
                        "demo-area", self.hid, self.day,
                        area["task_id"]).randint(0, 18)), "hk", c["id"])
        last = datetime.fromisoformat(shift["last_activity"]
                                      or shift["started_at"])
        done = conn.execute(
            "SELECT COUNT(*) FROM cleaning_sessions s JOIN day_rooms dr "
            "ON dr.id=s.day_room_id WHERE s.cleaner_id=? AND dr.date=? "
            "AND s.finished_at IS NOT NULL",
            (c["id"], self.day)).fetchone()[0]
        # the trolley to the next door, not a sit-down: two to six
        # minutes (mostly three or four), and the queue already knows
        # where she is going
        roll = _rng("demo-gap", self.hid, self.day, c["id"], done)
        gap = 2 + roll.randint(0, 2) + roll.randint(0, 2)
        if c["activity"] == "laundry":
            gap = 38
        elif c["activity"] == "rooms" and not self._rooms_left():
            # the board is done: a few minutes to put the trolley away
            # and hand over, then the shift ends (a longer tail drew as
            # a red "long pause" at the end of every day bar)
            gap = 5 + _rng("demo-wrap", self.hid, self.day,
                           c["id"]).randint(0, 4)
        due = last + timedelta(minutes=gap)
        if c["activity"] == "rooms":
            # a door that opens inside the walk to the next room is
            # walked to then, not at the end of an idle poll
            coming = [datetime.fromisoformat(t) for r in self.board()
                      if r["status"] == "pending" and not r["dnd"]
                      for t in (r["not_before"], r["hold_until"]) if t]
            coming = [t for t in coming if last < t < due]
            if coming:
                due = min(coming)
        return due, "hk", c["id"]

    def _hk_step(self, c, minutes):
        conn = self.conn
        who = self.by_id[c["id"]]
        shift = hk.open_shift(conn, who)
        if shift is None:
            return
        if hk.open_break(conn, shift):
            # back from the break and straight to the queue: ending
            # the step here left a free room standing in front of a
            # housekeeper who had just come back for it
            hk.end_break(conn, who)
        session = conn.execute(
            "SELECT s.*, dr.kind, dr.returned_count FROM "
            "cleaning_sessions s JOIN day_rooms dr ON dr.id=s.day_room_id "
            "WHERE s.cleaner_id=? AND s.finished_at IS NULL AND dr.date=? "
            "ORDER BY s.id DESC", (c["id"], self.day)).fetchone()
        if session:
            if session["helping"]:
                help_row = hk.open_help(conn, who)
                if help_row:
                    hk.finish_help(conn, who, help_row["id"])
            else:
                self._finish_room(who, session)
            hk.touch(conn, who)
            return
        area = conn.execute(
            "SELECT * FROM hk_task_marks WHERE hotel_id=? AND "
            "account_id=? AND date=? AND done_at IS NULL",
            (self.hid, c["id"], self.day)).fetchone()
        if area:
            hk.finish_area(conn, who, area["task_id"])
            hk.touch(conn, who)
            return
        # idle: a break when it is time, the end of the shift when the
        # day is done, else the next piece of work the system gives her
        took_break = conn.execute(
            "SELECT 1 FROM shift_breaks WHERE shift_id=?",
            (shift["id"],)).fetchone()
        if not took_break and c["break"] <= minutes < c["break"] + 150 \
                and not [w for w in hk.open_work(conn, who)
                         if w[0] != "room"]:
            try:
                hk.start_break(conn, who)
                hk.touch(conn, who)
                return
            except ValueError:
                pass
        worked = self._next_work(c, who, minutes)
        if worked:
            hk.touch(conn, who)
            return
        done_for_today = c["activity"] != "rooms" or \
            not self._rooms_left()
        if (done_for_today and (c["activity"] == "rooms" or
                                minutes >= c["end"])) or \
                minutes >= c["end"] or minutes >= 16 * 60 + 30:
            self._record_waits(c, who)
            try:
                hk.end_shift(conn, who)
            except ValueError:
                pass
        else:
            hk.touch(conn, who)

    def _rooms_left(self):
        """Rooms of today's board still to be cleaned (pending, sent
        back, or in somebody's hands)."""
        # rooms already in another housekeeper's hands are hers to
        # finish; only a room nobody has started still needs a hand
        return any(r["status"] == "pending"
                   and not r["out_of_order"] and not r["dnd"]
                   and r["kind"] != "vacant_clean"
                   for r in self.board())

    def _record_waits(self, c, who):
        """A rooms housekeeper who had to wait for a door goes to help
        the laundry meanwhile; the supervisor writes those minutes down
        at the end of her shift, the way a house records it (12.12)."""
        if c["activity"] != "rooms":
            return
        conn = self.conn
        rows = conn.execute(
            "SELECT s.started_at, s.finished_at FROM cleaning_sessions s JOIN "
            "day_rooms dr ON dr.id=s.day_room_id WHERE s.cleaner_id=? AND "
            "dr.date=? AND s.finished_at IS NOT NULL ORDER BY s.started_at",
            (c["id"], self.day)).fetchall()
        shift = hk.open_shift(conn, who)
        breaks = conn.execute(
            "SELECT started_at, ended_at FROM shift_breaks WHERE "
            "shift_id=?", (shift["id"],)).fetchall() if shift else []
        prev, waited = shift["started_at"] if shift else None, 0
        for r in rows:
            if prev:
                gap = clock.minutes_between(prev, r["started_at"]) or 0
                for b in breaks:
                    if b["ended_at"] and prev <= b["started_at"] and \
                            b["ended_at"] <= r["started_at"]:
                        gap -= clock.minutes_between(
                            b["started_at"], b["ended_at"]) or 0
                if gap >= 20:
                    waited += gap - 5
            prev = max(prev or "", r["finished_at"])
        boss = self.actor(16 * 60, "HKS", "EHK", "RDM", "GM")
        if waited and boss is not None:
            try:
                services.add_laundry(conn, boss, c["id"], 0, int(waited),
                                     self.day, "Helped the laundry while "
                                     "waiting for a room")
            except (ValueError, PermissionError, LookupError):
                pass

    def _finish_room(self, who, session):
        conn = self.conn
        room = conn.execute("SELECT * FROM day_rooms WHERE id=?",
                            (session["day_room_id"],)).fetchone()
        if room is None or room["status"] != "in_progress":
            return
        need_b, need_a = hk.photos_needed(room["kind"])
        if not need_b and not need_a:
            hk.stop_room(conn, who, room["id"])
            return
        counts = hk.photo_counts(conn, room["id"])
        names = [photo(self.storage, "clean-%d-%d-after-%d"
                       % (room["id"], room["returned_count"], i))
                 for i in range(max(0, need_b - counts["before"])
                                + max(0, need_a - counts["after"]))]
        if names:
            hk.add_photos(conn, who, room["id"], names)

    def _next_work(self, c, who, minutes):
        conn = self.conn
        if c["activity"] == "laundry":
            marks = hk.day_marks(conn, self.hid, "laundry", self.day)
            todo = [t for t in hk.tasks(conn, self.hid, "laundry")
                    if t["id"] not in marks]
            if todo:
                hk.toggle_laundry(conn, who, todo[0]["id"])
                return True
            return False
        if c["activity"] == "areas":
            marks = hk.day_marks(conn, self.hid, "area", self.day)
            todo = [t for t in hk.tasks(conn, self.hid, "area")
                    if t["id"] not in marks]
            if todo:
                hk.start_area(conn, who, todo[0]["id"])
                return True
            return False
        # the scheduler's hk_plan job re-plans every minute on the
        # live server; a day lived in one advance must do it itself,
        # or a room whose guests just left waits for nobody
        hk.rebalance(conn, self.hid)
        for _ in range(6):                # DND doors are walked past
            room, mode = hk.current(conn, who)
            if room is None:
                return False
            if mode == "help":
                help_row = hk.open_help(conn, who)
                if help_row and not help_row["started_at"]:
                    hk.start_help(conn, who, help_row["id"])
                return True
            if room["status"] == "in_progress" and not room["paused_at"]:
                return True               # a session the due list owns
            if mode in ("next", "urgent") and \
                    room["kind"] in hk.STAYOVER_KINDS and _chance(
                        .16, "dnd", self.hid, self.day, room["id"]) and \
                    not conn.execute(
                        "SELECT 1 FROM day_log WHERE hotel_id=? AND date=? "
                        "AND action='dnd_on' AND room_number=?",
                        (self.hid, self.day, room["number"])).fetchone():
                hk.mark_dnd(conn, who, room["id"])
                continue
            if mode in ("next", "urgent") and \
                    room["kind"] == "checkout" and minutes < 11 * 60 \
                    and _chance(.12, "guests-in", self.hid, self.day,
                                room["id"]) and not conn.execute(
                        "SELECT 1 FROM day_log WHERE hotel_id=? AND date=? "
                        "AND action='guests_in' AND room_number=?",
                        (self.hid, self.day, room["number"])).fetchone():
                hk.mark_guests_in(conn, who, room["id"])
                continue
            hk.start_room(conn, who, room["id"])
            need_b, _a = hk.photos_needed(room["kind"])
            counts = hk.photo_counts(conn, room["id"])
            if need_b > counts["before"]:
                hk.add_photos(conn, who, room["id"], [
                    photo(self.storage, "clean-%d-%d-before-%d"
                          % (room["id"], room["returned_count"], i))
                    for i in range(need_b - counts["before"])])
            return True
        return True

    def _checker_due(self):
        rows = self.conn.execute(
            "SELECT id, finished_at FROM day_rooms WHERE hotel_id=? AND "
            "date=? AND status='awaiting_check' ORDER BY finished_at, id",
            (self.hid, self.day)).fetchall()
        if not rows:
            return None
        row = rows[0]
        delay = 8 + _rng("demo-check", self.hid, self.day,
                         row["id"]).randint(0, 16)
        due = datetime.fromisoformat(row["finished_at"]) \
            + timedelta(minutes=delay)
        # nobody checks before the checker (or the supervisor) is in
        floor = self.moment(8 * 60 + 35 if self.people.get("CHECKER")
                            else 8 * 60 + 30)
        return max(due, floor.astimezone(due.tzinfo)), "check", row["id"]

    def _check_step(self, room_id, minutes):
        conn = self.conn
        room = conn.execute("SELECT * FROM day_rooms WHERE id=?",
                            (room_id,)).fetchone()
        if room is None or room["status"] != "awaiting_check":
            return
        who = self.actor(minutes, "CHECKER", "HKS", "EHK", "FOM")
        if who is None:
            return
        name, ctype = photo(self.storage, "check-%d-%d"
                            % (room_id, room["returned_count"]))
        services.add_inspection_photo(conn, who, room_id, name, ctype)
        cleaner = self.by_id.get(room["assignee_id"])
        send_back = (not room["returned_count"] and minutes < 16 * 60
                     and cleaner is not None
                     and hk.open_shift(conn, cleaner) is not None
                     and _chance(.055, "return", self.hid, self.day,
                                 room_id))
        services.check_room(
            conn, who, room_id, passed=not send_back,
            note="Bathroom mirror and the coffee station" if send_back
            else "")

    def _requests_due(self):
        mine = self.sim_ids("greq")
        if not mine:
            return None
        rows = self.conn.execute(
            "SELECT id, created_at FROM guest_requests WHERE hotel_id=? "
            "AND status<>'done' AND deleted_at='' AND created_at<? AND "
            "id IN (%s) ORDER BY created_at" % ",".join("?" * len(mine)),
            (self.hid, clock.iso(self.moment(1440 + 7 * 60 + 30)))
            + tuple(mine)).fetchall()
        best = None
        for r in rows:
            rng = _rng("demo-greq", self.hid, r["id"])
            minutes = rng.randint(25, 52) if rng.random() < .2 \
                else rng.randint(7, 18)
            due = datetime.fromisoformat(r["created_at"]) \
                + timedelta(minutes=minutes)
            if best is None or due < best[0]:
                best = due, "greq", r["id"]
        return best

    def _request_step(self, request_id, minutes):
        conn = self.conn
        g = conn.execute("SELECT * FROM guest_requests WHERE id=?",
                         (request_id,)).fetchone()
        if g is None or g["status"] == "done":
            return
        who = self.by_id.get(g["assignee_id"]) or self.actor(
            minutes, "FOS", "GSS", "FOM")
        if who is None:
            return
        try:
            guestreq.finish(conn, who, request_id, "Done")
        except (ValueError, PermissionError, LookupError):
            manager = self.actor(minutes, "FOM", "FOS", "GSM")
            if manager is not None:
                try:
                    guestreq.finish(conn, manager, request_id, "Done")
                except (ValueError, PermissionError, LookupError):
                    pass

    # ----------------------------------------------------------- advance
    def _run_event(self, minutes, key):
        name, _c, arg = key.partition(":")
        handler = getattr(self, "ev_" + name)
        if name in ("staff_start", "staff_end", "hk_start", "tech_start",
                    "tech_end"):
            handler(minutes, int(arg))
        elif name in ("tickets_work", "requests", "spot"):
            handler(minutes, int(arg or 1))
        else:
            handler(minutes)
        if name == "urgent":
            self._maybe_help(minutes)

    def _maybe_help(self, minutes):
        """Half the urgent rooms get a second pair of hands, sent by
        the manager the way the board sends help."""
        conn, rng = self.conn, self.rng("help")
        if rng.random() > .55:
            return
        manager = self.actor(minutes, "FOM", "EHK", "RDM", "HKS")
        urgent = [r for r in self.board() if r["urgent"]
                  and r["status"] in ("pending", "in_progress")]
        if manager is None or not urgent:
            return
        room = urgent[0]
        helpers = [self.by_id[c["id"]] for c in self.plan["crew"]
                   if c["activity"] == "rooms" and c["id"] in self.by_id
                   and c["id"] != room["assignee_id"]
                   and hk.open_shift(conn, self.by_id[c["id"]])
                   and not hk.open_break(
                       conn, hk.open_shift(conn, self.by_id[c["id"]]))
                   and not hk.open_help(conn, self.by_id[c["id"]])]
        if not helpers:
            return
        try:
            hk.send_help(conn, manager, room["id"],
                         rng.choice(helpers)["id"])
        except (ValueError, PermissionError, LookupError):
            pass

    def advance(self, limit):
        """Live everything due by `limit` (an aware datetime), in time
        order, and nothing after it.  Returns how many steps ran.
        A step whose moment state changes pushed into the past runs
        at the cursor, never backwards; the cursor never passes the
        limit, so no completed event is ever in the future."""
        self._repaced(limit)
        steps = 0
        cursor = None
        seen, blocked = {}, set()
        for _ in range(6000):
            done = self.marked()
            candidates = []
            for minutes, key in self.plan["events"]:
                if key not in done:
                    candidates.append((self.moment(minutes), "event",
                                       (minutes, key)))
                    break               # fixed events keep their order
            for c in self.plan["crew"]:
                due = self._hk_due(c)
                if due:
                    candidates.append(due)
            for due in (self._checker_due(), self._requests_due()):
                if due:
                    candidates.append(due)
            if not candidates:
                break
            candidates = [(max(at, cursor) if cursor else at, kind, arg)
                          for at, kind, arg in candidates
                          if (kind, str(arg)) not in blocked]
            if not candidates:
                break
            at, kind, arg = min(candidates, key=lambda x: x[0])
            if at > limit:
                break
            cursor = at
            # a step that changes nothing (nobody may check the room,
            # a request nobody may close) must not spin the tick
            stamp = (kind, str(arg), at)
            seen[stamp] = seen.get(stamp, 0) + 1
            if seen[stamp] > 3:
                blocked.add((kind, str(arg)))
                continue
            minutes = int((at - self.midnight).total_seconds() // 60)
            with clock.at(at):
                if kind == "event":
                    planned, key = arg
                    self._run_event(planned, key)
                    self.mark(key, at)
                elif kind == "hk":
                    c = next(c for c in self.plan["crew"]
                             if c["id"] == arg)
                    self._hk_step(c, minutes)
                elif kind == "check":
                    self._check_step(arg, minutes)
                else:
                    self._request_step(arg, minutes)
            steps += 1
        return steps + self._pickup(limit)


def _day_end(conn, hotel_id, day):
    """When a business day is fully lived: the next morning, after
    the audit and the night shift."""
    d = _Day.__new__(_Day)
    d.tz = clock.hotel_tz(conn, hotel_id)
    dd = date_cls.fromisoformat(day)
    return datetime(dd.year, dd.month, dd.day, tzinfo=d.tz) \
        + timedelta(minutes=1440 + 7 * 60 + 30)


# ------------------------------------------------------------ templates
# The GM's templates of the test hotel (owner, 10.12: "invent them
# yourself and add them for every role reports are meant for").  Rows
# are real catalogue metrics only (stats.metric_values; the catalogue
# grew the departments it lacked), the department report beside each
# template carries the lists.  Nobody without timers.view gets a time
# row even on paper: the supervisor's, the checker's, the storekeeper's
# and the night auditor's templates are written without time, not
# merely cut at reading.
TEMPLATES = (
    ("Executive daily brief", ("GM", "AGM", "OM"), "weekly", (
        ("The house", ""), ("Rooms ready", "rooms_ready"),
        ("Rooms cleaned", "cleans_total"),
        ("Average clean, minutes", "avg_clean_minutes"),
        ("Within standard, %", "within_standard_pct"),
        ("Rooms out of order at the end", "rooms_out_of_order_end"),
        ("Guests", ""), ("Guest requests done", "guest_requests_done"),
        ("Guest requests late", "guest_requests_late"),
        ("Incidents open at the end", "incidents_open_end"),
        ("Minibar revenue", "minibar_revenue"),
        ("Behind the house", ""),
        ("Urgent repairs open at the end", "tickets_urgent_open_end"),
        ("Items below par at the end", "stock_below_par_end"),
        ("Night audit problems", "night_audit_problems"),
        ("Shifts worked", "shifts_worked"))),
    ("Rooms division daily", ("RDM",), "", (
        ("Rooms", ""), ("Rooms ready", "rooms_ready"),
        ("Check-out cleans", "cleans_checkout"),
        ("Stayover cleans", "cleans_stayover"),
        ("Arrival checks", "cleans_arrival"),
        ("Rooms checked", "rooms_checked"),
        ("Rooms returned by inspection", "rooms_returned"),
        ("Do not disturb rooms", "dnd_rooms"),
        ("Service", ""), ("Guest requests", "guest_requests_total"),
        ("Guest requests late", "guest_requests_late"),
        ("Repair tickets open at the end", "tickets_open_now"),
        ("Items below par at the end", "stock_below_par_end"),
        ("Shifts worked", "shifts_worked"))),
    ("Front office daily", ("FOM",), "", (
        ("The board", ""), ("Rooms ready", "rooms_ready"),
        ("Check-out cleans", "cleans_checkout"),
        ("Arrival checks", "cleans_arrival"),
        ("Rooms out of order at the end", "rooms_out_of_order_end"),
        ("Guests", ""), ("Guest requests", "guest_requests_total"),
        ("Guest requests done", "guest_requests_done"),
        ("Guest requests late", "guest_requests_late"),
        ("Guest requests open at the end", "guest_requests_open_end"),
        ("Incidents", "incidents"),
        ("Lost and found, new items", "lost_found_new"),
        ("Night audit problems", "night_audit_problems"))),
    ("Front desk shift", ("FOS",), "", (
        ("Rooms ready", "rooms_ready"),
        ("Guest requests", "guest_requests_total"),
        ("Guest requests done", "guest_requests_done"),
        ("Guest requests late", "guest_requests_late"),
        ("Guest requests open at the end", "guest_requests_open_end"),
        ("Incidents open at the end", "incidents_open_end"),
        ("Lost and found, new items", "lost_found_new"),
        ("Rounds done", "rounds_done"))),
    ("Guest service daily", ("GSM",), "", (
        ("Guest requests", "guest_requests_total"),
        ("Guest requests done", "guest_requests_done"),
        ("Guest requests late", "guest_requests_late"),
        ("Incidents", "incidents"),
        ("Incidents resolved", "incidents_resolved"),
        ("Incidents open at the end", "incidents_open_end"),
        ("Lost and found, new items", "lost_found_new"),
        ("Photo remarks open at the end", "remarks_open_end"),
        ("Minibar revenue", "minibar_revenue"))),
    ("Requests and incidents", ("GSS",), "", (
        ("Guest requests", "guest_requests_total"),
        ("Guest requests done", "guest_requests_done"),
        ("Guest requests late", "guest_requests_late"),
        ("Guest requests open at the end", "guest_requests_open_end"),
        ("Incidents", "incidents"),
        ("Incidents open at the end", "incidents_open_end"),
        ("Lost and found, new items", "lost_found_new"))),
    ("Housekeeping and people", ("EHK",), "weekly", (
        ("Rooms", ""), ("Rooms cleaned", "cleans_total"),
        ("Check-out cleans", "cleans_checkout"),
        ("Stayover cleans", "cleans_stayover"),
        ("Average clean, minutes", "avg_clean_minutes"),
        ("Within standard, %", "within_standard_pct"),
        ("Over standard", "over_standard"),
        ("Help on rooms, minutes", "help_minutes"),
        ("Quality", ""), ("Rooms checked", "rooms_checked"),
        ("Rooms returned by inspection", "rooms_returned"),
        ("Spot checks done", "spot_checks_done"),
        ("Spot checks missed", "spot_checks_missed"),
        ("Behind the rooms", ""), ("Laundry loads", "laundry_loads"),
        ("Laundry minutes", "laundry_minutes"),
        ("Public areas, minutes", "public_area_minutes"),
        ("Shifts worked", "shifts_worked"))),
    ("Shift and rooms", ("HKS",), "", (
        ("Rooms cleaned", "cleans_total"),
        ("Check-out cleans", "cleans_checkout"),
        ("Stayover cleans", "cleans_stayover"),
        ("Rooms ready", "rooms_ready"),
        ("Rooms checked", "rooms_checked"),
        ("Rooms returned by inspection", "rooms_returned"),
        ("Do not disturb rooms", "dnd_rooms"),
        ("Spot checks done", "spot_checks_done"),
        ("Spot checks missed", "spot_checks_missed"),
        ("Laundry loads", "laundry_loads"),
        ("Photo remarks open at the end", "remarks_open_end"),
        ("Shifts worked", "shifts_worked"))),
    ("Checks and returns", ("CHECKER",), "", (
        ("Rooms checked", "rooms_checked"),
        ("Rooms returned by inspection", "rooms_returned"),
        ("Rooms ready", "rooms_ready"),
        ("Spot checks done", "spot_checks_done"),
        ("Spot checks missed", "spot_checks_missed"),
        ("Do not disturb rooms", "dnd_rooms"),
        ("Minibar revenue", "minibar_revenue"))),
    ("Maintenance daily", ("MAINTENANCE",), "", (
        ("Repair tickets opened", "tickets_opened"),
        ("Repair tickets closed", "tickets_closed"),
        ("Repair tickets open at the end", "tickets_open_now"),
        ("Urgent repairs open at the end", "tickets_urgent_open_end"),
        ("Planned maintenance done", "pm_tickets_closed"),
        ("Rooms out of order at the end", "rooms_out_of_order_end"),
        ("Rounds done", "rounds_done"),
        ("Incidents open at the end", "incidents_open_end"))),
    ("Stock and orders", ("STOREKEEPER",), "monthly", (
        ("Stock movements", "stock_movements"),
        ("Items below par at the end", "stock_below_par_end"),
        ("Orders open at the end", "orders_open_end"),
        ("Orders received", "orders_received"),
        ("Floor requests open at the end", "floor_requests_open_end"),
        ("Laundry loads", "laundry_loads"))),
    ("Night and problems", ("NIGHT_AUDITOR",), "", (
        ("Night audits closed", "night_audits_closed"),
        ("Night audit problems", "night_audit_problems"),
        ("Rooms ready", "rooms_ready"),
        ("Guest requests open at the end", "guest_requests_open_end"),
        ("Incidents", "incidents"),
        ("Incidents open at the end", "incidents_open_end"),
        ("Rooms out of order at the end", "rooms_out_of_order_end"),
        ("Rounds done", "rounds_done"))),
)


def ensure_templates(conn, hotel_id, first_day):
    """The templates above, assigned, once.  A template of the same
    name is kept as it is (its assignments are only completed).  A
    fresh one's created_at is the first seeded morning: these are
    test data, and the backfill rightly refuses to fill a template
    before it existed -- so in the test hotel's story the GM made
    them when the month began."""
    people = roster(conn, hotel_id)
    gm = _person(people, "GM", "AGM", "OM")
    if gm is None:
        raise SimRefused("no GM contour account to own the templates")
    enabled = set(services.hotel_enabled_roles(conn, hotel_id))
    made = []
    for name, role_keys, schedule, rows in TEMPLATES:
        row = conn.execute(
            "SELECT id FROM report_templates WHERE hotel_id=? AND name=? "
            "AND deleted_at=''", (hotel_id, name)).fetchone()
        if row is None:
            import csv
            import io
            buf = io.StringIO()
            writer = csv.writer(buf)
            for label, metric in rows:
                writer.writerow([label, 1] if metric else [label])
            sample = buf.getvalue().encode()
            tid = reports.create_template(conn, gm, name,
                                          "demo-template.csv", sample)
            for i, (_label, metric) in enumerate(rows):
                reports.set_row_metric(conn, gm, tid, i, metric)
            if schedule:
                reports.set_template_schedule(conn, gm, tid, schedule)
            conn.execute(
                "UPDATE report_templates SET created_at=? WHERE id=?",
                (services._local_hm_to_utc(conn, hotel_id, first_day,
                                           "08:00"), tid))
            conn.commit()
            made.append(name)
        else:
            tid = row["id"]
        for role in role_keys:
            if role in enabled:
                reports.assign_template(conn, gm, tid, role)
    return made


# ---------------------------------------------------------------- the seed
def _purge_old_photos(conn, hotel_id, storage, now):
    """The product's 7-day photo rule, scoped to the test hotel (the
    scheduler's own purge is global and runs nightly anyway): old
    cleaning and ticket photos go, a fixed remark's too, an open
    remark keeps its picture."""
    cutoff = clock.iso(now - timedelta(days=PHOTO_KEEP_DAYS))
    gone = 0
    for table, where in (
            ("clean_photos", "uploaded_at<?"),
            ("ticket_photos", "uploaded_at<?"),
            ("remark_photos",
             "uploaded_at<? AND remark_id IN (SELECT id FROM remarks "
             "WHERE status='fixed' AND fixed_at<?)")):
        args = (hotel_id, cutoff, cutoff) if table == "remark_photos" \
            else (hotel_id, cutoff)
        rows = conn.execute(
            "SELECT id, stored_name FROM %s WHERE hotel_id=? AND %s"
            % (table, where), args).fetchall()
        if table == "clean_photos" and rows:
            conn.execute(
                "UPDATE spot_check_tasks SET photo_id=NULL WHERE "
                "hotel_id=? AND photo_id IN (%s)"
                % ",".join(str(r["id"]) for r in rows), (hotel_id,))
        for r in rows:
            conn.execute("DELETE FROM %s WHERE id=?" % table, (r["id"],))
            if not conn.execute(
                    "SELECT 1 FROM clean_photos WHERE stored_name=? "
                    "UNION SELECT 1 FROM ticket_photos WHERE stored_name=? "
                    "UNION SELECT 1 FROM remark_photos WHERE stored_name=?",
                    (r["stored_name"],) * 3).fetchone():
                try:
                    os.remove(os.path.join(
                        storage, os.path.basename(r["stored_name"])))
                except OSError:
                    pass
            gone += 1
    conn.commit()
    return gone


def _live_days(conn, hotel_id, storage, days, now, log):
    steps = 0
    for day in days:
        limit = min(_day_end(conn, hotel_id, day), now)
        n = _Day(conn, hotel_id, storage, day).advance(limit)
        steps += n
        # the month's bells were read as the days went by; nobody
        # opens the test hotel to a thousand unread notices
        conn.execute(
            "UPDATE notifications SET read_at=? WHERE hotel_id=? AND "
            "read_at IS NULL AND created_at<=?",
            (clock.iso(limit), hotel_id, clock.iso(limit)))
        conn.execute("UPDATE demo_sim SET seeded_through=?, updated_at=? "
                     "WHERE hotel_id=? AND seeded_through<?",
                     (day, clock.iso(now), hotel_id, day))
        conn.commit()
        if log:
            log("  %s: %d steps" % (day, n))
    return steps


def seed_month(conn, hotel_id, storage, days=30, rebuild=False, log=None):
    """A whole fresh month ending yesterday, then its reports.

    First time (or with rebuild): the operational history is rebuilt
    clean (see _wipe_operational), the catalogue and the templates
    are completed, every day is lived, old photos leave by the 7-day
    rule and each finished day's reports are built by the product's
    own cycle in backfill mode (dailyreports.build_day -- the same
    numbers, no notification pile).  Again on the same day: nothing
    new.  Later: only the days not yet lived are added, so a seed
    that died halfway resumes where it stopped.  Today is never
    seeded and never reported final: today belongs to the live day.
    """
    from . import dailyreports
    guard(conn, hotel_id)
    now = clock.now_utc()
    today = clock.hotel_now(conn, hotel_id).date()
    end = today - timedelta(days=1)
    row = state(conn, hotel_id)
    was_enabled = bool(row and row["enabled"])
    if was_enabled:
        # the scheduler must not tick the live day into a half-seeded
        # month; the switch goes back as it was at the end
        conn.execute("UPDATE demo_sim SET enabled=0 WHERE hotel_id=?",
                     (hotel_id,))
        conn.commit()
    with services.suppress_external():
        if row is not None and not rebuild:
            if row["version"] != SIM_VERSION:
                raise SimRefused(
                    "the test hotel was seeded by simulation version %d, "
                    "this is %d: seed again with --rebuild"
                    % (row["version"], SIM_VERSION))
            first = date_cls.fromisoformat(row["seeded_from"])
            through = row["seeded_through"]
            start = date_cls.fromisoformat(through) + timedelta(days=1) \
                if through else first
            if start > end:
                if was_enabled:
                    conn.execute("UPDATE demo_sim SET enabled=1 WHERE "
                                 "hotel_id=?", (hotel_id,))
                    conn.commit()
                return {"already": True, "new_days": 0,
                        "from": row["seeded_from"],
                        "through": through, "reports": 0}
            todo = [start + timedelta(days=i)
                    for i in range((end - start).days + 1)]
            added, templates, wiped = {}, [], 0
        else:
            first = end - timedelta(days=days - 1)
            wiped = _wipe_operational(conn, hotel_id, storage)
            conn.execute("DELETE FROM demo_sim WHERE hotel_id=?",
                         (hotel_id,))
            conn.execute(
                "INSERT INTO demo_sim(hotel_id, enabled, version, "
                "seeded_from, seeded_through, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (hotel_id, 0,
                 SIM_VERSION, first.isoformat(), "", clock.iso(now),
                 clock.iso(now)))
            conn.commit()
            added = ensure_catalogue(conn, hotel_id, first.isoformat())
            templates = ensure_templates(conn, hotel_id,
                                         first.isoformat())
            todo = [first + timedelta(days=i) for i in range(days)]
        ensure_catalogue(conn, hotel_id, first.isoformat())
        ensure_templates(conn, hotel_id, first.isoformat())
        steps = _live_days(conn, hotel_id, storage,
                           [d.isoformat() for d in todo], now, log)
        purged = _purge_old_photos(conn, hotel_id, storage, now)
        for d in todo:
            dailyreports.build_day(conn, hotel_id, d.isoformat(), storage,
                                   trigger="backfill", notify=False)
    if was_enabled:
        conn.execute("UPDATE demo_sim SET enabled=1 WHERE hotel_id=?",
                     (hotel_id,))
        conn.commit()
    return {"already": False, "new_days": len(todo), "steps": steps,
            "from": first.isoformat(), "through": end.isoformat(),
            "reports": len(todo), "catalogue": added,
            "templates": templates, "files_wiped": wiped,
            "photos_purged": purged,
            "missing_roles": missing_roles(conn, hotel_id)}


# -------------------------------------------------------------- the live day
CATCHUP_DAYS = 14


def tick_hotel(conn, hotel_id, storage, now=None):
    """One live tick: yesterday's tail and today up to now (and up to
    a fortnight of sleep caught up day by day).  In the morning the
    board and the shifts open, in the day housekeepers are in rooms
    with running timers and the departments move, in the evening the
    day winds down, at night there is an honest night shift, the
    round and the audit -- after which the reports job, later in the
    same scheduler round, builds the day by itself."""
    guard(conn, hotel_id)
    row = state(conn, hotel_id)
    if row is None or not row["enabled"]:
        return 0
    now = now or clock.now_utc()
    today = now.astimezone(clock.hotel_tz(conn, hotel_id)).date()
    seeded = row["seeded_through"]
    start = today - timedelta(days=1)
    if seeded:
        start = min(start, date_cls.fromisoformat(seeded)
                    + timedelta(days=1))
    start = max(start, today - timedelta(days=CATCHUP_DAYS))
    steps = 0
    with services.suppress_external():
        day = start
        while day <= today:
            end = _day_end(conn, hotel_id, day.isoformat())
            steps += _Day(conn, hotel_id, storage,
                          day.isoformat()).advance(min(end, now))
            if now >= end:
                conn.execute(
                    "UPDATE demo_sim SET seeded_through=? WHERE "
                    "hotel_id=? AND seeded_through<?",
                    (day.isoformat(), hotel_id, day.isoformat()))
                conn.commit()
            day += timedelta(days=1)
        # its own late requests, alerted inside the no-mail thread
        with clock.at(now):
            guestreq.alert_overdue(conn, hotel_id)
            # a technician between tickets is still at work: his
            # minute-to-minute doings are not modelled, and the idle
            # -shift closer must not send him home at eleven
            for a in roster(conn, hotel_id).get("MAINTENANCE", []):
                if services.open_fix_shift(conn, a):
                    hk.touch(conn, a)
        conn.execute("UPDATE demo_sim SET updated_at=? WHERE hotel_id=?",
                     (clock.iso(now), hotel_id))
        conn.commit()
    return steps


def run_due(conn, storage):
    """The scheduler job.  No row, no switch, or a hotel that is not
    called the test hotel's name letter for letter: a no-op.  A real
    hotel cannot be simulated by a stray row."""
    if not storage:
        return 0
    total = 0
    for row in conn.execute(
            "SELECT s.hotel_id FROM demo_sim s JOIN hotels h ON "
            "h.id=s.hotel_id WHERE s.enabled=1 AND h.name IN (%s)"
            % ",".join("?" * len(DEMO_HOTEL_NAMES)),
            DEMO_HOTEL_NAMES).fetchall():
        total += tick_hotel(conn, row["hotel_id"], storage)
    return total
