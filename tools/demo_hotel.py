"""The test hotel's month and living day, from the command line.

    python3 tools/demo_hotel.py inventory --db <db> --hotel-id 1
    python3 tools/demo_hotel.py dry-run   --db <db> --hotel-id 1
    python3 tools/demo_hotel.py seed      --db <db> --hotel-id 1 \
        --storage <uploads> --yes-rebuild-the-test-hotel
    python3 tools/demo_hotel.py enable    --db <db> --hotel-id 1
    python3 tools/demo_hotel.py disable   --db <db> --hotel-id 1
    python3 tools/demo_hotel.py tick      --db <db> --hotel-id 1 \
        --storage <uploads>
    python3 tools/demo_hotel.py status    --db <db> --hotel-id 1

The engine and its guard are bellmanboard/demosim.py: the id must be
named AND the hotel must be called one of demosim.DEMO_HOTEL_NAMES letter for
letter, or every command refuses.  Seeding rebuilds the test hotel's
operational history clean the first time (accounts, roles, rooms and
catalogues stay), so it wants the long flag above and a backup taken
before it -- dry-run prints exactly what is there and what would go.
The living day itself needs no cron and no systemd unit: the
scheduler's demo_sim job ticks it every minute once it is enabled.
No password is read or printed anywhere here.
"""
import argparse
import os
import sys
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..")))

from bellmanboard import clock, db, demosim, reports, roles  # noqa: E402


def _show_inventory(inv):
    h = inv["hotel"]
    print("Hotel #%d %r, %s, %d rooms"
          % (h["id"], h["name"], h["timezone"], inv["rooms"]))
    print("People: " + ", ".join(
        "%s x%d" % (roles.title(r), n) for r, n in inv["people"].items()))
    if inv["missing_roles"]:
        print("Enabled roles nobody holds (reported, never invented): "
              + ", ".join(roles.title(r) for r in inv["missing_roles"]))
    b = inv["board_days"]
    print("Board: %s .. %s (%d days)" % (b["from"], b["to"], b["days"]))
    for day, n in inv["board_by_day"]:
        print("  %s  %d rooms" % (day, n))
    print("Operational rows: " + ", ".join(
        "%s=%d" % kv for kv in inv["counts"].items() if kv[1]))
    print("Templates: %s" % (", ".join(inv["templates"]) or "none"))
    print("Simulation state: %s" % (inv["state"] or "never seeded"))
    if inv["pms_connections"] or inv["webhooks"]:
        print("WARNING: %d PMS connection(s), %d active webhook(s) -- "
              "a live PMS sync would fight the simulated board; turn "
              "the sync off for the test hotel first.  The simulation "
              "itself sends no mail, push, webhook or PMS write-back."
              % (inv["pms_connections"], inv["webhooks"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=("inventory", "dry-run", "seed",
                                        "enable", "disable", "tick",
                                        "status"))
    ap.add_argument("--db", required=True)
    ap.add_argument("--hotel-id", type=int, required=True)
    ap.add_argument("--storage", default="")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--rebuild", action="store_true",
                    help="rebuild even a seeded month, clean")
    ap.add_argument("--yes-rebuild-the-test-hotel", action="store_true",
                    help="the explicit confirmation seed wants")
    args = ap.parse_args()
    storage = args.storage or os.path.join(
        os.path.dirname(os.path.abspath(args.db)), "uploads")
    conn = db.connect(args.db)
    try:
        demosim.guard(conn, args.hotel_id)
    except demosim.SimRefused as exc:
        print(str(exc), file=sys.stderr)
        return 2
    hid = args.hotel_id
    if args.command in ("inventory", "dry-run", "status"):
        inv = demosim.inventory(conn, hid)
        _show_inventory(inv)
        if args.command == "dry-run":
            today = clock.hotel_now(conn, hid).date()
            end = today - timedelta(days=1)
            row = inv["state"]
            if row and not args.rebuild:
                print("\nPlan: already seeded %s .. %s; seed would add "
                      "only the days not yet lived, up to %s.  "
                      "--rebuild would start clean."
                      % (row["seeded_from"], row["seeded_through"], end))
            else:
                print("\nPlan: REBUILD the operational history above "
                      "(every row counted, and its files), keep "
                      "accounts/roles/rooms/catalogues/settings, "
                      "live %d days %s .. %s through the app's own "
                      "services, complete the catalogue and the %d "
                      "role templates, purge photos older than %d "
                      "days, build each day's reports in backfill "
                      "mode.  Today (%s) is left to the live day."
                      % (args.days, end - timedelta(days=args.days - 1),
                         end, len(demosim.TEMPLATES),
                         demosim.PHOTO_KEEP_DAYS, today))
            print("Nothing was changed.")
        if args.command == "status":
            today = clock.hotel_today(conn, hid)
            print("\nToday %s (%s):" % (
                today, clock.hotel_now(conn, hid).strftime("%H:%M")))
            for label, sql, a in (
                    ("board", "SELECT status, COUNT(*) FROM day_rooms "
                     "WHERE hotel_id=? AND date=? GROUP BY status",
                     (hid, today)),
                    ("open shifts", "SELECT a.role, COUNT(*) FROM shifts "
                     "s JOIN accounts a ON a.id=s.account_id WHERE "
                     "s.hotel_id=? AND s.ended_at IS NULL GROUP BY a.role",
                     (hid,)),
                    ("cleaning now", "SELECT a.full_name, r.number FROM "
                     "cleaning_sessions s JOIN accounts a ON "
                     "a.id=s.cleaner_id JOIN day_rooms dr ON "
                     "dr.id=s.day_room_id JOIN rooms r ON r.id=dr.room_id "
                     "WHERE s.hotel_id=? AND s.finished_at IS NULL",
                     (hid,)),
                    ("reports", "SELECT kind, COUNT(*) FROM report_runs "
                     "WHERE hotel_id=? GROUP BY kind", (hid,)),
                    ("job", "SELECT last_status, last_detail, "
                     "last_finished_at FROM job_runs WHERE "
                     "job='demo_sim'", ())):
                print("  %s: %s" % (label, [tuple(r) for r in
                                            conn.execute(sql, a)]))
            for role, people in sorted(demosim.roster(conn, hid).items()):
                who = people[0]
                try:
                    n = reports.count_runs(conn, who)
                except PermissionError:
                    n = "no archive right"
                print("  reports for %-26s %s" % (roles.title(role), n))
        return 0
    if args.command == "seed":
        if not args.yes_rebuild_the_test_hotel:
            print("Refusing: seed rebuilds the test hotel's operational "
                  "history.  Take a backup, read dry-run, then pass "
                  "--yes-rebuild-the-test-hotel.", file=sys.stderr)
            return 2
        _show_inventory(demosim.inventory(conn, hid))
        result = demosim.seed_month(conn, hid, storage, days=args.days,
                                    rebuild=args.rebuild, log=print)
        print("Seed: %s" % result)
        return 0
    if args.command in ("enable", "disable"):
        try:
            demosim.set_enabled(conn, hid, args.command == "enable")
        except demosim.SimRefused as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print("The live day is %s.  The scheduler ticks it every minute; "
              "no cron, no unit." % ("ON" if args.command == "enable"
                                     else "OFF"))
        return 0
    if args.command == "tick":
        print("Tick: %d steps" % demosim.tick_hotel(conn, hid, storage))
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
