"""QA2 (09.12): disk care, photo metadata stripping, month-simulator
agreement.  LOCAL / isolated only: every database, upload folder and
watchdog copy lives under /tmp; production paths are never touched and
deploy/watchdog.sh itself is never executed (only a sandboxed copy
with its paths rewritten, systemctl/logger stubbed).

    ~/workspace/qa-venv/bin/python tools/qa_built_care.py [--section X]

Sections: disk, photo, sim, all (default).  One PASS/FAIL line per
sub-check, with the evidence on the same line.
"""
import argparse
import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tests"))
os.environ.setdefault("BB_PBKDF2_ROUNDS", "1000")
os.environ.pop("BB_SMTP_HOST", None)

RESULTS = []


def check(name, ok, evidence):
    RESULTS.append(ok)
    print("%s %s | %s" % ("PASS" if ok else "FAIL", name, evidence),
          flush=True)
    return ok


# --------------------------------------------------------------- disk care
def section_disk():
    import helpers
    from bellmanboard import diskcare, hk

    conn, ids = helpers.make_fixture()
    helpers.load_board(conn, ids)
    db_path = ids["_db"]
    base = os.path.dirname(db_path)
    storage = os.path.join(base, "uploads")
    bdir = os.path.join(base, "backups")
    os.makedirs(storage, exist_ok=True)
    os.makedirs(bdir, exist_ok=True)

    def put(name, age_h, size):
        path = os.path.join(storage, name)
        with open(path, "wb") as fh:
            fh.write(b"\xff\xd8\xff\xe0" + b"k" * (size - 4))
        t = time.time() - age_h * 3600
        os.utime(path, (t, t))
        return path

    maria = helpers.acct(conn, ids["maria"])
    hk.start_shift(conn, maria, "rooms")
    room, _m = hk.current(conn, maria)
    hk.start_room(conn, maria, room["id"])
    kept = put("kept.jpg", age_h=100, size=500)          # referenced, old
    hk.add_photos(conn, maria, room["id"], [("kept.jpg", "image/jpeg")])
    orphan_size = 1234
    orphan = put("orphan.jpg", age_h=100, size=orphan_size)   # > 48 h
    young = put("young.jpg", age_h=1, size=700)               # < 48 h
    daily = os.path.join(bdir, "bellmanboard-20200101-0300.bbk")
    with open(daily, "wb") as fh:
        fh.write(b"x" * 100)
    old_t = time.time() - 400 * 86400
    os.utime(daily, (old_t, old_t))

    res = diskcare.cleanup(conn, db_path, storage, bdir)
    items = res["items"]
    check("diskcare.referenced_file_kept", os.path.exists(kept),
          "kept.jpg exists after cleanup; items=%s" % items)
    check("diskcare.young_unreferenced_kept", os.path.exists(young),
          "young.jpg (1 h old, unreferenced) exists after cleanup")
    check("diskcare.old_unreferenced_removed", not os.path.exists(orphan),
          "orphan.jpg (100 h old, unreferenced) removed; "
          "items['files without a record']=%s"
          % items.get("files without a record"))
    check("diskcare.daily_backup_kept", os.path.exists(daily),
          "400-day-old daily .bbk in backups dir still exists "
          "(cleanup never touches the backup dir)")
    check("diskcare.freed_bytes_reported", res["freed"] >= orphan_size,
          "freed=%d bytes, orphan alone was %d bytes"
          % (res["freed"], orphan_size))
    conn.close()

    # disk_state thresholds (the levels diskcare.watch / opsconsole use)
    levels = {}
    for pct_free in (50, 15, 5):
        fake = mock.Mock(free=pct_free, total=100, used=100 - pct_free)
        with mock.patch("shutil.disk_usage", return_value=fake):
            levels[pct_free] = diskcare.disk_state("/tmp")["level"]
    check("diskcare.disk_state_thresholds",
          levels == {50: "ok", 15: "warn", 5: "bad"},
          "mocked free %% -> level: %s (warn<%s%%, bad<%s%%)"
          % (levels, diskcare.WARN_PCT, diskcare.BAD_PCT))

    section_watchdog()


def section_watchdog():
    src_path = os.path.join(REPO, "deploy", "watchdog.sh")
    src = open(src_path).read()
    check("watchdog.threshold_logic_static",
          '-lt 5' in src and "cleanup" in src and '"$N" -ge 2' in src,
          "watchdog.sh: cleanup only when free<5%%, restart only after "
          "2 consecutive bad answers (text inspection of deploy/watchdog.sh)")

    import getpass
    import http.server
    import threading

    sb = tempfile.mkdtemp(prefix="bb-qa2-watchdog-")
    base = os.path.join(sb, "base")
    data = os.path.join(base, "data")
    for d in (data, os.path.join(data, "uploads"),
              os.path.join(data, "backups"), os.path.join(base, "app"),
              os.path.join(sb, "bin")):
        os.makedirs(d, exist_ok=True)
    dbfile = os.path.join(data, "bellmanboard.db")
    with open(dbfile, "wb") as fh:
        fh.write(b"fake-db")
    os.chmod(dbfile, 0o644)                     # wrong on purpose
    stub_log = os.path.join(sb, "stub.log")
    for tool in ("systemctl", "logger"):
        p = os.path.join(sb, "bin", tool)
        with open(p, "w") as fh:
            fh.write('#!/bin/sh\necho "%s $@" >> %s\n' % (tool, stub_log))
        os.chmod(p, 0o755)
    state = os.path.join(sb, "fail.state")

    def sandbox(url):
        txt = src.replace("BASE=/opt/bellmanboard", "BASE=%s" % base)
        txt = txt.replace("STATE=/run/bb-watchdog.fail", "STATE=%s" % state)
        txt = txt.replace("USER_NAME=bellman",
                          "USER_NAME=%s" % getpass.getuser())
        txt = txt.replace("URL=http://127.0.0.1:8080/login", "URL=%s" % url)
        assert "/opt/bellmanboard" not in txt and "/run/bb-" not in txt
        path = os.path.join(sb, "watchdog.sh")
        with open(path, "w") as fh:
            fh.write(txt)
        return path

    env = dict(os.environ)
    env["PATH"] = os.path.join(sb, "bin") + ":" + env["PATH"]

    def run(path):
        return subprocess.run(["sh", path], env=env,
                              capture_output=True, text=True, timeout=60)

    # --- site answers 200: permissions repaired, no restart
    handler = type("H", (http.server.BaseHTTPRequestHandler,), {
        "do_GET": lambda s: (s.send_response(200), s.end_headers(),
                             s.wfile.write(b"ok")),
        "log_message": lambda *a: None})
    httpd = http.server.HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/login" % httpd.server_address[1]
    r = run(sandbox(url))
    mode = oct(os.stat(dbfile).st_mode & 0o777)
    stub = open(stub_log).read() if os.path.exists(stub_log) else ""
    check("watchdog.sandbox_perms_fixed_and_no_restart_when_up",
          r.returncode == 0 and mode == "0o600"
          and "systemctl" not in stub and not os.path.exists(state),
          "exit=%d db mode %s->0o600, systemctl stub calls: %s, "
          "fail-state exists=%s" % (r.returncode, mode,
                                    stub.count("systemctl"),
                                    os.path.exists(state)))
    httpd.shutdown()

    # --- site dead: 1st run only counts, 2nd run restarts (stubbed)
    if os.path.exists(stub_log):
        os.unlink(stub_log)
    dead = "http://127.0.0.1:9/login"           # discard port: refused
    path = sandbox(dead)
    r1 = run(path)
    n1 = open(state).read().strip() if os.path.exists(state) else "?"
    stub1 = open(stub_log).read() if os.path.exists(stub_log) else ""
    r2 = run(path)
    stub2 = open(stub_log).read() if os.path.exists(stub_log) else ""
    check("watchdog.sandbox_two_failures_then_restart",
          r1.returncode == 0 and n1 == "1" and "systemctl" not in stub1
          and "systemctl restart bellmanboard" in stub2
          and not os.path.exists(state),
          "run1: fail-count=%s, systemctl called=%s; run2: systemctl "
          "stub log=%r, fail-state cleared=%s"
          % (n1, "systemctl" in stub1, stub2.strip().splitlines()[-1:]
             if stub2.strip() else [], not os.path.exists(state)))
    print("NOT COVERED watchdog.live_fire | breaking real permissions, "
          "filling the real disk and stopping the real service on "
          "production were not done (task instruction); covered instead "
          "via the sandboxed copy above", flush=True)


# ---------------------------------------------------------- photo metadata
def _jpeg_with_gps(w=23, h=11):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (30, 120, 200)).save(buf, "JPEG")
    raw = buf.getvalue()
    gps = (b"Exif\x00\x00" + b"II*\x00\x08\x00\x00\x00" + b"GPSMARKERQA2"
           + b"\x00" * 16)
    app1 = b"\xff\xe1" + struct.pack(">H", len(gps) + 2) + gps
    com = b"\xff\xfe" + struct.pack(">H", len(b"GPSCOMMENT") + 2) \
        + b"GPSCOMMENT"
    return raw[:2] + app1 + com + raw[2:], (w, h)


def _png_with_text(w=19, h=7):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (10, 200, 90)).save(buf, "PNG")
    raw = buf.getvalue()

    def chunk(typ, data):
        return (struct.pack(">I", len(data)) + typ + data
                + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF))

    text = chunk(b"tEXt", b"GPS\x00GPSMARKERQA2")
    exif = chunk(b"eXIf", b"GPSMARKERQA2")
    iend = raw.rfind(b"IEND") - 4
    return raw[:iend] + text + exif + raw[iend:], (w, h)


def _webp_with_exif(w=17, h=9):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (220, 160, 20)).save(buf, "WEBP")
    raw = buf.getvalue()
    payload = b"GPSMARKERQA2" + b"\x00" * 6          # 18 bytes, even
    exif = b"EXIF" + struct.pack("<I", len(payload)) + payload
    body = raw[12:] + exif
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WEBP" + body, \
        (w, h)


def section_photo():
    from PIL import Image
    from bellmanboard import imagemeta, services

    cases = [("jpeg_gps_exif", _jpeg_with_gps(), ".jpg"),
             ("png_text_chunks", _png_with_text(), ".png"),
             ("webp_exif", _webp_with_exif(), ".webp")]
    for name, (raw, dims), ext in cases:
        assert b"GPSMARKERQA2" in raw, name
        # the app's upload path: web.save_upload/save_uploads do
        # sniff_image() then imagemeta.strip(data, ext) before storing
        _ctype, sniffed_ext = services.sniff_image(raw)
        out = imagemeta.strip(raw, sniffed_ext)
        ok_meta = (b"GPSMARKERQA2" not in out and b"GPSCOMMENT" not in out
                   and b"Exif" not in out and b"tEXt" not in out
                   and b"eXIf" not in out and b"EXIF" not in out)
        try:
            im = Image.open(io.BytesIO(out))
            im.load()
            ok_img = im.size == dims
            got = im.size
        except Exception as exc:                       # noqa: BLE001
            ok_img, got = False, repr(exc)
        check("imagemeta.%s" % name,
              sniffed_ext == ext and ok_meta and ok_img,
              "ext sniffed=%s, in=%dB out=%dB, GPS/text markers in stored "
              "bytes=%s, PIL opens stored bytes size=%s (expected %s)"
              % (sniffed_ext, len(raw), len(out), not ok_meta, got, dims))
    print("NOT COVERED imagemeta.real_device_photos | no real iPhone/"
          "Android photos were used; synthetic PIL-built files only "
          "(task instruction)", flush=True)


# ------------------------------------------------------- month agreement
def section_sim():
    import helpers
    from bellmanboard import clock, db, hk, payroll, staffing, stats

    tmp = tempfile.mkdtemp(prefix="bb-qa2-sim-")
    db_path = os.path.join(tmp, "sim.db")
    storage = os.path.join(tmp, "uploads")
    conn, ids = helpers.make_fixture(path=db_path)
    hotel = ids["hotel"]
    gm = helpers.acct(conn, ids["gm"])
    conn.close()

    sys.path.insert(0, os.path.join(REPO, "tools"))
    os.environ.setdefault("BB_TEST_PASSWORD", "sim-month-2026")
    from simulate_month import Sim
    sim = Sim(db_path, storage, hotel, days=30, seed=1)
    totals = sim.run()
    conn = db.connect(db_path)

    # period = the simulated days (hotel-local), derived from the data
    d_from, d_to = conn.execute(
        "SELECT MIN(date), MAX(date) FROM day_rooms WHERE hotel_id=?",
        (hotel,)).fetchone()
    ndays = conn.execute(
        "SELECT COUNT(DISTINCT date) FROM day_rooms WHERE hotel_id=?",
        (hotel,)).fetchone()[0]

    # (a) statistics service
    mv = stats.metric_values(conn, hotel, d_from, d_to)
    hk_stats = stats.housekeeper_stats(conn, hotel, d_from, d_to)
    a_cleans = mv["cleans_total"]
    a_cleans_per_person = sum(p["cleans"] for p in hk_stats)
    a_shift_min = sum(p["worked_minutes"] for p in hk_stats)

    # (b) daily reports data (staffing.day_summary, one call per day)
    from datetime import date as _date, timedelta as _td
    b_cleans = b_cleans_pp = 0
    cur = _date.fromisoformat(d_from)
    while cur <= _date.fromisoformat(d_to):
        s = staffing.day_summary(conn, gm, cur.isoformat())
        b_cleans += s["done"] + len(s["waiting_check"])
        b_cleans_pp += sum(c for _n, c, _col in s["per_person"])
        cur += _td(days=1)

    # (c) payroll / timesheet data
    lines, people = payroll.timesheet(conn, gm, d_from, d_to)
    c_shift_min = round(sum(p["hours"] for p in people) * 60, 2)
    c_shift_count = sum(p["shifts"] for p in people)
    ot = hk.overtime_summary(conn, gm, d_from, d_to)
    c2_shift_min = round(sum(t * 60 for _n, t, _d, _w in ot), 2)

    print("SIM period %s..%s (%d board days, %d sim days requested) | "
          "simulator's own counters: %s" % (d_from, d_to, ndays, 30,
                                            totals), flush=True)
    print("SIM cleanings: stats.metric_values=%d "
          "stats.housekeeper_stats(sum)=%d daily_reports(done+waiting,"
          " summed)=%d daily_reports(per_person sum)=%d simulator=%d"
          % (a_cleans, a_cleans_per_person, b_cleans, b_cleans_pp,
             totals["cleaned"]), flush=True)
    print("SIM shift minutes: stats.housekeeper_stats worked=%.1f "
          "payroll.timesheet=%.2f (per-shift hours rounded to 0.01 h) "
          "hk.overtime_summary=%.2f (per-person hours rounded to 0.1 h) "
          "shifts: payroll=%d stats=%d"
          % (a_shift_min, c_shift_min, c2_shift_min, c_shift_count,
             sum(p["shifts"] for p in hk_stats)), flush=True)
    print("SIM cleaning minutes (context): room_cleans main minutes "
          "sum=%.1f over %d timed cleans"
          % (sum(c["minutes"] for c in
                 stats.room_cleans(conn, hotel, d_from, d_to)),
             mv["cleaning_sessions"]), flush=True)

    check("sim.cleanings_stats_vs_daily",
          a_cleans == b_cleans == b_cleans_pp,
          "stats=%d daily=%d daily_per_person=%d delta=%d"
          % (a_cleans, b_cleans, b_cleans_pp, a_cleans - b_cleans))
    check("sim.cleanings_stats_vs_per_person",
          a_cleans == a_cleans_per_person,
          "stats.metric_values=%d housekeeper_stats sum=%d delta=%d; "
          "payroll/timesheet carries no cleaning count (documented: "
          "payroll.py counts shifts/hours only), so no third cleaning "
          "number exists there" % (a_cleans, a_cleans_per_person,
                                   a_cleans - a_cleans_per_person))
    sessions = conn.execute(
        "SELECT COUNT(*) FROM cleaning_sessions WHERE hotel_id=? AND "
        "helping=0 AND finished_at IS NOT NULL", (hotel,)).fetchone()[0]
    returned = conn.execute(
        "SELECT COALESCE(SUM(returned_count),0) FROM day_rooms WHERE "
        "hotel_id=? AND date>=? AND date<=?",
        (hotel, d_from, d_to)).fetchone()[0]
    check("sim.cleanings_vs_simulator_counter",
          sessions == totals["cleaned"]
          and a_cleans + returned == sessions,
          "stats/daily count cleaned room-days=%d; simulator counts "
          "clean_room() calls=%d; finished non-help cleaning_sessions="
          "%d; delta=%d = re-cleans after failed checks "
          "(SUM(returned_count)=%d) -- documented in stats.room_cleans: "
          "'One row per room-day that was cleaned -- the unit every "
          "cleaning figure counts', while sessions count every clean "
          "including re-cleans" % (a_cleans, totals["cleaned"], sessions,
                                   sessions - a_cleans, returned))
    zero_len = conn.execute(
        "SELECT COUNT(*) FROM cleaning_sessions WHERE hotel_id=? AND "
        "finished_at IS NOT NULL AND started_at=finished_at",
        (hotel,)).fetchone()[0]
    all_sess = conn.execute(
        "SELECT COUNT(*) FROM cleaning_sessions WHERE hotel_id=? AND "
        "finished_at IS NOT NULL", (hotel,)).fetchone()[0]
    clean_mins = sum(c["minutes"] for c in
                     stats.room_cleans(conn, hotel, d_from, d_to))
    check("sim.cleaning_minutes_zero_is_simulator_artifact",
          clean_mins == 0 and zero_len == all_sess,
          "total main cleaning minutes=%.1f because %d/%d finished "
          "sessions have started_at=finished_at: the simulator sets "
          "the clock once per round and starts+finishes a room within "
          "the same simulated minute (simulate_month.run_day), so "
          "session durations are 0 by construction, not by an app bug"
          % (clean_mins, zero_len, all_sess))
    d_pay = c_shift_min - a_shift_min
    check("sim.shift_minutes_stats_vs_payroll",
          abs(d_pay) <= 0.6 * max(c_shift_count, 1),
          "stats=%.1f payroll=%.2f delta=%.2f min over %d shifts; "
          "documented reason: payroll.timesheet rounds each shift's "
          "hours to 0.01 h (max 0.3 min/shift rounding), stats keeps "
          "exact minutes" % (a_shift_min, c_shift_min, d_pay,
                             c_shift_count))
    d_ot = c2_shift_min - a_shift_min
    n_people = max(len(ot), 1)
    check("sim.shift_minutes_stats_vs_overtime_summary",
          abs(d_ot) <= 3.0 * n_people,
          "stats=%.1f overtime_summary=%.2f delta=%.2f min over %d "
          "people; documented reason: hk.overtime_summary rounds each "
          "person's total to 0.1 h (max 3 min/person)"
          % (a_shift_min, c2_shift_min, d_ot, n_people))
    print("NOT COVERED sim.shift_minutes_in_daily_reports | "
          "staffing.day_summary exposes per-person clean counts and an "
          "overtime list only; it has no total shift-minutes figure to "
          "agree with (documented in staffing.day_summary)", flush=True)
    conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--section", default="all",
                    choices=("all", "disk", "photo", "sim"))
    args = ap.parse_args()
    if args.section in ("all", "disk"):
        section_disk()
    if args.section in ("all", "photo"):
        section_photo()
    if args.section in ("all", "sim"):
        section_sim()
    print("OVERALL %s (%d/%d sub-checks passed)"
          % ("PASS" if all(RESULTS) else "FAIL",
             sum(RESULTS), len(RESULTS)), flush=True)
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
