import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from helpers import make_fixture, load_board, start_server, PASSWORD  # noqa: E402
from bellmanboard import auth  # noqa: E402

conn, ids = make_fixture()
load_board(conn, ids)
auth.create_account(conn, email="store@test.example", full_name="Store",
                    role="STOREKEEPER", password=PASSWORD,
                    hotel_id=ids["hotel"], created_by=ids["owner"])
server, port = start_server(ids["_db"], os.path.join(ids["_tmp"], "up"))
from playwright.sync_api import sync_playwright  # noqa: E402

NAV = """() => { const n=document.querySelector('.mobile-nav');
  if (!n) return null;
  return [...n.querySelectorAll('a')].map(a=>a.getAttribute('href')); }"""
try:
    with sync_playwright() as p:
        br = p.chromium.launch()
        for email in ("fom@test.example", "ehk@test.example",
                      "checker@test.example", "ivanov@test.example",
                      "store@test.example", "fos@test.example"):
            ctx = br.new_context(
                viewport={"width": 390, "height": 844},
                user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 "
                           "like Mac OS X) Mobile/15E148")
            pg = ctx.new_page()
            pg.goto("http://127.0.0.1:%d/login" % port)
            pg.fill("input[name=email]", email)
            pg.fill("input[name=password]", PASSWORD)
            pg.click("button[type=submit]")
            pg.wait_for_timeout(700)
            links = None
            for cand in ("/day", "/rooms", "/tickets", "/supplies",
                         "/photos", "/stats"):
                r = pg.goto("http://127.0.0.1:%d%s" % (port, cand))
                if r and r.status == 200:
                    pg.wait_for_timeout(300)
                    links = pg.evaluate(NAV)
                    if links:
                        break
            stats = {}
            if links:
                for h in links:
                    r = pg.goto("http://127.0.0.1:%d%s" % (port, h))
                    stats[h] = r.status if r else None
            print(email.split("@")[0], "bar:", links, "statuses:", stats)
            ctx.close()
        br.close()
finally:
    server.shutdown()
