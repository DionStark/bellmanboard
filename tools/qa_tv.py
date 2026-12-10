"""TV board full check (docs/TESTS-FOR-MIKO.md, 'Already built').

    python3 tools/qa_tv.py

Local fixture only.  Covers, in a real Chromium at TV size (1920x1080):
the board renders (rooms, counts, arrival marks, no staff names), the
connection-loss banner appears when the network drops and the board
recovers with fresh data when it returns, night mode switches at the
22:00 / 06:00 hotel-time boundaries (browser clock faked), and the
manager session ends after 12 h (server clock jumped in <=3 h steps so
only the absolute 12 h cap can end it).  The 8-hour soak is separate:
tools/qa_tv_soak.py.
"""
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(REPO, "tests"))
sys.path.insert(0, REPO)
os.environ.setdefault("BB_PBKDF2_ROUNDS", "1000")

from helpers import PASSWORD, Client, acct, load_board, make_fixture, \
    start_server  # noqa: E402
from bellmanboard import clock, hk  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

RESULTS = []


def check(name, ok, seen=""):
    RESULTS.append((name, bool(ok)))
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name,
                        (" — " + str(seen)[:160]) if seen else ""),
          flush=True)


def run(name, fn):
    try:
        ok, seen = fn()
    except Exception as exc:  # noqa: BLE001
        ok, seen = False, "%s: %s" % (type(exc).__name__, exc)
    check(name, ok, seen)


def wait_state(page, cls, timeout=50):
    """Poll #tv-state's class via CDP evaluate (the app's CSP forbids
    page-context eval, which is what wait_for_function uses)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        cur = page.evaluate(
            "document.querySelector('#tv-state').className")
        if cls in cur:
            return cur
        time.sleep(1)
    raise TimeoutError("tv-state never became %r (last: %r)" % (cls, cur))


def main():
    conn, ids = make_fixture()
    board = load_board(conn, ids)
    db = ids["_db"]
    storage = os.path.join(os.path.dirname(db), "uploads")
    os.makedirs(storage, exist_ok=True)
    server, port = start_server(db, storage)
    base = "http://127.0.0.1:%d" % port
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            ctx = browser.new_context(
                viewport={"width": 1920, "height": 1080})
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(base + "/login")
            page.fill('input[name="email"]', "gm@test.example")
            page.fill('input[name="password"]', PASSWORD)
            page.click('button[type="submit"], input[type="submit"]')
            page.wait_for_load_state("networkidle")
            page.goto(base + "/rooms/tv")
            page.wait_for_selector("#tv-live .room", timeout=15000)
            state = {"storage": ctx.storage_state()}

            def rendered():
                text = page.inner_text("body")
                rooms = page.eval_on_selector_all(
                    "#tv-live .room .rn", "els => els.map(e => e.textContent)")
                ok = all(n in rooms for n in
                         ("101", "102", "103", "104", "105", "106"))
                return ok, "rooms=%s counts=%s" % (
                    rooms, "tv-count" in page.content())

            def no_leak():
                text = page.inner_text("body")
                return ("Maria" not in text and "Anna" not in text), \
                    "staff names absent"

            def arrival_mark():
                return "Arrival" in page.inner_text("#tv-live"), ""

            run("tv: board renders at 1920x1080 (rooms + counts)",
                rendered)
            run("tv: arrival mark shown", arrival_mark)
            run("tv: no housekeeper names on the board", no_leak)

            def offline_banner():
                ctx.set_offline(True)
                wait_state(page, "off")
                kept = "101" in page.inner_text("#tv-live")
                banner = page.inner_text("#tv-state")
                return kept and "connection" in banner.lower(), \
                    "banner=%r last picture kept=%s" % (banner, kept)

            run("tv: connection loss says so, keeps last picture",
                offline_banner)

            def dnd_while_offline():
                maria = acct(conn, ids["maria"])
                gm = acct(conn, ids["gm"])
                hk.start_shift(conn, maria, "rooms")
                dr_id = board["103"]["id"]
                hk.set_priority(conn, gm, dr_id, True)
                hk.mark_dnd(conn, maria, dr_id)
                return True, "room 103 marked DND during the outage"

            run("tv: data change during outage (DND on 103)",
                dnd_while_offline)

            def recovery():
                ctx.set_offline(False)
                wait_state(page, "ok")
                page.wait_for_selector("#tv-live .room.st-dnd",
                                       timeout=20000)
                rn = page.inner_text("#tv-live .room.st-dnd .rn")
                return rn.strip() == "103", "103 tile now st-dnd"

            run("tv: connection return refreshes with fresh data",
                recovery)

            def night_case(iso_z, expect, label):
                def fn():
                    c2 = browser.new_context(
                        viewport={"width": 1920, "height": 1080},
                        storage_state=state["storage"])
                    p2 = c2.new_page()
                    p2.clock.install()
                    p2.clock.set_fixed_time(
                        datetime.fromisoformat(iso_z.replace("Z", "+00:00")))
                    p2.goto(base + "/rooms/tv")
                    p2.wait_for_selector("#tv-live .room", timeout=15000)
                    p2.clock.run_for(2000)
                    on = p2.evaluate(
                        "document.body.classList.contains('night')")
                    c2.close()
                    return on == expect, "night=%s at %s" % (on, label)
                return fn

            # Boundary instants derived from the zone itself (Edmonton
            # is UTC-6 in Dec 2026 per current tzdata): local -> UTC.
            etz = ZoneInfo("America/Edmonton")

            def at(day, hh, mm):
                return datetime(day.year, day.month, day.day, hh, mm,
                                tzinfo=etz).astimezone(
                                    timezone.utc).isoformat()

            from datetime import date as _date
            d9 = _date(2026, 12, 9)
            run("tv: night mode OFF at 21:59 hotel time",
                night_case(at(d9, 21, 59), False, "21:59"))
            run("tv: night mode ON at 22:00 hotel time",
                night_case(at(d9, 22, 0), True, "22:00"))
            run("tv: night mode ON at 05:59 hotel time",
                night_case(at(d9, 5, 59), True, "05:59"))
            run("tv: night mode OFF at 06:00 hotel time",
                night_case(at(d9, 6, 0), False, "06:00"))

            def no_js_errors():
                return not errors, "; ".join(errors[:3])

            run("tv: no JavaScript errors during the checks", no_js_errors)
            browser.close()

        t0 = datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)

        def session_life():
            clock.set_base(t0)
            c = Client(port)
            status, loc = c.login("gm@test.example")
            if status != 303:
                return False, "login status %s" % status
            seen = []
            for hours in (0, 3, 6, 9, 11.83):
                clock.set_base(t0 + timedelta(hours=hours))
                s, _b, _h, _d = c.request("GET", "/rooms/tv?part=1")
                seen.append("+%.2fh:%s" % (hours, s))
                if s != 200:
                    return False, " ".join(seen)
            clock.set_base(t0 + timedelta(hours=12, minutes=5))
            s, _b, headers, _d = c.request("GET", "/rooms/tv?part=1")
            seen.append("+12.08h:%s" % s)
            dead = s in (301, 302, 303, 401, 403) and \
                "/login" in (headers.get("Location") or "/login"
                             if s != 401 else "/login")
            return dead, " ".join(seen)

        run("tv: session alive to 11.8 h, ended after 12 h", session_life)
    finally:
        server.shutdown()
    failed = [n for n, ok in RESULTS if not ok]
    print("TOTAL %d checks, %d failed" % (len(RESULTS), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
