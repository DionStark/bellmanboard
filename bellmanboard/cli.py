"""Command line entry points.

  python3 -m bellmanboard init-owner   --db PATH --email E --name N
      (password from env BB_OWNER_PASSWORD; runs once on an empty DB)
  python3 -m bellmanboard seed-test    --db PATH [--password PW]
      Creates the audit fixture: one hotel, a GM, two Maintenance
      workers with different assignments, and one account per
      remaining hotel role.  Prints the credentials it created.
  python3 -m bellmanboard serve        --db PATH --port N
  python3 -m bellmanboard backup       --db PATH --dir DIR
"""
import argparse
import os
import sys

from . import auth, backup as backup_mod, db, roles as roles_mod
from . import services


def _connect(path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return db.connect(path)


def cmd_init_owner(args):
    password = os.environ.get("BB_OWNER_PASSWORD")
    if not password:
        print("Set BB_OWNER_PASSWORD in the environment.", file=sys.stderr)
        return 2
    conn = _connect(args.db)
    existing = conn.execute(
        "SELECT COUNT(*) AS n FROM accounts WHERE role='OWNER'"
    ).fetchone()["n"]
    if existing:
        print("An Owner already exists; init-owner runs once.",
              file=sys.stderr)
        return 1
    auth.create_account(conn, email=args.email, full_name=args.name,
                        role="OWNER", password=password)
    print("Owner created: %s" % args.email)
    return 0


def cmd_seed_test(args):
    password = args.password or os.environ.get(
        "BB_TEST_PASSWORD", "audit-test-2026")
    conn = _connect(args.db)
    owner = conn.execute(
        "SELECT * FROM accounts WHERE role='OWNER' LIMIT 1").fetchone()
    if owner is None:
        print("Run init-owner first.", file=sys.stderr)
        return 1
    hotel_id = services.create_hotel(
        conn, owner, "Audit Test Hotel", roles_mod.hotel_roles())
    made = []

    def mk(email, name, role, color="#2f5aa8"):
        aid = auth.create_account(
            conn, email=email, full_name=name, role=role,
            password=password, hotel_id=hotel_id,
            created_by=owner["id"], color=color)
        made.append((role, email))
        return aid

    gm = mk("gm@test.example", "Grace Manager", "GM", "#177a45")
    gm_row = conn.execute("SELECT * FROM accounts WHERE id=?",
                          (gm,)).fetchone()
    ivanov = mk("ivanov@test.example", "Ivan Ivanov", "MAINTENANCE",
                "#a8322a")
    petrov = mk("petrov@test.example", "Petr Petrov", "MAINTENANCE",
                "#64449b")
    hk = mk("housekeeper@test.example", "Hanna Housekeeper",
            "HOUSEKEEPER", "#2f5aa8")
    mk("checker@test.example", "Chris Checker", "CHECKER", "#9a6a08")
    for role, email, name in [
            ("OM", "om@test.example", "Olga Operations"),
            ("AGM", "agm@test.example", "Anna Assistant"),
            ("RDM", "rdm@test.example", "Roman Rooms"),
            ("FOM", "fom@test.example", "Fiona Front"),
            ("EHK", "ehk@test.example", "Elena Executive"),
            ("HKS", "hks@test.example", "Hugo Supervisor"),
            ("FOS", "fos@test.example", "Felix Front"),
            ("GSM", "gsm@test.example", "Gina Guest"),
            ("GSS", "gss@test.example", "Greta Guest")]:
        mk(email, name, role)
    # Room stock + a day board with work for the housekeeper.
    for number in ("101", "102", "103", "104"):
        services.add_room(conn, gm_row, number, "Main", "1")
    services.add_standard(conn, gm_row, "Check-out clean", 30,
                          "checkout")
    services.add_standard(conn, gm_row, "Stayover clean", 15,
                          "stayover")
    from .services import today_str
    services.build_day(conn, gm_row, today_str())
    board = services.day_board(conn, gm_row, today_str())
    for row in board[:2]:
        services.assign_room(conn, gm_row, row["id"], hk)
    # One finished-and-checked clean plus laundry/area records, so
    # the Statistics page demonstrates real numbers, not zeros.
    hk_row = conn.execute("SELECT * FROM accounts WHERE id=?",
                          (hk,)).fetchone()
    checker_row = conn.execute(
        "SELECT * FROM accounts WHERE email='checker@test.example'"
    ).fetchone()
    services.start_clean(conn, hk_row, board[0]["id"])
    services.finish_clean(conn, hk_row, board[0]["id"])
    services.check_room(conn, checker_row, board[0]["id"])
    services.add_laundry(conn, gm_row, hk, 3, 90, today_str())
    services.add_public_area(conn, gm_row, hk, "Lobby", 45,
                             today_str())
    # Two repair tasks with DIFFERENT assignees (acceptance scenario).
    rooms = services.list_rooms(conn, gm_row)
    t1 = services.create_ticket(conn, gm_row, "Leaking tap in bathroom",
                                "Room 101", "urgent", rooms[0]["id"])
    services.assign_ticket(conn, gm_row, t1, ivanov)
    t2 = services.create_ticket(conn, gm_row, "Broken lamp",
                                "Room 102", "normal", rooms[1]["id"])
    services.assign_ticket(conn, gm_row, t2, petrov)
    print("Seeded hotel #%d 'Audit Test Hotel'" % hotel_id)
    print("Password for all test accounts: %s" % password)
    for role, email in made:
        print("  %-12s %s" % (roles_mod.title(role), email))
    print("Tickets: #%d -> Ivanov, #%d -> Petrov" % (t1, t2))
    return 0


def cmd_serve(args):
    from . import webpanel
    secret = os.environ.get("BB_SECRET", "dev-secret-change-me")
    storage = args.storage or os.path.join(
        os.path.dirname(os.path.abspath(args.db)), "uploads")
    print("BellmanBoard clean v2 on http://%s:%d" % (args.host,
                                                     args.port))
    webpanel.serve(args.db, storage, secret, args.host, args.port)
    return 0


def cmd_backup(args):
    target = backup_mod.make_backup(args.db, args.dir)
    print("Backup written: %s" % target)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="bellmanboard")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init-owner")
    p.add_argument("--db", required=True)
    p.add_argument("--email", required=True)
    p.add_argument("--name", required=True)
    p.set_defaults(fn=cmd_init_owner)
    p = sub.add_parser("seed-test")
    p.add_argument("--db", required=True)
    p.add_argument("--password")
    p.set_defaults(fn=cmd_seed_test)
    p = sub.add_parser("serve")
    p.add_argument("--db", required=True)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--storage")
    p.set_defaults(fn=cmd_serve)
    p = sub.add_parser("backup")
    p.add_argument("--db", required=True)
    p.add_argument("--dir", required=True)
    p.set_defaults(fn=cmd_backup)
    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
