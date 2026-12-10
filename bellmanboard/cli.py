"""Command line entry points.

  python3 -m bellmanboard init-owner  --db PATH --email E --name N
      first Owner; password from env BB_OWNER_PASSWORD (runs once)
  python3 -m bellmanboard seed-test   --db PATH
      audit/demo fixture (one hotel, people for every role, a small
      board); passwords from env BB_TEST_PASSWORD -- required
  python3 -m bellmanboard serve       --db PATH [--host H] [--port N]
      needs env BB_SECRET (32+ random characters)
  python3 -m bellmanboard backup      --db PATH --dir DIR [--storage DIR]
  python3 -m bellmanboard verify      --from FILE
  python3 -m bellmanboard restore     --db PATH --from FILE [--storage DIR]
  python3 -m bellmanboard run-jobs    --db PATH   (scheduler, once)
"""
import argparse
import os
import shutil
import sqlite3
import sys

from . import auth, backup as backup_mod, clock, db, roles as roles_mod
from . import services

_WEAK_SECRETS = {"", "dev-secret-change-me", "change-me", "secret"}


def _connect(path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return db.connect(path)


def cmd_init_owner(args):
    password = os.environ.get("BB_OWNER_PASSWORD")
    if not password:
        print("Set BB_OWNER_PASSWORD in the environment.", file=sys.stderr)
        return 2
    conn = _connect(args.db)
    if conn.execute("SELECT COUNT(*) AS n FROM accounts WHERE "
                    "role='OWNER'").fetchone()["n"]:
        print("An Owner already exists; init-owner runs once.",
              file=sys.stderr)
        return 1
    try:
        auth.create_account(conn, email=args.email, full_name=args.name,
                            role="OWNER", password=password,
                            must_change=False)
    except ValueError as exc:
        print("Cannot create the Owner: %s" % exc, file=sys.stderr)
        return 2
    print("Owner created: %s" % args.email)
    return 0


def cmd_seed_test(args):
    password = os.environ.get("BB_TEST_PASSWORD")
    if not password:
        print("Set BB_TEST_PASSWORD (10+ characters) for the test accounts.",
              file=sys.stderr)
        return 2
    conn = _connect(args.db)
    owner = conn.execute(
        "SELECT * FROM accounts WHERE role='OWNER' LIMIT 1").fetchone()
    if owner is None:
        print("Run init-owner first.", file=sys.stderr)
        return 1
    owner = dict(owner)
    hotel_id = services.create_hotel(conn, owner, "Audit Test Hotel",
                                     roles_mod.hotel_roles(),
                                     "America/Edmonton")
    made = []

    def mk(email, name, role, username=""):
        aid = auth.create_account(
            conn, email=email, full_name=name, role=role,
            password=password, hotel_id=hotel_id, created_by=owner["id"],
            username=username)
        made.append((role, email or username))
        return aid

    gm = mk("gm@test.example", "Grace Manager", "GM")
    for role, email, name in [
            ("AGM", "agm@test.example", "Anna Assistant"),
            ("OM", "om@test.example", "Olga Operations"),
            ("RDM", "rdm@test.example", "Roman Rooms"),
            ("FOM", "fom@test.example", "Fiona Front"),
            ("EHK", "ehk@test.example", "Elena Executive"),
            ("HKS", "hks@test.example", "Hugo Supervisor"),
            ("FOS", "fos@test.example", "Felix Front"),
            ("GSM", "gsm@test.example", "Gina Guest"),
            ("GSS", "gss@test.example", "Greta Guest"),
            ("CHECKER", "checker@test.example", "Chris Checker")]:
        mk(email, name, role)
    ivanov = mk("ivanov@test.example", "Ivan Ivanov", "MAINTENANCE")
    petrov = mk("petrov@test.example", "Petr Petrov", "MAINTENANCE")
    mk(None, "Maria Housekeeper", "HOUSEKEEPER", "maria")
    mk(None, "Anna Housekeeper", "HOUSEKEEPER", "anna")
    mk(None, "Sofia Housekeeper", "HOUSEKEEPER", "sofia")
    gm_row = dict(conn.execute("SELECT * FROM accounts WHERE id=?",
                               (gm,)).fetchone())
    gm_row["_caps"] = services.effective_caps(conn, gm_row)
    services.add_room_range(conn, gm_row, "", 101, 110, "Main", "1")
    services.add_room_range(conn, gm_row, "", 201, 206, "Main", "2")
    services.add_room_range(conn, gm_row, "WW-", 1, 4, "West Wing", "1")
    services.add_standard(conn, gm_row, "Check-out clean", 30, "checkout")
    services.add_standard(conn, gm_row, "Stayover clean", 15, "stayover")
    day = clock.hotel_today(conn, hotel_id)
    services.load_day(conn, gm_row, day, services.parse_manual_day(
        "101 checkout\n102 checkout\n103 stayover\n104 stayover dnd\n"
        "105 arrival\n201 checkout\n202 stayover\nWW-1 checkout"))
    board = services.day_board(conn, gm_row, day)
    t1 = services.create_ticket(conn, gm_row, "Leaking tap in bathroom",
                                "Room 101", "urgent", board[0]["room_id"])
    services.assign_ticket(conn, gm_row, t1, ivanov)
    t2 = services.create_ticket(conn, gm_row, "Broken lamp", "Room 102",
                                "normal", board[1]["room_id"])
    services.assign_ticket(conn, gm_row, t2, petrov)
    print("Seeded hotel #%d 'Audit Test Hotel' (America/Edmonton)"
          % hotel_id)
    for role, login in made:
        print("  %-26s %s" % (roles_mod.title(role), login))
    print("Housekeepers sign in with their login name on a phone and get "
          "rooms from the system after Start Shift.")
    return 0


def cmd_serve(args):
    from . import web
    secret = os.environ.get("BB_SECRET", "")
    if secret in _WEAK_SECRETS or len(secret) < 32:
        print("Set BB_SECRET to a random string of at least 32 characters.",
              file=sys.stderr)
        return 2
    storage = args.storage or os.path.join(
        os.path.dirname(os.path.abspath(args.db)), "uploads")
    _connect(args.db).close()
    print("BellmanBoard on http://%s:%d" % (args.host, args.port))
    web.serve(args.db, storage, secret, args.host, args.port,
              run_scheduler=not args.no_scheduler)
    return 0


def _storage(args):
    return args.storage or os.path.join(
        os.path.dirname(os.path.abspath(args.db)), "uploads")


def cmd_backup(args):
    print("Backup written: %s" % backup_mod.make_backup(
        args.db, args.dir, storage_dir=_storage(args)))
    return 0


def cmd_verify(args):
    try:
        info = backup_mod.verify(args.source)
    except backup_mod.BackupError as exc:
        print(backup_mod.damaged_line(exc) + " Do not restore from it.",
              file=sys.stderr)
        return 2
    print("%s Hotels: %s." % (
        backup_mod.state_line(info),
        ", ".join(h["name"] for h in info["hotels"]) or "—"))
    return 0


def cmd_restore(args):
    """Restore a backup (database and files) -- stop the service first.
    Everything is checked before anything live is replaced; the previous
    database and files are kept as *.before-restore-<time>."""
    try:
        info = backup_mod.restore(args.source, args.db, _storage(args))
    except backup_mod.BackupError as exc:
        print(backup_mod.damaged_line(exc) + " Restore stopped, nothing "
              "was changed.", file=sys.stderr)
        return 2
    print("Restored %s: %d files, hotels: %s" % (
        args.source, info["files"],
        ", ".join(h["name"] for h in info["hotels"]) or "—"))
    if backup_mod.state(info) == "incomplete":
        print("Warning: " + backup_mod.state_line(info))
    if info["old_format"]:
        print("Note: an old database-only backup -- photos and reports "
              "were not part of it.")
    for what, path in info["kept"].items():
        print("Previous %s kept as %s" % (what, path))
    return 0


def cmd_reset_2fa(args):
    """Server command for a locked-out account (lost phone, an
    authenticator nobody has): the next sign-in shows a new key."""
    conn = db.connect(args.db)
    try:
        row = conn.execute("SELECT id, full_name, role FROM accounts WHERE "
                           "email=? OR username=?", (args.email, args.email)
                           ).fetchone()
        if row is None:
            print("no such account: %s" % args.email)
            return 1
        auth.reset_2fa(conn, row["id"])
        auth.audit(conn, None, "2fa_reset_cli", target=args.email)
        print("two-factor reset for %s (%s); the next sign-in shows a new "
              "key" % (row["full_name"], row["role"]))
        return 0
    finally:
        conn.close()


def cmd_cleanup(args):
    from . import diskcare
    conn = db.connect(args.db)
    try:
        res = diskcare.cleanup(conn, args.db, args.storage, args.dir or
                               os.path.join(os.path.dirname(os.path.abspath(
                                   args.db)), "backups"))
    finally:
        conn.close()
    st = diskcare.disk_state(os.path.dirname(os.path.abspath(args.db)))
    print("Freed %s; free now %s (%.0f %%)." % (
        diskcare.human(res["freed"]), diskcare.human(st["free"]), st["pct"]))
    return 0


def cmd_run_jobs(args):
    from . import scheduler
    backup_dir = os.path.join(os.path.dirname(os.path.abspath(args.db)),
                              "backups")
    scheduler.run_once(args.db, backup_dir)
    print("Jobs ran once.")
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
    p.set_defaults(fn=cmd_seed_test)
    p = sub.add_parser("serve")
    p.add_argument("--db", required=True)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--storage")
    p.add_argument("--no-scheduler", action="store_true")
    p.set_defaults(fn=cmd_serve)
    p = sub.add_parser("backup")
    p.add_argument("--db", required=True)
    p.add_argument("--dir", required=True)
    p.add_argument("--storage")
    p.set_defaults(fn=cmd_backup)
    p = sub.add_parser("verify")
    p.add_argument("--from", dest="source", required=True)
    p.set_defaults(fn=cmd_verify)
    p = sub.add_parser("restore")
    p.add_argument("--db", required=True)
    p.add_argument("--from", dest="source", required=True)
    p.add_argument("--storage")
    p.set_defaults(fn=cmd_restore)
    p = sub.add_parser("cleanup", help="safe clean-up to free disk space")
    p.add_argument("--db", required=True)
    p.add_argument("--storage", required=True)
    p.add_argument("--dir", default=None, help="backup folder")
    p.set_defaults(fn=cmd_cleanup)
    p = sub.add_parser("reset-2fa", help="forget an account's authenticator")
    p.add_argument("--db", required=True)
    p.add_argument("--email", required=True, help="e-mail or login")
    p.set_defaults(fn=cmd_reset_2fa)
    p = sub.add_parser("run-jobs")
    p.add_argument("--db", required=True)
    p.set_defaults(fn=cmd_run_jobs)
    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
