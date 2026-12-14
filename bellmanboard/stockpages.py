"""Stock pages (owner decisions 09.12): purchase list, orders, stock
count, floor requests, suppliers, item history -- in the panel (menu
Stock) and on the phone (/m/stock).  The service layer is stock.py."""
from . import services, stock, stockui, xlsxio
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
    """What to buy, grouped by supplier -- one card is one order."""
    acc, conn = req.account, req.conn
    rows = stock.purchase_list(conn, acc)
    by_sup, order = {}, []
    for r in rows:
        key = r["supplier"] or ""
        if key not in by_sup:
            by_sup[key] = []
            order.append(key)
        by_sup[key].append(r)
    cards = []
    for key in order:
        lines = "".join(
            '<div class="st-li"><div class="grow"><b>%s</b><span class="sub"'
            ' style="display:block">%s · %s %d / %d</span></div><div style="'
            'width:110px">%s</div><div class="st-qty"><b>%d</b> %s</div>'
            '</div>' % (esc(r["name"]), esc(r["category"] or ""),
                        esc(_("in stock")), r["stock"], r["par_level"],
                        stockui.bar(r["stock"], r["par_level"]), r["need"],
                        esc(r["unit"])) for r in by_sup[key])
        cards.append(
            '<section class="st-list"><div class="st-li" style="background:'
            'var(--line-soft)"><div class="grow"><b>%s</b></div><span class='
            '"sub">%s</span></div>%s</section>' % (
                esc(key or _("No supplier yet")),
                esc(_("%d items") % len(by_sup[key])), lines))
    acts = ""
    if rows:
        acts = ('<div class="st-tools"><span class="sub">%s</span><span '
                'class="sp"></span><a class="btn" href="/supplies/purchase.'
                'xlsx">%s</a>%s%s</div>' % (
                    esc(_("Everything below its par level and how much "
                          "brings it back to par.")),
                    esc(_("Download (Excel)")), post_button(
                        acc, "/supplies/purchase/mail", {},
                        _("E-mail it to me"), "btn"),
                    post_button(acc, "/supplies/orders/make", {},
                                _("Make orders from the list"), "btn gold")
                    if _can(acc, "supplies.stock") else ""))
    body = (stockui.strip(req, "/supplies/purchase") + acts + (
        "".join(cards) or card('<div class="empty-note">%s</div>' % esc(
            _("Nothing is below par.")))))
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
    live, past = [], []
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
        chips = "".join(
            '<span class="st-chip">%s<b>× %d</b></span>' % (
                esc(l["name"]), l["received_qty"] if l["received_qty"]
                is not None else l["qty"]) for l in lines)
        if o["status"] in ("draft", "sent"):
            live.append(
                '<article class="st-card %s"><div class="st-h"><h4>%s</h4>%s'
                '</div><div class="st-meta"><span>#%d</span><span>%s</span>'
                '<span>%s</span></div><div class="st-chips">%s</div><div '
                'class="st-foot">%s</div></article>' % (
                    "open" if o["status"] == "draft" else "sent",
                    esc(o["supplier"] or _("no supplier")),
                    pill(_(label), colour), o["id"],
                    esc(_when(req, o["created_at"])),
                    esc(_("%d lines") % len(lines)), chips, acts))
        else:
            past.append(
                '<div class="st-li"><span>#%d</span>%s<div class="grow"><b>'
                '%s</b><span class="sub" style="display:block">%s</span>'
                '</div><span class="sub">%s</span></div>' % (
                    o["id"], pill(_(label), colour),
                    esc(o["supplier"] or _("no supplier")),
                    esc(", ".join("%s × %d" % (l["name"], l["received_qty"]
                                              if l["received_qty"] is not
                                              None else l["qty"])
                                  for l in lines)),
                    esc(_when(req, o["created_at"]))))
    body = (stockui.strip(req, "/supplies/orders") +
            '<div class="st-h"><h3>%s</h3><span class="sub">%s</span></div>'
            % (esc(_("On the way")), esc(_(
                "Draft → sent → received. Receiving adds the quantities to "
                "stock."))) +
            ('<div class="st-cards">%s</div>' % "".join(live) if live else
             card('<div class="empty-note">%s</div>' % esc(_(
                 "No orders yet. Make them from the purchase list.")))) +
            ('<details class="st-fold"><summary>%s · %d</summary><div class='
             '"st-list">%s</div></details>' % (esc(_("Received and "
                                                     "cancelled")),
                                               len(past), "".join(past))
             if past else ""))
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
    groups, order = {}, []
    for r in rows:
        key = r["category"] or _("No category")
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(r)
    secs = []
    for key in order:
        lines = "".join(
            '<label class="st-count%s"><span><b>%s</b><span class="sub sys" '
            'style="display:block">%s %d %s</span></span><span class="sub '
            'sys" style="text-align:right">%s</span><input type="number" '
            'min="0" name="c%d" value="%s" inputmode="numeric" aria-label='
            '"%s"></label>' % (
                "" if r["counted"] is None else (
                    " done" if r["counted"] == r["stock"] else " diff"),
                esc(r["name"]), esc(_("system:")), r["stock"],
                esc(r["unit"]), esc("" if r["counted"] is None else (
                    "%+d" % (r["counted"] - r["stock"]))), r["item_id"],
                "" if r["counted"] is None else r["counted"], esc(r["name"]))
            for r in groups[key])
        secs.append('<details class="st-sec" open><summary>%s <span class='
                    '"sub">%s</span></summary>%s</details>' % (
                        esc(key), esc(_("%d items") % len(groups[key])),
                        lines))
    done = sum(1 for r in rows if r["counted"] is not None)
    pct = int(done * 100 / len(rows)) if rows else 0
    form = ('<style>%s</style><div class="st-progress"><i style="width:%d%%">'
            '</i></div>'
            '<form method="post" action="/supplies/count/save">%s<input '
            'type="hidden" name="id" value="%d"><input type="hidden" name='
            '"back" value="%s">%s<div class="st-tools"><button class="btn '
            'navy" type="submit">%s</button><span class="sp"></span>%s</div>'
            '</form>' % (stockui.CSS, pct, csrf_field(acc), c["id"],
                         esc(action_back),
                         "".join(secs), esc(_("Save")), post_button(
                             acc, "/supplies/count/close", {
                                 "id": c["id"], "back": action_back},
                             _("Close the count and book the differences"),
                             "btn gold")))
    return (c, done, len(rows)), form


def page_count(req):
    info, form = _count_form(req, "/supplies/count")
    sub = _("Type what is really on the shelf; blank = not counted. "
            "Closing books every difference.")
    title = _("Stock count")
    if info:
        sub = _("%d of %d items counted.") % (info[1], info[2]) + " " + sub
    return req.page(title, stockui.strip(req, "/supplies/count") +
                    '<div class="st-h"><span class="sub">%s</span></div>%s'
                    % (esc(sub), form), active="/supplies/count")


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
    open_cards, done = [], []
    for r in rows:
        what = (r["item"] or "") + ((" × %d" % r["qty"]) if r["qty"] else "")
        if r["status"] == "open":
            acts = ""
            if _can(acc, "supplies.stock"):
                if r["item_id"] and r["qty"]:
                    acts += post_button(acc, "/supplies/requests/done", {
                        "id": r["id"], "issue": "1"},
                        _("Done, take from stock"), "btn small navy")
                acts += post_button(acc, "/supplies/requests/done",
                                    {"id": r["id"]}, _("Done"), "btn small")
            open_cards.append(
                '<article class="st-card open"><h4>%s</h4>%s<div class="st-'
                'meta"><span>%s</span><span>%s</span><span>%s</span></div>'
                '<div class="st-foot">%s</div></article>' % (
                    esc(what or r["text"]),
                    '<div>%s</div>' % esc(r["text"]) if what and r["text"]
                    else "", esc(r["place"] or "—"), esc(r["who"]),
                    esc(_when(req, r["created_at"])), acts))
        elif len(done) < 30:
            done.append(
                '<div class="st-li">%s<div class="grow"><b>%s</b><span class='
                '"sub" style="display:block">%s · %s</span></div><span class='
                '"sub">%s</span></div>' % (
                    pill(_("Done"), "green"), esc(what or r["text"]),
                    esc(r["place"] or "—"), esc(r["who"]),
                    esc(_when(req, r["created_at"]))))
    body = (stockui.strip(req, "/supplies/requests") +
            '<div class="st-h"><h3>%s · %d</h3><span class="sub">%s</span>'
            '</div>' % (esc(_("Open")), len(open_cards), esc(_(
                "Housekeepers and supervisors press \"Running low\" in "
                "their app; you get a notification."))) +
            ('<div class="st-cards">%s</div>' % "".join(open_cards)
             if open_cards else card('<div class="empty-note">%s</div>' %
                                     esc(_("No requests from the floors.")))) +
            ('<details class="st-fold"><summary>%s</summary><div class="st-'
             'list">%s</div></details>' % (esc(_("Done recently")),
                                          "".join(done)) if done else ""))
    return req.page(_("Floor requests"), body, active="/supplies/requests")


def act_request_done(req):
    stock.finish_request(req.conn, req.account, req.f("id"),
                         req.f("issue") == "1")
    raise Redirect(_back(req, "/supplies/requests"), ("ok", _("Saved.")))


# --------------------------------------------------------------- suppliers

def page_suppliers(req):
    acc, conn = req.account, req.conn
    rows = stock.suppliers(conn, acc)
    cards = []
    for sup in rows:
        n = conn.execute("SELECT COUNT(*) FROM supply_items WHERE "
                         "supplier_id=?", (sup["id"],)).fetchone()[0]
        contact = "".join(x for x in (
            '<span>%s</span>' % esc(sup["contact"]) if sup["contact"]
            else "",
            '<a href="tel:%s">☎ %s</a>' % (esc(sup["phone"]),
                                           esc(sup["phone"]))
            if sup["phone"] else "",
            '<a href="mailto:%s">✉ %s</a>' % (esc(sup["email"]),
                                              esc(sup["email"]))
            if sup["email"] else ""))
        cards.append('<article class="st-card ok"><div class="st-h"><h4>%s'
                     '</h4><span class="sub">%s</span></div><div class="st-'
                     'meta">%s</div></article>' % (
                         esc(sup["name"]), esc(_("%d items") % n),
                         contact or esc(_("No contact details yet."))))
    body = (stockui.strip(req, "/supplies/suppliers") +
            '<div class="st-h"><span class="sub">%s</span></div>' % esc(_(
                "Give each item its supplier on the item's page (click its "
                "name in Stock).")) +
            ('<div class="st-cards">%s</div>' % "".join(cards) if cards
             else card('<div class="empty-note">%s</div>' % esc(
                 _("No suppliers yet.")))))
    if _can(acc, "supplies.manage"):
        body += (
            '<details class="st-fold"><summary>%s</summary><form method="'
            'post" action="/supplies/suppliers" class="grid grid-2">%s%s%s%s'
            '%s<div><button class="btn gold" type="submit">%s</button></div>'
            '</form></details>' % (
                esc(_("New supplier")), csrf_field(acc),
                field(_("Name"), '<input name="name" required maxlength="120">'),
                field(_("Contact person"), '<input name="contact">'),
                field(_("Phone"), '<input name="phone">'),
                field(_("E-mail"), '<input name="email" type="email">'),
                esc(_("Add supplier"))))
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
