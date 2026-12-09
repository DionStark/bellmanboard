"""Backup and restore of whole hotels, photos included (review 3.2).

Two fictitious hotels get cleaning, repair and Lost & Found photos; a
backup is made with the normal command; ONLY the backup folder is copied
to a fresh, empty place (no access to the original uploads); it is
restored there with the normal command; a server is started on the
restored copy and ordinary accounts open the photos.  Then: a photo file
missing at backup time, a damaged backup (must be refused before any
live data is replaced), and what the Operator sees.

    python3 tools/restore_check.py [path-to-repo]
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else
                       os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(REPO, "tests"))
sys.path.insert(0, REPO)
os.environ.setdefault("BB_PBKDF2_ROUNDS", "1000")

from helpers import Client, acct, load_board, make_fixture, start_server  # noqa
from bellmanboard import hk  # noqa: E402

RESULTS = []


def check(name, ok, seen):
    RESULTS.append((name, ok))
    print("%s  %s  — %s" % ("PASS" if ok else "FAIL", name, seen), flush=True)


def cli(*args):
    r = subprocess.run([sys.executable, "-m", "bellmanboard"] + list(args),
                       cwd=REPO, capture_output=True, text=True,
                       env=dict(os.environ, PYTHONPATH=REPO))
    return r.returncode, (r.stdout + r.stderr).strip()


def supports_storage():
    return "--storage" in cli("backup", "--help")[1]


def put_file(storage, name, seed):
    os.makedirs(storage, exist_ok=True)
    data = (b"\xff\xd8\xff\xe0" + hashlib.sha256(seed.encode()).digest()
            * 300)
    with open(os.path.join(storage, name), "wb") as fh:
        fh.write(data)
    return hashlib.sha256(data).hexdigest()


def build():
    conn, ids = make_fixture()
    load_board(conn, ids)
    storage = os.path.join(os.path.dirname(ids["_db"]), "uploads")
    sums = {}
    maria = acct(conn, ids["maria"])
    hk.start_shift(conn, maria, "rooms")
    room, _m = hk.current(conn, maria)
    hk.start_room(conn, maria, room["id"])
    names = []
    for i in range(3):
        n = "clean%d.jpg" % i
        sums[n] = put_file(storage, n, n)
        names.append((n, "image/jpeg"))
    hk.add_photos(conn, maria, room["id"], names)
    n = "repairA.jpg"
    sums[n] = put_file(storage, n, n)
    hk.report_problem(conn, maria, "Leak", (n, "image/jpeg"), room["id"])
    n = "foundA.jpg"
    sums[n] = put_file(storage, n, n)
    hk.report_found(conn, maria, "Charger", (n, "image/jpeg"), room["id"])
    n = "repairB.jpg"
    sums[n] = put_file(storage, n, n)
    from bellmanboard import auth
    olga = auth.create_account(conn, email="", full_name="Olga B",
                               role="HOUSEKEEPER", password="Olga-Pass-2026x",
                               hotel_id=ids["hotel_b"], username="olga")
    hk.report_problem(conn, acct(conn, olga), "Door", (n, "image/jpeg"))
    conn.commit()
    return conn, ids, storage, sums


def photo_urls(conn):
    """(stored name, url, hotel) of every photo, like the cards link."""
    out = []
    for table, src in (("clean_photos", "clean"), ("ticket_photos", "ticket"),
                       ("lostfound_photos", "found")):
        for r in conn.execute("SELECT id, hotel_id, stored_name FROM %s"
                              % table):
            url = ("/photos/file/%d" % r["id"]) if src == "clean" else (
                "/tickets/photo/%d" % r["id"] if src == "ticket" else
                "/photos/file/%d?src=found" % r["id"])
            out.append((r["stored_name"], url, r["hotel_id"]))
    return out


def main():
    conn, ids, storage, sums = build()
    backups = os.path.join(os.path.dirname(ids["_db"]), "backups-test")
    args = ["backup", "--db", ids["_db"], "--dir", backups]
    if supports_storage():
        args += ["--storage", storage]
    code, out = cli(*args)
    check("backup command", code == 0, out.splitlines()[-1] if out else "")
    bundle = max((os.path.join(backups, f) for f in os.listdir(backups)),
                 key=os.path.getmtime)

    # a fresh place: only the backup file is brought over
    fresh = tempfile.mkdtemp(prefix="bb-fresh-")
    shutil.copy2(bundle, fresh)
    copy = os.path.join(fresh, os.path.basename(bundle))
    rdb = os.path.join(fresh, "data", "bb.db")
    rfiles = os.path.join(fresh, "data", "uploads")
    os.makedirs(os.path.dirname(rdb))
    args = ["restore", "--db", rdb, "--from", copy]
    if supports_storage():
        args += ["--storage", rfiles]
    code, out = cli(*args)
    check("restore into an empty place", code == 0, out.replace("\n", " | ")
          [:160])
    os.makedirs(rfiles, exist_ok=True)

    server, port = start_server(rdb, rfiles)
    import sqlite3
    rconn = sqlite3.connect(rdb)
    rconn.row_factory = sqlite3.Row
    urls = photo_urls(rconn)
    ga, gb = Client(port), Client(port)
    ga.login("gm@test.example")
    gb.login("gm_b@test.example")
    good = bad = 0
    for name, url, hotel in urls:
        c = ga if hotel == ids["hotel"] else gb
        st, _t, _h, data = c.request("GET", url)
        if st == 200 and hashlib.sha256(data).hexdigest() == sums.get(name):
            good += 1
        else:
            bad += 1
    check("photos open from their cards after restore (checksums equal)",
          bad == 0 and good == len(sums),
          "%d of %d photos opened with the right content" % (good,
                                                            len(sums)))
    cross = [u for n, u, h in urls if h == ids["hotel_b"]]
    st = ga.request("GET", cross[0])[0] if cross else 0
    check("hotels stay apart after restore", st in (403, 404),
          "GM of hotel A opening hotel B's photo -> HTTP %s" % st)
    server.shutdown()
    server.server_close()
    rconn.close()

    if not supports_storage():
        print("\n(older version: the remaining checks need the new backup "
              "format)")
        return finish()

    # a file already missing when the backup is made
    os.remove(os.path.join(storage, "foundA.jpg"))
    code, out = cli("backup", "--db", ids["_db"], "--dir", backups,
                    "--storage", storage)
    newest = max((os.path.join(backups, f) for f in os.listdir(backups)),
                 key=os.path.getmtime)
    code2, vout = cli("verify", "--from", newest)
    check("file missing at backup time is reported, backup still usable",
          code == 0 and code2 == 0 and "missing" in vout, vout)

    # a damaged backup is refused before anything live changes
    damaged = os.path.join(fresh, "damaged.bbk")
    with open(newest, "rb") as fh:
        raw = bytearray(fh.read())
    raw[len(raw) // 2] ^= 0xFF
    with open(damaged, "wb") as fh:
        fh.write(raw)
    live = hashlib.sha256(open(rdb, "rb").read()).hexdigest()
    before_files = sorted(os.listdir(rfiles))
    code, out = cli("restore", "--db", rdb, "--from", damaged,
                    "--storage", rfiles)
    after = hashlib.sha256(open(rdb, "rb").read()).hexdigest()
    check("damaged backup refused, live data untouched",
          code != 0 and live == after and
          sorted(os.listdir(rfiles)) == before_files,
          out.splitlines()[-1] if out else "")
    truncated = os.path.join(fresh, "cut.bbk")
    with open(truncated, "wb") as fh:
        fh.write(bytes(raw[: len(raw) // 3]))
    code, out = cli("verify", "--from", truncated)
    check("cut-off backup refused", code != 0, out.splitlines()[-1])

    # what the Operator sees
    from bellmanboard import scheduler
    scheduler.run_once(ids["_db"], backups, storage)
    s, p = start_server(ids["_db"], storage)
    op = Client(p)
    op.login("operator@test.example")
    st, page, _h, _d = op.request("GET", "/operator")
    s.shutdown()
    s.server_close()
    check("Operator sees last backup and restore check",
          "Last backup" in page and "Restore check" in page and
          ".bbk" in page,
          "console shows: Last backup=%s, Restore check=%s" % (
              "Last backup" in page, "Restore check" in page))
    return finish()


def finish():
    failed = [r for r in RESULTS if not r[1]]
    print("\n%d checks, %d failed" % (len(RESULTS), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
