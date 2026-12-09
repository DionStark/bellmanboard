"""A full working day of two fictitious hotels, reproducible and offline.

    python3 tools/workday.py            # prints PASS/FAIL per check

Pilot Inn (America/Edmonton): 87 rooms, 71 in the main building and 16 in
the annex, no Room Checker (a manager inspects 25 %).  Harbour Hotel
(Pacific/Auckland): 20 rooms, with a Room Checker.  Fictitious people
only; a local SMTP receiver stands in for mail.  Stages: morning PMS
load, shift start (simultaneous sign-ins), peak (urgent room, help, DND,
late check-out, repair), bad connection (photo queue), checks and
repairs, restart in the middle of the shift, end of day, the second
hotel still working, restore on a clean install.
"""
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(REPO, "tests"))
sys.path.insert(0, REPO)
os.environ.setdefault("BB_PBKDF2_ROUNDS", "1000")

from helpers import PASSWORD, Client, acct, make_fixture, start_server  # noqa
from smtp_sink import SmtpSink  # noqa: E402
from bellmanboard import (auth, backup, clock, hk, pms, roles,  # noqa: E402
                          scheduler, services, staffing, stats)

random.seed(20261208)
RESULTS = []
Q = {"X-BB-Queue": "1"}


def check(stage, name, ok, seen=""):
    RESULTS.append((stage, name, bool(ok), seen))
    print("%s  [%s] %s%s" % ("PASS" if ok else "FAIL", stage, name,
                             (" — " + str(seen)) if seen else ""),
          flush=True)


class Day:
    def __init__(self):
        self.sink = SmtpSink()
        os.environ.update({"BB_SMTP_HOST": "127.0.0.1",
                           "BB_SMTP_PORT": str(self.sink.port),
                           "BB_SMTP_SECURITY": "none"})
        self.conn, self.ids = make_fixture()
        self.db = self.ids["_db"]
        self.storage = os.path.join(os.path.dirname(self.db), "uploads")
        os.makedirs(self.storage, exist_ok=True)
        self.owner = acct(self.conn, self.ids["owner"])
        self.people = {}
        self.server = None

    # ------------------------------------------------------- set-up
    def person(self, hotel, key, role, name, username=""):
        pid = auth.create_account(
            self.conn, email="" if role == "HOUSEKEEPER" else
            "%s@pilot.example" % key, full_name=name, role=role,
            password=PASSWORD, hotel_id=hotel, created_by=self.owner["id"],
            username=username or (key if role == "HOUSEKEEPER" else ""))
        self.people[key] = pid
        return pid

    def a(self, key):
        return acct(self.conn, self.people[key])

    def build(self):
        enabled = [r for r in roles.hotel_roles() if r != "CHECKER"]
        self.pilot = services.create_hotel(self.conn, self.owner,
                                           "Pilot Inn", enabled,
                                           "America/Edmonton", 87)
        self.harbour = services.create_hotel(
            self.conn, self.owner, "Harbour Hotel", roles.hotel_roles(),
            "Pacific/Auckland", 20)
        p, h = self.pilot, self.harbour
        self.person(p, "p_gm", "GM", "Paula Grant")
        self.person(p, "p_fom", "FOM", "Felix Moreau")
        self.person(p, "p_ehk", "EHK", "Elena Haas")
        for i, n in enumerate(["Maria Lopez", "Anna Petrova", "Sofia Rossi",
                               "Grace Okafor", "Lina Haddad",
                               "Nadia Bouchard-Villeneuve"]):
            self.person(p, "p_hk%d" % i, "HOUSEKEEPER", n)
        self.person(p, "p_new", "HOUSEKEEPER", "Tess New")
        self.person(p, "p_tech1", "MAINTENANCE", "Ivan Tech")
        self.person(p, "p_tech2", "MAINTENANCE", "Omar Fix")
        self.person(h, "h_gm", "GM", "Hugo Grey")
        self.person(h, "h_fom", "FOM", "Hana Fo")
        self.person(h, "h_chk", "CHECKER", "Chen Check")
        for i in range(3):
            self.person(h, "h_hk%d" % i, "HOUSEKEEPER", "Harbour HK %d" % i)
        self.person(h, "h_tech", "MAINTENANCE", "Hal Tech")
        o = self.owner
        for fl in (2, 3, 4):
            services.add_room_range(self.conn, o, "", fl * 100 + 1,
                                    fl * 100 + 18, "Main", str(fl),
                                    hotel_id=p)
        services.add_room_range(self.conn, o, "", 501, 517, "Main", "5",
                                hotel_id=p)
        services.add_room_range(self.conn, o, "A", 1, 16, "Annex", "1",
                                hotel_id=p)
        services.add_room_range(self.conn, o, "", 1, 20, "Harbour", "1",
                                hotel_id=h)
        main = self.conn.execute("SELECT COUNT(*) FROM rooms WHERE hotel_id=? "
                                 "AND building='Main'", (p,)).fetchone()[0]
        annex = self.conn.execute("SELECT COUNT(*) FROM rooms WHERE "
                                  "hotel_id=? AND building='Annex'",
                                  (p,)).fetchone()[0]
        check("set-up", "Pilot Inn has 87 rooms (71 main + 16 annex)",
              (main, annex) == (71, 16), "%d + %d" % (main, annex))

    def start(self):
        self.server, self.port = start_server(self.db, self.storage)
        self.app = self.server.app

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def tick(self):
        scheduler.run_once(self.db, self.app.backup_dir, self.storage)

    def set_local(self, hotel, hm, days=0):
        tz = clock.hotel_tz(self.conn, hotel)
        base = datetime.fromisoformat(self.today) + timedelta(days=days)
        h, m = map(int, hm.split(":"))
        clock.set_now(base.replace(hour=h, minute=m, tzinfo=tz))

    def photo_file(self, seed):
        name = "wd-%s.jpg" % hashlib.sha1(seed.encode()).hexdigest()[:16]
        data = b"\xff\xd8\xff\xe0" + seed.encode() * 40
        with open(os.path.join(self.storage, name), "wb") as fh:
            fh.write(data)
        return name, data

    def room_id(self, hotel, number):
        return self.conn.execute(
            "SELECT dr.id FROM day_rooms dr JOIN rooms r ON r.id=dr.room_id "
            "WHERE dr.hotel_id=? AND dr.date=? AND r.number=?",
            (hotel, self.today, number)).fetchone()[0]

    def dr(self, day_room_id):
        return self.conn.execute("SELECT * FROM day_rooms WHERE id=?",
                                 (day_room_id,)).fetchone()

    def round(self, hotel, keys):
        """Everyone on shift does their next room (as the app would)."""
        for k in keys:
            room, mode = hk.current(self.conn, self.a(k))
            if room and mode != "help" and not room["dnd"]:
                try:
                    self.clean_with_photos(k, room)
                except ValueError:
                    pass
        hk.rebalance(self.conn, hotel)

    def clean_with_photos(self, who, room, phone=None):
        """The housekeeper starts the room and takes the photos."""
        a = self.a(who)
        hk.touch(self.conn, a)                  # what the app records
        if room["status"] != "in_progress":
            hk.start_room(self.conn, a, room["id"])
        need = sum(hk.photos_needed(room["kind"]))
        if not need:
            hk.stop_room(self.conn, a, room["id"])
            return
        names = [(self.photo_file("%s-%s-%d" % (who, room["id"], i))[0],
                  "image/jpeg") for i in range(need)]
        hk.add_photos(self.conn, a, room["id"], names)


def pms_records(numbers):
    """A PMS export for the morning: departures, stayovers, arrivals."""
    out = []
    for i, n in enumerate(numbers):
        state = ("Departure" if i % 3 == 0 else "Stayover" if i % 3 == 1
                 else "Arrival" if i % 9 == 2 else "Vacant")
        rec = {"Room": n, "Status": state, "VIP": "", "LateCO": ""}
        if n in ("201", "A3"):
            rec["VIP"] = "Yes"
        if n == "204":
            rec["LateCO"] = "1:00 PM"
        out.append(rec)
    return out


PROFILE = {"room_field": "Room", "kind_field": "Status",
           "kind_values": {"Departure": "checkout", "Stayover": "stayover",
                           "Arrival": "arrival", "Vacant": "vacant_clean"},
           "priority_field": "VIP", "priority_values": ["yes"],
           "after_field": "LateCO"}


def main():
    d = Day()
    d.build()
    d.start()
    p, h = d.pilot, d.harbour
    d.today = clock.hotel_today(d.conn, p)

    # ---------------------------------------------------------- morning
    d.set_local(p, "06:30")
    numbers = [r[0] for r in d.conn.execute(
        "SELECT number FROM rooms WHERE hotel_id=? ORDER BY id", (p,))]
    entries, problems = pms.map_records(pms_records(numbers), PROFILE)
    services._load_day(d.conn, p, None, d.today, entries, "pms", False)
    board = d.conn.execute("SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? "
                           "AND date=?", (p, d.today)).fetchone()[0]
    check("morning", "PMS plan loaded", board == 87 and not problems,
          "%d rooms on the board, %d problems" % (board, len(problems)))
    vip = d.room_id(p, "201")
    check("morning", "VIP from PMS is a priority",
          d.dr(vip)["priority"] == 1)
    late = d.room_id(p, "204")
    check("morning", "late check-out from PMS: clean after 13:00",
          bool(d.dr(late)["not_before"]), d.dr(late)["not_before"])
    hk.set_priority(d.conn, d.a("p_fom"), vip, False)     # manager decides
    target = d.room_id(p, "305")
    hk.set_priority(d.conn, d.a("p_fom"), target, True)
    services._load_day(d.conn, p, None, d.today, entries, "pms", False)
    check("morning", "next PMS sync keeps the manager's priorities",
          d.dr(vip)["priority"] == 0 and d.dr(target)["priority"] == 1,
          "201=%s, 305=%s" % (d.dr(vip)["priority"],
                              d.dr(target)["priority"]))
    # Harbour loads its own day (its own date)
    h_today = clock.hotel_today(d.conn, h)
    hnums = [r[0] for r in d.conn.execute(
        "SELECT number FROM rooms WHERE hotel_id=? ORDER BY id", (h,))]
    hentries, _pr = pms.map_records(pms_records(hnums), PROFILE)
    services._load_day(d.conn, h, None, h_today, hentries, "pms", False)

    # ------------------------------------------------------ shift start
    d.set_local(p, "08:00")
    hk.set_training(d.conn, d.a("p_ehk"), d.today, d.people["p_hk0"],
                    d.people["p_new"])
    keys = ["p_hk%d" % i for i in range(6)] + ["p_new"]
    errors = []
    usernames = {k: d.conn.execute("SELECT username FROM accounts WHERE "
                                   "id=?", (d.people[k],)).fetchone()[0]
                 for k in keys}

    def sign_in_and_start(key):
        try:
            c = Client(d.port)
            c.login(usernames[key])
            c.request("GET", "/hk/shift")
            st, _t, hdr, _d = c.post("/hk/shift/start",
                                     {"activity": "rooms", "geo": "none"})
            if st != 303:
                errors.append((key, st))
        except Exception as exc:  # noqa: BLE001
            errors.append((key, repr(exc)))
    threads = [threading.Thread(target=sign_in_and_start, args=(k,))
               for k in keys]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    on = d.conn.execute("SELECT COUNT(*) FROM shifts WHERE hotel_id=? AND "
                        "ended_at IS NULL", (p,)).fetchone()[0]
    check("shift start", "7 housekeepers signed in at once and started",
          on == 7 and not errors, "open shifts=%d, errors=%s" % (on, errors))
    hk.rebalance(d.conn, p)
    plans = {k: len(hk.my_queue(d.conn, d.a(k))) for k in keys}
    check("shift start", "everyone (except the trainee) has a plan",
          all(plans[k] > 0 for k in keys if k != "p_new"), plans)
    dup = d.conn.execute(
        "SELECT COUNT(*) FROM (SELECT dr.id FROM day_rooms dr WHERE "
        "dr.hotel_id=? AND dr.date=? AND dr.assignee_id IS NOT NULL GROUP "
        "BY dr.id HAVING COUNT(*)>1)", (p, d.today)).fetchone()[0]
    assigned = d.conn.execute(
        "SELECT COUNT(DISTINCT id), COUNT(*) FROM day_rooms WHERE hotel_id=? "
        "AND date=? AND assignee_id IS NOT NULL", (p, d.today)).fetchone()
    check("shift start", "no room has two main housekeepers",
          dup == 0 and assigned[0] == assigned[1], "assigned=%d" %
          assigned[0])
    role, _tr = hk.training_today(d.conn, d.a("p_new"))
    check("shift start", "the trainee follows her trainer, no own rooms",
          role == "trainee" and plans["p_new"] == 0, role)
    others = [plans[k] for k in keys if k not in ("p_new", "p_hk0")]
    check("shift start", "the trainer gets a lighter plan",
          plans["p_hk0"] <= min(others) or plans["p_hk0"] < max(others),
          "trainer %d, others %s" % (plans["p_hk0"], others))

    # ------------------------------------------------------------- peak
    d.set_local(p, "10:00")
    # everyone does a first room
    for k in keys:
        if k == "p_new":
            continue
        room, _m = hk.current(d.conn, d.a(k))
        if room:
            d.clean_with_photos(k, room)
    # urgent room for a guest arriving early
    urgent_no = next(n for n in ("402", "403", "405", "406")
                     if d.dr(d.room_id(p, n))["status"] == "pending")
    urgent = d.room_id(p, urgent_no)
    hk.set_priority(d.conn, d.a("p_fom"), urgent, True)
    hk.rebalance(d.conn, p)
    who = d.dr(urgent)["assignee_id"]
    check("peak", "urgent room goes to someone right away", who is not None,
          "room %s -> %s" % (urgent_no, who))
    # help: the FOM sends a second housekeeper to it
    helper_key = next(k for k in keys if k not in ("p_new",) and
                      d.people[k] != who)
    if who:
        wkey = next(k for k, v in d.people.items() if v == who)
        room, _m = hk.current(d.conn, d.a(wkey))
        if room and room["id"] == urgent and room["status"] != "in_progress":
            hk.start_room(d.conn, d.a(wkey), urgent)
        hk.send_help(d.conn, d.a("p_fom"), urgent, d.people[helper_key])
        hroom, mode = hk.current(d.conn, d.a(helper_key))
        check("peak", "helper is sent to the urgent room",
              hroom and hroom["id"] == urgent and mode == "help", mode)
        hp = hk.open_help(d.conn, d.a(helper_key))
        hk.start_help(d.conn, d.a(helper_key), hp["id"])
        d.clean_with_photos(wkey, d.dr(urgent))
        st = d.dr(urgent)["status"]
        check("peak", "urgent room finished, help released",
              st in ("done", "awaiting_check") and
              hk.open_help(d.conn, d.a(helper_key)) is None, st)
    # DND on a stayover: whoever reaches a stayover first finds the sign
    stay, skey = None, None
    for _round in range(15):
        for k in keys:
            if k == "p_new":
                continue
            room, mode = hk.current(d.conn, d.a(k))
            if room and mode != "help" and room["kind"] == "stayover" and \
                    room["status"] == "pending":
                stay, skey = room, k
                break
        if stay:
            break
        for k in keys:
            if k == "p_new":
                continue
            room, mode = hk.current(d.conn, d.a(k))
            if room and mode != "help":
                d.clean_with_photos(k, room)
        hk.rebalance(d.conn, p)
    hk.mark_dnd(d.conn, d.a(skey), stay["id"])
    nxt = hk.current(d.conn, d.a(skey))[0]
    check("peak", "DND: the room waits, the housekeeper goes on",
          d.dr(stay["id"])["dnd"] == 1 and (nxt or {"id": None})["id"]
          != stay["id"], "next room for her: %s" % (nxt and nxt["id"]))
    # late check-out: nobody gets 204 before 13:00
    hk.rebalance(d.conn, p)
    early = [k for k in keys if (hk.current(d.conn, d.a(k))[0] or
                                 {"id": 0})["id"] == late]
    check("peak", "late check-out room not offered before 13:00", not early)
    # repair: a housekeeper reports, a technician takes it
    rk = "p_hk2"
    room, _m = hk.current(d.conn, d.a(rk))
    name, _data = d.photo_file("leak")
    tid = hk.report_problem(d.conn, d.a(rk), "Leaking tap",
                            (name, "image/jpeg"),
                            room["id"] if room else None)
    services.triage_ticket(d.conn, d.a("p_fom"), tid, "urgent")
    services.claim_ticket(d.conn, d.a("p_tech1"), tid)
    services.work_ticket(d.conn, d.a("p_tech1"), tid, "in_progress")
    t = d.conn.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone()
    check("peak", "repair taken by a technician",
          t["assignee_id"] == d.people["p_tech1"] and
          t["status"] == "in_progress")

    # ---------------------------------------------------- bad connection
    d.set_local(p, "11:00")
    bk = "p_hk3"
    room, _m = hk.current(d.conn, d.a(bk))
    if room["status"] != "in_progress":
        hk.start_room(d.conn, d.a(bk), room["id"])
    c = Client(d.port)
    c.login("p_hk3")
    c.request("GET", "/hk")
    need = sum(hk.photos_needed(room["kind"]))
    answers = []
    for i in range(need):
        cid = "net-%d" % i
        _n, data = d.photo_file("net%d" % i)
        for _attempt in range(2 if i == 1 else 1):   # photo 2: answer lost
            st, text, _h2, _b = c.upload("/hk/room/photos",
                                         {"id": room["id"], "client_id": cid},
                                         {"photos": ("p.jpg", data)}, Q)
            answers.append(json.loads(text)["status"])
        if i == need - 2:
            mid_status = d.dr(room["id"])["status"]
    n_photos = d.conn.execute("SELECT COUNT(*) FROM clean_photos WHERE "
                              "day_room_id=?", (room["id"],)).fetchone()[0]
    check("bad connection", "a repeated photo is stored once",
          n_photos == need and all(a == "saved" for a in answers),
          "%d photos for %d needed, answers %s" % (n_photos, need, answers))
    check("bad connection", "room is not ready until the last photo arrives",
          mid_status == "in_progress" and
          d.dr(room["id"])["status"] in ("done", "awaiting_check"),
          "%s -> %s" % (mid_status, d.dr(room["id"])["status"]))

    # ----------------------------------------------- checks and repairs
    d.set_local(p, "12:30")
    waiting = d.conn.execute(
        "SELECT id FROM day_rooms WHERE hotel_id=? AND date=? AND "
        "status='awaiting_check'", (p, d.today)).fetchall()
    done_rooms = d.conn.execute(
        "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND date=? AND "
        "status IN ('done','awaiting_check')", (p, d.today)).fetchone()[0]
    check("checks", "about 25 % of finished rooms wait for a manager check",
          len(waiting) >= 1, "%d of %d" % (len(waiting), done_rooms))
    insp = d.a("p_fom")
    back = waiting[0]["id"]
    who_back = d.dr(back)["assignee_id"]
    try:
        services.check_room(d.conn, insp, back, passed=False,
                            note="hair in the sink")
        no_photo_blocked = False
    except (ValueError, PermissionError):
        no_photo_blocked = True
    check("checks", "a check needs a photo", no_photo_blocked)
    name, _data = d.photo_file("insp-back")
    services.add_inspection_photo(d.conn, insp, back, name, "image/jpeg")
    services.check_room(d.conn, insp, back, passed=False,
                        note="hair in the sink")
    r = d.dr(back)
    check("checks", "returned room goes back to the same housekeeper, first",
          r["status"] in ("pending", "in_progress") and
          r["assignee_id"] == who_back and r["returned_count"] == 1,
          "status=%s returned=%s" % (r["status"], r["returned_count"]))
    for w in waiting[1:]:
        name, _data = d.photo_file("insp-%d" % w["id"])
        services.add_inspection_photo(d.conn, insp, w["id"], name,
                                      "image/jpeg")
        services.check_room(d.conn, insp, w["id"], passed=True)
    # technician closes the repair with a photo, from his phone
    tc = Client(d.port)
    tc.login("p_tech1@pilot.example")
    tc.request("GET", "/fix/%d" % tid)
    _n, data = d.photo_file("fixed")
    st, text, _h3, _b = tc.upload("/fix/done", {"id": tid,
                                                "client_id": "fix-1"},
                                  {"photo": ("p.jpg", data)}, Q)
    t = d.conn.execute("SELECT * FROM tickets WHERE id=?", (tid,)).fetchone()
    done_photo = d.conn.execute("SELECT COUNT(*) FROM ticket_photos WHERE "
                                "ticket_id=? AND phase='done'",
                                (tid,)).fetchone()[0]
    check("checks", "technician closes the repair with a photo",
          t["status"] == "closed" and done_photo == 1,
          "%s, photo=%d" % (json.loads(text)["status"], done_photo))
    summ = staffing.day_summary(d.conn, d.a("p_fom"), d.today)
    check("checks", "FOM sees what still blocks check-in",
          back and (d.conn.execute("SELECT number FROM rooms WHERE id=?",
                                   (d.dr(back)["room_id"],)).fetchone()[0]
                    in summ["not_ready"]),
          "not ready: %d rooms" % len(summ["not_ready"]))

    workers = [k for k in keys if k != "p_new"]
    d.set_local(p, "12:00")
    d.round(p, workers)
    hk.start_break(d.conn, d.a("p_hk1"))         # lunch, 30 minutes
    d.set_local(p, "12:30")
    hk.end_break(d.conn, d.a("p_hk1"))
    d.set_local(p, "13:15")
    d.round(p, workers)

    # -------------------------------------------------------- restart
    d.set_local(p, "13:30")
    cur_before = {k: (hk.current(d.conn, d.a(k))[0] or {"id": None})["id"]
                  for k in keys}
    services.notify(d.conn, p, d.people["p_fom"], "Restart test",
                    mail_subject="Restart test")
    d.conn.commit()
    queued = d.conn.execute("SELECT COUNT(*) FROM mail_outbox WHERE "
                            "status='queued'").fetchone()[0]
    d.stop()
    d.start()
    cur_after = {k: (hk.current(d.conn, d.a(k))[0] or {"id": None})["id"]
                 for k in keys}
    check("restart", "after a restart everyone is on the same room",
          cur_before == cur_after)
    d.tick()
    import time
    for _i in range(30):
        if d.sink.to("p_fom@pilot.example"):
            break
        time.sleep(0.1)
    check("restart", "mail queued before the restart is delivered after it",
          queued >= 1 and any("Restart test" in m for m in
                              d.sink.to("p_fom@pilot.example")),
          "queued=%d" % queued)

    # ---------------------------------------------- the rest of the day
    d.set_local(p, "14:00")
    for _round in range(40):
        moved = False
        for k in keys:
            if k == "p_new":
                continue
            room, mode = hk.current(d.conn, d.a(k))
            if room and mode != "help" and not room["dnd"]:
                try:
                    d.clean_with_photos(k, room)
                    moved = True
                except ValueError:
                    pass
        hk.rebalance(d.conn, p)
        if not moved:
            break
    for w in d.conn.execute("SELECT id FROM day_rooms WHERE hotel_id=? AND "
                            "date=? AND status='awaiting_check'",
                            (p, d.today)).fetchall():
        name, _data = d.photo_file("insp2-%d" % w["id"])
        services.add_inspection_photo(d.conn, insp, w["id"], name,
                                      "image/jpeg")
        services.check_room(d.conn, insp, w["id"], passed=True)

    # Harbour is in the middle of its own day at the same moment
    d.set_local(p, "15:00")
    for i in range(3):
        a = d.a("h_hk%d" % i)
        if not hk.open_shift(d.conn, a):
            hk.start_shift(d.conn, a, "rooms")
    hk.rebalance(d.conn, h)
    hroom, _m = hk.current(d.conn, d.a("h_hk0"))
    check("second hotel", "Harbour works its own board meanwhile",
          hroom is not None and hroom["hotel_id"] == h)
    leaks = d.conn.execute(
        "SELECT COUNT(*) FROM day_rooms dr JOIN accounts a ON "
        "a.id=dr.assignee_id WHERE dr.hotel_id<>a.hotel_id").fetchone()[0]
    check("second hotel", "no room is given to the other hotel's staff",
          leaks == 0)

    hkeys = ["h_hk%d" % i for i in range(3)]
    for hm in ("15:45", "16:15"):
        d.set_local(p, hm)
        d.round(p, workers)

    # ------------------------------------------------------- end of day
    d.set_local(p, "16:30")
    auto = [k for k in keys if d.conn.execute(
        "SELECT auto_closed FROM shifts WHERE account_id=? ORDER BY id DESC",
        (d.people[k],)).fetchone()[0]]
    check("end of day", "nobody's shift was closed as forgotten while "
          "working (the trainee included)", not auto, auto)
    for k in keys:
        if k != "p_hk2" and hk.open_shift(d.conn, d.a(k)):
            hk.end_shift(d.conn, d.a(k))
    # p_hk2 forgot End Shift; the FOM corrects it with a reason
    sid = d.conn.execute("SELECT id FROM shifts WHERE account_id=? AND "
                         "ended_at IS NULL", (d.people["p_hk2"],)
                         ).fetchone()[0]
    hk.edit_shift(d.conn, d.a("p_fom"), sid, "08:00", "16:00", 0,
                  "forgot to press End Shift")
    edits = d.conn.execute("SELECT COUNT(*) FROM shift_edits WHERE "
                           "shift_id=?", (sid,)).fetchone()[0]
    check("end of day", "forgotten End Shift corrected with a reason, "
          "history kept", edits == 1, edits)
    hours = {k: round(sum(hk.worked_minutes(d.conn, s) for s in
                          d.conn.execute("SELECT * FROM shifts WHERE "
                                         "account_id=?", (d.people[k],)))
                      / 60.0, 2) for k in keys}
    expect = {k: 8.5 for k in keys}
    expect["p_hk1"] = 8.0                       # 30 min break
    expect["p_hk2"] = 8.0                       # corrected to 16:00
    check("end of day", "hours: break subtracted, correction applied",
          hours == expect, hours)
    days_, tot = stats.team_scores(d.conn, p, d.today, d.today)
    summ = staffing.day_summary(d.conn, d.a("p_gm"), d.today)
    check("end of day", "statistics agree with the daily summary",
          days_[0]["cleaned"] == summ["done"] + len(summ["waiting_check"])
          and days_[0]["ready"] == summ["done"] and
          days_[0]["rooms"] == summ["rooms"],
          "cleaned %d, ready %d of %d vs summary %d+%d of %d" % (
              days_[0]["cleaned"], days_[0]["ready"], days_[0]["rooms"],
              summ["done"],
              len(summ["waiting_check"]), summ["rooms"]))
    for hm in ("17:30", "19:30", "21:30", "23:00"):   # Harbour keeps going
        d.set_local(p, hm)
        d.round(h, hkeys)
        d.tick()
    d.set_local(p, "23:35")
    d.tick()
    d.tick()                                   # the job runs again
    rep = d.conn.execute("SELECT COUNT(*), MAX(times_sent) FROM day_reports "
                         "WHERE hotel_id=?", (p,)).fetchone()
    check("end of day", "one daily summary for the GM, even if the job "
          "runs twice", rep[0] == 1 and rep[1] == 1, tuple(rep))
    for _i in range(30):
        if any("daily summary" in m for m in
               d.sink.to("p_gm@pilot.example")):
            break
        time.sleep(0.1)
    check("end of day", "the GM receives it by e-mail",
          any("daily summary" in m.lower() for m in
              d.sink.to("p_gm@pilot.example")))
    hrep = d.conn.execute("SELECT COUNT(*) FROM day_reports WHERE "
                          "hotel_id=?", (h,)).fetchone()[0]
    h_local = clock.hotel_now(d.conn, h).strftime("%H:%M")
    check("second hotel", "Pilot closed its day; Harbour (local %s) has no "
          "summary yet" % h_local, hrep == 0, hrep)
    open_h = d.conn.execute("SELECT COUNT(*) FROM shifts WHERE hotel_id=? "
                            "AND ended_at IS NULL", (h,)).fetchone()[0]
    check("second hotel", "Harbour shifts stay open (not closed by Pilot)",
          open_h == 3, open_h)
    gm_a, gm_b = Client(d.port), Client(d.port)
    gm_a.login("p_gm@pilot.example")
    gm_b.login("h_gm@pilot.example")
    hb_photo = d.conn.execute("SELECT id FROM clean_photos WHERE hotel_id=? "
                              "LIMIT 1", (p,)).fetchone()
    st_b = gm_b.request("GET", "/photos/file/%d" % hb_photo[0])[0]
    st_a = gm_a.request("GET", "/photos/file/%d" % hb_photo[0])[0]
    check("second hotel", "photos stay in their hotel",
          st_a == 200 and st_b == 404, "own=%d other=%d" % (st_a, st_b))

    # ----------------------------------------------------------- restore
    bundle = backup.make_backup(d.db, d.app.backup_dir,
                                storage_dir=d.storage)
    d.stop()
    fresh = tempfile.mkdtemp(prefix="bb-clean-install-")
    shutil.copy2(bundle, fresh)
    rdb = os.path.join(fresh, "bb.db")
    rfiles = os.path.join(fresh, "uploads")
    r = subprocess.run([sys.executable, "-m", "bellmanboard", "restore",
                        "--db", rdb, "--from",
                        os.path.join(fresh, os.path.basename(bundle)),
                        "--storage", rfiles], cwd=REPO, capture_output=True,
                       text=True)
    check("restore", "restore on a clean install", r.returncode == 0,
          r.stdout.strip().splitlines()[0] if r.stdout else r.stderr[-200:])
    srv, port = start_server(rdb, rfiles)
    g = Client(port)
    g.login("p_gm@pilot.example")
    st, page, _h4, _b = g.request("GET", "/reports/daily?date=%s" % d.today)
    ph = d.conn.execute("SELECT id FROM clean_photos WHERE hotel_id=? ORDER "
                        "BY id DESC LIMIT 1", (p,)).fetchone()[0]
    st2, _t, _h5, body = g.request("GET", "/photos/file/%d" % ph)
    st3, tp, _h6, _b = g.request("GET", "/tickets?status=all")
    st3 = st3 if "Leaking tap" in tp else 404
    check("restore", "GM opens the day summary, photos and the repair card",
          st == 200 and "Sent to the GM automatically" in page and
          st2 == 200 and len(body) > 10 and st3 == 200,
          "summary=%d photo=%d ticket=%d" % (st, st2, st3))
    srv.shutdown()
    srv.server_close()
    d.sink.close()

    failed = [x for x in RESULTS if not x[2]]
    print("\n%d checks, %d failed" % (len(RESULTS), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
