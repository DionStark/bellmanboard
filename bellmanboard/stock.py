"""Stock for the managers who keep it full (owner decisions 09.12).

On top of the item list (services.py: categories, items, par level,
restock / use / correct):

- an alert to the stock team when an item falls below its par level
  (once, until it is above par again);
- the purchase list: everything below par and how much brings it back
  to par, by supplier; as a spreadsheet or by e-mail to oneself;
- suppliers and orders: draft -> sent -> received; receiving adds the
  quantities to stock;
- stock counts: walk the store with the phone, type what is there; on
  closing, the differences are booked and listed;
- requests from the floors ("running low on towels"), from the
  housekeeper app or any phone; the stock team gets a task;
- the history of each item and the use per period.

The stock team is the remarks department "stock": Executive
Housekeeper, Rooms Division Manager and the Storekeeper / Purchasing
role (owner, 09.12).
"""
from datetime import timedelta

from . import clock, mailer, remarks, services


def _iso():
    return clock.iso()


def team(conn, hotel_id):
    return remarks._members(conn, hotel_id, "stock")


def _tell_team(conn, hotel_id, text, link, skip=()):
    for p in team(conn, hotel_id):
        if p["id"] not in skip:
            services.notify(conn, hotel_id, p["id"], text, link,
                            mail_subject="BellmanBoard: stock")


# ------------------------------------------------------------ below par

def check_low(conn, hotel_id, item_id):
    """After any movement: tell the team once when the item goes below
    par; forget it when it is back at par."""
    it = conn.execute("SELECT * FROM supply_items WHERE id=? AND hotel_id=?",
                      (item_id, hotel_id)).fetchone()
    if it is None:
        return
    low = it["active"] and it["par_level"] and it["stock"] < it["par_level"]
    if low and not it["low_alerted"]:
        conn.execute("UPDATE supply_items SET low_alerted=1 WHERE id=?",
                     (it["id"],))
        _tell_team(conn, hotel_id, "Below par: %s -- %d %s left, par %d"
                   % (it["name"], it["stock"], it["unit"], it["par_level"]),
                   "/supplies/purchase")
    elif not low and it["low_alerted"]:
        conn.execute("UPDATE supply_items SET low_alerted=0 WHERE id=?",
                     (it["id"],))
    conn.commit()


def move(conn, account, item_id, delta, reason):
    services.move_stock(conn, account, item_id, delta, reason)
    check_low(conn, account["hotel_id"], int(item_id))


# -------------------------------------------------------- purchase list

def purchase_list(conn, account):
    """[{item, need, supplier}] -- below par, quantity back to par."""
    services.require_cap(account, "supplies.view")
    return [dict(r) for r in conn.execute(
        "SELECT i.id, i.name, i.unit, i.stock, i.par_level, "
        "i.par_level - i.stock AS need, s.id AS supplier_id, s.name AS "
        "supplier, c.name AS category FROM supply_items i LEFT JOIN "
        "suppliers s ON s.id=i.supplier_id LEFT JOIN supply_categories c ON "
        "c.id=i.category_id WHERE i.hotel_id=? AND i.active=1 AND "
        "i.stock<i.par_level ORDER BY s.name IS NULL, s.name, c.name, i.name",
        (account["hotel_id"],))]


def purchase_rows(rows):
    out = [["Supplier", "Category", "Item", "In stock", "Par", "To buy",
            "Unit"]]
    for r in rows:
        out.append([r["supplier"] or "", r["category"] or "", r["name"],
                    r["stock"], r["par_level"], r["need"], r["unit"]])
    return out


def mail_purchase_list(conn, account):
    rows = purchase_list(conn, account)
    if not account["email"]:
        raise ValueError("your account has no e-mail")
    lines = ["%s: %s %s (in stock %d, par %d)%s" % (
        r["name"], r["need"], r["unit"], r["stock"], r["par_level"],
        (" -- " + r["supplier"]) if r["supplier"] else "") for r in rows]
    mailer.queue(conn, account["email"], "BellmanBoard: purchase list",
                 "\n".join(lines) or "Nothing is below par.",
                 kind="notice", hotel_id=account["hotel_id"])
    conn.commit()
    return len(rows)


# ------------------------------------------------- suppliers and orders

def suppliers(conn, account):
    services.require_cap(account, "supplies.view")
    return conn.execute("SELECT * FROM suppliers WHERE hotel_id=? ORDER BY "
                        "name", (account["hotel_id"],)).fetchall()


def save_supplier(conn, account, name, contact="", phone="", email="",
                  supplier_id=None):
    services.require_cap(account, "supplies.manage")
    name = services._text(name, 120, "name")
    vals = ((contact or "")[:120], (phone or "")[:40], (email or "")[:120])
    if supplier_id:
        s = services._row(conn, "suppliers", supplier_id, account["hotel_id"])
        conn.execute("UPDATE suppliers SET name=?, contact=?, phone=?, "
                     "email=? WHERE id=?", (name,) + vals + (s["id"],))
    else:
        conn.execute("INSERT INTO suppliers(hotel_id, name, contact, phone, "
                     "email) VALUES (?,?,?,?,?)",
                     (account["hotel_id"], name) + vals)
    conn.commit()


def set_item_supplier(conn, account, item_id, supplier_id):
    services.require_cap(account, "supplies.manage")
    it = services._row(conn, "supply_items", item_id, account["hotel_id"])
    sid = None
    if supplier_id not in (None, "", "0"):
        sid = services._row(conn, "suppliers", supplier_id,
                            account["hotel_id"])["id"]
    conn.execute("UPDATE supply_items SET supplier_id=? WHERE id=?",
                 (sid, it["id"]))
    conn.commit()


def orders(conn, account, open_only=False):
    services.require_cap(account, "supplies.view")
    return conn.execute(
        "SELECT o.*, s.name AS supplier, a.full_name AS creator, "
        "(SELECT COUNT(*) FROM supply_order_lines l WHERE l.order_id=o.id) "
        "AS lines FROM supply_orders o LEFT JOIN suppliers s ON "
        "s.id=o.supplier_id JOIN accounts a ON a.id=o.created_by WHERE "
        "o.hotel_id=?%s ORDER BY o.id DESC LIMIT 100"
        % (" AND o.status IN ('draft', 'sent')" if open_only else ""),
        (account["hotel_id"],)).fetchall()


def order_lines(conn, order_id):
    return conn.execute(
        "SELECT l.*, i.name, i.unit FROM supply_order_lines l JOIN "
        "supply_items i ON i.id=l.item_id WHERE l.order_id=? ORDER BY "
        "i.name", (order_id,)).fetchall()


def orders_from_list(conn, account):
    """One draft order per supplier from the purchase list.  Items
    already on an open order are left out."""
    services.require_cap(account, "supplies.stock")
    hid = account["hotel_id"]
    on_order = {r[0] for r in conn.execute(
        "SELECT l.item_id FROM supply_order_lines l JOIN supply_orders o ON "
        "o.id=l.order_id WHERE o.hotel_id=? AND o.status IN ('draft', "
        "'sent')", (hid,))}
    by_supplier = {}
    for r in purchase_list(conn, account):
        if r["id"] in on_order or r["need"] <= 0:
            continue
        by_supplier.setdefault(r["supplier_id"], []).append(r)
    made = []
    for sid, rows in by_supplier.items():
        cur = conn.execute(
            "INSERT INTO supply_orders(hotel_id, supplier_id, status, "
            "created_by, created_at) VALUES (?,?,'draft',?,?)",
            (hid, sid, account["id"], _iso()))
        for r in rows:
            conn.execute("INSERT INTO supply_order_lines(hotel_id, order_id, "
                         "item_id, qty) VALUES (?,?,?,?)",
                         (hid, cur.lastrowid, r["id"], r["need"]))
        made.append(cur.lastrowid)
    conn.commit()
    return made


def set_order_status(conn, account, order_id, status, received=None):
    """sent | cancelled | received (received: {line_id: qty})."""
    services.require_cap(account, "supplies.stock")
    o = services._row(conn, "supply_orders", order_id, account["hotel_id"])
    if status == "sent" and o["status"] == "draft":
        conn.execute("UPDATE supply_orders SET status='sent', sent_at=? "
                     "WHERE id=?", (_iso(), o["id"]))
    elif status == "cancelled" and o["status"] in ("draft", "sent"):
        conn.execute("UPDATE supply_orders SET status='cancelled' WHERE "
                     "id=?", (o["id"],))
    elif status == "received" and o["status"] in ("draft", "sent"):
        for line in order_lines(conn, o["id"]):
            qty = line["qty"]
            if received is not None:
                try:
                    qty = max(0, int(received.get(line["id"], qty)))
                except (TypeError, ValueError):
                    qty = line["qty"]
            conn.execute("UPDATE supply_order_lines SET received_qty=? WHERE "
                         "id=?", (qty, line["id"]))
            if qty:
                services.move_stock(conn, account, line["item_id"], qty,
                                    "order")
                check_low(conn, account["hotel_id"], line["item_id"])
        conn.execute("UPDATE supply_orders SET status='received', "
                     "received_at=?, received_by=? WHERE id=?",
                     (_iso(), account["id"], o["id"]))
    else:
        raise ValueError("this order cannot change that way")
    conn.commit()


# ---------------------------------------------------------- stock count

def open_count(conn, account):
    return conn.execute("SELECT * FROM stock_counts WHERE hotel_id=? AND "
                        "closed_at IS NULL ORDER BY id DESC LIMIT 1",
                        (account["hotel_id"],)).fetchone()


def start_count(conn, account):
    services.require_cap(account, "supplies.stock")
    c = open_count(conn, account)
    if c:
        return c["id"]
    cur = conn.execute("INSERT INTO stock_counts(hotel_id, started_by, "
                       "started_at) VALUES (?,?,?)",
                       (account["hotel_id"], account["id"], _iso()))
    conn.commit()
    return cur.lastrowid


def count_lines(conn, account, count_id):
    return conn.execute(
        "SELECT i.id AS item_id, i.name, i.unit, i.stock, l.counted, "
        "c.name AS category FROM supply_items i LEFT JOIN stock_count_lines "
        "l ON l.item_id=i.id AND l.count_id=? LEFT JOIN supply_categories c "
        "ON c.id=i.category_id WHERE i.hotel_id=? AND i.active=1 ORDER BY "
        "c.name IS NULL, c.name, i.name", (count_id,
                                           account["hotel_id"])).fetchall()


def save_counts(conn, account, count_id, values):
    """values: {item_id: counted} (blank = not counted yet)."""
    services.require_cap(account, "supplies.stock")
    c = services._row(conn, "stock_counts", count_id, account["hotel_id"])
    if c["closed_at"]:
        raise ValueError("this count is closed")
    for item_id, val in values.items():
        if val in ("", None):
            continue
        n = int(val)
        if n < 0 or n > 1000000:
            raise ValueError("bad quantity")
        services._row(conn, "supply_items", item_id, account["hotel_id"])
        conn.execute(
            "INSERT INTO stock_count_lines(hotel_id, count_id, item_id, "
            "counted, counted_by, counted_at) VALUES (?,?,?,?,?,?) ON "
            "CONFLICT(count_id, item_id) DO UPDATE SET counted=excluded."
            "counted, counted_by=excluded.counted_by, counted_at=excluded."
            "counted_at", (account["hotel_id"], c["id"], int(item_id), n,
                           account["id"], _iso()))
    conn.commit()


def close_count(conn, account, count_id):
    """Book the differences; returns [(name, was, counted)]."""
    services.require_cap(account, "supplies.stock")
    c = services._row(conn, "stock_counts", count_id, account["hotel_id"])
    if c["closed_at"]:
        raise ValueError("this count is closed")
    diffs = []
    for r in count_lines(conn, account, c["id"]):
        if r["counted"] is None or r["counted"] == r["stock"]:
            continue
        services.move_stock(conn, account, r["item_id"],
                            r["counted"] - r["stock"], "count")
        check_low(conn, account["hotel_id"], r["item_id"])
        diffs.append((r["name"], r["stock"], r["counted"]))
    conn.execute("UPDATE stock_counts SET closed_at=?, closed_by=?, note=? "
                 "WHERE id=?", (_iso(), account["id"], "%d differences"
                                % len(diffs), c["id"]))
    conn.commit()
    return diffs


# ------------------------------------------------------ floor requests

def request(conn, account, text, item_id=None, qty=0, where=""):
    """Anybody of the hotel (housekeepers too): "running low on ..."."""
    services.require_hotel_account(account)
    item = None
    if item_id not in (None, "", "0"):
        item = services._row(conn, "supply_items", item_id,
                             account["hotel_id"])
    text = (text or "").strip()[:300]
    if not text and item is None:
        raise ValueError("say what is running low")
    try:
        qty = max(0, min(100000, int(qty or 0)))
    except ValueError:
        qty = 0
    cur = conn.execute(
        "INSERT INTO supply_requests(hotel_id, item_id, text, qty, place, "
        "created_by, created_at) VALUES (?,?,?,?,?,?,?)",
        (account["hotel_id"], item["id"] if item else None, text, qty,
         (where or "")[:120], account["id"], _iso()))
    what = (item["name"] if item else text) + (
        (" x%d" % qty) if qty else "")
    _tell_team(conn, account["hotel_id"], "Running low (%s): %s%s" % (
        account["full_name"], what, (" -- %s" % where) if where else ""),
        "/supplies/requests", skip={account["id"]})
    conn.commit()
    return cur.lastrowid


def requests(conn, account, open_only=True):
    services.require_cap(account, "supplies.view")
    return conn.execute(
        "SELECT r.*, i.name AS item, i.unit, a.full_name AS who, d.full_name "
        "AS doer FROM supply_requests r LEFT JOIN supply_items i ON "
        "i.id=r.item_id JOIN accounts a ON a.id=r.created_by LEFT JOIN "
        "accounts d ON d.id=r.done_by WHERE r.hotel_id=?%s ORDER BY "
        "r.status='done', r.id DESC LIMIT 200"
        % (" AND r.status='open'" if open_only else ""),
        (account["hotel_id"],)).fetchall()


def finish_request(conn, account, request_id, issue=False):
    """Done; with issue=True the quantity leaves the stock ('issue')."""
    services.require_cap(account, "supplies.stock")
    r = services._row(conn, "supply_requests", request_id,
                      account["hotel_id"])
    if r["status"] == "done":
        raise ValueError("this request is already done")
    if issue and r["item_id"] and r["qty"]:
        move(conn, account, r["item_id"], -r["qty"], "issue")
    conn.execute("UPDATE supply_requests SET status='done', done_by=?, "
                 "done_at=? WHERE id=?", (account["id"], _iso(), r["id"]))
    if r["created_by"] != account["id"]:
        services.notify(conn, r["hotel_id"], r["created_by"],
                        "Supplies on the way: %s" % (r["text"] or "")[:200]
                        if r["text"] else "Your supply request is done",
                        "")
    conn.commit()


# ------------------------------------------------------ history and use

def history(conn, account, item_id, limit=100):
    services.require_cap(account, "supplies.view")
    it = services._row(conn, "supply_items", item_id, account["hotel_id"])
    rows = conn.execute(
        "SELECT m.*, a.full_name AS who FROM supply_movements m JOIN "
        "accounts a ON a.id=m.actor_id WHERE m.item_id=? ORDER BY m.id DESC "
        "LIMIT ?", (it["id"], int(limit))).fetchall()
    return it, rows


def use_per_item(conn, hotel_id, date_from, date_to):
    """{item_id: (name, unit, used)} -- what left the stock (use, issue)
    in the hotel-local period."""
    start = services._local_hm_to_utc(conn, hotel_id, date_from, "00:00")
    from datetime import date as _d
    end = services._local_hm_to_utc(conn, hotel_id, (
        _d.fromisoformat(date_to) + timedelta(days=1)).isoformat(), "00:00")
    out = {}
    for r in conn.execute(
            "SELECT i.id, i.name, i.unit, -SUM(m.delta) AS used FROM "
            "supply_movements m JOIN supply_items i ON i.id=m.item_id WHERE "
            "m.hotel_id=? AND m.reason IN ('use', 'issue') AND m.at>=? AND "
            "m.at<? GROUP BY i.id ORDER BY used DESC", (hotel_id, start,
                                                        end)):
        out[r["id"]] = (r["name"], r["unit"], r["used"] or 0)
    return out
