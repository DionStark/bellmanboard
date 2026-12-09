"""Compressed busy day under load (adapted from the draft's stress day).

    python3 tools/stress_day.py [rounds]

87 rooms, 8 housekeepers each on its own database connection (as the
server's request threads are) tapping Start / photos / DND as fast as
they can, while a manager thread keeps re-planning, pinning, marking
urgent and sending help.  Then the invariants: every room in progress
has exactly one open main session and it belongs to the room's
housekeeper; nobody has two rooms in progress; no finished room lacks
its photos; no session belongs to someone other than the room's
housekeeper or a helper.
"""
import os
import random
import sqlite3
import sys
import threading

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(REPO, "tests"))
sys.path.insert(0, REPO)
os.environ.setdefault("BB_PBKDF2_ROUNDS", "1000")

from helpers import PASSWORD, acct, make_fixture  # noqa: E402
from bellmanboard import auth, db, hk, roles, services  # noqa: E402

ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 25


def main():
    conn, ids = make_fixture()
    owner = acct(conn, ids["owner"])
    hid = services.create_hotel(conn, owner, "Stress Inn",
                                [r for r in roles.hotel_roles()
                                 if r != "CHECKER"], "America/Edmonton", 87)
    gm = auth.create_account(conn, email="sgm@x.example", full_name="S GM",
                             role="GM", password=PASSWORD, hotel_id=hid)
    fom = auth.create_account(conn, email="sfom@x.example", full_name="S F",
                              role="FOM", password=PASSWORD, hotel_id=hid)
    hks = [auth.create_account(conn, email="", full_name="HK %d" % i,
                               role="HOUSEKEEPER", password=PASSWORD,
                               hotel_id=hid, username="shk%d" % i)
           for i in range(8)]
    for fl in (2, 3, 4):
        services.add_room_range(conn, owner, "", fl * 100 + 1, fl * 100 + 18,
                                "Main", str(fl), hotel_id=hid)
    services.add_room_range(conn, owner, "", 501, 517, "Main", "5",
                            hotel_id=hid)
    services.add_room_range(conn, owner, "A", 1, 16, "Annex", "1",
                            hotel_id=hid)
    nums = [r[0] for r in conn.execute("SELECT number FROM rooms WHERE "
                                       "hotel_id=? ORDER BY id", (hid,))]
    kinds = ["checkout", "stayover", "arrival"]
    text = "\n".join("%s %s" % (n, kinds[i % 3]) for i, n in enumerate(nums))
    services.load_day(conn, acct(conn, gm), services.today(
        conn, acct(conn, gm)), services.parse_manual_day(text))
    for h in hks:
        hk.start_shift(conn, acct(conn, h), "rooms")
    hk.rebalance(conn, hid)
    errors, stop = [], threading.Event()

    def housekeeper(pid, seed):
        rnd = random.Random(seed)
        c = db.connect(ids["_db"])
        try:
            for _i in range(ROUNDS * 4):
                a = acct(c, pid)
                room, mode = hk.current(c, a)
                if room is None or mode == "help":
                    continue
                try:
                    if room["status"] != "in_progress" or room["paused_at"]:
                        hk.start_room(c, a, room["id"])
                    if rnd.random() < 0.08 and room["kind"] == "stayover":
                        hk.mark_dnd(c, a, room["id"])
                        continue
                    need = sum(hk.photos_needed(room["kind"]))
                    if need:
                        hk.add_photos(c, a, room["id"], [
                            ("s%d-%d-%d.jpg" % (pid, room["id"], k),
                             "image/jpeg") for k in range(need)])
                    else:
                        hk.stop_room(c, a, room["id"])
                except (ValueError, PermissionError, LookupError):
                    pass                    # the app shows the next room
                except sqlite3.OperationalError as exc:
                    errors.append(("hk", repr(exc)))
        finally:
            c.close()

    def manager(seed):
        rnd = random.Random(seed)
        c = db.connect(ids["_db"])
        try:
            while not stop.is_set():
                f = acct(c, fom)
                day = services.today(c, f)
                pend = [r[0] for r in c.execute(
                    "SELECT id FROM day_rooms WHERE hotel_id=? AND date=? AND "
                    "status='pending'", (hid, day))]
                if not pend:
                    break
                rid = rnd.choice(pend)
                try:
                    op = rnd.random()
                    if op < 0.3:
                        hk.set_priority(c, f, rid, True)
                    elif op < 0.6:
                        services.assign_room(c, f, rid, rnd.choice(hks))
                    elif op < 0.7:
                        hk.send_help(c, f, rid, rnd.choice(hks))
                    else:
                        hk.rebalance(c, hid)
                except (ValueError, PermissionError, LookupError):
                    pass
                except sqlite3.OperationalError as exc:
                    errors.append(("mgr", repr(exc)))
        finally:
            c.close()

    threads = [threading.Thread(target=housekeeper, args=(h, i))
               for i, h in enumerate(hks)]
    mgr = threading.Thread(target=manager, args=(99,))
    mgr.start()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    stop.set()
    mgr.join()

    day = services.today(conn, acct(conn, gm))
    bad = []
    for r in conn.execute("SELECT * FROM day_rooms WHERE hotel_id=? AND "
                          "date=?", (hid, day)):
        mains = conn.execute(
            "SELECT cleaner_id FROM cleaning_sessions WHERE day_room_id=? AND "
            "helping=0 AND finished_at IS NULL", (r["id"],)).fetchall()
        if r["status"] == "in_progress" and r["paused_at"] is None:
            if len(mains) != 1 or mains[0][0] != r["assignee_id"]:
                bad.append("room %d in progress: open sessions %s, "
                           "housekeeper %s" % (r["id"], [m[0] for m in mains],
                                               r["assignee_id"]))
        elif mains:
            bad.append("room %d %s has an open session" % (r["id"],
                                                          r["status"]))
        others = conn.execute(
            "SELECT DISTINCT cleaner_id FROM cleaning_sessions WHERE "
            "day_room_id=? AND helping=0", (r["id"],)).fetchall()
        if r["status"] in ("done", "awaiting_check") and \
                any(o[0] != r["assignee_id"] for o in others):
            bad.append("room %d cleaned by %s but belongs to %s" % (
                r["id"], [o[0] for o in others], r["assignee_id"]))
        if r["status"] in ("done", "awaiting_check"):
            need = sum(hk.photos_needed(r["kind"]))
            have = conn.execute("SELECT COUNT(*) FROM clean_photos WHERE "
                                "day_room_id=?", (r["id"],)).fetchone()[0]
            if have < need:
                bad.append("room %d finished with %d of %d photos" % (
                    r["id"], have, need))
    for pid in hks:
        n = conn.execute("SELECT COUNT(*) FROM day_rooms WHERE assignee_id=? "
                         "AND status='in_progress' AND paused_at IS NULL",
                         (pid,)).fetchone()[0]
        if n > 1:
            bad.append("housekeeper %d has %d rooms in progress" % (pid, n))
    done = conn.execute("SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND "
                        "date=? AND status IN ('done','awaiting_check')",
                        (hid, day)).fetchone()[0]
    print("rooms finished: %d of 87; database errors: %d; broken "
          "invariants: %d" % (done, len(errors), len(bad)))
    for b in bad[:15]:
        print("  BROKEN:", b)
    if bad and os.environ.get("BB_TRACE"):
        rid = int(bad[0].split()[1])
        rm = conn.execute("SELECT r.number FROM day_rooms d JOIN rooms r ON "
                          "r.id=d.room_id WHERE d.id=?", (rid,)).fetchone()[0]
        for e in conn.execute("SELECT at, actor_id, action, details FROM "
                              "day_log WHERE room_number=? AND hotel_id=? "
                              "ORDER BY id", (rm, hid)):
            print("   ", tuple(e))
        for e in conn.execute("SELECT * FROM cleaning_sessions WHERE "
                              "day_room_id=?", (rid,)):
            print("    S", tuple(e))
    for e in errors[:5]:
        print("  ERROR:", e)
    return 1 if (bad or errors) else 0


if __name__ == "__main__":
    sys.exit(main())
