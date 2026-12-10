"""Phone photo queue in a real mobile browser (review 3.1).

Runs a throw-away server on a test copy (fixture hotel, fictitious
people) and drives Chrome as Maria's phone through the cases the review
asked for.  Prints one line per case: PASS / FAIL and what was seen.

    python3 tools/photo_queue_check.py [path-to-repo]

The repo path lets the same check run against an older version (to show
the defect before the fix).  Needs Playwright with Chrome.
"""
import io
import json
import os
import sys
import time

REPO = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else
                       os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(REPO, "tests"))
sys.path.insert(0, REPO)
os.environ.setdefault("BB_PBKDF2_ROUNDS", "1000")

from helpers import PASSWORD, acct, load_board, make_fixture, start_server  # noqa
from bellmanboard import hk  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

CHROME = os.environ.get("CHROME", "/usr/bin/google-chrome")
RESULTS = []


def jpeg(seed=0):
    from PIL import Image
    im = Image.new("RGB", (2400, 1800), (120 + seed * 20 % 100, 140, 160))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=90)
    return out.getvalue()


IDB = """() => new Promise(ok => {
  const r = indexedDB.open('bb-app', 1);
  r.onupgradeneeded = () => r.result.createObjectStore('queue', {keyPath: 'cid'});
  r.onsuccess = () => {
    const x = r.result.transaction('queue', 'readonly').objectStore('queue').getAll();
    x.onsuccess = () => ok(x.result.map(i => ({cid: i.cid, state: i.state || '',
      reason: i.reason || '', account: i.account || ''})));
  };
})"""


def check(name, ok, seen):
    RESULTS.append((name, ok, seen))
    print("%s  %s  — %s" % ("PASS" if ok else "FAIL", name, seen), flush=True)


class World:
    def __init__(self):
        self.conn, self.ids = make_fixture()
        load_board(self.conn, self.ids)
        self.server, self.port = start_server(self.ids["_db"])
        self.base = "http://127.0.0.1:%d" % self.port

    def fresh_room(self, who="maria"):
        """Start the person's shift (if needed) and a room needing photos."""
        a = acct(self.conn, self.ids[who])
        if not hk.open_shift(self.conn, a):
            hk.start_shift(self.conn, a, "rooms")
        room, _m = hk.current(self.conn, a)
        if room["status"] != "in_progress":
            hk.start_room(self.conn, a, room["id"])
        return room

    def photos(self, room_id):
        return self.conn.execute(
            "SELECT COUNT(*) FROM clean_photos WHERE day_room_id=?",
            (room_id,)).fetchone()[0]

    def status(self, room_id):
        return self.conn.execute("SELECT status FROM day_rooms WHERE id=?",
                                 (room_id,)).fetchone()[0]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.conn.close()


def login(page, base, who):
    page.goto(base + "/login")
    page.fill("input[name=email]", who)
    page.fill("input[name=password]", PASSWORD)
    page.click("button[type=submit]")
    page.wait_for_load_state()
    page.goto(base + "/hk")


def take(page, seed=0):
    path = "/tmp/bb-shot-%d.jpg" % seed
    with open(path, "wb") as fh:
        fh.write(jpeg(seed))
    page.set_input_files("form[data-photos] input[type=file]", path)


def settle(page, ms=2500):
    page.wait_for_timeout(ms)


def queue(page):
    try:
        return page.evaluate(IDB)
    except Exception:            # the page was reloading: ask again
        page.wait_for_timeout(800)
        return page.evaluate(IDB)


def fulfil(status, state, message):
    def handler(route):
        route.fulfill(status=status, content_type="application/json",
                      body=json.dumps({"status": state, "message": message}))
    return handler


def main():
    with sync_playwright() as p:
        br = p.chromium.launch(
            executable_path=CHROME if os.path.exists(CHROME) else None,
            args=["--no-sandbox"])  # Playwright's Chromium when
            # no system Chrome is installed

        def phone():
            ctx = br.new_context(viewport={"width": 390, "height": 844},
                                 is_mobile=True, has_touch=True)
            return ctx, ctx.new_page()

        # 1-4: refusals of the server must not delete the photo -----------
        for code, label in ((422, "file refused by the server (422)"),
                            (403, "photo refused: no right (403)"),
                            (413, "file too large (413)")):
            w = World()
            room = w.fresh_room()
            ctx, page = phone()
            login(page, w.base, "maria")
            page.route("**/hk/room/photos", fulfil(code, "rejected",
                                                    "test refusal"))
            take(page, 1)
            settle(page)
            q = queue(page)
            listed = page.locator("#bb-queue .qrow").count()
            check(label, len(q) == 1 and listed == 1,
                  "phone queue=%d, listed on screen=%d, states=%s" % (
                      len(q), listed, [i["state"] for i in q]))
            ctx.close()
            w.close()

        # 5: no network, then back ----------------------------------------
        w = World()
        room = w.fresh_room()
        ctx, page = phone()
        login(page, w.base, "maria")
        page.route("**/hk/room/photos", lambda r: r.abort())
        take(page, 2)
        settle(page)
        kept = len(queue(page))
        page.unroute("**/hk/room/photos")
        page.evaluate("window.dispatchEvent(new Event('online'))")
        settle(page, 4000)
        check("network lost, then back", kept == 1 and len(queue(page)) == 0
              and w.photos(room["id"]) == 1,
              "kept while offline=%d, left after=%d, on server=%d" % (
                  kept, len(queue(page)), w.photos(room["id"])))
        ctx.close()
        w.close()

        # 6: answer lost after the server saved ---------------------------
        w = World()
        room = w.fresh_room()
        ctx, page = phone()
        login(page, w.base, "maria")
        state = {"n": 0}

        def lose_answer(route):
            state["n"] += 1
            if state["n"] == 1:
                route.fetch()             # the server stores it ...
                route.abort()             # ... but the phone never hears
            else:
                route.continue_()
        page.route("**/hk/room/photos", lose_answer)
        take(page, 3)
        settle(page)
        kept = len(queue(page))
        page.evaluate("window.dispatchEvent(new Event('online'))")
        settle(page, 4000)
        check("answer lost after saving, then retry",
              w.photos(room["id"]) == 1 and len(queue(page)) == 0,
              "kept after lost answer=%d, on server=%d, left=%d" % (
                  kept, w.photos(room["id"]), len(queue(page))))
        ctx.close()
        w.close()

        # 7: session ended, sign in again ---------------------------------
        w = World()
        room = w.fresh_room()
        ctx, page = phone()
        login(page, w.base, "maria")
        ctx.clear_cookies()
        take(page, 4)
        settle(page)
        kept = len(queue(page))
        login(page, w.base, "maria")
        settle(page, 4000)
        check("session ended, signed in again",
              kept == 1 and w.photos(room["id"]) == 1 and not queue(page),
              "kept=%d, on server after sign-in=%d" % (
                  kept, w.photos(room["id"])))
        ctx.close()
        w.close()

        # 8: shared phone: Maria's photo must not go out under Anna ---------
        w = World()
        room = w.fresh_room("maria")
        w.fresh_room("anna")
        ctx, page = phone()
        login(page, w.base, "maria")
        page.route("**/hk/room/photos", lambda r: r.abort())
        take(page, 5)
        settle(page)
        page.unroute("**/hk/room/photos")
        ctx.clear_cookies()
        login(page, w.base, "anna")
        settle(page, 3500)
        q = queue(page)
        mine = [i for i in q]
        check("shared phone: another person signs in",
              len(mine) == 1 and w.photos(room["id"]) == 0,
              "Maria's photo still on phone=%d, sent under Anna=%d" % (
                  len(mine), w.photos(room["id"])))
        ctx.clear_cookies()
        login(page, w.base, "maria")
        settle(page, 4000)
        check("shared phone: Maria back, her photo goes",
              w.photos(room["id"]) == 1 and not queue(page),
              "on server=%d, left=%d" % (w.photos(room["id"]),
                                         len(queue(page))))
        ctx.close()
        w.close()

        # 9: two tabs send the same queue at once -------------------------
        w = World()
        room = w.fresh_room()
        ctx, page = phone()
        login(page, w.base, "maria")
        page.route("**/hk/room/photos", lambda r: r.abort())
        take(page, 6)
        settle(page)
        page.unroute("**/hk/room/photos")
        other = ctx.new_page()
        other.goto(w.base + "/hk")
        page.evaluate("window.dispatchEvent(new Event('online'))")
        other.evaluate("window.dispatchEvent(new Event('online'))")
        settle(page, 4500)
        check("two open tabs", w.photos(room["id"]) == 1,
              "copies on server=%d" % w.photos(room["id"]))
        ctx.close()
        w.close()

        # 10: the last required photo finishes the room -------------------
        w = World()
        room = w.fresh_room()
        ctx, page = phone()
        login(page, w.base, "maria")
        need = sum(hk.photos_needed(room["kind"]))
        for i in range(need):
            take(page, 10 + i)
            settle(page, 2500)
            page.goto(w.base + "/hk")
        check("room status after the last photo",
              w.photos(room["id"]) == need and
              w.status(room["id"]) in ("done", "awaiting_check"),
              "photos=%d of %d, room status=%s" % (
                  w.photos(room["id"]), need, w.status(room["id"])))
        ctx.close()
        w.close()
        br.close()
    failed = [r for r in RESULTS if not r[1]]
    print("\n%d checks, %d failed" % (len(RESULTS), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
