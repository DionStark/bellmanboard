"""A virtual month of work for one hotel, through the app's own functions.

    BB_TEST_PASSWORD=<pw> python3 tools/simulate_month.py \
        --db <copy.db> --storage <copy/uploads> --hotel <id> \
        --days 30 --seed 1

The month ends yesterday (hotel time); every day is lived with the same
service calls the web app makes: the morning PMS load (pms.map_records +
services._load_day), shifts, cleanings with photos, breaks, DND, guests
still in, urgent rooms, help, manager checks, repair tickets and the
night scheduler (scheduler.run_once).  The clock only moves through
clock.set_now.  No SQL touches the app's tables from here.

People are fictitious.  The seed hotel brings maria/anna/sofia; five
more housekeepers (olga, petra, lucia, emma, ivana) are created through
auth.create_account when missing, with the BB_TEST_PASSWORD password.
Mail never leaves: BB_SMTP_HOST is removed from the environment, so
everything the month produces stays in the outbox for the caller to
clean up on the copy.
"""
import argparse
import hashlib
import os
import random
import sys
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, REPO)
os.environ.setdefault("BB_PBKDF2_ROUNDS", "1000")
os.environ.pop("BB_SMTP_HOST", None)          # nothing is sent, ever

from bellmanboard import auth, clock, db, hk, pms, scheduler, services  # noqa: E402

PROFILE = {"room_field": "Room", "kind_field": "Status",
           "kind_values": {"Departure": "checkout", "Stayover": "stayover",
                           "Arrival": "arrival", "Vacant": "vacant_clean"},
           "priority_field": "VIP", "priority_values": ["yes"],
           "after_field": "LateCO"}

EXTRA_HK = [("olga", "Olga Sim"), ("petra", "Petra Sim"),
            ("lucia", "Lucia Sim"), ("emma", "Emma Sim"),
            ("ivana", "Ivana Sim")]
TICKET_TITLES = ["Leaking tap", "Broken lamp", "AC not cooling",
                 "TV remote missing", "Clogged drain", "Door lock battery",
                 "No hot water", "Curtain rail loose", "Safe will not open",
                 "Window latch broken", "Shower head dripping",
                 "Flickering light"]


def acct(conn, account_id):
    row = dict(conn.execute("SELECT * FROM accounts WHERE id=?",
                            (account_id,)).fetchone())
    row["_caps"] = services.effective_caps(conn, row)
    return row


def acct_by(conn, hotel, role=None, email=None, username=None):
    q = "SELECT id FROM accounts WHERE hotel_id=?"
    args = [hotel]
    if role:
        q += " AND role=?"
        args.append(role)
    if email:
        q += " AND email=?"
        args.append(email)
    if username:
        q += " AND username=?"
        args.append(username)
    row = conn.execute(q + " LIMIT 1", args).fetchone()
    return acct(conn, row[0]) if row else None


class Sim:
    def __init__(self, db_path, storage, hotel, days, seed):
        self.db_path = db_path
        self.storage = storage
        self.hotel = hotel
        self.days = days
        self.rng = random.Random(seed)
        self.conn = db.connect(db_path)
        self.backup_dir = os.path.join(os.path.dirname(
            os.path.abspath(db_path)), "backups")
        os.makedirs(storage, exist_ok=True)
        os.makedirs(self.backup_dir, exist_ok=True)
        self.tz = clock.hotel_tz(self.conn, hotel)
        self.stats = {"shifts": 0, "cleaned": 0, "tickets": 0, "dnd": 0,
                      "guests_in": 0, "checks": 0, "returned": 0,
                      "forgot_edits": 0, "help": 0, "queued_photos": 0}
        self.open_tickets = []          # dicts: id, born (day index)
        self.prepare_people()

    # ------------------------------------------------------------ people
    def prepare_people(self):
        conn, hotel = self.conn, self.hotel
        owner = conn.execute("SELECT id FROM accounts WHERE role='OWNER' "
                             "LIMIT 1").fetchone()[0]
        self.owner = acct(conn, owner)
        password = os.environ.get("BB_TEST_PASSWORD", "sim-month-2026")
        self.hks = []
        for row in conn.execute(
                "SELECT id FROM accounts WHERE hotel_id=? AND "
                "role='HOUSEKEEPER' AND active=1 ORDER BY id", (hotel,)):
            self.hks.append(acct(conn, row[0]))
        have = {a["username"] for a in self.hks}
        for username, name in EXTRA_HK:
            if username in have:
                continue
            aid = auth.create_account(
                conn, email="", full_name=name, role="HOUSEKEEPER",
                password=password, hotel_id=hotel,
                created_by=self.owner["id"], username=username)
            self.hks.append(acct(conn, aid))
        self.fom = acct_by(conn, hotel, role="FOM")
        self.gm = acct_by(conn, hotel, role="GM")
        self.checker = acct_by(conn, hotel, role="CHECKER") or self.fom
        self.techs = [acct(conn, r[0]) for r in conn.execute(
            "SELECT id FROM accounts WHERE hotel_id=? AND "
            "role='MAINTENANCE' AND active=1 ORDER BY id", (hotel,))]
        self.rooms = [r[0] for r in conn.execute(
            "SELECT number FROM rooms WHERE hotel_id=? ORDER BY id",
            (hotel,))]

    # ------------------------------------------------------------ helpers
    def set_local(self, day, hm):
        h, m = map(int, hm.split(":"))
        clock.set_now(datetime(day.year, day.month, day.day, h, m,
                               tzinfo=self.tz))

    def photo(self, tag):
        name = "sim-%s.jpg" % hashlib.sha1(tag.encode()).hexdigest()[:20]
        path = os.path.join(self.storage, name)
        if not os.path.exists(path):
            with open(path, "wb") as fh:
                fh.write(b"\xff\xd8\xff\xe0" + tag.encode() * 40)
        return name

    def dr(self, day_room_id):
        return self.conn.execute("SELECT * FROM day_rooms WHERE id=?",
                                 (day_room_id,)).fetchone()

    def clean_room(self, who, room, tag):
        conn = self.conn
        hk.touch(conn, who)
        if room["status"] != "in_progress":
            hk.start_room(conn, who, room["id"])
        need = sum(hk.photos_needed(room["kind"]))
        if not need:
            hk.stop_room(conn, who, room["id"])
        else:
            names = [(self.photo("%s-%s-%d" % (tag, room["id"], i)),
                      "image/jpeg") for i in range(need)]
            hk.add_photos(conn, who, room["id"], names)
        self.stats["cleaned"] += 1
        self.day_counts[who["id"]] = self.day_counts.get(who["id"], 0) + 1

    def tick(self):
        scheduler.run_once(self.db_path, self.backup_dir, self.storage)
        self.conn.close()
        self.conn = db.connect(self.db_path)

    # ------------------------------------------------------------ one day
    def pms_records(self, day):
        rng = self.rng
        weekday = day.weekday()                     # Mon=0 .. Sun=6
        occupancy = {0: .62, 1: .60, 2: .64, 3: .70,
                     4: .86, 5: .92, 6: .78}[weekday]
        records = []
        vip_room = rng.choice(self.rooms) if rng.random() < .5 else None
        late = set(rng.sample(self.rooms, rng.randint(0, 2)))
        for n in self.rooms:
            if rng.random() < occupancy:
                state = "Departure" if rng.random() < .45 else "Stayover"
            else:
                state = "Arrival" if rng.random() < .3 else "Vacant"
            rec = {"Room": n, "Status": state, "VIP": "", "LateCO": ""}
            if n == vip_room and state != "Vacant":
                rec["VIP"] = "Yes"
            if n in late and state == "Departure":
                rec["LateCO"] = "1:00 PM"
            records.append(rec)
        return records

    def run_day(self, day, index):
        conn, hotel, rng = self.conn, self.hotel, self.rng
        day_s = day.isoformat()
        queue_day = index in (9, 21)                # bad-connection days
        forgot_day = index in (6, 16, 26)           # forgotten End Shift
        self.day_counts = {}

        # --- morning load
        self.set_local(day, "06:30")
        entries, _problems = pms.map_records(self.pms_records(day), PROFILE)
        services._load_day(conn, hotel, None, day_s, entries, "pms", False)
        board = {r["id"]: dict(r) for r in conn.execute(
            "SELECT * FROM day_rooms WHERE hotel_id=? AND date=?",
            (hotel, day_s))}
        dnd_ids = {r["id"] for r in board.values()
                   if r["kind"] == "stayover" and rng.random() < .25}
        dnd_ids = set(list(dnd_ids)[:3])
        guests_ids = {r["id"] for r in board.values()
                      if r["kind"] == "checkout" and rng.random() < .12}

        # --- shifts start, staggered 07:30-09:00
        crew = rng.sample(self.hks, rng.randint(4, len(self.hks)))
        queue_victim = crew[0] if queue_day else None
        reserved_id = None          # armed at 11:00 on bad-connection days
        minute = 7 * 60 + 30
        for who in crew:
            minute += rng.randint(0, 18)
            self.set_local(day, "%02d:%02d" % (minute // 60, minute % 60))
            hk.start_shift(conn, who, "rooms")
            self.stats["shifts"] += 1
        hk.rebalance(conn, hotel)

        # --- tickets: new reports in the morning, work on the pool
        self.ticket_work(day, index, crew)

        # --- urgent room + help, mid-morning
        self.set_local(day, "10:00")
        pending = [r for r in self.board(day_s)
                   if r["status"] == "pending" and r["kind"] in
                   ("checkout", "arrival")]
        helper_done = False
        if pending and rng.random() < .8:
            urgent = rng.choice(pending)
            hk.set_priority(conn, self.fom, urgent["id"], True)
            hk.rebalance(conn, hotel)
            urgent = self.dr(urgent["id"])
            if urgent["assignee_id"] and rng.random() < .6:
                main_a = acct(conn, urgent["assignee_id"])
                helper = next((w for w in crew
                               if w["id"] != urgent["assignee_id"]), None)
                if helper is not None:
                    try:
                        room, _m = hk.current(conn, main_a)
                        if room and room["id"] == urgent["id"] and \
                                room["status"] != "in_progress":
                            hk.start_room(conn, main_a, urgent["id"])
                        hk.send_help(conn, self.fom, urgent["id"],
                                     helper["id"])
                        hp = hk.open_help(conn, helper)
                        hk.start_help(conn, helper, hp["id"])
                        self.clean_room(main_a, self.dr(urgent["id"]),
                                        "urgent-%s" % day_s)
                        self.stats["help"] += 1
                        helper_done = True
                    except ValueError:
                        pass

        # --- cleaning rounds until ~16:30
        deferred = None                              # (account, room_id)
        guests_done = set()                          # marked once per day
        broke = set()
        clock_min = 10 * 60
        for _round in range(34):
            clock_min += rng.randint(16, 28)
            if clock_min >= 16 * 60 + 30:
                break
            self.set_local(day, "%02d:%02d" % (clock_min // 60,
                                               clock_min % 60))
            if queue_day and reserved_id is None and clock_min >= 11 * 60:
                photo_rooms = [r for r in self.board(day_s)
                               if r["status"] == "pending" and
                               sum(hk.photos_needed(r["kind"])) > 0]
                if photo_rooms:
                    reserved_id = rng.choice(photo_rooms)["id"]
                    try:
                        hk.give_room(conn, self.fom, reserved_id,
                                     queue_victim["id"])
                    except ValueError:
                        pass
            if clock_min >= 12 * 60 and len(broke) < 3:
                for who in crew:
                    if who["id"] not in broke and rng.random() < .5:
                        try:
                            hk.start_break(conn, who)
                            broke.add(who["id"])
                        except ValueError:
                            pass
            if clock_min >= 12 * 60 + 30:
                for who in crew:
                    if who["id"] in broke:
                        try:
                            hk.end_break(conn, who)
                            broke.discard(who["id"])
                        except ValueError:
                            pass
            for who in crew:
                if deferred and deferred[0]["id"] == who["id"]:
                    continue
                room, mode = hk.current(conn, who)
                if room is None or mode == "help":
                    continue
                if room["id"] in dnd_ids and not room["dnd"]:
                    try:
                        hk.mark_dnd(conn, who, room["id"])
                        self.stats["dnd"] += 1
                    except ValueError:
                        pass
                    continue
                if room["id"] in guests_ids and \
                        room["id"] not in guests_done and \
                        room["status"] == "pending":
                    guests_done.add(room["id"])
                    try:
                        hk.mark_guests_in(conn, who, room["id"])
                        self.stats["guests_in"] += 1
                    except ValueError:
                        pass
                    continue
                if room["dnd"]:
                    continue
                if queue_day and deferred is None and \
                        queue_victim is not None and \
                        who["id"] == queue_victim["id"] and \
                        room["id"] == reserved_id and \
                        self.day_counts.get(who["id"], 0) >= 1:
                    hk.touch(conn, who)
                    if room["status"] != "in_progress":
                        hk.start_room(conn, who, room["id"])
                    deferred = (who, room["id"])
                    continue
                try:
                    self.clean_room(who, room, "%s-r%d" % (day_s, _round))
                except ValueError:
                    pass
            hk.rebalance(conn, hotel)

        # --- a bad-connection day may reach the evening with the
        # reserved room still untouched: she starts it only now
        if queue_day and deferred is None and queue_victim is not None \
                and reserved_id is not None and \
                hk.open_shift(conn, queue_victim):
            room = self.dr(reserved_id)
            if room["status"] in ("pending", "in_progress"):
                try:
                    hk.give_room(conn, self.fom, reserved_id,
                                 queue_victim["id"])
                    if room["status"] != "in_progress":
                        hk.start_room(conn, queue_victim, reserved_id)
                    deferred = (queue_victim, reserved_id)
                except ValueError:
                    pass

        # --- queued photos land in the evening
        if deferred is not None:
            who, room_id = deferred
            self.set_local(day, "17:30")
            room = self.dr(room_id)
            need = sum(hk.photos_needed(room["kind"]))
            names = [(self.photo("queued-%s-%d" % (room_id, i)),
                      "image/jpeg") for i in range(need)]
            hk.add_photos(conn, who, room_id, names)
            self.stats["queued_photos"] += 1
            self.stats["cleaned"] += 1

        # --- manager checks (~25 % are picked by the app itself)
        self.set_local(day, "15:45")
        self.inspections(day_s)
        hk.rebalance(conn, hotel)

        # --- end of shifts
        self.set_local(day, "16:45")
        forgetter = rng.choice(crew) if forgot_day else None
        for who in crew:
            if forgetter and who["id"] == forgetter["id"]:
                continue
            if deferred is not None and who["id"] == deferred[0]["id"]:
                self.set_local(day, "17:45")   # she waited for the queue
            if hk.open_shift(conn, who):
                try:
                    hk.end_shift(conn, who)
                except ValueError:
                    pass
        if forgetter is not None:
            sid = conn.execute(
                "SELECT id FROM shifts WHERE account_id=? AND "
                "ended_at IS NULL", (forgetter["id"],)).fetchone()
            if sid:
                self.set_local(day, "18:05")
                hk.edit_shift(conn, self.fom, sid[0], "08:00", "16:30", 30,
                              "forgot to press End Shift")
                self.stats["forgot_edits"] += 1

        # --- evening jobs (after the shifts: the idle-shift closer in a
        # midday run would swallow the forgotten shift before the FOM
        # can correct it), then the night run at 23:35
        self.set_local(day, "18:20")
        self.tick()
        conn = self.conn
        self.set_local(day, "23:35")
        self.tick()
        self.finish_spot_checks(day_s)

    def board(self, day_s):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM day_rooms WHERE hotel_id=? AND date=?",
            (self.hotel, day_s))]

    def inspections(self, day_s):
        conn, rng = self.conn, self.rng
        waiting = [r for r in self.board(day_s)
                   if r["status"] == "awaiting_check"]
        for room in waiting:
            name = self.photo("insp-%s-%s" % (day_s, room["id"]))
            services.add_inspection_photo(conn, self.checker, room["id"],
                                          name, "image/jpeg")
            passed = rng.random() > .15
            services.check_room(conn, self.checker, room["id"],
                                passed=passed,
                                note="" if passed else "bathroom mirror")
            self.stats["checks"] += 1
            if not passed:
                self.stats["returned"] += 1
                room = self.dr(room["id"])
                if room["assignee_id"]:
                    who = acct(conn, room["assignee_id"])
                    if hk.open_shift(conn, who):
                        try:
                            self.clean_room(who, room,
                                            "redo-%s" % day_s)
                        except ValueError:
                            pass
                room = self.dr(room["id"])
                if room["status"] == "awaiting_check":
                    name = self.photo("insp2-%s-%s" % (day_s, room["id"]))
                    services.add_inspection_photo(conn, self.checker,
                                                  room["id"], name,
                                                  "image/jpeg")
                    services.check_room(conn, self.checker, room["id"],
                                        passed=True)
                    self.stats["checks"] += 1

    def finish_spot_checks(self, day_s):
        try:
            tasks = services.list_spot_checks(self.conn, self.fom, day_s)
        except Exception:                            # noqa: BLE001
            return
        for t in tasks:
            t = dict(t)
            if t["status"] != "pending":
                continue
            try:
                who = acct(self.conn, t["assignee_id"]) \
                    if t["assignee_id"] else self.checker
                name = self.photo("spot-%s" % t["id"])
                services.complete_spot_check(self.conn, who, t["id"], name,
                                             "image/jpeg")
            except Exception:                        # noqa: BLE001
                pass

    # ------------------------------------------------------------ tickets
    def ticket_work(self, day, index, crew):
        conn, rng = self.conn, self.rng
        # new reports: 0-3, by a housekeeper on shift
        for _ in range(rng.randint(0, 3)):
            who = rng.choice(crew)
            room, _m = hk.current(conn, who)
            name = self.photo("ticket-%s-%d" % (day.isoformat(), _))
            try:
                tid = hk.report_problem(
                    conn, who, rng.choice(TICKET_TITLES),
                    (name, "image/jpeg"), room["id"] if room else None)
            except ValueError:
                continue
            self.open_tickets.append({"id": tid, "born": index})
            self.stats["tickets"] += 1
            r = rng.random()
            services.triage_ticket(conn, self.fom, tid,
                                   "urgent" if r < .3 else
                                   "deferred" if r < .45 else "")
        # work the pool: assign, start, close over 1-2 days
        still_open = []
        for t in self.open_tickets:
            age = index - t["born"]
            row = conn.execute("SELECT * FROM tickets WHERE id=?",
                               (t["id"],)).fetchone()
            if row is None or row["status"] == "closed":
                continue
            tech = rng.choice(self.techs)
            try:
                if row["assignee_id"] is None:
                    services.assign_ticket(conn, self.fom, t["id"],
                                           tech["id"])
                    row = conn.execute("SELECT * FROM tickets WHERE id=?",
                                       (t["id"],)).fetchone()
                tech = acct(conn, row["assignee_id"])
                if row["status"] == "open" and age >= 0:
                    services.work_ticket(conn, tech, t["id"], "in_progress")
                    row = conn.execute("SELECT * FROM tickets WHERE id=?",
                                       (t["id"],)).fetchone()
                if row["status"] == "in_progress" and \
                        (age >= 1 or rng.random() < .4):
                    services.work_ticket(conn, tech, t["id"], "closed")
                    continue
            except (ValueError, PermissionError, LookupError):
                pass
            still_open.append(t)
        self.open_tickets = still_open

    # ------------------------------------------------------------ run
    def run(self):
        today = datetime.fromisoformat(
            clock.hotel_today(self.conn, self.hotel)).date()
        end = today - timedelta(days=1)
        start = end - timedelta(days=self.days - 1)
        for i in range(self.days):
            day = start + timedelta(days=i)
            self.run_day(day, i)
            print("day %2d/%d %s done: %s" % (i + 1, self.days,
                                             day.isoformat(), self.stats),
                  flush=True)
        print("TOTAL %s" % self.stats)
        return self.stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--storage", required=True)
    ap.add_argument("--hotel", type=int, required=True)
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    sim = Sim(args.db, args.storage, args.hotel, args.days, args.seed)
    sim.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
