"""Stock pages (owner decisions 09.12): purchase list, orders, stock
count, floor requests, suppliers, item history -- in the panel (menu
Stock) and on the phone (/m/stock).  The service layer is stock.py."""
from . import services, stock, xlsxio
from . import roles as roles_mod
from .i18n import _
from .web import (Redirect, Response, card, csrf_field, esc, field, options,
                  pill, post_button, table)

G, P = "GET", "POST"
VIEW = "HOTEL:supplies.view"
STOCK = "HOTEL:supplies.stock"
MANAGE = "HOTEL:supplies.manage"

_REASON = {"restock": "Restock", "use": "Use", "adjust": "Correction",
           "order": "Order received", "count": "Stock count",
           "issue": "Given to the floor"}
_ORDER = {"draft": ("Draft", "gray"), "sent": ("Sent", "blue"),
          "received": ("Received", "green"), "cancelled": ("Cancelled",
                                                           "gray")}


def _can(acc, cap):
    return roles_mod.has_cap(acc, cap)


def _when(req, iso_text):
    from .mobilepages import _hm
    return _hm(req.conn, req.account, iso_text)


# ---------------------------------------------------------- purchase list

def page_purchase(req):
    acc, conn = req.account, req.conn
    rows = stock.purchase_list(conn, acc)
    trs = [[esc(r["name"]), esc(r["category"] or ""),
            "%d / %d" % (r["stock"], r["par_level"]),
            "<b>%d %s</b>" % (r["need"], esc(r["unit"])),
            esc(r["supplier"] or _("no supplier"))] for r in rows]
    acts = ""
    if rows:
        acts = ('<div style="display:flex;gap:8px;flex-wrap:wrap" class="mt">'
                '<a class="btn" href="/supplies/purchase.xlsx">%s</a>%s%s'
                '</div>' % (esc(_("Download (Excel)")), post_button(
                    acc, "/supplies/purchase/mail", {}, _("E-mail it to me"),
                    "btn"), post_button(acc, "/supplies/orders/make", {},
                                        _("Make orders from the list"),
                                        "btn navy") if _can(
                                            acc, "supplies.stock") else ""))
    body = card(table([_("Item"), _("Category"), _("In stock / par"),
                       _("To buy"), _("Supplier")], trs,
                      _("Nothing is below par.")) + acts,
                _("Purchase list"),
                _("Everything below its par level and how much brings it "
                  "back to par."))
    return req.page(_("Purchase list"), body, active="/supplies/purchase")


def purchase_xlsx(req):
    data = xlsxio.write_rows(stock.purchase_rows(stock.purchase_list(
        req.conn, req.account)), "Purchase list")
    return Response(data, 200, "application/vnd.openxmlformats-officedocument"
                    ".spreadsheetml.sheet", {"Content-Disposition":
                                             'attachment; filename="purchase-'
                                             'list.xlsx"'})


def act_purchase_mail(req):
    n = stock.mail_purchase_list(req.conn, req.account)
    raise Redirect("/supplies/purchase", ("ok", _("Sent to your e-mail "
                                                  "(%d lines).") % n))


# ----------------------------------------------------------------- orders

def page_orders(req):
    acc, conn = req.account, req.conn
    out = []
    for o in stock.orders(conn, acc):
        label, colour = _ORDER.get(o["status"], (o["status"], "gray"))
        lines = stock.order_lines(conn, o["id"])
        acts = ""
        if _can(acc, "supplies.stock") and o["status"] in ("draft", "sent"):
            recv = "".join(
                '<label style="display:flex;gap:8px;align-items:center">'
                '<span style="flex:1">%s</span><input type="number" min="0" '
                'name="q%d" value="%d" style="width:80px"> %s</label>'
                % (esc(l["name"]), l["id"], l["qty"], esc(l["unit"]))
                for l in lines)
            acts = ('%s<details class="more"><summary class="btn small navy">'
                    '%s</summary><div class="more-body"><form method="post" '
                    'action="/supplies/orders/receive" style="display:flex;'
                    'flex-direction:column;gap:6px;width:100%%">%s<input type='
                    '"hidden" name="id" value="%d">%s<button class="btn navy" '
                    'type="submit">%s</button></form></div></details>%s'
                    % (post_button(acc, "/supplies/orders/status", {
                        "id": o["id"], "status": "sent"}, _("Mark sent"))
                       if o["status"] == "draft" else "",
                       esc(_("Received")), csrf_field(acc), o["id"], recv,
                       esc(_("Add to stock")), post_button(
                           acc, "/supplies/orders/status", {
                               "id": o["id"], "status": "cancelled"},
                           _("Cancel"), "btn small danger")))
        out.append([
            "#%d" % o["id"], pill(_(label), colour),
            esc(o["supplier"] or _("no supplier")),
            esc(", ".join("%s × %d" % (l["name"], l["received_qty"]
                                       if l["received_qty"] is not None
                                       else l["qty"]) for l in lines)),
            esc(_when(req, o["created_at"])), acts])
    body = card(table([_("Order"), _("Status"), _("Supplier"), _("Lines"),
                       _("Made"), ""], out, _("No orders yet. Make them from "
                                              "the purchase list.")),
                _("Orders"), _("Draft → sent → received. Receiving adds the "
                               "quantities to stock."))
    return req.page(_("Orders"), body, active="/supplies/orders")


def act_orders_make(req):
    made = stock.orders_from_list(req.conn, req.account)
    raise Redirect("/supplies/orders", ("ok", _("%d orders made.")
                                        % len(made)))


def act_order_status(req):
    stock.set_order_status(req.conn, req.account, req.f("id"),
                           req.f("status"))
    raise Redirect("/supplies/orders", ("ok", _("Saved.")))


def act_order_receive(req):
    got = {}
    for k, v in req.form.items():
        if k.startswith("q") and k[1:].isdigit():
            got[int(k[1:])] = v
    stock.set_order_status(req.conn, req.account, req.f("id"), "received",
                           got)
    raise Redirect("/supplies/orders", ("ok", _("Added to stock.")))


# ------------------------------------------------------------ stock count

def _count_form(req, action_back):
    acc, conn = req.account, req.conn
    c = stock.open_count(conn, acc)
    if c is None:
        return None, post_button(acc, "/supplies/count/start", {
            "back": action_back}, _("Start a stock count"), "btn gold")
    rows = stock.count_lines(conn, acc, c["id"])
    inputs = "".join(
        '<label style="display:flex;gap:10px;align-items:center;padding:6px '
        '0;border-bottom:1px solid var(--line-soft,#e7ecf3)"><span style="'
        'flex:1">%s<span class="sub" style="display:block">%s · %s %d</span>'
        '</span><input type="number" min="0" name="c%d" value="%s" '
        'inputmode="numeric" style="width:90px" aria-label="%s"></label>'
        % (esc(r["name"]), esc(r["category"] or ""), esc(_("system:")),
           r["stock"], r["item_id"], "" if r["counted"] is None
           else r["counted"], esc(r["name"])) for r in rows)
    done = sum(1 for r in rows if r["counted"] is not None)
    form = ('<form method="post" action="/supplies/count/save" style="display:'
            'flex;flex-direction:column;gap:4px">%s<input type="hidden" name='
            '"id" value="%d"><input type="hidden" name="back" value="%s">%s'
            '<button class="btn navy mt" type="submit">%s</button></form>%s'
            % (csrf_field(acc), c["id"], esc(action_back), inputs,
               esc(_("Save")), post_button(acc, "/supplies/count/close", {
                   "id": c["id"], "back": action_back},
                   _("Close the count and book the differences"),
                   "btn gold mt")))
    return (c, done, len(rows)), form


def page_count(req):
    info, form = _count_form(req, "/supplies/count")
    sub = _("Type what is really on the shelf; blank = not counted. "
            "Closing books every difference.")
    title = _("Stock count")
    if info:
        sub = _("%d of %d items counted.") % (info[1], info[2]) + " " + sub
    return req.page(title, card(form, title, sub), active="/supplies/count")


def act_count_start(req):
    stock.start_count(req.conn, req.account)
    raise Redirect(req.f("back") if req.f("back").startswith("/")
                   else "/supplies/count")


def _back(req, default):
    b = req.f("back")
    return b if b.startswith("/") and not b.startswith("//") else default


def act_count_save(req):
    vals = {int(k[1:]): v for k, v in req.form.items()
            if k.startswith("c") and k[1:].isdigit()}
    stock.save_counts(req.conn, req.account, req.f("id"), vals)
    raise Redirect(_back(req, "/supplies/count"), ("ok", _("Saved.")))


def act_count_close(req):
    diffs = stock.close_count(req.conn, req.account, req.f("id"))
    text = "; ".join("%s %d→%d" % d for d in diffs[:15]) or _(
        "no differences")
    raise Redirect(_back(req, "/supplies/count"),
                   ("ok", _("Count closed: %s") % text))


# --------------------------------------------------------- floor requests

def page_requests(req):
    acc, conn = req.account, req.conn
    rows = stock.requests(conn, acc, open_only=False)
    trs = []
    for r in rows:
        what = (r["item"] or "") + ((" × %d" % r["qty"]) if r["qty"] else "")
        acts = ""
        if r["status"] == "open" and _can(acc, "supplies.stock"):
            acts = post_button(acc, "/supplies/requests/done",
                               {"id": r["id"]}, _("Done"), "btn small")
            if r["item_id"] and r["qty"]:
                acts += post_button(acc, "/supplies/requests/done", {
                    "id": r["id"], "issue": "1"},
                    _("Done, take from stock"), "btn small navy")
        trs.append([esc(what or r["text"]), esc(r["text"] if what else ""),
                    esc(r["place"]), esc(r["who"]),
                    esc(_when(req, r["created_at"])),
                    pill(_("Done"), "green") if r["status"] == "done"
                    else pill(_("Open"), "gold"), acts])
    body = card(table([_("What"), _("Note"), _("Where"), _("From"),
                       _("When"), _("Status"), ""], trs,
                      _("No requests from the floors.")),
                _("Requests from the floors"),
                _("Housekeepers and supervisors press \"Running low\" in "
                  "their app; you get a notification."))
    return req.page(_("Floor requests"), body, active="/supplies/requests")


def act_request_done(req):
    stock.finish_request(req.conn, req.account, req.f("id"),
                         req.f("issue") == "1")
    raise Redirect(_back(req, "/supplies/requests"), ("ok", _("Saved.")))


# --------------------------------------------------------------- suppliers

def page_suppliers(req):
    acc, conn = req.account, req.conn
    rows = stock.suppliers(conn, acc)
    trs = [[esc(s["name"]), esc(s["contact"]), esc(s["phone"]),
            esc(s["email"]), str(conn.execute(
                "SELECT COUNT(*) FROM supply_items WHERE supplier_id=?",
                (s["id"],)).fetchone()[0])] for s in rows]
    body = card(table([_("Supplier"), _("Contact"), _("Phone"), _("E-mail"),
                       _("Items")], trs, _("No suppliers yet.")),
                _("Suppliers"), _("Give each item its supplier on the "
                                  "item's page (click its name in Stock)."))
    if _can(acc, "supplies.manage"):
        body += card(
            '<form method="post" action="/supplies/suppliers" class="grid '
            'grid-2">%s%s%s%s%s<div><button class="btn gold" type="submit">'
            '%s</button></div></form>' % (
                csrf_field(acc),
                field(_("Name"), '<input name="name" required maxlength="120">'),
                field(_("Contact person"), '<input name="contact">'),
                field(_("Phone"), '<input name="phone">'),
                field(_("E-mail"), '<input name="email" type="email">'),
                esc(_("Add supplier"))), _("New supplier"))
    return req.page(_("Suppliers"), body, active="/supplies/suppliers")


def act_supplier(req):
    stock.save_supplier(req.conn, req.account, req.f("name"),
                        req.f("contact"), req.f("phone"), req.f("email"))
    raise Redirect("/supplies/suppliers", ("ok", _("Saved.")))


# ------------------------------------------------------------- item page

def page_item(req):
    acc, conn = req.account, req.conn
    it, rows = stock.history(conn, acc, req.int_param("id"))
    from datetime import date, timedelta
    today = services.today(conn, acc)
    used30 = stock.use_per_item(conn, acc["hotel_id"], (
        date.fromisoformat(today) - timedelta(days=29)).isoformat(),
        today).get(it["id"], (0, 0, 0))[2]
    used7 = stock.use_per_item(conn, acc["hotel_id"], (
        date.fromisoformat(today) - timedelta(days=6)).isoformat(),
        today).get(it["id"], (0, 0, 0))[2]
    kv = table([_("What"), _("Value")], [
        [esc(_("In stock")), "%d %s" % (it["stock"], esc(it["unit"]))],
        [esc(_("Par level")), str(it["par_level"])],
        [esc(_("Used, last 7 days")), str(used7)],
        [esc(_("Used, last 30 days")), str(used30)]])
    sup = ""
    if _can(acc, "supplies.manage"):
        sup = ('<form method="post" action="/supplies/item/supplier" class='
               '"inline mt">%s<input type="hidden" name="id" value="%d">'
               '<select name="supplier">%s</select> <button class="btn small" '
               'type="submit">%s</button></form>' % (
                   csrf_field(acc), it["id"], options(
                       [(s["id"], s["name"]) for s in stock.suppliers(
                           conn, acc)], it["supplier_id"],
                       blank=_("No supplier")), esc(_("Save supplier"))))
    hist = table([_("When"), _("Change"), _("Why"), _("Who")], [[
        esc(_when(req, m["at"])), ("+%d" % m["delta"]) if m["delta"] > 0
        else str(m["delta"]), esc(_(_REASON.get(m["reason"], m["reason"]))),
        esc(m["who"])] for m in rows], _("No movements yet."))
    return req.page(it["name"], card(kv + sup, _("Item")) +
                    card(hist, _("History")), active="/supplies",
                    head_actions='<a class="btn" href="/supplies">%s</a>'
                    % esc(_("All items")))


def act_item_supplier(req):
    stock.set_item_supplier(req.conn, req.account, req.f("id"),
                            req.f("supplier"))
    raise Redirect("/supplies/item/%d" % int(req.f("id")), ("ok",
                                                           _("Saved.")))


# ------------------------------------------------------------------ phone

def m_stock(req):
    from .mobilepages import _row, _screen, _empty, _post
    acc, conn = req.account, req.conn
    low = stock.purchase_list(conn, acc)
    reqs = stock.requests(conn, acc)
    can_stock = _can(acc, "supplies.stock")
    low_html = "".join(
        '<div class="item"><div style="font-weight:600">%s</div><div class='
        '"muted small">%s %d / %s %d · %s %d %s</div>%s</div>' % (
            esc(r["name"]), esc(_("in stock")), r["stock"], esc(_("par")),
            r["par_level"], esc(_("buy")), r["need"], esc(r["unit"]),
            ('<form method="post" action="/m/stock/move" class="two" style="'
             'margin-top:8px">%s<input type="hidden" name="id" value="%d">'
             '<input type="number" name="qty" min="1" value="%d" '
             'inputmode="numeric" aria-label="%s" style="min-height:44px;'
             'border:1.5px solid #dbe1ec;border-radius:10px;padding:0 10px">'
             '<button class="btn sm green" type="submit" style="width:100%%">'
             '%s</button></form>' % (csrf_field(acc), r["id"], r["need"],
                                     esc(_("Quantity")), esc(_("Restock +"))))
            if can_stock else "") for r in low)
    req_html = "".join(
        '<div class="item"><div style="font-weight:600">%s</div><div class='
        '"muted small">%s · %s%s</div>%s</div>' % (
            esc((r["item"] or r["text"]) + ((" × %d" % r["qty"]) if r["qty"]
                                            else "")),
            esc(r["who"]), esc(_when(req, r["created_at"])),
            (" · " + esc(r["place"])) if r["place"] else "",
            ('<div class="two" style="margin-top:8px">%s%s</div>' % (
                _post(acc, "/supplies/requests/done", _("Done"), "btn sm",
                      {"id": r["id"], "back": "/m/stock"}),
                _post(acc, "/supplies/requests/done", _("Take from stock"),
                      "btn sm green", {"id": r["id"], "issue": "1",
                                       "back": "/m/stock"})
                if r["item_id"] and r["qty"] else ""))
            if can_stock else "") for r in reqs)
    body = ('<div class="card"><div class="pad" style="padding-bottom:4px;'
            'font-weight:700">%s · %d</div>%s</div><div class="card"><div '
            'class="pad" style="padding-bottom:4px;font-weight:700">%s · %d'
            '</div>%s</div><div class="card list">%s%s%s</div>' % (
                esc(_("Requests from the floors")), len(reqs),
                req_html or _empty(_("No requests.")),
                esc(_("Below par")), len(low),
                low_html or _empty(_("Nothing is below par.")),
                _row("/m/stock/count", esc(_("Stock count"))) if can_stock
                else "", _row("/supplies/purchase", esc(_("Purchase list"))),
                _row("/m/stock/request", esc(_("Running low: ask for "
                                                "supplies")))))
    return _screen(req, body, _("Stock"))


def m_stock_move(req):
    stock.move(req.conn, req.account, req.f("id"), int(req.f("qty") or 0),
               "restock")
    raise Redirect("/m/stock", ("ok", _("Stock updated.")))


def m_stock_count(req):
    from .mobilepages import _screen
    info, form = _count_form(req, "/m/stock/count")
    head = ('<div class="muted small" style="margin:0 4px">%s</div>'
            % esc(_("%d of %d items counted.") % (info[1], info[2]))) \
        if info else ""
    return _screen(req, head + '<div class="card pad">%s</div>' % form,
                   _("Stock count"), back="/m/stock")


def m_request(req):
    from .mobilepages import _screen
    acc, conn = req.account, req.conn
    services.require_hotel_account(acc)
    items = conn.execute("SELECT id, name, unit FROM supply_items WHERE "
                         "hotel_id=? AND active=1 ORDER BY name",
                         (acc["hotel_id"],)).fetchall()
    back = "/hk" if acc["role"] in roles_mod.NO_PANEL else "/m"
    body = ('<form method="post" action="/m/stock/request" class="card pad" '
            'style="display:flex;flex-direction:column;gap:12px">%s%s%s%s%s'
            '<button class="btn gold" type="submit">%s</button></form>'
            % (csrf_field(acc),
               field(_("What is running low"), '<select name="item">%s'
                     '</select>' % options([(i["id"], "%s (%s)" % (
                         i["name"], i["unit"])) for i in items],
                         blank=_("Something else (write below)"))),
               field(_("How many (optional)"), '<input type="number" name='
                     '"qty" min="0" inputmode="numeric">'),
               field(_("Where"), '<input type="text" name="where" maxlength='
                     '"120" placeholder="%s">' % esc(_("e.g. linen closet, "
                                                       "floor 3"))),
               field(_("Note"), '<input type="text" name="text" maxlength='
                     '"300">'), esc(_("Send"))))
    return _screen(req, body, _("Running low"), back=back)


def m_request_send(req):
    stock.request(req.conn, req.account, req.f("text"), req.f("item"),
                  req.f("qty"), req.f("where"))
    back = "/hk" if req.account["role"] in roles_mod.NO_PANEL else "/m"
    raise Redirect(back, ("ok", _("Sent to the stock team.")))


def register(app):
    app.add(G, "/supplies/purchase", VIEW, page_purchase)
    app.add(G, r"/supplies/purchase\.xlsx", VIEW, purchase_xlsx)
    app.add(P, "/supplies/purchase/mail", VIEW, act_purchase_mail)
    app.add(G, "/supplies/orders", VIEW, page_orders)
    app.add(P, "/supplies/orders/make", STOCK, act_orders_make)
    app.add(P, "/supplies/orders/status", STOCK, act_order_status)
    app.add(P, "/supplies/orders/receive", STOCK, act_order_receive)
    app.add(G, "/supplies/count", STOCK, page_count)
    app.add(P, "/supplies/count/start", STOCK, act_count_start)
    app.add(P, "/supplies/count/save", STOCK, act_count_save)
    app.add(P, "/supplies/count/close", STOCK, act_count_close)
    app.add(G, "/supplies/requests", VIEW, page_requests)
    app.add(P, "/supplies/requests/done", STOCK, act_request_done)
    app.add(G, "/supplies/suppliers", VIEW, page_suppliers)
    app.add(P, "/supplies/suppliers", MANAGE, act_supplier)
    app.add(G, r"/supplies/item/(?P<id>\d+)", VIEW, page_item)
    app.add(P, "/supplies/item/supplier", MANAGE, act_item_supplier)
    app.add(G, "/m/stock", VIEW, m_stock)
    app.add(P, "/m/stock/move", STOCK, m_stock_move)
    app.add(G, "/m/stock/count", STOCK, m_stock_count)
    app.add(G, "/m/stock/request", "AUTH", m_request)
    app.add(P, "/m/stock/request", "AUTH", m_request_send)
