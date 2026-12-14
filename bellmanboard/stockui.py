"""The look shared by the Stock pages (owner, 13.12: "everything is one
long list").  One overview strip on every Stock page -- each number is
a door to its page -- and small building blocks: a level bar, an item
row, a fold.  Server-rendered HTML and CSS only (no script on panel
pages)."""
from . import roles as roles_mod
from . import stock
from .i18n import _
from .web import esc

CSS = (
    ".st-strip{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));"
    "gap:8px;margin:0 0 16px}.st-k{display:flex;flex-direction:column;gap:2px"
    ";padding:10px 12px;border-radius:12px;border:1px solid var(--line);"
    "background:var(--panel);text-decoration:none;color:var(--muted);font-"
    "size:12.5px;transition:transform .1s}.st-k:hover{transform:translateY("
    "-1px)}.st-k b{font-size:21px;color:var(--ink);line-height:1.15}.st-k.on"
    "{outline:2px solid #2f5aa8;outline-offset:1px}.st-k.bad b{color:"
    "var(--red)}.st-k.warn b{color:var(--amber)}.st-k.good b{color:"
    "var(--green)}"
    ".st-sec{background:var(--panel);border:1px solid var(--line);border-"
    "radius:14px;margin-bottom:12px;overflow:hidden}.st-sec>summary{display:"
    "flex;gap:10px;align-items:center;padding:12px 16px;cursor:pointer;list-"
    "style:none;font-weight:700}.st-sec>summary::-webkit-details-marker{"
    "display:none}.st-sec>summary::before{content:'▾';color:var(--muted);"
    "transition:transform .15s}.st-sec:not([open])>summary::before{transform"
    ":rotate(-90deg)}.st-sec>summary .sub{font-weight:500}.st-sec>summary "
    ".st-r{margin-left:auto;display:flex;gap:6px}"
    ".st-row{display:grid;grid-template-columns:minmax(0,2.2fr) minmax(120px,"
    "1.4fr) 120px auto;gap:14px;align-items:center;padding:9px 16px;border-"
    "top:1px solid var(--line-soft)}.st-row:hover{background:var(--line-soft"
    ")}.st-name a{font-weight:600;color:var(--ink);text-decoration:none}.st-"
    "name a:hover{text-decoration:underline}.st-name .sub{display:block;font-"
    "size:12px}.st-qty{font-size:13px;color:var(--muted);text-align:right;"
    "white-space:nowrap}.st-qty b{font-size:15px;color:var(--ink)}.st-act{"
    "display:flex;gap:6px;justify-content:flex-end;align-items:center}"
    ".st-bar{height:8px;border-radius:99px;background:var(--line-soft);"
    "overflow:hidden;position:relative}.st-bar i{display:block;height:100%;"
    "border-radius:99px;background:var(--green)}.st-bar.low i{background:"
    "var(--red)}.st-bar.near i{background:var(--amber)}"
    ".st-tools{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:"
    "0 0 12px}.st-tools .sp{flex:1}.st-tools input[type=radio]{position:"
    "absolute;opacity:0;pointer-events:none}.st-tools label.chip{padding:6px "
    "12px;border-radius:999px;border:1px solid var(--line);font-size:13px;"
    "cursor:pointer;color:var(--muted);background:var(--panel)}.st-tools "
    "label.chip:has(input:checked){background:#2f5aa8;border-color:#2f5aa8;"
    "color:#fff}"
    ".st-page:has(#sf-low:checked) .st-row:not(.low),.st-page:has(#sf-low:"
    "checked) .st-sec:not(.has-low){display:none}"
    ".st-cards{display:grid;grid-template-columns:repeat(auto-fill,minmax("
    "300px,1fr));gap:12px;margin-bottom:14px}.st-card{background:var(--panel"
    ");border:1px solid var(--line);border-left:4px solid var(--line);border-"
    "radius:12px;padding:14px 16px;display:flex;flex-direction:column;gap:8px"
    "}.st-card.open{border-left-color:var(--amber)}.st-card.sent{border-left-"
    "color:var(--blue)}.st-card.ok{border-left-color:var(--green)}.st-card h4"
    "{margin:0;font-size:15.5px;color:var(--ink)}.st-card .st-meta{display:"
    "flex;flex-wrap:wrap;gap:4px 12px;font-size:12.5px;color:var(--muted)}"
    ".st-card .st-foot{display:flex;flex-wrap:wrap;gap:6px;margin-top:auto;"
    "padding-top:4px}.st-chips{display:flex;flex-wrap:wrap;gap:5px}.st-chip{"
    "font-size:12.5px;padding:3px 9px;border-radius:7px;background:var(--"
    "line-soft);color:var(--ink)}.st-chip b{margin-left:4px}"
    ".st-list{background:var(--panel);border:1px solid var(--line);border-"
    "radius:14px;overflow:hidden;margin-bottom:12px}.st-list .st-li{display:"
    "flex;gap:12px;align-items:center;padding:8px 16px;border-top:1px solid "
    "var(--line-soft);font-size:13.5px}.st-list .st-li:first-child{border-"
    "top:0}.st-li .grow{flex:1;min-width:0}.st-li .sub{font-size:12px}"
    ".st-h{display:flex;gap:10px;align-items:baseline;margin:6px 0 10px}"
    ".st-h h3{margin:0;font-size:16px}"
    ".st-fold{background:var(--panel);border:1px solid var(--line);border-"
    "radius:14px;padding:12px 16px;margin-bottom:12px}.st-fold>summary{"
    "cursor:pointer;font-weight:700;list-style:none}.st-fold>summary::-"
    "webkit-details-marker{display:none}.st-fold>summary::before{content:"
    "'▸ ';color:var(--muted)}.st-fold[open]>summary::before{content:'▾ '}"
    ".st-fold[open]>summary{margin-bottom:12px}"
    ".st-progress{height:10px;border-radius:99px;background:var(--line-soft)"
    ";overflow:hidden;margin:6px 0 12px}.st-progress i{display:block;height:"
    "100%;background:#2f5aa8}"
    ".st-count{display:grid;grid-template-columns:minmax(0,1fr) 110px 100px;"
    "gap:12px;align-items:center;padding:8px 16px;border-top:1px solid "
    "var(--line-soft)}.st-count input{width:100%;padding:6px 8px;text-align:"
    "right}.st-count.done{background:var(--green-bg)}.st-count.diff{"
    "background:var(--amber-bg)}"
    "@media (max-width:1100px){.st-strip{grid-template-columns:repeat(3,"
    "minmax(0,1fr))}}"
    "@media (max-width:640px){.st-strip{grid-template-columns:repeat(2,"
    "minmax(0,1fr))}.st-row{grid-template-columns:minmax(0,1fr) auto;gap:"
    "6px 10px}.st-row .st-bar{grid-column:1/-1;grid-row:2}.st-row .st-act{"
    "grid-column:1/-1;justify-content:flex-start}.st-count{grid-template-"
    "columns:minmax(0,1fr) 90px}.st-count .sub.sys{display:none}"
    ".st-cards{grid-template-columns:1fr}}")


def bar(stock_n, par):
    """A level bar: full at par; red under it, amber just above it."""
    par = max(int(par or 0), 0)
    pct = 100 if par == 0 else max(0, min(100, int(stock_n * 100 / par)))
    cls = "low" if stock_n < par else ("near" if stock_n < par * 1.25
                                       else "")
    return '<div class="st-bar %s" title="%d / %d"><i style="width:%d%%">' \
           '</i></div>' % (cls, stock_n, par, pct)


def strip(req, active):
    """The overview on every Stock page: the numbers that matter, each a
    link to its page."""
    acc, conn = req.account, req.conn
    hid = acc["hotel_id"]
    items = conn.execute("SELECT COUNT(*), SUM(stock<par_level) FROM "
                         "supply_items WHERE hotel_id=? AND active=1",
                         (hid,)).fetchone()
    reqs = conn.execute("SELECT COUNT(*) FROM supply_requests WHERE "
                        "hotel_id=? AND status='open'", (hid,)).fetchone()[0]
    orders = conn.execute("SELECT COUNT(*) FROM supply_orders WHERE "
                          "hotel_id=? AND status IN ('draft','sent')",
                          (hid,)).fetchone()[0]
    sups = conn.execute("SELECT COUNT(*) FROM suppliers WHERE hotel_id=?",
                        (hid,)).fetchone()[0]
    count = stock.open_count(conn, acc)
    if count:
        lines = stock.count_lines(conn, acc, count["id"])
        count_txt = "%d/%d" % (sum(1 for r in lines
                                   if r["counted"] is not None), len(lines))
    else:
        count_txt = "—"
    low = items[1] or 0
    tiles = [
        ("/supplies", items[0] or 0, _("items in stock"), "good"),
        ("/supplies/purchase", low, _("below par, to buy"),
         "bad" if low else "good"),
        ("/supplies/requests", reqs, _("floor requests open"),
         "warn" if reqs else "good"),
        ("/supplies/orders", orders, _("orders on the way"), ""),
        ("/supplies/count", count_txt, _("stock count in progress")
         if count else _("no stock count open"),
         "warn" if count else ""),
        ("/supplies/suppliers", sups, _("suppliers"), "")]
    allowed = {"/supplies/count": roles_mod.has_cap(acc, "supplies.stock")}
    return '<style>%s</style><nav class="st-strip">%s</nav>' % (CSS, "".join(
        '<a class="st-k %s%s" href="%s"><b>%s</b><span>%s</span></a>' % (
            cls, " on" if href == active else "", href, esc(str(n)),
            esc(label)) for href, n, label, cls in tiles
        if allowed.get(href, True)))
