"""No page wider than a phone (owner, 09.12): every GET page, at 390 px,
for the roles given (default five). Prints the pages with an element past
the right edge.  Run: python3 tools/qa_no_sideways.py [email ...]"""
import sys, os, json
_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(_ROOT, "tests")); sys.path.insert(0, _ROOT)
from helpers import make_fixture, load_board, start_server, PASSWORD, acct
from bellmanboard import auth, services, remarks
conn, ids = make_fixture(); b = load_board(conn, ids)
for key, role in (("na", "NIGHT_AUDITOR"), ("store", "STOREKEEPER")):
    auth.create_account(conn, email="%s@test.example" % key,
                        full_name=key.title(), role=role, password=PASSWORD,
                        hotel_id=ids["hotel"], created_by=ids["owner"])
gm = acct(conn, ids["gm"])
for t in ("Leaking tap in bathroom with a long description", "Broken lamp", "TV remote"):
    services.create_ticket(conn, gm, t, "details here", "normal", b["101"]["room_id"])
services.create_guest_request(conn, gm, "Extra towels please", b["102"]["room_id"])
server, port = start_server(ids["_db"])
from bellmanboard import clock as _clock, dailyreports as _dr
_dr.build_day(conn, ids["hotel"], _clock.hotel_today(conn, ids["hotel"]), server.app.storage_dir)
_rep = conn.execute("SELECT id FROM report_runs WHERE department='housekeeping'").fetchone()[0]
app = server.app
routes = []
for r in app.routes:
    if r.method != "GET" or r.public or r.raw or "(?P" in r.regex.pattern: continue
    p = r.regex.pattern.strip("^$")
    if p.endswith((".xlsx", ".csv", ".js", ".json", ".pdf", ".webmanifest")) or "/state" in p or p.startswith("/api") or p in ("/logout",): continue
    routes.append(p)
extra = ["/stats/person/%d" % ids["maria"], "/admin/hotels/%d" % ids["hotel"], "/m/rooms/%d" % b["101"]["id"], "/rooms/card/%d" % b["101"]["room_id"], "/m/rooms/card/%d" % b["101"]["room_id"], "/m/reports/%d" % _rep, "/reports/run/%d" % _rep]
from playwright.sync_api import sync_playwright
users = sys.argv[1:] or ["gm@test.example", "owner@test.example", "ehk@test.example", "ivanov@test.example", "fos@test.example"]
bad = []
with sync_playwright() as p:
    br = p.chromium.launch()
    for email in users:
        ctx = br.new_context(viewport={"width": 390, "height": 844}, user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148")
        pg = ctx.new_page()
        pg.goto("http://127.0.0.1:%d/login" % port)
        pg.fill("input[name=email]", email); pg.fill("input[name=password]", PASSWORD); pg.click("button[type=submit]")
        for path in routes + extra:
            try:
                resp = pg.goto("http://127.0.0.1:%d%s" % (port, path))
            except Exception:
                continue
            if resp is None or resp.status != 200 or pg.url.endswith("/login"): continue
            pg.add_style_tag(content="html,body{overflow-x:visible !important}")
            w = pg.evaluate("""() => {const W=document.documentElement.clientWidth; const sw=document.documentElement.scrollWidth;
              if (sw<=W+1) return null; let worst=null, wr=0;
              for (const el of document.querySelectorAll('body *')) { const r=el.getBoundingClientRect(); if (r.right>W+1 && r.width>0 && r.right>wr && getComputedStyle(el).position!=='fixed') {wr=r.right; worst=el.tagName+'.'+el.className+' '+(el.textContent||'').trim().slice(0,40);} }
              return [sw, worst]; }""")
            if w: bad.append((email.split("@")[0], path, w[0], w[1]))
        ctx.close()
    br.close()
server.shutdown()
for x in bad: print(x)
print("checked", len(routes)+len(extra), "routes x", len(users), "users; wide pages:", len(bad))
sys.exit(1 if bad else 0)
