"""QA for the 09.12 evening package: guest requests, long pauses, stock,
Storekeeper, photos on the room page, phone sections.

Fixture-based (tests/helpers), service level plus light HTTP.
Run: python3 tools/qa_package.py
"""
import os
import re
import sys
from datetime import timedelta

_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(_ROOT, "tests"))
sys.path.insert(0, _ROOT)

from helpers import (  # noqa: E402
    make_fixture, load_board, start_server, acct, Client, PASSWORD)
from bellmanboard import (  # noqa: E402
    auth, clock, guestreq, hk, insights, services, stock)

FAILS = []
N = [0]


def check(name, ok, seen=""):
    N[0] += 1
    if not ok:
        FAILS.append("%s (%s)" % (name, seen))
    print("%s %s %s" % ("PASS" if ok else "FAIL", name, seen if not ok else ""))


def notif_count(conn, like, account_id=None):
    q = "SELECT COUNT(*) FROM notifications WHERE text LIKE ?"
    args = [like]
    if account_id is not None:
        q += " AND account_id=?"
        args.append(account_id)
    return conn.execute(q, args).fetchone()[0]


def ago(hours):
    return clock.iso(clock.now_utc() - timedelta(hours=hours))


conn, ids = make_fixture()
H = ids["hotel"]
gm = acct(conn, ids["gm"])
fos = acct(conn, ids["fos"])
ehk = acct(conn, ids["ehk"])
maria = acct(conn, ids["maria"])
anna = acct(conn, ids["anna"])
ivanov = acct(conn, ids["ivanov"])
checker = acct(conn, ids["checker"])
board = load_board(conn, ids)

# ------------------------------------------------------------ guest requests
r1 = guestreq.create(conn, fos, "Extra towels please",
                     board["101"]["room_id"], "team:housekeeping")
g = conn.execute("SELECT * FROM guest_requests WHERE id=?", (r1,)).fetchone()
check("GR team:housekeeping assigned", g["team"] == "housekeeping"
      and g["status"] == "in_progress", str(dict(g)))
check("GR team notified", notif_count(conn, "Guest request%") >= 1)
guestreq.finish(conn, ehk, r1)
g = conn.execute("SELECT * FROM guest_requests WHERE id=?", (r1,)).fetchone()
check("GR housekeeping team lead can finish it", g["status"] == "done")

r2 = guestreq.create(conn, fos, "Water please", board["102"]["room_id"],
                     "person:%d" % ids["maria"])
hk.start_shift(conn, maria, "rooms")
mine = [g["id"] for g in guestreq.for_housekeeper(conn, maria)]
check("GR person visible to the housekeeper", r2 in mine, str(mine))
guestreq.finish(conn, maria, r2)
hk.end_shift(conn, maria)
hk.start_shift(conn, maria, "areas")
r2b = guestreq.create(conn, fos, "Mop the lobby", board["102"]["room_id"],
                      "team:public_areas")
mine = [g["id"] for g in guestreq.for_housekeeper(conn, maria)]
check("GR activity team visible on shift", r2b in mine, str(mine))
guestreq.finish(conn, maria, r2b)
hk.end_shift(conn, maria)
g = conn.execute("SELECT * FROM guest_requests WHERE id=?", (r2,)).fetchone()
check("GR housekeeper Done", g["status"] == "done")
check("GR creator told about Done",
      notif_count(conn, "Done by%", ids["fos"]) >= 1)

r3 = guestreq.create(conn, fos, "Tap is dripping", board["103"]["room_id"],
                     "team:maintenance")
g = conn.execute("SELECT * FROM guest_requests WHERE id=?", (r3,)).fetchone()
t = conn.execute("SELECT * FROM tickets WHERE id=?",
                 (g["ticket_id"],)).fetchone() if g["ticket_id"] else None
check("GR maintenance becomes a ticket",
      t is not None and t["urgency"] == "urgent", str(dict(g)))

r4 = guestreq.create(conn, fos, "AC too loud", board["104"]["room_id"],
                     "person:%d" % ids["ivanov"])
g = conn.execute("SELECT * FROM guest_requests WHERE id=?", (r4,)).fetchone()
t = conn.execute("SELECT * FROM tickets WHERE id=?",
                 (g["ticket_id"],)).fetchone()
check("GR to a technician: ticket is his", t["assignee_id"] == ids["ivanov"])
services.work_ticket(conn, ivanov, t["id"], "closed")
g = conn.execute("SELECT * FROM guest_requests WHERE id=?", (r4,)).fetchone()
check("GR closes when its ticket closes", g["status"] == "done")

r5 = guestreq.create(conn, fos, "Late one", board["105"]["room_id"])
conn.execute("UPDATE guest_requests SET due_at=? WHERE id=?",
             (ago(1), r5))
conn.commit()
n0 = notif_count(conn, "Late guest request%")
sent = guestreq.alert_overdue(conn)
n1 = notif_count(conn, "Late guest request%")
sent2 = guestreq.alert_overdue(conn)
n2 = notif_count(conn, "Late guest request%")
check("GR late alert sent once", sent == 1 and n1 > n0, "%d %d->%d"
      % (sent, n0, n1))
check("GR late alert never twice", sent2 == 0 and n2 == n1)

before = conn.execute("SELECT COUNT(*) FROM guest_requests").fetchone()[0]
try:
    guestreq.create(conn, fos, "Forged", board["101"]["room_id"],
                    "person:%d" % ids["fom_b"])
    forged = False
except Exception:
    forged = True
after = conn.execute("SELECT COUNT(*) FROM guest_requests").fetchone()[0]
check("GR other-hotel person refused before writing",
      forged and after == before)

# ------------------------------------------------------------ long pauses
conn.execute("UPDATE hotels SET gap_alert_minutes=30 WHERE id=?", (H,))
conn.commit()
hk.start_shift(conn, anna, "rooms")
conn.execute("UPDATE shifts SET started_at=? WHERE account_id=? AND "
             "ended_at IS NULL", (ago(2), ids["anna"]))
conn.commit()
lp_room, _mode = hk.current(conn, anna)
LP_ROOM_NUMBER = lp_room["number"]
hk.start_room(conn, anna, lp_room["id"])
p0 = notif_count(conn, "%no room for%")
insights.alert_long_pauses(conn)
p1 = notif_count(conn, "%no room for%")
check("LP open room in progress: no pause alert", p1 == p0,
      "%d->%d" % (p0, p1))
_nd = sum(hk.photos_needed(lp_room["kind"])) or 1
hk.add_photos(conn, anna, lp_room["id"],
              [("lp-%d.jpg" % i, "image/jpeg") for i in range(_nd)])
conn.execute("UPDATE cleaning_sessions SET finished_at=? WHERE "
             "cleaner_id=? AND day_room_id=?",
             (ago(2), ids["anna"], lp_room["id"]))
conn.commit()
insights.alert_long_pauses(conn)
p2 = notif_count(conn, "%no room for%")
check("LP idle 2h: supervisors alerted", p2 > p1, "%d->%d" % (p1, p2))
insights.alert_long_pauses(conn)
p3 = notif_count(conn, "%no room for%")
check("LP exactly one alert per pause", p3 == p2)
hk.start_break(conn, anna)
conn.execute("UPDATE shifts SET gap_notified_for=NULL WHERE account_id=?",
             (ids["anna"],))
conn.commit()
insights.alert_long_pauses(conn)
p4 = notif_count(conn, "%no room for%")
check("LP on break: no alert", p4 == p3)
hk.end_break(conn, anna)
hk.end_shift(conn, anna)
hk.start_shift(conn, anna, "laundry")
conn.execute("UPDATE shifts SET started_at=? WHERE account_id=? AND "
             "ended_at IS NULL", (ago(3), ids["anna"]))
conn.commit()
insights.alert_long_pauses(conn)
p5 = notif_count(conn, "%no room for%")
check("LP laundry shift: no alert", p5 == p4)
hk.end_shift(conn, anna)
hk.start_shift(conn, anna, "rooms")
conn.execute("UPDATE shifts SET started_at=? WHERE account_id=? AND "
             "ended_at IS NULL", (ago(25), ids["anna"]))
conn.commit()
insights.alert_long_pauses(conn)
p6 = notif_count(conn, "%no room for%")
check("LP pause started yesterday still alerts", p6 > p5)
hk.end_shift(conn, anna)
conn.execute("UPDATE hotels SET gap_alert_minutes=0 WHERE id=?", (H,))
conn.commit()
hk.start_shift(conn, maria, "rooms")
conn.execute("UPDATE shifts SET started_at=? WHERE account_id=? AND "
             "ended_at IS NULL", (ago(2), ids["maria"]))
conn.commit()
insights.alert_long_pauses(conn)
p7 = notif_count(conn, "%no room for%")
check("LP threshold 0 switches alerts off", p7 == p6)
hk.end_shift(conn, maria)
conn.execute("UPDATE hotels SET gap_alert_minutes=30 WHERE id=?", (H,))
conn.commit()

# ------------------------------------------------------------ stock
store_id = auth.create_account(
    conn, email="store@test.example", full_name="Store Keeper",
    role="STOREKEEPER", password=PASSWORD, hotel_id=H,
    created_by=ids["owner"])
store = acct(conn, store_id)
members = [p["id"] for p in stock.team(conn, H)]
check("ST storekeeper is on the stock team", store_id in members,
      str(members))

item = services.add_supply_item(conn, gm, "QA towels", "pcs", par_level=10,
                                stock=20)


def stock_of(iid):
    return conn.execute("SELECT stock FROM supply_items WHERE id=?",
                        (iid,)).fetchone()[0]


def low_flag(iid):
    return conn.execute("SELECT low_alerted FROM supply_items WHERE id=?",
                        (iid,)).fetchone()[0]


s0 = notif_count(conn, "Below par%")
stock.move(conn, store, item, -15, "use")
s1 = notif_count(conn, "Below par%")
check("ST dip below par alerts the team once",
      low_flag(item) == 1 and s1 > s0 and stock_of(item) == 5,
      "flag %s, notifs %d->%d, stock %d"
      % (low_flag(item), s0, s1, stock_of(item)))
stock.move(conn, store, item, -1, "use")
check("ST still below par: no second alert",
      notif_count(conn, "Below par%") == s1 and stock_of(item) == 4)
stock.move(conn, store, item, 10, "restock")
check("ST back at par: alert flag resets",
      low_flag(item) == 0 and stock_of(item) == 14)
stock.move(conn, store, item, -10, "use")
plist = [r["id"] if "id" in r.keys() else r[0]
         for r in stock.purchase_list(conn, store)]
check("ST below-par item is on the purchase list", item in plist,
      str(plist))
stock.orders_from_list(conn, store)
lines = conn.execute(
    "SELECT COUNT(*) FROM supply_order_lines l JOIN supply_orders o "
    "ON o.id=l.order_id WHERE l.item_id=? AND o.status IN ('draft','sent')",
    (item,)).fetchone()[0]
stock.orders_from_list(conn, store)
lines2 = conn.execute(
    "SELECT COUNT(*) FROM supply_order_lines l JOIN supply_orders o "
    "ON o.id=l.order_id WHERE l.item_id=? AND o.status IN ('draft','sent')",
    (item,)).fetchone()[0]
check("ST orders never duplicate an item on an open order",
      lines == 1 and lines2 == 1, "%d -> %d" % (lines, lines2))
line = conn.execute(
    "SELECT l.id, l.order_id, l.qty FROM supply_order_lines l JOIN "
    "supply_orders o ON o.id=l.order_id WHERE l.item_id=? AND "
    "o.status IN ('draft','sent')", (item,)).fetchone()
before = stock_of(item)
stock.set_order_status(conn, store, line["order_id"], "sent")
stock.set_order_status(conn, store, line["order_id"], "received",
                       {line["id"]: 3})
got = conn.execute("SELECT received_qty FROM supply_order_lines WHERE "
                   "id=?", (line["id"],)).fetchone()[0]
check("ST partial receive books only what arrived",
      got == 3 and stock_of(item) == before + 3,
      "recv %s, stock %d -> %d" % (got, before, stock_of(item)))

cid = stock.start_count(conn, store)
stock.save_counts(conn, store, cid, {item: 7})
stock.save_counts(conn, gm, cid, {item: 9})
diffs = stock.close_count(conn, store, cid)
check("ST two people can count; close books the last count",
      stock_of(item) == 9 and any(d[0] == "QA towels" for d in diffs),
      str(diffs))
try:
    stock.close_count(conn, store, cid)
    twice = False
except ValueError:
    twice = True
check("ST closing a count twice is refused", twice
      and stock_of(item) == 9)

item2 = services.add_supply_item(conn, gm, "QA shampoo", "pcs",
                                 par_level=0, stock=2)
rq = stock.request(conn, fos, "Shampoo for floor 1", item2, 5, "floor 1")
try:
    stock.finish_request(conn, store, rq, issue=True)
    refused = False
except ValueError:
    refused = True
rrow = conn.execute("SELECT status FROM supply_requests WHERE id=?",
                    (rq,)).fetchone()
check("ST issuing more than in stock is refused",
      refused and stock_of(item2) == 2 and rrow["status"] != "done")

# ------------------------------------------------------------ HTTP checks
storage = os.path.join(ids["_tmp"], "uploads")
os.makedirs(storage, exist_ok=True)


def photo_file(seed):
    name = "qa-%s.jpg" % seed
    with open(os.path.join(storage, name), "wb") as fh:
        fh.write(b"\xff\xd8\xff\xe0" + seed.encode() * 40)
    return name


hk.start_shift(conn, anna, "rooms")
_ph, _m = hk.current(conn, anna)
dr = _ph["id"]
PH_ROOM_ID = _ph["room_id"]
PH_KIND = _ph["kind"]
hk.start_room(conn, anna, dr)
need = sum(hk.photos_needed(PH_KIND)) or 2
hk.add_photos(conn, anna, dr,
              [(photo_file("a1-%d" % i), "image/jpeg") for i in range(need)])
services.add_inspection_photo(conn, checker, dr, photo_file("chk1"),
                              "image/jpeg")
services.check_room(conn, checker, dr, passed=False, note="mirror")
hk.start_room(conn, anna, dr)
hk.add_photos(conn, anna, dr,
              [(photo_file("a2-%d" % i), "image/jpeg") for i in range(need)])
services.add_inspection_photo(conn, checker, dr, photo_file("chk2"),
                              "image/jpeg")
services.check_room(conn, checker, dr, passed=True)
hk.end_shift(conn, anna)
n_photos = conn.execute("SELECT COUNT(*) FROM clean_photos WHERE "
                        "day_room_id=?", (dr,)).fetchone()[0]
check("PH two attempts keep their photos", n_photos >= 2 * need,
      "%d photos" % n_photos)


def GET(client, path):
    st, body, _h, _d = client.request("GET", path)
    return st, body


server, port = start_server(ids["_db"], storage)
try:
    c = Client(port)
    c.login("gm@test.example")
    status, body = GET(c, "/rooms/%d" % PH_ROOM_ID)
    hrefs = re.findall(r'href="([^"]*(?:photo|upload)[^"]*)"', body)
    check("PH room page shows every attempt's photos",
          status == 200 and len(set(hrefs)) >= 2,
          "status %d, %d links" % (status, len(set(hrefs))))
    gss = acct(conn, ids["gss"])
    caps = services.effective_caps(conn, gss)
    c2 = Client(port)
    c2.login("gss@test.example")
    status2, body2 = GET(c2, "/rooms/%d" % PH_ROOM_ID)
    hrefs2 = re.findall(r'href="([^"]*(?:photo|upload)[^"]*)"', body2)
    file_status = None
    if hrefs:
        file_status, _ = GET(c2, hrefs[0])
    check("PH role without photos.view sees none, file is 403",
          "photos.view" not in caps and not hrefs2 and file_status == 403,
          "links %d, file %s" % (len(hrefs2), file_status))

    c3 = Client(port)
    c3.login("store@test.example")
    s_sup, _ = GET(c3, "/supplies")
    s_day, _ = GET(c3, "/day")
    s_stats, _ = GET(c3, "/stats")
    check("SK storekeeper: stock pages open, rooms and stats closed",
          s_sup == 200 and s_day != 200 and s_stats != 200,
          "%d %d %d" % (s_sup, s_day, s_stats))

    for email, home in (("gm@test.example", "/m"),
                        ("store@test.example", "/m")):
        cx = Client(port)
        cx.login(email)
        s_m, body_m = GET(cx, home)
        links = set(re.findall(r'href="(/m[^"]*)"', body_m))
        check("BB sections linked on %s home" % email,
              s_m == 200 and len(links) >= 3, "%d links" % len(links))
    cx = Client(port)
    cx.login("maria")
    s_m, body_m = GET(cx, "/hk")
    links = set(re.findall(r'href="(/hk[^"]*)"', body_m))
    check("BB sections linked on housekeeper home",
          s_m == 200 and len(links) >= 3, "%d links" % len(links))
    # The bottom bar itself is the panel's .mobile-nav: verified with a
    # real browser in tools/qa_sideways_matrix.py and qa_bar_probe.py.
finally:
    server.shutdown()

print()
print("%d checks, %d failed" % (N[0], len(FAILS)))
for f in FAILS:
    print("FAILED:", f)
sys.exit(1 if FAILS else 0)
