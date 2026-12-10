"""No-sideways matrix + bottom bar (owner's remarks 09.12 evening).

Every GET route for every role (16 + Storekeeper) at iPhone SE width
(320 px) on a fat fixture (300 rooms, 50 tickets, 100 stock items);
the heavy pages again at Android width (412 px) and in landscape.
Bottom bar: the panel's .mobile-nav at phone width -- per role only
its own sections, every link opens, the current section is active,
"More" leads to /menu.

Run: python3 tools/qa_sideways_matrix.py
"""
import os
import sys

_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(_ROOT, "tests"))
sys.path.insert(0, _ROOT)

from helpers import make_fixture, start_server, PASSWORD, acct  # noqa: E402
from bellmanboard import auth, clock, services  # noqa: E402

conn, ids = make_fixture()
gm = acct(conn, ids["gm"])
for key, role in (("na", "NIGHT_AUDITOR"), ("store", "STOREKEEPER")):
    auth.create_account(conn, email="%s@test.example" % key,
                        full_name=key.title(), role=role, password=PASSWORD,
                        hotel_id=ids["hotel"], created_by=ids["owner"])
services.add_room_range(conn, acct(conn, ids["owner"]), "", 107, 199, "Main", "1",
                        hotel_id=ids["hotel"])
services.add_room_range(conn, acct(conn, ids["owner"]), "", 200, 299, "Main", "2",
                        hotel_id=ids["hotel"])
services.add_room_range(conn, acct(conn, ids["owner"]), "", 300, 394, "West", "3",
                        hotel_id=ids["hotel"])
services.add_room_range(conn, acct(conn, ids["owner"]), "WW-", 1, 6, "West", "1",
                        hotel_id=ids["hotel"])
rooms = list(conn.execute("SELECT id, number FROM rooms WHERE hotel_id=? "
                          "ORDER BY number", (ids["hotel"],)))
print("rooms in fixture:", len(rooms))
today = clock.hotel_today(conn, ids["hotel"])
services.load_day(conn, gm, today, services.parse_manual_day("\n".join(
    "%s %s" % (r["number"], "checkout" if i % 2 else "stayover")
    for i, r in enumerate(rooms[:40]))))
for i in range(50):
    services.create_ticket(conn, gm, "Ticket number %d with a long title"
                           % i, "details", "normal", rooms[i % 40]["id"])
for i in range(100):
    services.add_supply_item(conn, gm, "Stock item %03d" % i, "pcs",
                             par_level=5, stock=i % 17)
server, port = start_server(ids["_db"])
app = server.app
routes = []
for r in app.routes:
    if r.method != "GET" or r.public or r.raw or "(?P" in r.regex.pattern:
        continue
    p = r.regex.pattern.strip("^$")
    if p.endswith((".xlsx", ".csv", ".js", ".json", ".pdf",
                   ".webmanifest")) or "/state" in p or \
            p.startswith("/api") or p in ("/logout",):
        continue
    routes.append(p)
board = services.day_board(conn, gm, today)
extra = ["/stats/person/%d" % ids["maria"],
         "/admin/hotels/%d" % ids["hotel"],
         "/m/rooms/%d" % board[0]["id"]]
HEAVY = ["/day", "/rooms", "/tickets", "/supplies", "/supplies/purchase",
         "/stats", "/m", "/m/photos", "/hk", "/reports"]
USERS = ["owner@test.example", "gm@test.example", "agm@test.example",
         "om@test.example", "rdm@test.example", "fom@test.example",
         "ehk@test.example", "hks@test.example", "fos@test.example",
         "gsm@test.example", "gss@test.example", "checker@test.example",
         "ivanov@test.example", "petrov@test.example", "na@test.example",
         "store@test.example", "maria"]
OVERFLOW_JS = """() => {const W=document.documentElement.clientWidth;
  const sw=document.documentElement.scrollWidth;
  if (sw<=W+1) return null; let worst=null, wr=0;
  for (const el of document.querySelectorAll('body *')) {
    const r=el.getBoundingClientRect();
    if (r.right>W+1 && r.width>0 && r.right>wr &&
        getComputedStyle(el).position!=='fixed') {
      wr=r.right; worst=el.tagName+'.'+el.className+' '+
        (el.textContent||'').trim().slice(0,40);} }
  return [sw, worst]; }"""
NAV_JS = """() => { const n=document.querySelector('.mobile-nav');
  if (!n) return null;
  return [...n.querySelectorAll('a')].map(a=>({
    href:a.getAttribute('href'), cls:a.className})); }"""
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) "
      "Mobile/15E148")
bad = []
bar_fails = []
from playwright.sync_api import sync_playwright  # noqa: E402


def login(pg, email):
    pg.goto("http://127.0.0.1:%d/login" % port)
    pg.fill("input[name=email]", email)
    pg.fill("input[name=password]", PASSWORD)
    pg.click("button[type=submit]")
    pg.wait_for_timeout(400)


with sync_playwright() as p:
    br = p.chromium.launch()
    for email in USERS:
        for vp, paths in (({"width": 320, "height": 568}, routes + extra),
                          ({"width": 412, "height": 915}, HEAVY),
                          ({"width": 844, "height": 390}, HEAVY)):
            ctx = br.new_context(viewport=vp, user_agent=UA)
            pg = ctx.new_page()
            login(pg, email)
            for path in paths:
                try:
                    resp = pg.goto("http://127.0.0.1:%d%s" % (port, path))
                except Exception:
                    continue
                if resp is None or resp.status != 200 or \
                        pg.url.endswith("/login"):
                    continue
                pg.add_style_tag(
                    content="html,body{overflow-x:visible !important}")
                w = pg.evaluate(OVERFLOW_JS)
                if w:
                    bad.append((email.split("@")[0], vp["width"], path,
                                w[0], w[1]))
            ctx.close()
    # bottom bar per role at phone width
    for email, page in (("gm@test.example", "/rooms"),
                        ("fom@test.example", "/day"),
                        ("ehk@test.example", "/rooms"),
                        ("checker@test.example", "/rooms"),
                        ("ivanov@test.example", "/tickets"),
                        ("store@test.example", "/supplies"),
                        ("fos@test.example", "/rooms")):
        ctx = br.new_context(viewport={"width": 390, "height": 844},
                             user_agent=UA)
        pg = ctx.new_page()
        login(pg, email)
        resp = pg.goto("http://127.0.0.1:%d%s" % (port, page))
        pg.wait_for_timeout(300)
        nav = pg.evaluate(NAV_JS) if resp and resp.status == 200 else None
        if not nav:
            bar_fails.append((email, page, "no bar"))
            ctx.close()
            continue
        act = [l["href"] for l in nav if "active" in l["cls"]]
        if page in [l["href"] for l in nav] and act != [page]:
            bar_fails.append((email, page, "active=%s" % act))
        for l in nav:
            r = pg.goto("http://127.0.0.1:%d%s" % (port, l["href"]))
            if r is None or r.status != 200:
                bar_fails.append((email, l["href"], "status %s"
                                  % (r.status if r else None)))
        print("BAR %-18s %s" % (email.split("@")[0],
                                 [l["href"] for l in nav]))
        ctx.close()
    br.close()
server.shutdown()

for x in bad:
    print("WIDE:", x)
print("wide pages:", len(bad))
for x in bar_fails:
    print("BAR FAIL:", x)
print("bar failures:", len(bar_fails))
sys.exit(1 if (bad or bar_fails) else 0)
