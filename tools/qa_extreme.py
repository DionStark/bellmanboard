"""Extreme sweep: everything runs on throwaway copies, never the
live site.  The server is killed mid-upload, the database is made
read-only, a backup bundle is corrupted, a photo file vanishes, the
clock jumps three days with a shift open, and two managers edit the
same shift at the same moment.

    python3 tools/qa_extreme.py     # prints PASS/FAIL per check
"""
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(REPO, "tests"))
sys.path.insert(0, REPO)
os.environ.setdefault("BB_PBKDF2_ROUNDS", "1000")

from helpers import PASSWORD, Client, acct, load_board, make_fixture, \
    start_server  # noqa: E402
from bellmanboard import backup, clock, db, hk, hotelcheck, \
    scheduler  # noqa: E402

RESULTS = []
JPEG = b"\xff\xd8\xff\xe0" + b"qa" * 2000


def check(name, ok, seen=""):
    RESULTS.append((name, bool(ok)))
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name,
                        (" — " + str(seen)[:150]) if seen else ""),
          flush=True)


def run(name, fn):
    try:
        ok, seen = fn()
    except Exception as exc:  # noqa: BLE001
        ok, seen = False, "%s: %s" % (type(exc).__name__, exc)
    check(name, ok, seen)


def fresh_fixture():
    tmp = tempfile.mkdtemp(prefix="bb-extreme-")
    conn, ids = make_fixture(os.path.join(tmp, "x.db"))
    load_board(conn, ids)
    storage = os.path.join(tmp, "uploads")
    os.makedirs(storage, exist_ok=True)
    return tmp, conn, ids, storage



def stage_code(tmp):
    """Copy the code where user nobody can read it (the repo lives
    under a private home directory)."""
    code = os.path.join(tmp, "code")
    shutil.copytree(os.path.join(REPO, "bellmanboard"),
                    os.path.join(code, "bellmanboard"))
    os.makedirs(os.path.join(code, "tests"))
    shutil.copy(os.path.join(REPO, "tests", "helpers.py"),
                os.path.join(code, "tests", "helpers.py"))
    for root, dirs, files in os.walk(tmp):
        for d in dirs:
            os.chmod(os.path.join(root, d), 0o777)
        for f in files:
            os.chmod(os.path.join(root, f), 0o666)
    return code

def t_kill_mid_upload():
    tmp, conn, ids, storage = fresh_fixture()
    db_path = ids["_db"]
    maria = acct(conn, ids["maria"])
    hk.start_shift(conn, maria, "rooms")
    hk.rebalance(conn, ids["hotel"])
    room, _m = hk.current(conn, maria)
    hk.start_room(conn, maria, room["id"])
    conn.close()
    env = dict(os.environ, PYTHONPATH=REPO, BB_SECRET="qa-extreme-secret-0123456789abcdef")
    proc = subprocess.Popen(
        [sys.executable, "-m", "bellmanboard", "serve", "--db", db_path,
         "--host", "127.0.0.1", "--port", "18741"],
        cwd=REPO, env=env, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL)
    try:
        c = Client(18741)
        for _i in range(50):
            try:
                c.request("GET", "/login")
                break
            except OSError:
                time.sleep(0.2)
        c.login("maria")
        c.request("GET", "/hk")

        def spam():
            for i in range(40):
                try:
                    c.upload("/hk/room/photos",
                             {"id": room["id"], "client_id": "kill-%d" % i},
                             {"photos": ("k.jpg", JPEG * 30)},
                             headers={"X-BB-Queue": "1"})
                except Exception:  # noqa: BLE001
                    return
        t = threading.Thread(target=spam, daemon=True)
        t.start()
        time.sleep(0.4)
        proc.send_signal(signal.SIGKILL)
        t.join(timeout=5)
    finally:
        if proc.poll() is None:
            proc.kill()
    conn2 = db.connect(db_path)
    integrity = conn2.execute("PRAGMA integrity_check").fetchone()[0]
    missing = 0
    for (stored,) in conn2.execute("SELECT stored_name FROM clean_photos"):
        if not os.path.exists(os.path.join(storage, stored)):
            missing += 1
    server, port = start_server(db_path, storage)
    c2 = Client(port)
    st, _loc = c2.login("fom@test.example")
    server.shutdown()
    server.server_close()
    shutil.rmtree(tmp, ignore_errors=True)
    return integrity == "ok" and missing == 0, \
        "integrity %s, photo rows without a file: %d, relogin %s" % (
            integrity, missing, st)


def t_corrupt_backup():
    tmp, conn, ids, storage = fresh_fixture()
    db_path = ids["_db"]
    bundle = backup.make_backup(db_path, os.path.join(tmp, "backups"),
                                storage_dir=storage)
    data = bytearray(open(bundle, "rb").read())
    for i in range(len(data) // 3, len(data) // 3 + 64):
        data[i] ^= 0xFF
    bad = os.path.join(tmp, "bad.bbk")
    open(bad, "wb").write(bytes(data))
    target = os.path.join(tmp, "restored.db")
    shutil.copy(db_path, target)
    before = open(target, "rb").read()
    try:
        backup.restore(bad, target, os.path.join(tmp, "rup"))
        return False, "a corrupted bundle restored without a word"
    except backup.BackupError as exc:
        intact = open(target, "rb").read() == before
        return intact, "BackupError (%s), target untouched: %s" % (
            str(exc)[:60], intact)


def t_readonly_db():
    tmp, conn, ids, storage = fresh_fixture()
    db_path = ids["_db"]
    conn.close()
    code = stage_code(tmp)
    scenario = os.path.join(tmp, "ro_scenario.py")
    with open(scenario, "w") as fh:
        fh.write(
            "import os, sys\n"
            "sys.path.insert(0, %r); sys.path.insert(0, %r)\n"
            "os.environ.setdefault('BB_PBKDF2_ROUNDS', '1000')\n"
            "from helpers import PASSWORD, Client, start_server\n"
            "server, port = start_server(%r, %r)\n"
            "c = Client(port)\n"
            "def ask(method, path, fields=None):\n"
            "    try:\n"
            "        st, text, _h, _b = c.request(method, path, fields)\n"
            "        return 'http %%d trace %%s' %% (st, 'Traceback' in text)\n"
            "    except Exception as exc:\n"
            "        return 'dropped: ' + type(exc).__name__\n"
            "print('GET', ask('GET', '/login'))\n"
            "print('POST', ask('POST', '/login', "
            "{'email': 'fom@test.example', 'password': PASSWORD}))\n"
            "server.shutdown()\n" % (os.path.join(code, "tests"), code,
                                      db_path, storage))
    os.chmod(tmp, 0o777)
    os.chmod(storage, 0o777)
    os.chmod(scenario, 0o644)
    os.chmod(db_path, 0o444)
    env = dict(os.environ, PYTHONPATH=REPO)
    out = subprocess.run(
        ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups",
         sys.executable, scenario], env=env, capture_output=True,
        text=True, timeout=120)
    os.chmod(db_path, 0o644)
    line = " | ".join(out.stdout.strip().splitlines())
    ok = "http" in line and "trace False" in line
    # and the same database works again once writable
    server, port = start_server(db_path, storage)
    c3 = Client(port)
    st3, _loc = c3.login("fom@test.example")
    server.shutdown()
    server.server_close()
    shutil.rmtree(tmp, ignore_errors=True)
    return ok and st3 == 303, \
        "as nobody with a read-only DB: %s; writable again, login %d" % (
            line, st3)


def t_missing_photo():
    tmp, conn, ids, storage = fresh_fixture()
    maria = acct(conn, ids["maria"])
    hk.start_shift(conn, maria, "rooms")
    hk.rebalance(conn, ids["hotel"])
    room, _m = hk.current(conn, maria)
    hk.start_room(conn, maria, room["id"])
    fn = "gone.jpg"
    with open(os.path.join(storage, fn), "wb") as fh:
        fh.write(JPEG)
    hk.add_photos(conn, maria, room["id"], [(fn, "image/jpeg")])
    pid, stored = conn.execute(
        "SELECT id, stored_name FROM clean_photos LIMIT 1").fetchone()
    os.unlink(os.path.join(storage, stored))
    server, port = start_server(ids["_db"], storage)
    c = Client(port)
    c.login("gm@test.example")
    st, text, _h, _b = c.request("GET", "/photos/file/%d" % pid)
    server.shutdown()
    server.server_close()
    hotelcheck.run(conn, ids["_db"], ids["hotel"], storage,
                   os.path.join(tmp, "backups"))
    row = conn.execute("SELECT results FROM hotel_checks ORDER BY id "
                       "DESC LIMIT 1").fetchone()
    flagged = row and "missing" in row[0]
    shutil.rmtree(tmp, ignore_errors=True)
    return st == 404 and bool(flagged), \
        "photo page %d, hotel check flags the loss: %s" % (st, flagged)


def t_backup_unwritable():
    tmp, conn, ids, storage = fresh_fixture()
    ro = os.path.join(tmp, "ro")
    os.makedirs(ro)
    os.chmod(tmp, 0o777)
    os.chmod(ro, 0o555)
    code = stage_code(tmp)
    scenario = os.path.join(tmp, "bu_scenario.py")
    with open(scenario, "w") as fh:
        fh.write(
            "import sys\n"
            "sys.path.insert(0, %r)\n"
            "from bellmanboard import backup\n"
            "try:\n"
            "    backup.make_backup(%r, %r, storage_dir=%r)\n"
            "    print('RESULT success')\n"
            "except Exception as exc:\n"
            "    print('RESULT raised', type(exc).__name__)\n"
            % (code, ids["_db"], ro, storage))
    os.chmod(scenario, 0o644)
    os.chmod(ro, 0o555)
    env = dict(os.environ, PYTHONPATH=code)
    out = subprocess.run(
        ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups",
         sys.executable, scenario], env=env, capture_output=True,
        text=True, timeout=120)
    line = (out.stdout.strip().splitlines() or [""])[-1]
    ok = conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    shutil.rmtree(tmp, ignore_errors=True)
    return "raised" in line and ok, \
        "as nobody: %s; source database intact: %s" % (line, ok)


def t_clock_jump():
    tmp, conn, ids, storage = fresh_fixture()
    maria = acct(conn, ids["maria"])
    hk.start_shift(conn, maria, "rooms")
    from datetime import timedelta
    before = clock.now_utc()
    clock.set_base(before + timedelta(days=3))
    scheduler.run_once(ids["_db"], os.path.join(tmp, "backups"), storage)
    conn2 = db.connect(ids["_db"])
    bad = conn2.execute(
        "SELECT COUNT(*) FROM shifts WHERE ended_at IS NOT NULL AND "
        "ended_at < started_at").fetchone()[0]
    open_left = conn2.execute(
        "SELECT COUNT(*) FROM shifts WHERE ended_at IS NULL").fetchone()[0]
    clock.set_base(before)   # not None: the next test needs the
    # fixture clock, or its 10:00 shift end is "in the future"
    # whenever the sweep runs in the morning
    shutil.rmtree(tmp, ignore_errors=True)
    return bad == 0, \
        "negative shifts: %d, still open after 3 days idle: %d" % (
            bad, open_left)


def t_two_managers_one_shift():
    tmp, conn, ids, storage = fresh_fixture()
    maria = acct(conn, ids["maria"])
    hk.start_shift(conn, maria, "rooms")
    shift_id = hk.open_shift(conn, maria)["id"]
    hk.end_shift(conn, maria)
    errors = []

    def edit(key, end_hm):
        try:
            c2 = db.connect(ids["_db"])
            hk.edit_shift(c2, acct(c2, ids[key]), shift_id, "08:00",
                          end_hm, 30, "qa race")
            c2.close()
        except Exception as exc:  # noqa: BLE001
            errors.append(repr(exc))
    t1 = threading.Thread(target=edit, args=("gm", "10:00"))
    t2 = threading.Thread(target=edit, args=("fom", "10:30"))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    n = conn.execute("SELECT COUNT(*) FROM shift_edits WHERE shift_id=?",
                     (shift_id,)).fetchone()[0]
    end = conn.execute("SELECT ended_at FROM shifts WHERE id=?",
                       (shift_id,)).fetchone()[0]
    shutil.rmtree(tmp, ignore_errors=True)
    return not errors and n >= 1 and end is not None, \
        "errors %s, history rows %d, final end %s" % (errors, n, end)


def main():
    run("server killed mid-upload: data survives", t_kill_mid_upload)
    run("corrupted backup is refused, target untouched", t_corrupt_backup)
    run("read-only database: no crash, no internals, recovers",
        t_readonly_db)
    run("a vanished photo file is a 404 and gets flagged", t_missing_photo)
    run("backup into an unwritable dir fails cleanly", t_backup_unwritable)
    run("clock jumps 3 days with a shift open", t_clock_jump)
    run("two managers edit one shift at once", t_two_managers_one_shift)
    failed = [r for r in RESULTS if not r[1]]
    print("\n%d checks, %d failed" % (len(RESULTS), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
