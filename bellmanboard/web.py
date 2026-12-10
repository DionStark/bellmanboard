"""HTTP core: routing with a capability on EVERY route, sessions, CSRF,
security headers, request limits, error handling, and the page frame in
the approved desktop etalon's markup and stylesheet.

Rules enforced here (the service layer re-checks everything again):
- Every route declares the capability it needs.  A path that is not in
  the table answers 404; a route a role does not hold answers 403.
- Every POST carries the per-session CSRF token and, when the browser
  sends Origin, the origin must be this site.
- Responses carry CSP, X-Frame-Options DENY, nosniff, Referrer-Policy,
  no-store caching, and HSTS when cookies are Secure.
- Bodies are size-limited; unexpected errors give a neutral page with a
  request ID and are recorded for the Operator (no secrets stored).
"""
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import imagemeta
from . import auth, clock, db, i18n, opsconsole, roles as roles_mod
from . import services
from .i18n import _

ASSETS_DIR = os.path.join(os.path.dirname(__file__), "assets")
SESSION_COOKIE = "bb_session"
CHALLENGE_COOKIE = "bb_challenge"
MAX_FORM = 1024 * 1024
MAX_UPLOAD = 25 * 1024 * 1024

_CSS = None
_ICONS = None
_EXTRA_CSS = """
.pill.gold{background:var(--amber-bg);color:var(--amber)}
.page-back{margin:0 0 14px}

/* The statistics colour system (owner, item 8): green is good, yellow
   asks for attention, red needs action, blue is in progress, violet
   is checks and remarks, grey is breaks and inactive -- the colour
   sits on the value itself, and every employee keeps their own
   colour in the charts. */
.c-good{color:var(--green)}.c-warn{color:var(--amber)}.c-bad{color:var(--red)}
.c-info{color:var(--blue)}.c-violet{color:var(--violet)}.c-grey{color:var(--gray)}
.delta{font-size:12px;font-weight:700;white-space:nowrap}
.attn{border:1px solid #e6cf9c;background:var(--amber-bg);border-radius:10px;padding:10px 14px;margin-top:14px;font-size:14px}
.attn b{color:#7a5406}
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:12.5px;color:var(--muted);margin-top:10px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px}
.daybar{display:flex;height:18px;border-radius:6px;overflow:hidden;background:var(--gray-bg);margin:4px 0 2px}
.daybar>div{min-width:2px;height:100%}
.ptabs{display:flex;gap:6px;flex-wrap:wrap;margin-top:14px}

/* Room tiles in their status colour everywhere (board, floor plan, TV) */
.room.st-ready{background:var(--green-bg);border-color:#a9d6bb}
.room.st-toclean{background:var(--amber-bg);border-color:#e6cf9c}
.room.st-cleaning{background:var(--blue-bg);border-color:#b3c6e8}
.room.st-stayover{background:var(--violet-bg);border-color:#cdbfea}
.room.st-dnd{background:var(--gray-bg);border-color:#c9d1de}
.room.st-oos{background:var(--red-bg);border-color:#e6b8b3}
.room.st-ready .rn{color:var(--green)}.room.st-toclean .rn{color:#7a5406}
.room.st-cleaning .rn{color:var(--blue)}.room.st-stayover .rn{color:var(--violet)}
.room.st-dnd .rn{color:var(--gray)}.room.st-oos .rn{color:var(--red)}
.room .rt,.room .rb{color:#4d5c75}
.tv .room.st-ready,.tv-body .room.st-ready{background:#177a45;border-color:#2b9a5c}
.tv .room.st-toclean,.tv-body .room.st-toclean{background:#9a6a08;border-color:#b98c2e}
.tv .room.st-cleaning,.tv-body .room.st-cleaning{background:#2f5aa8;border-color:#5079c4}
.tv .room.st-stayover,.tv-body .room.st-stayover{background:#64449b;border-color:#8366b8}
.tv .room.st-dnd,.tv-body .room.st-dnd{background:#4d5c75;border-color:#6b7b95}
.tv .room.st-oos,.tv-body .room.st-oos{background:#a8322a;border-color:#c4554c}
.tv .room .rn,.tv-body .room .rn,.tv .room .rs,.tv-body .room .rs{color:#fff !important}
.tv .room .rb,.tv-body .room .rb{color:rgba(255,255,255,.8)}

/* Server-rendered additions: forms instead of JS buttons, same look. */
form.inline{display:inline}
.seg form{display:contents}
a.nav-item,a.btn,.mobile-nav a{text-decoration:none}
.swatch{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px;vertical-align:-1px}
.room{font:inherit;color:inherit;text-align:center}
a.room{text-decoration:none;display:block}
a.room:hover{outline:2px solid var(--navy-2,#2f5aa8)}
.room .rt{font-size:11px;color:var(--muted);margin-top:2px}
.room .rx{display:flex;gap:4px;justify-content:center;margin-top:4px;flex-wrap:wrap}
.table-wrap{overflow-x:auto}
.flash.err{background:var(--red-bg);color:var(--red);border:1px solid #e3c4c1}
.flash.ok{background:var(--green-bg);color:var(--green);border:1px solid #bfdcc9}
.flash{border-radius:8px;padding:10px 14px;margin-bottom:14px;font-size:13.5px;font-weight:600}
.help{color:var(--muted);font-size:12.5px;margin-top:4px}
.stack > * + *{margin-top:10px}
.lvl-ok{color:var(--green)}.lvl-warn{color:var(--amber)}.lvl-bad{color:var(--red)}
pre.trace{white-space:pre-wrap;font-size:12px;background:#f7f9fc;border:1px solid var(--line);border-radius:8px;padding:12px;max-height:420px;overflow:auto}
.photo-grid img{width:100%;border-radius:8px;display:block}
.bar-row{display:flex;align-items:center;gap:10px;margin:6px 0}
.bar-row .nm{width:150px;font-weight:600;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.bar-row .tr{flex:1;background:var(--gray-bg);border-radius:6px;height:16px;overflow:hidden}
.bar-row .fl{height:100%;border-radius:6px;background:linear-gradient(180deg,rgba(255,255,255,.35),rgba(0,0,0,.08)),var(--c,#2f5aa8)}
.bar-row .vl{width:90px;text-align:right;font-size:12.5px;color:var(--muted);font-variant-numeric:tabular-nums}
.fp-grid{display:grid;gap:8px;grid-template-columns:repeat(auto-fill,minmax(86px,1fr))}
.tv-body{background:#0d2149;min-height:100vh;padding:24px;color:#fff}
.tv-body .room{background:#fff}
a.brand{text-decoration:none;color:inherit}
.mob-only{display:none}
.bell .count{background:var(--red);color:#fff;border-radius:999px;padding:0 7px;font-size:12px}
details.more{display:inline-block}
details.more>summary{list-style:none;cursor:pointer;display:inline-flex;align-items:center;gap:4px}
details.more>summary::-webkit-details-marker{display:none}
details.more[open]>.more-body{display:flex}
.more-body{display:none;flex-wrap:wrap;gap:6px;margin-top:8px;padding:10px;border:1px solid var(--line);border-radius:10px;background:#f8fafd}
.more-body label{font-size:12px;color:var(--muted);font-weight:600;width:100%}
.mobile-nav{display:none}
/* Phone (owner, 09.12): nothing scrolls sideways; one slim top bar
   (logo = home, hotel name, bell, initial = account); sections in a
   bottom bar; every table becomes a list of cards. */
@media (max-width:860px){
html,body{overflow-x:hidden;max-width:100%;height:auto !important}
.topbar .brand{order:0}.topbar .hotel-chip{order:1}.topbar .bell{order:2}.topbar .me-link{order:3}
.q-row{flex-wrap:wrap;padding:12px !important;gap:8px !important}
.q-row .q-main{flex:1 1 100% !important}
.q-actions{flex:1 1 100% !important;justify-content:flex-start}
form.inline{display:inline-flex;flex-wrap:wrap;gap:6px;align-items:center;max-width:100%}
.seg{flex-wrap:wrap}
.main [style*="display:flex"],.main [style*="display: flex"],.main [style*="inline-flex"]{flex-wrap:wrap !important;max-width:100%}
.app{height:auto;min-height:100vh;overflow:visible}
.shell{display:block}
.sidebar{display:none !important}
.main{padding:14px 12px 96px !important;overflow:visible;min-width:0;max-width:100vw}
.desk-only,.date-chip,.topbar .person,.brand-text{display:none !important}
.mob-only{display:inline-flex}
.topbar{position:sticky;top:0;flex-wrap:nowrap !important;height:56px !important;padding:0 12px !important;gap:10px !important}
.topbar .hotel-chip{border:0;background:none;padding:0;font-size:15px;min-width:0;overflow:hidden;text-overflow:ellipsis;flex:1 1 auto;justify-content:flex-start}
.topbar .hotel-chip .dot{display:none}
.topbar .spacer{display:none}
.topbar .btn.bell{border:0;padding:6px;background:none;gap:4px}
.me-link{width:36px;height:36px;border-radius:50%;background:var(--navy-2,#2f5aa8);color:#fff;align-items:center;justify-content:center;font-weight:700;text-decoration:none;flex:none}
.mobile-nav{display:flex !important;position:fixed;left:0;right:0;bottom:0;z-index:40;background:var(--panel,#fff);border-top:1px solid var(--line);padding:6px 4px calc(6px + env(safe-area-inset-bottom));justify-content:space-around;gap:0;overflow:hidden}
.mobile-nav a{flex:1 1 0;min-width:0;display:flex;flex-direction:column;align-items:center;gap:2px;font-size:11px;font-weight:600;color:var(--muted);text-decoration:none;padding:4px 2px;border:0;border-radius:8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mobile-nav a svg{width:22px;height:22px}
.mobile-nav a.active{color:var(--navy);background:#e9eef7}
.view-head{gap:8px !important;margin-bottom:12px !important}
.view-head h1{font-size:21px !important}
.view-head>div:last-child{display:flex;flex-wrap:wrap;gap:6px}
.subtabs{gap:6px !important;margin:0 0 12px !important}
.subtabs a:not(.btn){border:1px solid var(--line);background:#fff}
.subtabs .spacer{display:none}
.grid,.grid-2,.grid-3,.grid-4,.grid-6,.tile-grid,.compare-hero{grid-template-columns:repeat(2,minmax(0,1fr)) !important;gap:10px !important}
.grid-2,.grid-3{grid-template-columns:minmax(0,1fr) !important}
.card,.card-pad{min-width:0;max-width:100%}
.card-pad{padding:14px !important}
img,svg,canvas,video{max-width:100%}
input,select,textarea{max-width:100%}
form{max-width:100%}
.table-wrap{overflow:visible !important}
table:not(.keep-table),table:not(.keep-table)>tbody,table:not(.keep-table)>tbody>tr,table:not(.keep-table)>tbody>tr>td{display:block;width:100%}
table:not(.keep-table)>thead{display:none}
table:not(.keep-table)>tbody>tr{border:1px solid var(--line);border-radius:12px;padding:10px 12px;margin:0 0 10px;background:var(--panel,#fff)}
table:not(.keep-table)>tbody>tr>td{border:0 !important;padding:3px 0 !important;display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;min-width:0;overflow-wrap:anywhere}
table:not(.keep-table)>tbody>tr>td:empty{display:none}
table:not(.keep-table)>tbody>tr>td[data-label]::before{content:attr(data-label);flex:0 0 100%;font-size:11px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:var(--faint,#8a94a6)}
table:not(.keep-table)>tbody>tr>td:first-child{font-weight:700;font-size:16px}
table:not(.keep-table)>tbody>tr>td:first-child::before{display:none}
table:not(.keep-table) form.inline{display:inline-flex;flex-wrap:wrap;gap:6px;align-items:center}
.room-grid{grid-template-columns:repeat(auto-fill,minmax(76px,1fr)) !important}
table.compact>tbody>tr{display:flex !important;flex-wrap:wrap;gap:6px 10px;align-items:center}
table.compact>tbody>tr>td{width:auto !important;display:inline-flex !important}
table.compact>tbody>tr>td::before{display:none !important}
table.compact>tbody>tr>td:nth-child(3){color:var(--muted);font-size:13px}
table.compact>tbody>tr>td:nth-child(4),table.compact>tbody>tr>td:nth-child(5){width:100% !important}
.flash{overflow-wrap:anywhere}
pre{white-space:pre-wrap;overflow-wrap:anywhere}
}
@media (max-width:640px){
.login-card input,.login-card button{min-height:50px;font-size:17px}
.login-card{margin:0 !important;border:0;box-shadow:none;max-width:none !important}
}
"""


_BELL = ('<svg width="20" height="20" viewBox="0 0 24 24" fill="none" '
         'stroke="currentColor" stroke-width="2" stroke-linecap="round" '
         'stroke-linejoin="round"><path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4z"/>'
         '<path d="M10 20a2 2 0 0 0 4 0"/></svg>')


def css():
    global _CSS
    if _CSS is None:
        with open(os.path.join(ASSETS_DIR, "panel.css"),
                  encoding="utf-8") as fh:
            _CSS = fh.read() + _EXTRA_CSS
    return _CSS


def icon(key):
    global _ICONS
    if _ICONS is None:
        with open(os.path.join(ASSETS_DIR, "icons.json"),
                  encoding="utf-8") as fh:
            _ICONS = json.load(fh)
    return _ICONS.get(key, "")


def esc(value):
    return html.escape("" if value is None else str(value), quote=True)


# ------------------------------------------------------------- navigation

# (path, label, capability, etalon icon key, section)
NAV = [
    ("/rooms", "Rooms", "rooms.view", "fom-rooms", "Operations"),
    ("/day", "Day", "day.manage", "fom-today", "Operations"),
    ("/plans", "Plans", "rooms.assign", "fom-today", "Operations"),
    ("/hk-setup", "Housekeeping", "laundry.manage", "fom-handover",
     "Operations"),
    ("/inspect", "Room checks (phone)", "inspections.perform",
     "fom-handover", "Operations"),
    ("/fix", "Repairs (phone)", "tickets.work", "fom-handover",
     "Operations"),
    ("/floorplan", "Floor plan", "floorplan.view", "gm-overview",
     "Operations"),
    ("/tickets", "Repair tickets", "tickets.view", "fom-maintenance",
     "Operations"),
    ("/guest-requests", "Guest requests", "guest_requests.view",
     "fom-today", "Operations"),
    ("/room-inspections", "Room Inspections", "inspections.view",
     "fom-evidence", "Operations"),
    ("/photos", "Photos", "photos.view", "fom-evidence", "Operations"),
    ("/night-audit", "Night audit", "nightaudit.view", "fom-today",
     "Operations"),
    ("/remarks", "Photo remarks", "remarks.send", "fom-evidence",
     "Operations"),
    ("/handover", "Handover", "handover.view", "fom-handover",
     "Operations"),
    ("/day-log", "Day log", "daylog.view", "gm-reports", "Operations"),
    ("/alerts", "Alerts", "alerts.view", "owner-system", "Operations"),
    ("/supplies", "Supplies", "supplies.view", "owner-defs", "Operations"),
    ("/supplies/purchase", "Purchase list", "supplies.view", "owner-defs",
     "Operations"),
    ("/supplies/orders", "Orders", "supplies.view", "owner-defs",
     "Operations"),
    ("/supplies/count", "Stock count", "supplies.stock", "owner-defs",
     "Operations"),
    ("/supplies/requests", "Floor requests", "supplies.view", "owner-defs",
     "Operations"),
    ("/supplies/suppliers", "Suppliers", "supplies.view", "owner-defs",
     "Operations"),
    ("/maintenance-plan", "Planned maintenance", "pm.view",
     "fom-maintenance", "Operations"),
    ("/incidents", "Incidents", "incidents.view", "owner-system",
     "Operations"),
    ("/rounds", "Rounds", "rounds.view", "fom-today", "Operations"),
    ("/lost-found", "Lost & found", "lostfound.view", "owner-defs",
     "Operations"),
    ("/announcements", "Announcements", "announcements.view",
     "fom-handover", "Operations"),
    ("/reports", "Reports", "reports.archive", "gm-reports",
     "Management"),
    ("/stats", "Statistics", "stats.view", "gm-analytics", "Management"),
    ("/stats/housekeepers", "Housekeepers", "stats.person", "gm-analytics",
     "Management"),
    ("/stats/ops", "Operations", "stats.view", "gm-analytics",
     "Management"),
    ("/history", "History", "history.view", "gm-reports", "Management"),
    ("/staff", "Staff", "staff.view", "gm-people", "Management"),
    ("/staffing", "Staffing", "staffing.approve", "gm-people",
     "Management"),
    ("/training", "Training", "training.manage", "gm-people", "Management"),
    ("/timesheets", "Timesheets", "timesheets.edit", "gm-people",
     "Management"),
    ("/payroll", "Timesheet & payroll", "payroll.view", "gm-people",
     "Management"),
    ("/settings", "Settings", "settings.view", "gm-settings", "Management"),
    ("/settings", "Settings", "standards.manage", "gm-settings",
     "Management"),
    ("/admin/hotels", "Our hotels", "hotels.manage", "owner-hotels",
     "Platform"),
    ("/admin/connect", "Connect a hotel", "hotels.manage", "owner-hotels",
     "Platform"),
    ("/admin/operators", "Operators", "hotels.manage", "gm-people",
     "Platform"),
    ("/operator", "System", "platform.tech", "owner-system", "Platform"),
    ("/operator/errors", "Errors", "platform.tech", "owner-defs",
     "Platform"),
    ("/operator/hotels", "Hotels", "platform.view_hotels", "owner-hotels",
     "Platform"),
    ("/operator/audit", "Service journal", "platform.tech", "gm-reports",
     "Platform"),
    ("/operator/hotel-checks", "Hotel checks", "platform.tech",
     "owner-system", "Platform"),
    ("/profile", "Profile", "AUTH", "gm-settings", "Account"),
]


def nav_items(account):
    seen, out = set(), []
    for path, label, cap, ico, section in NAV:
        if path in seen:
            continue
        if cap == "AUTH" or roles_mod.has_cap(account, cap):
            seen.add(path)
            out.append((path, label, ico, section))
    return out


# The sidebar shows these sections only; the pages of a section are tabs
# at the top of the page (owner decision 08.12: forty menu lines were too
# many). A path missing here still opens, it just has no menu line.
NAV_GROUPS = [
    ("Today", "fom-today", ["/day", "/plans", "/alerts", "/handover",
                            "/night-audit", "/remarks",
                            "/day-log", "/announcements",
                            "/guest-requests"]),
    ("Rooms", "fom-rooms", ["/rooms", "/floorplan", "/hk-setup",
                            "/lost-found"]),
    # owner, 09.12: housekeepers' photos must be easy to find
    ("Photos", "fom-evidence", ["/photos", "/room-inspections"]),
    ("Repairs", "fom-maintenance", ["/tickets", "/maintenance-plan",
                                    "/incidents", "/rounds"]),
    ("Stock", "owner-defs", ["/supplies", "/supplies/requests",
                             "/supplies/purchase", "/supplies/orders",
                             "/supplies/count", "/supplies/suppliers",
                             "/room-stock"]),
    ("People", "gm-people", ["/staff", "/staffing", "/training",
                             "/timesheets", "/payroll"]),
    ("Reports", "gm-analytics", ["/stats", "/stats/housekeepers",
                                 "/stats/ops", "/reports", "/history"]),
    ("Settings", "gm-settings", ["/settings"]),
    ("Chain", "owner-hotels", ["/admin/hotels", "/admin/connect",
                               "/admin/operators"]),
    ("System", "owner-system", ["/operator", "/operator/hotel-checks",
                                "/operator/hotels", "/operator/errors",
                                "/operator/audit"]),
    ("Profile", "gm-settings", ["/profile"]),
]
def nav_groups(account):
    """[(label, icon, first path, [(path, label), ...])] the account may
    open, in menu order; a section with no allowed page is left out."""
    allowed = {path: label for path, label, _ico, _s in nav_items(account)}
    out = []
    for label, ico, paths in NAV_GROUPS:
        pages = [(p, allowed[p]) for p in paths if p in allowed]
        if pages:
            out.append((label, ico, pages[0][0], pages))
    return out


def _owns(page, path):
    return path == page or path.startswith(page.rstrip("/") + "/")


def current_group(groups, path):
    """The section and page the path belongs to (longest match wins)."""
    best = (None, None, -1)
    for group in groups:
        for page, _label in group[3]:
            if _owns(page, path) and len(page) > best[2]:
                best = (group, page, len(page))
    return best[0], best[1]


def section_tabs(account, groups, group, page):
    if group is None:
        return ""
    tabs = []
    if len(group[3]) > 1:
        for path, label in group[3]:
            tabs.append('<a class="%s" href="%s">%s</a>' % (
                "on" if path == page else "", path, esc(_(label))))
    if not tabs:
        return ""
    return ('<nav class="subtabs" aria-label="%s">%s</nav>'
            % (esc(_(group[0])), "".join(tabs)))


# Files of the phone app, served without signing in.
STATIC_FILES = {
    "/assets/tv.js": ("tv.js", "application/javascript; charset=utf-8",
                      {}),
    "/assets/app.js": ("app.js", "application/javascript; charset=utf-8",
                       {}),
    "/assets/push.js": ("push.js", "application/javascript; charset=utf-8",
                        {}),
    "/sw.js": ("sw.js", "application/javascript; charset=utf-8", {}),
    "/hk/manifest.webmanifest": ("manifest.webmanifest",
                                 "application/manifest+json", {}),
    "/assets/icon-192.png": ("icon-192.png", "image/png", {}),
    "/assets/icon-512.png": ("icon-512.png", "image/png", {}),
    "/assets/apple-touch-icon.png": ("apple-touch-icon.png", "image/png",
                                     {}),
}


MOBILE_UA = re.compile(r"iPhone|iPod|Android.*Mobile|Mobile.*Firefox|"
                       r"Windows Phone", re.I)


def is_phone(user_agent):
    return bool(MOBILE_UA.search(user_agent or ""))


def home_for(account, phone=False):
    """Where an account lands after signing in.  On a phone everybody
    except a housekeeper lands on the card grid (/m) -- Maintenance
    too (owner, 10.12: "the main grid, sign-in goes there as well");
    his Repairs card still opens his working app.  On a desktop
    Maintenance keeps /fix and a housekeeper keeps /hk.  The Night
    Auditor's main page is his checklist itself (owner, 10.12): the
    phone checklist on a phone, the panel checklist on a desktop,
    never the grid or Rooms; the rest of his sections stay one tap
    away in the navigation."""
    if account["role"] == "NIGHT_AUDITOR":
        return "/m/audit" if phone else "/night-audit"
    if phone and account["role"] not in roles_mod.NO_PANEL:
        return "/m"
    if account["role"] in roles_mod.NO_PANEL:
        return "/hk"
    if account["role"] == "MAINTENANCE":
        return "/fix"
    if roles_mod.has_cap(account, "hotels.manage"):
        return "/admin/hotels"
    if roles_mod.has_cap(account, "platform.tech"):
        return "/operator"
    if not roles_mod.has_cap(account, "rooms.view") and \
            roles_mod.has_cap(account, "supplies.view"):
        return "/supplies"
    return "/rooms"


def push_card_page(account, path):
    """The one panel page that may carry the asked-once push card and
    its script: this hotel account's own desktop landing, and only
    when that landing is a panel page.  A housekeeper's /hk and a
    technician's /fix are phone shells and carry the card already;
    the platform has no hotel notifications.  The same page opened
    by anybody else (a technician looking at Rooms, a manager
    looking at the night audit) runs no script, as before."""
    return bool(account and account.get("hotel_id")
                and path in ("/rooms", "/supplies", "/night-audit")
                and path == home_for(account))


def back_button(href):
    """The panel's quiet way back, in the panel's ordinary button
    style: an arrow and the word Back."""
    if not href:
        return ""
    return ('<div class="page-back"><a class="btn small back-button" href="%s">'
            '<span aria-hidden="true">←</span> %s</a></div>' % (esc(href), esc(_("Back"))))


def back_target(account, path, query=None):
    """The deterministic parent of a panel page.

    Browser history is deliberately not used: POST redirects, a fresh
    tab and a link from a notification would all make \"previous\" mean
    something different.  A detail goes to its list, a child section to
    its section, and every other non-home page to the account's own
    home.  The wizard is the one query-driven flow, so its step and
    hotel are read here as well.
    """
    if account is None or not path:
        return None
    query = query or {}
    home = home_for(account)
    if path in ("/", "/admin", "/profile/first-password") or path == home:
        return None

    def hotel_id():
        try:
            value = int(query.get("hotel") or 0)
        except (TypeError, ValueError):
            return None
        return value if value > 0 else None

    if path in ("/admin/connect", "/admin/connect/rooms"):
        step = "2" if path.endswith("/rooms") else \
            str(query.get("step") or "1")
        hid = hotel_id()
        previous = {"2": "1", "3": "2", "4": "3", "5": "4",
                    "done": "5"}.get(step)
        if previous and hid:
            return "/admin/connect?step=%s&hotel=%d" % (previous, hid)
        return "/admin/hotels"
    if path in ("/admin/rooms", "/room-stock", "/admin/hotels/delete"):
        hid = hotel_id()
        return "/admin/hotels/%d" % hid if hid else "/admin/hotels"
    if re.fullmatch(r"/rooms/card/\d+", path):
        day = str(query.get("date") or "")
        return "/floorplan?date=" + day if re.fullmatch(
            r"\d{4}-\d{2}-\d{2}", day) else "/floorplan"
    if re.fullmatch(r"/rooms/\d+", path):
        return "/rooms"
    if re.fullmatch(r"/stats/person/\d+", path):
        return "/stats/housekeepers"
    if re.fullmatch(r"/stats/tech/\d+", path):
        return "/stats/maintenance"
    if re.fullmatch(r"/operator/error/\d+", path):
        return "/operator/errors"
    if re.fullmatch(r"/operator/hotel/\d+", path):
        return "/operator/hotels"
    if re.fullmatch(r"/operator/hotel-checks/\d+", path):
        return "/operator/hotel-checks"
    if re.fullmatch(r"/admin/hotels/\d+", path):
        return "/admin/hotels"
    for prefix, parent in (("/stats/", "/stats"),
                           ("/supplies/", "/supplies"),
                           ("/reports/", "/reports"),
                           ("/operator/", "/operator"),
                           ("/admin/", "/admin/hotels")):
        if path.startswith(prefix):
            return parent
    parents = {
        "/floorplan": "/rooms",
        "/hk-setup": "/rooms",
        "/room-inspections": "/photos",
        "/maintenance-plan": "/tickets",
        "/incidents": "/tickets",
        "/rounds": "/tickets",
        "/staffing": "/staff",
        "/training": "/staff",
        "/timesheets": "/staff",
        "/payroll": "/staff",
    }
    target = parents.get(path, home)
    # A section parent is only useful when this account may open it;
    # otherwise the account's own home is always a safe landing place.
    nav_paths = {p for p, _label, _cap, _ico, _section in NAV}
    allowed = {p for p, _label, _ico, _section in nav_items(account)}
    return target if target not in nav_paths or target in allowed else home


# ------------------------------------------------------------------ frame

def layout(account, title, body, active="", subtitle="", flash=None,
           head_actions="", back="auto"):
    lang = i18n.get_lang()
    links, mobile = [], []
    groups = nav_groups(account) if account else []
    group, page = current_group(groups, active or "")
    for n, (label, ico, first, _pages) in enumerate(groups):
        on = group is not None and group[0] == label
        links.append('<a class="%s" href="%s">%s<span>%s</span></a>'
                     % ("nav-item active" if on else "nav-item", first,
                        icon(ico), esc(_(label))))
        if n < 4:
            mobile.append('<a class="%s" href="%s">%s<span>%s</span></a>' % (
                "active" if on else "", first, icon(ico), esc(_(label))))
    if account is not None and len(groups) > 4:
        more_on = group is not None and group[0] not in [
            g[0] for g in groups[:4]]
        mobile.append('<a class="%s" href="/menu">%s<span>%s</span></a>' % (
            "active" if more_on else "", icon("owner-defs"),
            esc(_("More"))))
    tabs = section_tabs(account, groups, group, page)
    if back == "auto":
        back = back_target(account, active or "")
    back_html = back_button(back)
    who = ""
    if account is not None:
        hotel = account.get("hotel_name") or ""
        platform = not account["hotel_id"]
        unread = account.get("_unread") or 0
        bell = ('<a class="btn small bell" href="/notifications" aria-label='
                '"%s"><span class="desk-only">%s</span><span class="mob-only"'
                ' aria-hidden="true">%s</span>%s</a>'
                % (esc(_("Notifications")), esc(_("Notifications")),
                   _BELL, (' <b class="count">%d</b>' % unread)
                   if unread else "")) \
            if account.get("hotel_id") else ""
        phone_view = ('<a class="btn small desk-only" href="/m">%s</a>'
                      % esc(_("Phone view")))
        me = ('<a class="me-link mob-only" href="/me" aria-label="%s">%s</a>'
              % (esc(_("Account")), esc((account["full_name"] or "?")[:1]
                                        .upper())))
        who = bell + phone_view + me + (
            '%s<div class="date-chip">%s</div>'
            '<div class="person"><span class="avatar">%s</span>'
            '<span><span class="p-role">%s</span><br>%s</span></div>'
            '<form method="post" action="/logout" class="inline desk-only">%s'
            '<button class="btn small" type="submit">%s</button></form>'
            % ('' if platform else
               '<div class="hotel-chip"><span class="dot"></span>%s</div>'
               % esc(hotel),
               esc(account.get("_today_label", "")),
               esc((account["full_name"] or "?")[:1]),
               esc(roles_mod.title(account["role"])),
               esc(account["full_name"]), csrf_field(account),
               esc(_("Sign out"))))
    flash_html = ""
    if flash:
        kind, text = flash
        flash_html = '<div class="flash %s">%s</div>' % (
            "err" if kind == "err" else "ok", esc(text))
    sub = '<p>%s</p>' % esc(subtitle) if subtitle else ""
    brand_sub = _("Platform administration") if account and \
        not account["hotel_id"] else _("Hotel operations panel")
    return (
        '<!doctype html><html lang="%s"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, '
        'initial-scale=1, viewport-fit=cover">'
        '<title>%s · BellmanBoard</title><style>%s</style></head>'
        '<body><div class="app">'
        '<header class="topbar"><a class="brand" href="/" aria-label="%s">'
        '<div class="monogram" aria-hidden="true">BB</div>'
        '<div class="brand-text"><div class="brand-name">BellmanBoard</div>'
        '<div class="brand-sub">%s</div></div></a>'
        '<div class="spacer"></div>%s</header>'
        '<nav class="mobile-nav">%s</nav>'
        '<div class="shell"><aside class="sidebar">%s</aside>'
        '<main class="main"><section class="view active">%s'
        '<div class="view-head"><div><h1>%s</h1>%s</div>'
        '<div class="spacer"></div>%s</div>%s%s%s'
        '</section></main></div></div></body></html>'
        % (lang, esc(title), css(), esc(_("Home")), esc(brand_sub), who, "".join(mobile),
           "".join(links), back_html, esc(title), sub, head_actions, tabs,
           flash_html, body))


def bare_page(title, body, refresh=None, body_class=""):
    meta = '<meta http-equiv="refresh" content="%d">' % refresh \
        if refresh else ""
    return ('<!doctype html><html lang="%s"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, '
            'initial-scale=1">%s<title>%s · BellmanBoard</title>'
            '<style>%s</style></head><body%s>%s</body></html>'
            % (i18n.get_lang(), meta, esc(title), css(),
               ' class="%s"' % esc(body_class) if body_class else "", body))


def auth_card(title, inner, error=None, note=None):
    err = '<div class="flash err">%s</div>' % esc(error) if error else ""
    ok = '<div class="flash ok">%s</div>' % esc(note) if note else ""
    return bare_page(title, (
        '<div class="card card-pad login-card" style="max-width:400px;margin:8vh auto">'
        '<a class="brand" href="/" style="margin-bottom:14px">'
        '<div class="monogram">BB</div><div><div class="brand-name">'
        'BellmanBoard</div><div class="brand-sub">%s</div></div></a>'
        '<h3>%s</h3>%s%s%s</div>'
        % (esc(_("Hotel operations panel")), esc(title), err, ok, inner)))


# ------------------------------------------------------------- form bits

def csrf_token(account):
    return account.get("_csrf", "") if account else ""


def csrf_field(account):
    return '<input type="hidden" name="csrf" value="%s">' % esc(
        csrf_token(account))


def post_button(account, action, fields, label, cls="btn small",
                confirm=False):
    hidden = "".join('<input type="hidden" name="%s" value="%s">'
                     % (esc(k), esc(v)) for k, v in fields.items())
    return ('<form method="post" action="%s" class="inline">%s%s'
            '<button class="%s" type="submit">%s</button></form>'
            % (esc(action), csrf_field(account), hidden, cls, esc(label)))


def options(items, selected=None, blank=None):
    out = []
    if blank is not None:
        out.append('<option value="">%s</option>' % esc(blank))
    for value, label in items:
        sel = " selected" if str(value) == str(selected) else ""
        out.append('<option value="%s"%s>%s</option>'
                   % (esc(value), sel, esc(label)))
    return "".join(out)


def field(label, inner, help_text=""):
    h = '<div class="help">%s</div>' % esc(help_text) if help_text else ""
    return '<div class="field"><label>%s</label>%s%s</div>' % (
        esc(label), inner, h)


def card(inner, title="", sub="", extra_cls=""):
    head = ""
    if title:
        head = '<h3>%s</h3>' % esc(title)
        if sub:
            head += '<div class="sub">%s</div>' % esc(sub)
        head = '<div style="margin-bottom:10px">%s</div>' % head
    return '<div class="card card-pad mt %s">%s%s</div>' % (
        extra_cls, head, inner)


def table(headers, rows, empty=None):
    if not rows:
        return '<div class="empty-note">%s</div>' % esc(
            empty or _("Nothing here yet."))
    head = "".join('<th>%s</th>' % esc(h) for h in headers)
    # data-label: on a phone each row becomes a card and every cell shows
    # its column name (owner, 09.12: no sideways scrolling anywhere)
    labels = [esc(h) for h in headers]
    body = "".join('<tr>%s</tr>' % "".join(
        '<td%s>%s</td>' % ((' data-label="%s"' % labels[i])
                           if i < len(labels) and labels[i] else "", c)
        for i, c in enumerate(r)) for r in rows)
    return ('<div class="table-wrap"><table><thead><tr>%s</tr></thead>'
            '<tbody>%s</tbody></table></div>' % (head, body))


def pill(text, colour="gray"):
    return '<span class="pill %s"><span class="dot"></span>%s</span>' % (
        colour, esc(text))


def seg(action, name, choices, current, keep=None):
    """Etalon segmented filter, rendered as a GET form of buttons."""
    hidden = "".join('<input type="hidden" name="%s" value="%s">'
                     % (esc(k), esc(v)) for k, v in (keep or {}).items()
                     if v)
    buttons = "".join(
        '<button type="submit" name="%s" value="%s"%s>%s</button>'
        % (esc(name), esc(value), ' class="active"'
           if str(value) == str(current) else "", esc(label))
        for value, label in choices)
    return ('<form method="get" action="%s" class="seg">%s%s</form>'
            % (esc(action), hidden, buttons))


def bar_chart(rows, unit=""):
    """Horizontal bars (one measure), each person in their own colour."""
    if not rows:
        return '<div class="empty-note">%s</div>' % esc(_("Nothing found."))
    top = max(v for _n, v, _c in rows) or 1
    return "".join(
        '<div class="bar-row" title="%s: %s %s"><div class="nm">%s</div>'
        '<div class="tr"><div class="fl" style="width:%.1f%%;--c:%s"></div>'
        '</div><div class="vl">%s %s</div></div>'
        % (esc(name), esc(value), esc(unit), esc(name),
           100.0 * value / top, esc(colour or "#2f5aa8"), esc(value),
           esc(unit)) for name, value, colour in rows)


def line_chart(points, label):
    """Small SVG line of one measure over dates."""
    if len(points) < 2:
        return '<div class="empty-note">%s</div>' % esc(
            _("Not enough days for a trend yet.") if points else
            _("Nothing found."))
    w, h, pad = 640, 200, 34
    vals = [v for _d, v in points]
    top = max(vals) or 1
    step = (w - 2 * pad) / (len(points) - 1)
    coords = [(pad + i * step, h - pad - (v / top) * (h - 2 * pad))
              for i, (_d, v) in enumerate(points)]
    path = " ".join("%s%.1f,%.1f" % ("M" if i == 0 else "L", x, y)
                    for i, (x, y) in enumerate(coords))
    dots = "".join('<circle cx="%.1f" cy="%.1f" r="3.5" fill="#2f5aa8">'
                   '<title>%s: %s</title></circle>'
                   % (x, y, esc(points[i][0]), esc(points[i][1]))
                   for i, (x, y) in enumerate(coords))
    return ('<svg class="chart-fig" viewBox="0 0 %d %d" role="img" '
            'aria-label="%s"><line x1="%d" y1="%d" x2="%d" y2="%d" '
            'stroke="#dbe1ec"/><text x="%d" y="%d" font-size="11" '
            'fill="#8494ad">%s</text><text x="%d" y="%d" font-size="11" '
            'fill="#8494ad" text-anchor="end">%s</text><text x="4" y="%d" '
            'font-size="11" fill="#8494ad">%s</text><path d="%s" fill="none"'
            ' stroke="#2f5aa8" stroke-width="2.5"/>%s</svg>'
            % (w, h, esc(label), pad, h - pad, w - pad, h - pad, pad,
               h - 10, esc(points[0][0]), w - pad, h - 10,
               esc(points[-1][0]), pad - 8, esc(top), path, dots))


def multi_line_chart(series, label, unit="", reference=None, floor=None):
    """Several measures over the same days on one SVG, with a legend.
    series: [(name, colour, [(day, value), ...]) or with a 4th item, a
    dict {"width": 4, "dash": "6 4", "note": "88%"}]; `reference` draws a
    dashed line (e.g. 100% = the standard); `floor` starts the scale
    above zero so lines close together stay apart."""
    points = [p for item in series for p in item[2]]
    days = sorted({d for d, _v in points})
    if len(days) < 2:
        return '<div class="empty-note">%s</div>' % esc(
            _("Not enough days for a trend yet.") if days else
            _("Nothing found."))
    w, h, pad = 640, 220, 38
    low = floor or 0
    top = max([v for _d, v in points] + [reference or 0]) or 1
    top = low + (top - low) * 1.1 if top > low else low + 1
    step = (w - 2 * pad) / (len(days) - 1)
    x = {d: pad + i * step for i, d in enumerate(days)}

    def y(v):
        return h - pad - ((max(v, low) - low) / (top - low)) * (h - 2 * pad)
    peak = max(v for _d, v in points)
    parts = ['<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#dbe1ec"/>'
             % (pad, h - pad, w - pad, h - pad),
             '<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#eef1f6"/>'
             '<text x="%d" y="%.1f" font-size="11" fill="#8494ad" text-anchor'
             '="end">%s</text><text x="%d" y="%d" font-size="11" fill="#8494'
             'ad" text-anchor="end">%s</text>'
             % (pad, y(peak), w - pad, y(peak), pad - 6, y(peak) + 4,
                esc(round(peak, 1) if isinstance(peak, float) else peak),
                pad - 6, h - pad + 4, esc(low))]
    if reference:
        parts.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#8494'
                     'ad" stroke-dasharray="5 4"/><text x="%d" y="%.1f" font-'
                     'size="11" fill="#5d6d88" text-anchor="end">%s%s</text>'
                     % (pad, y(reference), w - pad, y(reference), w - pad,
                        y(reference) - 4, esc(reference), esc(unit)))
    legend = []
    for item in series:
        name, colour, pts = item[0], item[1], sorted(item[2])
        style = item[3] if len(item) > 3 else {}
        if not pts:
            continue
        width = style.get("width", 2.5)
        dash = (' stroke-dasharray="%s"' % style["dash"]
                if style.get("dash") else "")
        path = " ".join("%s%.1f,%.1f" % ("M" if i == 0 else "L", x[d], y(v))
                        for i, (d, v) in enumerate(pts))
        parts.append('<path d="%s" fill="none" stroke="%s" stroke-width="%s"'
                     '%s stroke-linejoin="round"/>' % (path, colour, width,
                                                      dash))
        parts.extend('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s"><title>'
                     '%s %s: %s%s</title></circle>'
                     % (x[d], y(v), max(2.5, width + 1), colour, esc(name),
                        esc(d), esc(v), esc(unit)) for d, v in pts)
        note = (' <b>%s</b>' % esc(style["note"])) if style.get("note") \
            else ""
        legend.append('<span style="display:inline-flex;gap:6px;align-items:'
                      'center;margin-right:14px"><span class="swatch" style="'
                      'background:%s"></span>%s%s</span>' % (colour, esc(name),
                                                             note))
    parts.append('<text x="%d" y="%d" font-size="11" fill="#8494ad">%s</text>'
                 '<text x="%d" y="%d" font-size="11" fill="#8494ad" text-'
                 'anchor="end">%s</text>' % (pad, h - 12, esc(days[0][5:]),
                                             w - pad, h - 12,
                                             esc(days[-1][5:])))
    return ('<svg class="chart-fig" viewBox="0 0 %d %d" role="img" aria-label'
            '="%s">%s</svg><div class="sub" style="margin-top:6px">%s</div>'
            % (w, h, esc(label), "".join(parts), "".join(legend)))


def donut(parts):
    total = sum(v for _l, v, _c in parts)
    if not total:
        return '<div class="empty-note">%s</div>' % esc(_("Nothing found."))
    r, c = 60, 2 * 3.14159 * 60
    offset, arcs, legend = 0.0, [], []
    for label, value, colour in parts:
        share = value / total
        arcs.append(
            '<circle r="%d" cx="80" cy="80" fill="none" stroke="%s" '
            'stroke-width="26" stroke-dasharray="%.2f %.2f" '
            'stroke-dashoffset="%.2f"><title>%s: %s</title></circle>'
            % (r, colour, share * c, c, -offset * c, esc(label), value))
        offset += share
        legend.append('<div><span class="swatch" style="background:%s">'
                      '</span>%s — <b>%s</b></div>'
                      % (colour, esc(label), value))
    return ('<div style="display:flex;gap:18px;align-items:center;'
            'flex-wrap:wrap"><svg width="160" height="160" viewBox="0 0 160 '
            '160" style="transform:rotate(-90deg)">%s</svg><div class="stack">'
            '%s</div></div>' % ("".join(arcs), "".join(legend)))


# ---------------------------------------------------------------- routing

class Route:
    def __init__(self, method, pattern, cap, fn, raw=False, public=False):
        self.method = method
        self.regex = re.compile("^" + pattern + "$")
        self.cap = cap
        self.fn = fn
        self.raw = raw        # handler writes its own response
        self.public = public  # no session required


class Redirect(Exception):
    def __init__(self, location, flash=None, cookies=None):
        super().__init__(location)
        self.location = location
        self.flash = flash
        self.cookies = cookies or []


class Response:
    def __init__(self, body, status=200, content_type=None, headers=None):
        self.body = body
        self.status = status
        self.content_type = content_type or "text/html; charset=utf-8"
        self.headers = headers or {}


def parse_multipart(body, content_type):
    m = re.search(r'boundary="?([^";]+)"?', content_type)
    if not m:
        raise ValueError("bad upload")
    boundary = ("--" + m.group(1)).encode()
    fields, files = {}, {}
    for part in body.split(boundary):
        if part.startswith(b"\r\n"):
            part = part[2:]
        if not part or part.startswith(b"--"):
            continue
        head, _sep, data = part.partition(b"\r\n\r\n")
        if data.endswith(b"\r\n"):
            data = data[:-2]
        name = filename = None
        for line in head.decode("utf-8", "replace").split("\r\n"):
            if line.lower().startswith("content-disposition:"):
                for chunk in line.split(";"):
                    chunk = chunk.strip()
                    if chunk.startswith("name="):
                        name = chunk[5:].strip('"')
                    elif chunk.startswith("filename="):
                        filename = chunk[9:].strip('"')
        if name is None:
            continue
        if filename is not None:
            item = (os.path.basename(filename)[:120], data)
            files.setdefault(name, item)
            files.setdefault("_all", {}).setdefault(name, []).append(item)
        else:
            fields[name] = data.decode("utf-8", "replace")
    return fields, files


class App:
    def __init__(self, db_path, storage_dir, secret, backup_dir=None):
        self.db_path = db_path
        self.storage_dir = storage_dir
        self.backup_dir = backup_dir or os.path.join(
            os.path.dirname(os.path.abspath(db_path)), "backups")
        self.secret = secret
        self.cookie_secure = os.environ.get("BB_COOKIE_SECURE", "1") != "0"
        self.trust_proxy = os.environ.get("BB_TRUST_PROXY") == "1"
        self.public_origin = os.environ.get("BB_PUBLIC_URL", "").rstrip("/")
        os.makedirs(storage_dir, exist_ok=True)
        os.makedirs(self.backup_dir, exist_ok=True)
        self.routes = []
        from . import pages, adminpages
        pages.register(self)
        adminpages.register(self)
        from . import fixpages, hkpages, inspectpages, staffpages
        staffpages.register(self)
        hkpages.register(self)
        inspectpages.register(self)
        fixpages.register(self)
        from . import insightpages, mobilepages, stockpages
        mobilepages.register(self)
        stockpages.register(self)
        insightpages.register(self)
        from . import connectpages, pushpages, reportpages
        connectpages.register(self)
        pushpages.register(self)
        reportpages.register(self)

    def conn(self):
        return db.connect(self.db_path)

    def add(self, method, pattern, cap, fn, raw=False, public=False):
        self.routes.append(Route(method, pattern, cap, fn, raw, public))

    def csrf_for(self, token):
        return hmac.new(self.secret.encode(), ("csrf|" + token).encode(),
                        hashlib.sha256).hexdigest()[:40]

    def cookie(self, name, value, max_age=None):
        parts = ["%s=%s" % (name, value), "Path=/", "HttpOnly",
                 "SameSite=Lax"]
        if self.cookie_secure:
            parts.append("Secure")
        if max_age is not None:
            parts.append("Max-Age=%d" % max_age)
        return "; ".join(parts)

    def match(self, method, path):
        allowed_other = False
        for route in self.routes:
            m = route.regex.match(path)
            if m:
                if route.method == method:
                    return route, m.groupdict()
                allowed_other = True
        return (None, "method") if allowed_other else (None, None)


# ---------------------------------------------------------------- handler

def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "BellmanBoard"
        sys_version = ""

        def log_message(self, fmt, *args):  # access log, no query strings
            return

        def version_string(self):
            return "BellmanBoard"

        # -------------------------------------------------------- output
        def _security_headers(self, cache=None):
            # The phone app runs our own app/push scripts, the TV board
            # its own, Profile only the push switch, and a hotel
            # account's own desktop landing only the asked-once push
            # card; every other panel page runs no script at all.
            path = self.path.split("?", 1)[0]
            app_page = path.startswith(("/hk", "/inspect", "/fix",
                                        "/notifications", "/sw.js",
                                        "/rooms/tv")) or path in (
                                            "/m", "/me") or \
                path.startswith("/m/")
            script_page = app_page or path == "/profile" or \
                push_card_page(getattr(self, "account", None), path)
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob:; script-src %s; "
                "worker-src 'self'; manifest-src 'self'; object-src 'none';"
                " form-action 'self'; frame-ancestors 'none'; "
                "base-uri 'none'" % ("'self'" if script_page else "'none'"))
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "same-origin")
            self.send_header("Permissions-Policy",
                             "camera=(self), microphone=(), "
                             "geolocation=(self)" if app_page else
                             "camera=(), microphone=(), geolocation=()")
            self.send_header("Cache-Control", cache or "no-store")
            self.send_header("X-Request-ID", self.request_id)
            if app.cookie_secure:
                self.send_header("Strict-Transport-Security",
                                 "max-age=31536000; includeSubDomains")

        def _send(self, body, status=200, content_type=None, headers=None,
                  cookies=None):
            data = body.encode("utf-8") if isinstance(body, str) else body
            headers = dict(headers or {})
            self.send_response(status)
            self.send_header("Content-Type", content_type
                             or "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self._security_headers(headers.pop("Cache-Control", None))
            for k, v in headers.items():
                self.send_header(k, v)
            for c in cookies or []:
                self.send_header("Set-Cookie", c)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def _redirect(self, location, flash=None, cookies=None):
            if flash:
                sep = "&" if "?" in location else "?"
                key = "ok" if flash[0] == "ok" else "err"
                location += sep + key + "=" + urllib.parse.quote(
                    flash[1][:200])
            if not location.startswith("/") or location.startswith("//"):
                location = "/"
            self._send("", 303, headers={"Location": location},
                       cookies=cookies)

        def _error_page(self, status, text):
            body = auth_card("BellmanBoard", (
                '<p>%s</p><p class="sub">%s: <span class="mono">%s</span>'
                '</p>%s'
                % (esc(text), esc(_("Request ID")), esc(self.request_id),
                   back_button("/"))))
            self._send(body, status)

        # --------------------------------------------------------- input
        def client_ip(self):
            if app.trust_proxy:
                real = self.headers.get("X-Real-IP") or ""
                if real:
                    return real.strip()[:64]
            return self.client_address[0]

        def _cookie(self, name):
            for chunk in (self.headers.get("Cookie") or "").split(";"):
                chunk = chunk.strip()
                if chunk.startswith(name + "="):
                    return chunk.split("=", 1)[1]
            return None

        def _read_form(self):
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise ValueError("bad Content-Length")
            ctype = self.headers.get("Content-Type") or ""
            limit = MAX_UPLOAD if ctype.startswith("multipart/") \
                else MAX_FORM
            if length < 0 or length > limit:
                raise OverflowError()
            body = self.rfile.read(length) if length else b""
            if ctype.startswith("multipart/form-data"):
                return parse_multipart(body, ctype)
            parsed = urllib.parse.parse_qs(body.decode("utf-8", "replace"),
                                           keep_blank_values=True)
            form = {k: v[-1] for k, v in parsed.items()}
            form["_multi"] = {k: v for k, v in parsed.items()}
            return form, {}

        def _origin_ok(self):
            origin = self.headers.get("Origin")
            if not origin or origin == "null":
                return origin != "null"
            host = self.headers.get("Host", "")
            parsed = urllib.parse.urlparse(origin)
            if app.public_origin:
                return origin.rstrip("/") == app.public_origin
            return parsed.netloc == host

        def load_account(self, conn):
            token = self._cookie(SESSION_COOKIE)
            row = auth.get_account_by_session(conn, token)
            if row is None:
                return None, token
            account = dict(row)
            account["_token"] = token
            account["_csrf"] = app.csrf_for(token)
            account["_caps"] = services.effective_caps(conn, account)
            account["hotel_name"] = ""
            if account["hotel_id"]:
                h = conn.execute("SELECT name FROM hotels WHERE id=?",
                                 (account["hotel_id"],)).fetchone()
                account["hotel_name"] = h["name"] if h else ""
                now = clock.hotel_now(conn, account["hotel_id"])
                account["_today_label"] = now.strftime("%a, %b %d · %H:%M")
            return account, token

        # -------------------------------------------------------- dispatch
        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            self._safe_dispatch("GET")

        def do_POST(self):
            self._safe_dispatch("POST")

        def _safe_dispatch(self, method):
            """Last safety net: whatever escapes (a database that cannot
            be opened or written, a full disk) still gets an answer
            instead of a dropped connection (QA 09.12 #2)."""
            try:
                self._dispatch(method)
            except Exception:                         # noqa: BLE001
                traceback.print_exc()
                try:
                    self._error_page(503, _(
                        "The service is temporarily unavailable. Please "
                        "try again in a few minutes."))
                except Exception:                     # noqa: BLE001
                    pass

        def _dispatch(self, method):
            self.account = None
            self.request_id = secrets.token_hex(6)
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            if len(self.path) > 4000:
                return self._send("URI too long", 414)
            query = {k: v[-1] for k, v in urllib.parse.parse_qs(
                parsed.query).items()}
            i18n.set_lang(query.get("lang") if path in (
                "/login", "/forgot", "/reset") else "en")
            if path == "/assets/logo.png":
                with open(os.path.join(ASSETS_DIR, "logo.png"), "rb") as fh:
                    return self._send(fh.read(), 200, "image/png")
            static = STATIC_FILES.get(path)
            if static and method in ("GET", "HEAD"):
                name, ctype, extra = static
                with open(os.path.join(ASSETS_DIR, name), "rb") as fh:
                    return self._send(fh.read(), 200, ctype, headers=dict(
                        extra, **{"Cache-Control": "no-cache"}))
            if path == "/hk/offline" and method in ("GET", "HEAD"):
                from .hkpages import offline_page
                return self._send(offline_page(), 200)
            route, params = app.match("HEAD" if False else method, path) \
                if method != "HEAD" else app.match("GET", path)
            if route is None:
                if params == "method":
                    return self._send("Method not allowed", 405,
                                      headers={"Allow": "GET, POST"})
                return self._error_page(404, _("This page is not available."))
            conn = app.conn()
            account = None
            try:
                account, token = self.load_account(conn)
                self.account = account   # the CSP knows whose landing
                if account:
                    i18n.set_lang(account["lang"])
                form, files = {}, {}
                if method == "POST":
                    form, files = self._read_form()
                    if not self._origin_ok():
                        return self._error_page(403, _(
                            "This page is not available."))
                req = Request(self, conn, account, query, form, files,
                              params, path, method)
                queued = (method == "POST" and
                          self.headers.get("X-BB-Queue") == "1")
                if not route.public:
                    if account is None:
                        if route.raw and path.startswith("/api/"):
                            pass
                        elif queued:
                            return self._queue_answer(401, "login", _(
                                "Sign in again to send the photos."))
                        else:
                            raise Redirect("/login")
                    else:
                        if method == "POST" and not hmac.compare_digest(
                                form.get("csrf", ""), account["_csrf"]):
                            if queued:
                                return self._queue_answer(403, "csrf", "")
                            return self._error_page(
                                403, _("The form expired. Reload the page "
                                       "and try again."))
                        if account["must_change_password"] and path not in (
                                "/profile/first-password", "/logout"):
                            raise Redirect("/profile/first-password")
                        if not self._allowed(route.cap, account):
                            return self._error_page(
                                403, _("This page is not available."))
                        self._audit_vacation(conn, account, route.cap, path)
                if queued and account is not None:
                    return self._queued(conn, account, route, req, path)
                result = route.fn(req)
                if route.raw:
                    return
                if isinstance(result, Response):
                    return self._send(result.body, result.status,
                                      result.content_type, result.headers)
                return self._send(result)
            except Redirect as r:
                return self._redirect(r.location, r.flash, r.cookies)
            except PermissionError:
                return self._error_page(403, _("This page is not available."))
            except LookupError:
                return self._error_page(404, _("This page is not available."))
            except OverflowError:
                if method == "POST" and self.headers.get("X-BB-Queue") == "1":
                    return self._queue_answer(413, "rejected", _(
                        "The file is too large."))
                return self._error_page(413, _("The file is too large."))
            except ValueError as exc:
                if method == "POST":
                    back = self._back_target(path)
                    return self._redirect(back, ("err", str(exc)))
                return self._error_page(400, str(exc))
            except Exception as exc:  # unexpected: neutral page + record
                opsconsole.record_error(conn, exc,
                                        request_id=self.request_id,
                                        method=method, path=path,
                                        account=account)
                traceback.print_exc()
                return self._error_page(500, _(
                    "Something went wrong on our side. The error was "
                    "recorded."))
            finally:
                conn.close()

        # ------------------------------------------- phone photo queue
        def _queue_answer(self, status, state, message="", **extra):
            body = dict(extra, status=state, message=message)
            return self._send(json.dumps(body), status, "application/json",
                              headers={"Cache-Control": "no-store"})

        def _queued(self, conn, account, route, req, path):
            """A photo sent from the phone's queue.  The phone deletes its
            copy only on status 'saved'.  'rejected' is final (show it to
            the person), 'retry' means try again later, 'login' and 'csrf'
            mean sign in / reload first.  A repeat of the same client_id
            gets the first answer (no second copy)."""
            import sqlite3
            cid = (req.form.get("client_id") or "")[:64]
            if not cid:
                return self._queue_answer(422, "rejected", "no client id")
            try:
                conn.execute(
                    "INSERT INTO upload_receipts(account_id, client_id, path, "
                    "created_at) VALUES (?,?,?,?)",
                    (account["id"], cid, path, services._iso()))
                conn.commit()
            except sqlite3.IntegrityError:
                row = conn.execute(
                    "SELECT * FROM upload_receipts WHERE account_id=? AND "
                    "client_id=?", (account["id"], cid)).fetchone()
                if row and row["status"] == "saved":
                    return self._queue_answer(200, "saved", row["message"],
                                              client_id=cid, duplicate=True)
                return self._queue_answer(409, "retry", _(
                    "This photo is being sent from another window."))
            state, code, message = "saved", 200, ""
            try:
                try:
                    route.fn(req)
                except Redirect as r:
                    if r.flash and r.flash[0] == "err":
                        state, code, message = "rejected", 422, r.flash[1]
                    elif r.flash:
                        message = r.flash[1]
            except PermissionError:
                state, code, message = "rejected", 403, _(
                    "This photo can no longer be added here.")
            except LookupError:
                state, code, message = "rejected", 404, _(
                    "This room or task is no longer there.")
            except ValueError as exc:
                state, code, message = "rejected", 422, str(exc)
            except Exception as exc:  # temporary: the phone tries again
                conn.rollback()
                opsconsole.record_error(conn, exc, request_id=self.request_id,
                                        method="POST", path=path,
                                        account=account)
                state, code, message = "retry", 500, ""
            if state == "saved":
                conn.execute("UPDATE upload_receipts SET status='saved', "
                             "message=? WHERE account_id=? AND client_id=?",
                             (message[:300], account["id"], cid))
            else:
                conn.execute("DELETE FROM upload_receipts WHERE account_id=? "
                             "AND client_id=? AND status='pending'",
                             (account["id"], cid))
                for leftover in getattr(req, "written", []):
                    try:                 # nothing was kept: no orphan file
                        os.remove(leftover)
                    except OSError:
                        pass
            conn.commit()
            return self._queue_answer(code, state, message, client_id=cid)

        def _back_target(self, path):
            referer = self.headers.get("Referer") or ""
            ref = urllib.parse.urlparse(referer)
            host = self.headers.get("Host", "")
            if ref.netloc == host and ref.path.startswith("/"):
                clean = urllib.parse.parse_qs(ref.query)
                clean.pop("ok", None)
                clean.pop("err", None)
                q = urllib.parse.urlencode({k: v[-1]
                                            for k, v in clean.items()})
                return ref.path + ("?" + q if q else "")
            return "/" + path.strip("/").split("/")[0]

        def _allowed(self, cap, account):
            if cap == "AUTH":
                return True
            if isinstance(cap, (tuple, list)):
                return any(self._allowed(c, account) for c in cap)
            if cap.startswith("HOTEL:"):
                return bool(account["hotel_id"]) and roles_mod.has_cap(
                    account, cap[6:])
            return roles_mod.has_cap(account, cap)

        def _audit_vacation(self, conn, account, cap, path):
            if isinstance(cap, str) and cap not in ("AUTH",) and \
                    not cap.startswith("HOTEL:") and \
                    not roles_mod.has_cap(account["role"], cap) and \
                    roles_mod.has_cap(account, cap):
                auth.audit(conn, account, "vacation_access", target=path,
                           ip=self.client_ip())

    return Handler


class Request:
    def __init__(self, handler, conn, account, query, form, files, params,
                 path, method):
        self.h = handler
        self.conn = conn
        self.account = account
        self.query = query
        self.form = form
        self.files = files
        self.params = params
        self.path = path
        self.method = method

    @property
    def ip(self):
        return self.h.client_ip()

    def flash(self):
        if "err" in self.query:
            return ("err", self.query["err"])
        if "ok" in self.query:
            return ("ok", self.query["ok"])
        return None

    def page(self, title, body, active=None, subtitle="", head_actions="",
             back="auto"):
        if self.account is not None and self.account.get("hotel_id"):
            self.account["_unread"] = len(services.unread_notifications(
                self.conn, self.account))
        if back == "auto":
            back = back_target(self.account, self.path, self.query)
        if push_card_page(self.account, self.path):
            # First entry on a desktop asks once too (owner, 10.12):
            # the same hidden card and the same asked flag per account
            # as the phone shells, on this landing and nowhere else.
            from . import pushpages
            body = (pushpages.first_card(self.account, desktop=True)
                    + body
                    + '<script src="/assets/push.js" defer></script>')
        return layout(self.account, title, body, active or self.path,
                      subtitle, self.flash(), head_actions, back=back)

    def int_param(self, name):
        try:
            return int(self.params[name])
        except (KeyError, ValueError, TypeError):
            raise LookupError("not found")

    def f(self, name, default=""):
        value = self.form.get(name, default)
        return value if isinstance(value, str) else default

    def multi(self, name):
        return [v for v in self.form.get("_multi", {}).get(name, []) if v]

    def audit(self, action, target="", detail=""):
        auth.audit(self.conn, self.account, action, target=target,
                   detail=detail, ip=self.ip)

    def today(self):
        return services.today(self.conn, self.account)

    def save_uploads(self, field_name, limit=6):
        """Every image sent under one name (an <input multiple>)."""
        out = []
        items = [i for i in self.files.get("_all", {}).get(field_name, [])
                 if i[1]][:limit]
        for filename, data in items:
            ctype, ext = services.sniff_image(data)
            data = imagemeta.strip(data, ext)     # GPS etc. never stored
            stored = "%s%s" % (secrets.token_hex(16), ext)
            path = os.path.join(self.h.server.app.storage_dir, stored)
            with open(path, "wb") as fh:
                fh.write(data)
            self.written = getattr(self, "written", []) + [path]
            out.append((stored, ctype))
        return out

    def save_upload(self, field_name, kind="image"):
        if field_name not in self.files:
            return None, None
        filename, data = self.files[field_name]
        if not data:
            return None, None
        if kind == "image":
            ctype, ext = services.sniff_image(data)
            data = imagemeta.strip(data, ext)     # GPS etc. never stored
        elif kind == "pdf":
            if not data.startswith(b"%PDF-"):
                raise ValueError("the file is not a PDF")
            ctype, ext = "application/pdf", ".pdf"
        else:
            raise ValueError("unsupported upload")
        stored = "%s%s" % (secrets.token_hex(16), ext)
        path = os.path.join(self.h.server.app.storage_dir, stored)
        with open(path, "wb") as fh:
            fh.write(data)
        self.written = getattr(self, "written", []) + [path]
        return stored, ctype


class _Server(ThreadingHTTPServer):
    # the morning sign-in burst: the default queue of 5 waiting
    # connections overflowed and phones got resets (QA 09.12 #3)
    request_queue_size = 128


def serve(db_path, storage_dir, secret, host="127.0.0.1", port=8080,
          backup_dir=None, run_scheduler=True):
    app = App(db_path, storage_dir, secret, backup_dir)
    server = _Server((host, port), make_handler(app))
    server.daemon_threads = True
    server.app = app
    if run_scheduler:
        from . import scheduler
        scheduler.start(db_path, app.backup_dir,
                        storage_dir=app.storage_dir)
        # A (re)start is the visible half of every update: the deploy
        # restarts the service, so the Owner's service journal gets
        # one line per start, with the version that came up.
        from . import __version__, db as _db, opsconsole
        _conn = _db.connect(db_path)
        try:
            opsconsole.system_event(_conn, "system_started",
                                    "version %s" % __version__)
        finally:
            _conn.close()
    server.serve_forever()


def build_server(db_path, storage_dir, secret, host="127.0.0.1", port=0,
                 backup_dir=None):
    """For tests: a server object without the scheduler."""
    app = App(db_path, storage_dir, secret, backup_dir)
    server = _Server((host, port), make_handler(app))
    server.daemon_threads = True
    server.app = app
    return server
