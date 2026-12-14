"""What needs a manager now (owner, 13.12): the first thing on the GM's
home, red first, then yellow -- instead of a grid of tiles half of
which say 0.  Each line is one sentence and one place to go.  Only what
the account may open is listed; nothing here changes anything."""
from . import clock, guestreq, remarks, services
from . import roles as roles_mod
from .i18n import _

RED, YELLOW = "red", "yellow"


def _can(acc, cap):
    return roles_mod.has_cap(acc, cap)


def items(conn, acc, phone=False):
    """[(level, text, href)] for the account's hotel, most urgent first."""
    if not acc.get("hotel_id"):
        return []
    hid, day = acc["hotel_id"], services.today(conn, acc)
    out = []
    if _can(acc, "rooms.view"):
        hotel = conn.execute("SELECT checkin_time FROM hotels WHERE id=?",
                             (hid,)).fetchone()
        local = clock.hotel_now(conn, hid).strftime("%H:%M")
        late = conn.execute(
            "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND date=? AND "
            "status IN ('pending','in_progress') AND (urgent=1 OR "
            "(kind IN ('arrival','checkout') AND ?>=?))",
            (hid, day, local, hotel["checkin_time"] if hotel else "15:00")
        ).fetchone()[0]
        if late:
            out.append((RED, _("%d rooms for arriving guests are not ready")
                        % late, "/m/rooms" if phone else "/rooms"))
    if _can(acc, "timesheets.edit") or _can(acc, "inspections.perform"):
        # the live housekeeping warnings (a long pause, a late room)
        from . import hk
        live = hk.manager_alerts(conn, hid)
        if _can(acc, "payroll.view"):
            live = hk.location_alerts(conn, hid) + live
        out += [(RED if lvl == "red" else YELLOW, text, href)
                for lvl, text, href in live]
    if _can(acc, "tickets.view"):
        n = conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE hotel_id=? AND status<>"
            "'closed' AND deleted_at='' AND (urgency='urgent' OR triage IN "
            "('urgent','ooo'))", (hid,)).fetchone()[0]
        if n:
            out.append((RED, _("%d urgent repairs open") % n,
                        "/m/tickets" if phone else "/tickets"))
    if _can(acc, "guest_requests.view"):
        n = sum(1 for g in conn.execute(
            "SELECT status, due_at FROM guest_requests WHERE hotel_id=? AND "
            "status<>'done' AND deleted_at=''", (hid,)) if
            guestreq.is_overdue(g))
        if n:
            out.append((RED, _("%d guest requests are late") % n,
                        "/m/requests" if phone else "/guest-requests"))
    if _can(acc, "inspections.view") or _can(acc, "inspections.perform"):
        n = conn.execute(
            "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND date=? AND "
            "status='awaiting_check'", (hid, day)).fetchone()[0]
        if n:
            out.append((YELLOW, _("%d rooms wait for a check") % n,
                        "/inspect" if phone else "/room-inspections"))
    n = remarks.open_count(conn, acc)
    if n:
        out.append((YELLOW, _("%d photo remarks open for you") % n,
                    "/m/remarks" if phone else "/remarks"))
    if _can(acc, "supplies.view"):
        from . import stock
        n = len(stock.purchase_list(conn, acc))
        if n:
            out.append((YELLOW, _("%d stock items below the minimum") % n,
                        "/m/stock" if phone else "/supplies/purchase"))
    if _can(acc, "rooms.view") and \
            clock.hotel_now(conn, hid).hour >= 14:
        n = conn.execute(
            "SELECT COUNT(*) FROM day_rooms WHERE hotel_id=? AND date=? AND "
            "dnd=1 AND status='pending'", (hid, day)).fetchone()[0]
        if n:
            out.append((YELLOW, _("%d Do Not Disturb rooms still closed")
                        % n, "/m/rooms" if phone else "/rooms"))
    out.sort(key=lambda x: x[0] != RED)       # red first, order kept
    return out


def html(conn, acc, phone=False, esc=None):
    """The block for a home page, or '' when everything is calm (then a
    single quiet line says so)."""
    from .web import esc as _esc
    esc = esc or _esc
    rows = items(conn, acc, phone)
    if not rows:
        return ('<div class="attn-box calm"><span class="attn-dot green">'
                '</span>%s</div>' % esc(_("All calm: nothing needs you "
                                          "right now.")))
    # folded by default to one line with the counts; open on a click
    # (owner, 13.12: the open list took the whole screen).  Six lines at
    # most inside, the rest one tap away.
    red = sum(1 for r in rows if r[0] == RED)
    yellow = len(rows) - red
    more = len(rows) - 6
    shown = rows[:6] if more > 0 else rows
    tail = ('<a class="attn-row" href="/alerts"><span class="attn-dot '
            'yellow"></span><span>%s</span><span class="attn-go">›</span></a>'
            % esc(_("%d more") % more)) if more > 0 else ""
    counts = "".join(
        '<span class="attn-count %s">%s</span>' % (lvl, esc(text))
        for lvl, text in ((RED, _("%d urgent") % red),
                          (YELLOW, _("%d to look at") % yellow)) if
        (red if lvl == RED else yellow))
    return ('<details class="attn-box attn-fold"><summary><span class='
            '"attn-dot %s"></span><span class="attn-title">%s</span>%s'
            '<span class="attn-chev">▾</span></summary>%s%s</details>'
            % (RED if red else YELLOW, esc(_("Needs attention now")),
               counts, "".join(
                   '<a class="attn-row %s" href="%s"%s><span class="attn-dot '
                   '%s"></span><span>%s</span><span class="attn-go">›</span>'
                   '</a>' % (lvl, esc(href), ' target="_blank" rel="noopener"'
                             if href.startswith("https://") else "", lvl,
                             esc(text)) for lvl, text, href in shown), tail))


CSS = (
    ".attn-box{background:var(--panel,#fff);border:1px solid #dbe1ec;"
    "border-radius:14px;padding:6px 0;margin:0 0 12px}"
    ".attn-box.calm{display:flex;align-items:center;gap:10px;padding:12px "
    "16px;color:#3f5f4a;font-weight:600}"
    ".attn-title{font-size:12px;font-weight:700;letter-spacing:.06em;"
    "text-transform:uppercase;color:#5d6d88;padding:8px 16px 4px}"
    ".attn-row{display:flex;align-items:center;gap:10px;padding:11px 16px;"
    "text-decoration:none;color:inherit;font-weight:600;border-top:1px "
    "solid #eef1f6}.attn-row:first-of-type{border-top:0}"
    ".attn-row.red{color:#8f2a23}.attn-go{margin-left:auto;color:#66758e;"
    "font-size:20px}.attn-dot{flex:0 0 10px;height:10px;border-radius:50%}"
    ".attn-dot.red{background:#c0392b}.attn-dot.yellow{background:#d49b1a}"
    ".attn-dot.green{background:#177a45}"
    ".attn-fold>summary{display:flex;align-items:center;gap:10px;padding:"
    "10px 16px;cursor:pointer;list-style:none}"
    ".attn-fold>summary::-webkit-details-marker{display:none}"
    ".attn-fold>summary .attn-title{padding:0;margin-right:4px}"
    ".attn-count{font-size:12.5px;font-weight:700;padding:2px 9px;"
    "white-space:nowrap;"
    "border-radius:999px}.attn-count.red{background:#f9e9e7;color:#a8322a}"
    ".attn-count.yellow{background:#f8efdb;color:#7a5406}"
    ".attn-chev{margin-left:auto;color:#66758e;transition:transform .15s}"
    ".attn-fold[open] .attn-chev{transform:rotate(180deg)}"
    ".attn-fold[open]>summary{border-bottom:1px solid #eef1f6}"
    "@media (prefers-color-scheme: dark){.attn-row,.attn-fold[open]>summary"
    "{border-color:#253045 !important}.attn-count.red{background:#3a1d1b;"
    "color:#ff9b90}.attn-count.yellow{background:#3a2f16;color:#f0c060}}")
