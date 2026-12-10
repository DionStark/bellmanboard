"""TV board 8-hour soak (docs/TESTS-FOR-MIKO.md, 'Already built').

    python3 tools/qa_tv_soak.py [log_path] [minutes]

Local fixture only.  Opens /rooms/tv in Chromium at 1920x1080 and, once
a minute for 8 hours, records the board state (tv-state class, clock
text, tile count, JS error count) as a JSON line.  The board refreshes
itself every 30 s; the soak proves it stays alive and current.
"""
import json
import os
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(REPO, "tests"))
sys.path.insert(0, REPO)
os.environ.setdefault("BB_PBKDF2_ROUNDS", "1000")

from helpers import PASSWORD, load_board, make_fixture, start_server  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

LOG = sys.argv[1] if len(sys.argv) > 1 else "/tmp/bbtv-soak/soak.log"
MINUTES = int(sys.argv[2]) if len(sys.argv) > 2 else 8 * 60


def main():
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    conn, ids = make_fixture()
    load_board(conn, ids)
    db = ids["_db"]
    storage = os.path.join(os.path.dirname(db), "uploads")
    os.makedirs(storage, exist_ok=True)
    server, port = start_server(db, storage)
    base = "http://127.0.0.1:%d" % port
    out = open(LOG, "a", buffering=1)
    out.write(json.dumps({"event": "start", "pid": os.getpid(),
                          "port": port,
                          "t": datetime.now(timezone.utc).isoformat()})
              + "\n")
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
            for i in range(MINUTES):
                rec = {"i": i,
                       "t": datetime.now(timezone.utc).isoformat()}
                try:
                    rec["state"] = page.evaluate(
                        "document.querySelector('#tv-state').className")
                    rec["clock"] = page.inner_text("#tv-clock")
                    rec["tiles"] = page.eval_on_selector_all(
                        "#tv-live .room", "els => els.length")
                except Exception as exc:  # noqa: BLE001
                    rec["error"] = "%s: %s" % (type(exc).__name__, exc)
                rec["js_errors"] = len(errors)
                out.write(json.dumps(rec) + "\n")
                if i < MINUTES - 1:
                    time.sleep(60)
            out.write(json.dumps(
                {"event": "done", "checks": MINUTES,
                 "js_errors": len(errors),
                 "t": datetime.now(timezone.utc).isoformat()}) + "\n")
            browser.close()
    finally:
        server.shutdown()
        out.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
