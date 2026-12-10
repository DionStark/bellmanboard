"""Load sweep on a throwaway instance: N hotels, a morning peak of
housekeepers signing in at once, starting shifts and uploading photos
while managers watch the board; then the night jobs timed.

    python3 tools/qa_load.py 5 20 50

Prints per scale: requests, errors, p50/p95/max answer time, database
size, night-job time.  Everything is local and fictitious; the live
site is never touched.  Password hashing is lowered (BB_PBKDF2_ROUNDS)
as in the test-suite, so sign-in times are a floor, not the ceiling.
"""
import io
import os
import statistics
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(REPO, "tests"))
sys.path.insert(0, REPO)
os.environ.setdefault("BB_PBKDF2_ROUNDS", "1000")

from helpers import PASSWORD, Client, make_fixture, start_server  # noqa
from bellmanboard import auth, db, scheduler, services  # noqa
from PIL import Image  # noqa

_buf = io.BytesIO()
Image.new("RGB", (320, 240), (120, 140, 160)).save(_buf, "JPEG")
JPEG = _buf.getvalue()

MAX_PARALLEL = 60


def build(scale_hotels, hk_per_hotel, workdir):
    conn, ids = make_fixture(os.path.join(workdir, "load.db"))
    owner = None
    from helpers import acct
    owner = acct(conn, ids["owner"])
    hotels = []
    for h in range(scale_hotels):
        if h == 0:
            hid = ids["hotel"]
            gm_id = ids["gm"]
        else:
            from bellmanboard import roles as roles_mod
            hid = services.create_hotel(conn, owner, "Load Hotel %d" % h,
                                        roles_mod.hotel_roles(),
                                        "America/Edmonton")
            gm_id = auth.create_account(
                conn, email="gm%d@load.example" % h,
                full_name="Load GM %d" % h, role="GM", password=PASSWORD,
                hotel_id=hid)
            for r in range(1, 41):
                services.add_room(conn, owner, str(100 + r), "Main", "1",
                                  hotel_id=hid)
        gm = acct(conn, gm_id)
        hk_ids = []
        existing = conn.execute(
            "SELECT id FROM accounts WHERE hotel_id=? AND role='HOUSEKEEPER'",
            (hid,)).fetchall()
        hk_ids.extend(r[0] for r in existing)
        for k in range(len(hk_ids), hk_per_hotel):
            hk_ids.append(auth.create_account(
                conn, email="", full_name="Load HK %d-%d" % (h, k),
                role="HOUSEKEEPER", password=PASSWORD, hotel_id=hid,
                username="loadhk%d_%d" % (h, k)))
        entries = []
        for r in range(1, 31):
            entries.append((str(100 + r),
                            "checkout" if r % 3 else "stayover", {}))
        from bellmanboard import clock
        services.load_day(conn, gm, clock.hotel_today(conn, hid), entries)
        named = []
        for hk_id in hk_ids:
            named.append((hk_id, conn.execute(
                "SELECT username FROM accounts WHERE id=?",
                (hk_id,)).fetchone()[0]))
        hotels.append((hid, gm_id, named))
    return conn, ids, hotels


def timed(fn, samples, errors):
    t0 = time.time()
    try:
        fn()
        samples.append(time.time() - t0)
    except Exception as exc:  # noqa: BLE001
        errors.append(repr(exc))


def run_scale(n_hotels, hk_per, workdir):
    conn, ids, hotels = build(n_hotels, hk_per, workdir)
    db_path = ids["_db"]
    storage = os.path.join(workdir, "uploads")
    os.makedirs(storage, exist_ok=True)
    server, port = start_server(db_path, storage)
    samples, errors = [], []
    sem = threading.Semaphore(MAX_PARALLEL)

    def housekeeper(hid, hk_id, username):
        with sem:
            c = Client(port)
            timed(lambda: c.login(username), samples, errors)
            timed(lambda: c.request("GET", "/hk"), samples, errors)
            timed(lambda: c.post("/hk/shift/start",
                                 {"activity": "rooms", "geo": "none"}),
                  samples, errors)
            for i in range(3):
                st, text, _h, _b = c.request("GET", "/hk")
                timed(lambda: c.upload(
                    "/hk/room/photos", {"client_id": "load-%d-%d" %
                                        (hk_id, i)},
                    {"photos": ("p.jpg", JPEG)},
                    headers={"X-BB-Queue": "1"}), samples, errors)
    threads = []
    t0 = time.time()
    for hid, _gm, named in hotels:
        for hk_id, username in named:
            t = threading.Thread(target=housekeeper,
                                 args=(hid, hk_id, username))
            t.start()
            threads.append(t)
    for t in threads:
        t.join()
    peak_s = time.time() - t0
    night0 = time.time()
    scheduler.run_once(db_path, os.path.join(workdir, "backups"), storage)
    night_s = time.time() - night0
    server.shutdown()
    server.server_close()
    size_mb = os.path.getsize(db_path) / 1e6
    p95 = statistics.quantiles(samples, n=20)[18] if len(samples) > 20 \
        else (max(samples) if samples else 0.0)
    print("hotels %2d x %d HK | requests %4d | errors %d | peak %.1fs | "
          "p50 %.2fs p95 %.2fs max %.2fs | db %.1f MB | night jobs %.1fs"
          % (n_hotels, hk_per, len(samples), len(errors), peak_s,
             statistics.median(samples) if samples else 0.0, p95,
             max(samples) if samples else 0.0, size_mb, night_s),
          flush=True)
    if errors:
        print("   first errors:", errors[:3])
    return len(errors)


def main():
    scales = [int(x) for x in sys.argv[1:]] or [5, 20, 50]
    import tempfile
    failed = 0
    for n in scales:
        with tempfile.TemporaryDirectory() as td:
            failed += run_scale(n, 10 if n < 50 else 8, td)
    print("load sweep done, total errors:", failed)
    return 1 if failed else 0   # was always 0: errors hid


if __name__ == "__main__":
    sys.exit(main())
