"""QA2 next-block part 1: phone screens matrix (Playwright, iPhone +
Android), sign-in landing, Night Auditor route matrix, audit across
midnight + server restart, concurrent marking, handover dates across
time zones with FOM notified exactly once, checklist setup (add /
switch off while open, 50 points, French).

LOCAL fixtures only (tests/helpers.py). Never contacts production.
Run: ~/workspace/qa-venv/bin/python tools/qa_nb_mobile.py
Log: ~/workspace/your_files/bellmanboard-qa2-2026-12-09/logs/qa_nb_mobile.log
"""
import json
import os
import sys
import threading
import traceback
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

os.environ.setdefault("BB_PBKDF2_ROUNDS", "1000")
os.environ.setdefault("BB_COOKIE_SECURE", "0")

from helpers import JPEG, PASSWORD, Client, acct, load_board, make_fixture, \
    start_server  # noqa: E402
from bellmanboard import auth, clock, db, nightaudit, remarks, roles, \
    services  # noqa: E402

LOG_PATH = os.path.expanduser(
    "~/workspace/your_files/bellmanboard-qa2-2026-12-09/logs/qa_nb_mobile.log")
LINES = []
COUNTS = {}


def log(section, ok, label, evidence=""):
    tag = "PASS" if ok else "FAIL"
    LINES.append("[%s] %s :: %s%s" % (section, tag, label,
                                      (" -- " + evidence) if evidence else ""))
    COUNTS.setdefault(section, [0, 0])
    COUNTS[section][0 if ok else 1] += 1
    print(LINES[-1], flush=True)


def note(section, text):
    LINES.append("[%s] NOTE :: %s" % (section, text))
    print(LINES[-1], flush=True)


def flush_log():
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    with open(LOG_PATH, "w") as fh:
        fh.write("\n".join(LINES) + "\n")


# ------------------------------------------------------------------ setup
conn, ids = make_fixture()
board = load_board(conn, ids)
storage = os.path.join(ids["_tmp"], "uploads")
os.makedirs(storage, exist_ok=True)


def _photo(name="p.jpg"):
    with open(os.path.join(storage, name), "wb") as fh:
        fh.write(JPEG)
    return (name, "image/jpeg")


def A(key):
    return acct(conn, ids[key])


ids["na"] = auth.create_account(
    conn, email="na@test.example", full_name="Nina Night",
    role="NIGHT_AUDITOR", password=PASSWORD, hotel_id=ids["hotel"],
    created_by=ids["owner"])
ids["na_b"] = auth.create_account(
    conn, email="na_b@test.example", full_name="Nora Night B",
    role="NIGHT_AUDITOR", password=PASSWORD, hotel_id=ids["hotel_b"],
    created_by=ids["owner"])

owner = A("owner")
hotel_c = services.create_hotel(conn, owner, "Hotel C",
                                roles.hotel_roles(), "Pacific/Auckland")
ids["hotel_c"] = hotel_c
for key, role in (("gm_c", "GM"), ("fom_c", "FOM"), ("na_c", "NIGHT_AUDITOR")):
    ids[key] = auth.create_account(
        conn, email="%s@test.example" % key, full_name=key.title(),
        role=role, password=PASSWORD, hotel_id=hotel_c,
        created_by=ids["owner"])

# Content so the phone pages have something to show (hotel A).
remark_id = remarks.create(conn, A("ehk"), storage, "Leaking tap in 101",
                           _photo(), "person:%d" % ids["ivanov"],
                           board["101"]["room_id"])
ticket_id = services.create_ticket(conn, A("gm"), "Lobby door closer broken",
                                   "slams shut", "normal", None)
services.create_guest_request(conn, A("fom"), "Extra towels please",
                              board["102"]["room_id"])
room_dr_id = board["101"]["id"]

server, port = start_server(ids["_db"])
BASE = "http://127.0.0.1:%d" % port

ROLE_LOGIN = [  # (role key, login identifier)
    ("GM", "gm@test.example"), ("AGM", "agm@test.example"),
    ("OM", "om@test.example"), ("RDM", "rdm@test.example"),
    ("FOM", "fom@test.example"), ("EHK", "ehk@test.example"),
    ("HKS", "hks@test.example"), ("FOS", "fos@test.example"),
    ("GSM", "gsm@test.example"), ("GSS", "gss@test.example"),
    ("CHECKER", "checker@test.example"),
    ("MAINTENANCE", "ivanov@test.example"),
    ("HOUSEKEEPER", "maria"),
    ("OWNER", "owner@test.example"),
    ("OPERATOR", "operator@test.example"),
    ("NIGHT_AUDITOR", "na@test.example"),
]
PATHS = ["/m", "/m/rooms", "/m/rooms/%d" % room_dr_id, "/m/remark",
         "/m/remarks", "/m/remarks/%d" % remark_id, "/m/tickets",
         "/m/tickets/new", "/m/requests", "/m/notes", "/m/audit",
         "/m/hotels", "/m/hotels/%d" % ids["hotel"], "/m/system"]

HOTEL_ROLES = {r for r, (_t, sc) in roles.ROLES.items() if sc == "hotel"}


def expected_ok(role, path):
    """True = 200 expected, False = refusal expected, None = only
    'no 500 / no stack trace' is asserted (AUTH pages, platform quirks)."""
    caps = roles.caps_for(role)
    if path == "/m":
        return None                      # housekeeper redirects to /hk
    if path.startswith("/m/rooms"):
        return "rooms.view" in caps and role in HOTEL_ROLES
    if path == "/m/remark":
        return "remarks.send" in caps
    if path in ("/m/remarks", "/m/notes") or path.startswith("/m/remarks/"):
        return None
    if path == "/m/tickets":
        return "tickets.view" in caps and role in HOTEL_ROLES
    if path == "/m/tickets/new":
        return "tickets.create" in caps and role in HOTEL_ROLES
    if path == "/m/requests":
        return "guest_requests.view" in caps and role in HOTEL_ROLES
    if path == "/m/audit":
        return "nightaudit.view" in caps and role in HOTEL_ROLES
    if path == "/m/hotels":
        return bool({"hotels.manage", "platform.view_hotels"} & caps)
    if path.startswith("/m/hotels/"):
        return "hotels.manage" in caps
    if path == "/m/system":
        return "platform.tech" in caps
    return None


# ------------------------------------------------------- 1. phone screens
def section_matrix():
    S = "1-matrix"
    from playwright.sync_api import sync_playwright
    devices = [
        ("iphone", "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) "
                   "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 "
                   "Mobile/15E148 Safari/604.1", 390, 844),
        ("android", "Mozilla/5.0 (Linux; Android 14; Pixel 8) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Mobile Safari/537.36", 412, 915),
    ]
    matrix_rows = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for dname, ua, w, h in devices:
            for role, login_id in ROLE_LOGIN:
                ctx = browser.new_context(user_agent=ua, viewport={
                    "width": w, "height": h}, is_mobile=True,
                    has_touch=True)
                page = ctx.new_page()
                try:
                    page.goto(BASE + "/login")
                    page.fill('input[name="email"]', login_id)
                    page.fill('input[name="password"]', PASSWORD)
                    page.click('button[type="submit"]')
                    page.wait_for_load_state("load")
                    logged_in = "/login" not in page.url
                    log(S, logged_in, "%s %s login" % (dname, role),
                        "landed on %s" % page.url)
                    for path in PATHS:
                        try:
                            resp = page.goto(BASE + path)
                            status = resp.status if resp else 0
                            body = page.content()
                        except Exception as exc:  # noqa: BLE001
                            status, body = 0, str(exc)
                        trace = ("Traceback" in body or "monospace" in body
                                 or "Internal Server Error" in body)
                        exp = expected_ok(role, path)
                        ok = status != 500 and not trace and status != 0
                        detail = "status=%d url=%s" % (status, page.url)
                        if exp is True and status != 200:
                            ok = False
                            detail += " EXPECTED 200"
                        if exp is False and status == 200 and \
                                path in page.url:
                            ok = False
                            detail += " EXPECTED refusal"
                        matrix_rows.append("%s|%s|%s|%d|%s" % (
                            dname, role, path, status,
                            "ok" if ok else "BAD"))
                        log(S, ok, "%s %s GET %s" % (dname, role, path),
                            detail)
                finally:
                    ctx.close()
        browser.close()
    note(S, "matrix table (device|role|path|status|verdict):")
    for r in matrix_rows:
        LINES.append("  " + r)
    # manifest + icons (served without sign-in)
    c = Client(port)
    st, body, _h, _d = c.request("GET", "/hk/manifest.webmanifest")
    log(S, st == 200, "GET /hk/manifest.webmanifest", "status=%d" % st)
    icons = []
    if st == 200:
        try:
            icons = [i["src"] for i in json.loads(body).get("icons", [])]
        except Exception as exc:  # noqa: BLE001
            log(S, False, "manifest parses as JSON", str(exc))
    log(S, bool(icons), "manifest lists icons", "icons=%s" % icons)
    for src in icons:
        st, _b, _h, _d = c.request("GET", src)
        log(S, st == 200, "icon %s exists" % src, "status=%d" % st)
    LINES.append("[1-matrix] NOT COVERED :: 'Add to Home Screen' install "
                 "prompt cannot be automated in this harness")
    print(LINES[-1], flush=True)


# ------------------------------------------------------- 2. sign-in landing
def section_landing():
    S = "2-landing"
    phone = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like "
                           "Mac OS X) Mobile/15E148"}
    desk = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/131.0.0.0 Safari/537.36"}
    for label, hdrs, want in (("phone", phone, "/m"),
                              ("desktop", desk, "/rooms")):
        c = Client(port)
        st, _b, h, _d = c.request("POST", "/login",
                                  {"email": "gm@test.example",
                                   "password": PASSWORD}, headers=hdrs)
        first = h.get("Location")
        st2, _b2, h2, _d2 = c.request("GET", "/", headers=hdrs)
        landed = h2.get("Location")
        log(S, st == 303 and landed == want,
            "GM sign-in with %s UA lands on %s" % (label, want),
            "POST /login -> %s (status %d); GET / -> %s (status %d)"
            % (first, st, landed, st2))
    c = Client(port)
    c.request("POST", "/login", {"email": "na@test.example",
                                 "password": PASSWORD}, headers=phone)
    _st, _b, h, _d = c.request("GET", "/", headers=phone)
    # owner 10.12: the checklist IS the auditor's home
    log(S, h.get("Location") == "/m/audit",
        "NA sign-in with phone UA lands on his checklist /m/audit",
        "GET / -> %s" % h.get("Location"))


# ------------------------------------------------------- 3. NA route matrix
def section_na_matrix():
    S = "3-na-matrix"
    c = Client(port)
    c.login("na@test.example")
    allowed = ["/m", "/m/audit", "/night-audit", "/m/requests", "/m/tickets",
               "/m/tickets/new", "/m/rooms", "/m/notes", "/m/remarks",
               "/incidents", "/lost-found", "/rounds", "/handover"]
    for path in allowed:
        st, body, _h, _d = c.request("GET", path)
        log(S, st == 200 and "Traceback" not in body,
            "NA allowed GET %s" % path, "status=%d" % st)
    refused = ["/staff", "/stats", "/settings", "/payroll", "/timesheets",
               "/m/hotels", "/m/hotels/%d" % ids["hotel"], "/m/system",
               "/m/remark", "/admin/hotels", "/operator"]
    for path in refused:
        st, _b, h, _d = c.request("GET", path)
        how = ("HTTP %d" % st) if st != 303 else \
            ("redirect -> %s" % h.get("Location"))
        log(S, st in (403, 404, 303), "NA refused GET %s" % path, how)


# ------------------------------------------- 4. audit across midnight + restart
def section_midnight_restart():
    S = "4-midnight-restart"
    global server, port, BASE
    na = A("na")
    hid = ids["hotel"]
    clock.set_now(datetime(2026, 12, 9, 9, 0, tzinfo=timezone.utc))
    bd0 = nightaudit.business_date(conn, hid)
    log(S, bd0 == "2026-12-08", "business date at 02:00 Edmonton",
        "business_date=%s" % bd0)
    nightaudit.start(conn, na)
    _a, rows, _done = nightaudit.progress(conn, na)
    nightaudit.mark(conn, na, rows[0][0]["id"], "done")
    nightaudit.mark(conn, na, rows[1][0]["id"], "issue", "QA midnight probe")
    clock.set_now(datetime(2026, 12, 9, 11, 30, tzinfo=timezone.utc))
    bd1 = nightaudit.business_date(conn, hid)
    _a, _rows, done = nightaudit.progress(conn, na)
    log(S, bd1 == bd0 and done == 2,
        "audit keeps business date + marks after midnight passes",
        "business_date=%s done=%d" % (bd1, done))
    # real server restart on the same DB, mid-audit
    server.shutdown()
    server.server_close()
    server, port = start_server(ids["_db"])
    BASE = "http://127.0.0.1:%d" % port
    c = Client(port)
    c.login("na@test.example")
    st, body, _h, _d = c.request("GET", "/m/audit")
    log(S, st == 200 and "2 of" in body,
        "open audit intact after server restart (HTTP view)",
        "status=%d, progress text present=%s" % (st, "2 of" in body))
    conn2 = db.connect(ids["_db"])
    try:
        na2 = acct(conn2, ids["na"])
        _a, _r, done2 = nightaudit.progress(conn2, na2)
        log(S, done2 == 2, "open audit intact after restart (service view)",
            "done=%d" % done2)
        for it, m in nightaudit.progress(conn2, na2)[1]:
            if m is None:
                nightaudit.mark(conn2, na2, it["id"], "done")
        morning = nightaudit.close(conn2, na2, "QA close after restart")
        log(S, morning == "2026-12-09", "audit closes after restart",
            "morning=%s" % morning)
    finally:
        conn2.close()


# ------------------------------------------------------- 5. concurrent marks
def section_concurrent():
    S = "5-concurrent"
    clock.set_now(datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc))
    na = A("na")
    nightaudit.start(conn, na)
    _a, rows, _d = nightaudit.progress(conn, na)
    item_id = rows[0][0]["id"]
    audit_id = nightaudit.current(conn, na)["id"]
    results = {}

    def worker(name, key):
        c2 = db.connect(ids["_db"])
        try:
            barrier.wait(timeout=15)
            nightaudit.mark(c2, acct(c2, ids[key]), item_id, "done")
            results[name] = "ok"
        except Exception as exc:  # noqa: BLE001
            results[name] = "%s: %s" % (type(exc).__name__, exc)
        finally:
            c2.close()

    barrier = threading.Barrier(2)
    t1 = threading.Thread(target=worker, args=("na", "na"))
    t2 = threading.Thread(target=worker, args=("fom", "fom"))
    t1.start(); t2.start(); t1.join(30); t2.join(30)
    n = conn.execute("SELECT COUNT(*) FROM night_audit_marks WHERE "
                     "audit_id=? AND item_id=?", (audit_id, item_id)
                     ).fetchone()[0]
    state = conn.execute("SELECT state FROM night_audit_marks WHERE "
                         "audit_id=? AND item_id=?", (audit_id, item_id)
                         ).fetchone()
    log(S, results.get("na") == "ok" and results.get("fom") == "ok",
        "two people mark the same point at the same time, no errors",
        "results=%s" % results)
    log(S, n == 1 and state and state[0] == "done",
        "single consistent final state", "mark rows=%d state=%s"
        % (n, state[0] if state else None))
    # leave this audit tidy: mark the rest and close it
    for it, m in nightaudit.progress(conn, na)[1]:
        if m is None:
            nightaudit.mark(conn, na, it["id"], "done")
    nightaudit.close(conn, na, "QA concurrent cleanup")


# --------------------------------------------- 6. time zones + FOM once
def section_timezones():
    S = "6-timezones"
    # One instant: Edmonton 06:00 Dec 9 (business Dec 8 -> morning Dec 9);
    # Auckland 02:00 Dec 10 (business Dec 9 -> morning Dec 10).
    clock.set_now(datetime(2026, 12, 9, 13, 0, tzinfo=timezone.utc))
    cases = [("hotel_b", "na_b", "fom_b", "2026-12-08", "2026-12-09"),
             ("hotel_c", "na_c", "fom_c", "2026-12-09", "2026-12-10")]
    for hkey, nakey, fomkey, want_bd, want_morning in cases:
        hid = ids[hkey]
        na = A(nakey)
        bd = nightaudit.business_date(conn, hid)
        log(S, bd == want_bd, "%s business date" % hkey,
            "business_date=%s" % bd)
        nightaudit.start(conn, na)
        for it, _m in nightaudit.progress(conn, na)[1]:
            nightaudit.mark(conn, na, it["id"], "done")
        morning = nightaudit.close(conn, na, "QA tz close")
        rows = conn.execute("SELECT date FROM handover_comments WHERE "
                            "hotel_id=? AND text LIKE 'Night audit%'",
                            (hid,)).fetchall()
        log(S, morning == want_morning and len(rows) == 1
            and rows[0]["date"] == want_morning,
            "%s handover note under local morning date" % hkey,
            "morning=%s handover rows=%s" % (morning, [r["date"]
                                                       for r in rows]))
        cnt = conn.execute("SELECT COUNT(*) FROM notifications WHERE "
                           "account_id=?", (ids[fomkey],)).fetchone()[0]
        log(S, cnt == 1, "%s FOM notified exactly once" % hkey,
            "notifications=%d" % cnt)
        # idempotency: close again (service) + close via HTTP + there is
        # no scheduler job that closes audits (checked in scheduler.py:
        # jobs are hotel_checks / cleanup only) -> count must stay 1.
        try:
            nightaudit.close(conn, na, "again")
            again = "no error"
        except ValueError as exc:
            again = "ValueError: %s" % exc
        c = Client(port)
        c.login({"na_b": "na_b@test.example",
                 "na_c": "na_c@test.example"}[nakey])
        c.request("GET", "/m/audit")
        st, _b, _h, _d = c.post("/m/audit/close", {"note": "again"})
        cnt2 = conn.execute("SELECT COUNT(*) FROM notifications WHERE "
                            "account_id=?", (ids[fomkey],)).fetchone()[0]
        log(S, cnt2 == 1, "%s FOM still exactly 1 after re-close attempts"
            % hkey, "service re-close: %s; HTTP close status=%d; "
            "notifications=%d" % (again, st, cnt2))
    from bellmanboard import scheduler
    jobs = [j for j in dir(scheduler) if not j.startswith("_")]
    note(S, "scheduler module exposes no night-audit close job "
            "(jobs are hotel_checks/cleanup); idempotency verified via "
            "repeat close attempts above. scheduler attrs sample: %s"
            % [j for j in jobs if "audit" in j.lower()])


# ------------------------------------------------------- 7. checklist setup
def section_setup():
    S = "7-setup"
    gm, na = A("gm"), A("na")
    hid = ids["hotel"]
    clock.set_now(datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc))
    nightaudit.start(conn, na)
    _a, rows, _d = nightaudit.progress(conn, na)
    first_id, second_id = rows[0][0]["id"], rows[1][0]["id"]
    nightaudit.mark(conn, na, first_id, "done")
    nightaudit.add_item(conn, gm, "QA extra point")
    _a, rows2, done2 = nightaudit.progress(conn, na)
    names2 = [it["name"] for it, _m in rows2]
    log(S, "QA extra point" in names2 and done2 == 1,
        "point added while audit open appears in the open audit, "
        "existing mark kept", "points=%d done=%d" % (len(rows2), done2))
    nightaudit.set_item_active(conn, gm, second_id, False)
    _a, rows3, done3 = nightaudit.progress(conn, na)
    mark_rows = conn.execute("SELECT COUNT(*) FROM night_audit_marks m "
                             "JOIN night_audits n ON n.id=m.audit_id "
                             "WHERE n.hotel_id=? AND n.business_date=?",
                             (hid, "2026-12-10")).fetchone()[0]
    log(S, all(it["id"] != second_id for it, _m in rows3)
        and done3 == 1 and mark_rows == 1,
        "point switched off while audit open leaves the open audit "
        "uncorrupted (mark rows intact in DB)",
        "visible points=%d done=%d stored marks=%d"
        % (len(rows3), done3, mark_rows))
    for it, m in rows3:
        if m is None:
            nightaudit.mark(conn, na, it["id"], "done")
    morning = nightaudit.close(conn, na, "QA setup close")
    log(S, morning == "2026-12-11", "open audit still closes cleanly "
        "after setup changes", "morning=%s" % morning)
    clock.set_now(datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc))
    _a, rows4, _d = nightaudit.progress(conn, na)
    names4 = [it["name"] for it, _m in rows4]
    log(S, "QA extra point" in names4 and
        all(it["id"] != second_id for it, _m in rows4),
        "next audit reflects the new setup",
        "points=%d" % len(rows4))
    # 50 points
    active = nightaudit.items(conn, hid)
    for i in range(50 - len(active)):
        nightaudit.add_item(conn, gm, "QA bulk point %02d" % i)
    total = len(nightaudit.items(conn, hid))
    c = Client(port)
    c.login("na@test.example")
    st1, b1, _h, _d = c.request("GET", "/m/audit")
    c2 = Client(port)
    c2.login("gm@test.example")
    st2, b2, _h, _d = c2.request("GET", "/night-audit")
    log(S, total == 50 and st1 == 200 and st2 == 200,
        "50 checklist points: audit page + setup page still work",
        "active points=%d /m/audit=%d /night-audit=%d" % (total, st1, st2))
    # French via the app's own mechanism (profile language)
    c2.request("GET", "/profile")
    st, _b, h, _d = c2.post("/profile/lang", {"lang": "fr"})
    st3, b3, _h, _d = c2.request("GET", "/night-audit")
    st4, b4, _h, _d = c2.request("GET", "/m/audit")
    fr_setup = ("Audit de nuit" in b3 and "Liste de cet hôtel" in b3
                and "Nouveau point" in b3)
    # NB: the apostrophe in "Date d'exploitation" is HTML-escaped
    # (&#x27;) in the page, so match on the unescaped fragments.
    fr_audit = ("Audit de nuit" in b4 and "exploitation" in b4)
    log(S, st3 == 200 and fr_setup,
        "French: night-audit setup screen renders French labels",
        "status=%d fr_labels=%s" % (st3, fr_setup))
    log(S, st4 == 200 and fr_audit,
        "French: phone audit screen renders French labels",
        "status=%d fr_labels=%s" % (st4, fr_audit))


SECTIONS = [section_matrix, section_landing, section_na_matrix,
            section_midnight_restart, section_concurrent,
            section_timezones, section_setup]

if __name__ == "__main__":
    for fn in SECTIONS:
        try:
            fn()
        except Exception:  # noqa: BLE001
            LINES.append("[%s] FAIL :: section crashed\n%s"
                         % (fn.__name__, traceback.format_exc()))
            print(LINES[-1], flush=True)
            COUNTS.setdefault(fn.__name__, [0, 0])[1] += 1
        flush_log()
    try:
        server.shutdown()
        server.server_close()
    except Exception:  # noqa: BLE001
        pass
    clock.set_now(None)
    total_pass = sum(v[0] for v in COUNTS.values())
    total_fail = sum(v[1] for v in COUNTS.values())
    print("SUMMARY pass=%d fail=%d" % (total_pass, total_fail))
    for k, v in COUNTS.items():
        print("  %s: pass=%d fail=%d" % (k, v[0], v[1]))
    flush_log()
    sys.exit(1 if total_fail else 0)
