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
import threading
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import helptips, imagemeta, maintenance
from . import auth, clock, db, i18n, opsconsole, roles as roles_mod
from . import services
from .i18n import _

ASSETS_DIR = os.path.join(os.path.dirname(__file__), "assets")

# The maintenance / planned-work line of the request being answered
# (maintenance.py): every page frame shows it on top.
_NOTICE = threading.local()


def notice_banner():
    """'' or the strip on top of a page: maintenance (blue) or a
    planned-work notice (yellow)."""
    text, kind = getattr(_NOTICE, "value", (None, None))
    if not text:
        return ""
    return ('<div class="bb-notice %s" role="status">%s</div>'
            % (kind, esc(text)))


MAINTENANCE_TEXT = ("Short maintenance: you can look, saving is paused for "
                    "a few minutes. Nothing is lost -- photos wait on the "
                    "phone and are sent by themselves.")
SESSION_COOKIE = "bb_session"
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
.fp-grid{display:grid;gap:8px;grid-template-columns:repeat(auto-fill,minmax(86px,1fr))}
.tv-body{background:#0d2149;min-height:100vh;padding:24px;color:#fff}
.tv-body .room{background:#fff}
a.brand{text-decoration:none;color:inherit}
.mob-only{display:none}
.login-card{max-width:460px;margin:10vh auto;padding:30px 32px;font-size:15px}
.login-card .monogram{width:44px;height:44px;flex-basis:44px;font-size:17px}
.login-card .brand-name{font-size:19px}.login-card .brand-sub{font-size:12.5px}
.login-card h3{font-size:21px;margin:6px 0 14px}
.login-card .field{margin-bottom:14px}.login-card .field label{font-size:13.5px}
.login-card .field input,.login-card input[type=password],.login-card input[type=text],.login-card input[type=email]{padding:12px 13px;font-size:16px;border-radius:9px}
.login-card .btn{padding:12px 20px;font-size:15.5px}.login-card .btn.wide{width:100%;justify-content:center}
.login-card a:not(.brand):not(.btn){font-size:14.5px}
@media (min-width:1600px){.login-card{max-width:520px;font-size:16px;padding:36px 40px}.login-card h3{font-size:23px}}
@media (max-width:520px){.login-card{margin:4vh 12px;padding:22px 18px}}
.bb-notice{padding:9px 16px;font-size:14px;font-weight:600;text-align:center;line-height:1.35}
.bb-notice.down{background:#2f5aa8;color:#fff}.bb-notice.plan{background:#f8efdb;color:#6b4a06}

.bb-band{position:absolute;left:0;right:0;background:rgba(23,122,69,.08);border-top:1px solid rgba(23,122,69,.22);border-bottom:1px solid rgba(23,122,69,.22);pointer-events:none}
.bb-band span{position:absolute;right:4px;top:2px;font-size:10.5px;font-weight:600;color:#2f7a4f;letter-spacing:.04em}
.bb-wkd{position:absolute;top:0;bottom:0;background:rgba(31,42,68,.035);pointer-events:none}
.st-ico{flex:0 0 auto;vertical-align:-1px}
.btn.soft{background:#eef2f8;border-color:#d3dbe8;color:var(--navy)}
.btn.soft:hover{background:#e3e9f3;border-color:#c3cde0}
.btn.danger{background:#fff}
@media (min-width:1100px){
table.cards>tbody>tr:nth-child(even)>td{background:#fafbfd}
table.cards>tbody>tr:hover>td{background:#f2f6fc}
.table-wrap{overflow:visible}
table.cards>thead>tr>th{position:sticky;top:-1px;z-index:2;background:var(--panel)}
}
.updated-stamp{color:var(--muted);font-size:12.5px;align-self:center}
body.invite{background:#eef1f6}
.invite-wrap{max-width:460px;margin:24px auto;padding:0 16px}
.invite-tools{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:14px;font-size:13px}
.invite-card{background:#fff;border:1px solid var(--line);border-radius:16px;padding:22px 24px;text-align:center;box-shadow:var(--shadow)}
.invite-head{display:flex;align-items:center;gap:10px;text-align:left;margin-bottom:14px}
.invite-hotel{font-weight:700;color:var(--navy)}
.invite-card h1{font-size:24px;margin:6px 0 2px;color:var(--navy)}
.invite-role{color:var(--muted);margin-bottom:10px}
.invite-qr svg{width:240px;height:240px;max-width:100%}
.invite-steps{text-align:left;margin:10px auto;padding-left:20px;max-width:320px;line-height:1.5}
.invite-login{display:inline-flex;gap:8px;align-items:baseline;background:#f3f6fb;border-radius:10px;padding:8px 14px;margin:6px 0}
.invite-login span{color:var(--muted);font-size:13px}
.invite-login b{font-size:17px;color:var(--navy)}
.invite-foot{color:var(--muted);font-size:12.5px;margin-top:8px}
.invite-link{margin-top:14px;text-align:left;font-size:12.5px;color:var(--muted)}
.invite-link input{width:100%;margin-top:4px;padding:8px;border:1px solid var(--line);border-radius:8px;font-size:12px}
@media print{body.invite{background:#fff}.no-print{display:none !important}.invite-card{box-shadow:none;border:1px solid #999}}
td.nw{white-space:nowrap}
.row-edit summary{list-style:none;cursor:pointer}
.row-edit summary::-webkit-details-marker{display:none}
.row-edit[open] summary{background:var(--navy);color:#fff;border-color:var(--navy)}
.row-edit-body{display:grid;gap:10px;margin-top:8px;padding:12px;border:1px solid var(--line);border-radius:10px;background:#f8fafd;min-width:260px}
.row-edit-body b{display:block;font-size:12px;color:var(--muted);margin-bottom:4px;font-weight:600}
.row-edit-body form.inline{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.tabs-more{display:none}
[data-tip]::after{display:none}
.tip-i{display:inline-flex;align-items:center;justify-content:center;width:15px;height:15px;margin-left:6px;border-radius:50%;border:1px solid #b9c4d6;color:#7d8aa3;font:600 10px/1 Georgia,serif;font-style:italic;vertical-align:2px}
@media (hover:hover) and (min-width:861px){
[data-tip]{position:relative}
.card-head[data-tip],label[data-tip]{cursor:help}
label[data-tip]{display:inline-block !important}
[data-tip]::after{display:block;content:attr(data-tip);position:absolute;z-index:60;top:calc(100% + 6px);left:0;width:max-content;max-width:280px;padding:8px 11px;border-radius:8px;background:#14234a;color:#fff;font:500 12.5px/1.45 inherit;font-family:inherit;letter-spacing:0;text-transform:none;text-align:left;white-space:normal;box-shadow:0 6px 20px rgba(13,33,73,.28);pointer-events:none;opacity:0;visibility:hidden;transition:opacity .12s ease 0s,visibility 0s linear .12s}
[data-tip]:hover::after{opacity:1;visibility:visible;transition:opacity .15s ease .4s,visibility 0s linear .4s}
[data-tip-at="end"]::after{left:auto;right:0}
.view-head [data-tip]::after,td:last-child [data-tip]::after,td:nth-last-child(2) [data-tip]::after,.q-actions [data-tip]::after{left:auto;right:0}
.main{overflow-x:hidden}
[data-tip-at="block"]::after,.bb-kpi[data-tip]::after{max-width:min(320px,100%)}
.sidebar [data-tip]::after{max-width:196px;left:8px}
div.bb-kpis{overflow:visible}div.bb-kpi{background:transparent}
.card-head[data-tip]:hover .tip-i{border-color:var(--navy);color:var(--navy)}
}
@media (hover:hover) and (min-width:861px) and (min-height:760px){
.sidebar{overflow:visible;position:relative;z-index:20}
.sidebar [data-tip]::after{top:50%;left:calc(100% + 10px);transform:translateY(-50%);max-width:260px}
}
.sidebar .side-label{margin-top:10px}
.sidebar .side-label:first-child{margin-top:0}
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
.subtabs a:not(.btn){border:1px solid var(--line);background:var(--panel);padding:8px 12px;min-height:36px;display:inline-flex;align-items:center}
.subtabs .spacer{display:none}
.subtabs a.far{display:none !important}
.tabs-more{display:block !important;position:relative}
.tabs-more summary{list-style:none;cursor:pointer;border:1px solid var(--line);background:#fff;border-radius:999px;padding:8px 14px;min-height:36px;display:inline-flex;align-items:center;font-weight:600}
.tabs-more summary::-webkit-details-marker{display:none}
.tabs-more summary::after{content:" ▾";margin-left:4px}
.tabs-more[open] summary{background:var(--navy,#1f2a44);color:#fff}
.tabs-more>div{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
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
table.cards>tbody>tr{display:grid !important;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:4px 14px}
table.cards>tbody>tr>td:first-child,table.cards>tbody>tr>td.wide{grid-column:1/-1}
table:not(.keep-table)>tbody>tr>td{border:0 !important;padding:3px 0 !important;display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;min-width:0;overflow-wrap:anywhere}
table:not(.keep-table)>tbody>tr>td:empty{display:none}
table:not(.keep-table)>tbody>tr>td[data-label]::before{content:attr(data-label);flex:0 0 100%;font-size:11px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:var(--faint,#66758e)}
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
/* ---- Statistics dashboard and charts (owner, 10.12 evening: compact
   blocks, real tooltips, neat bars and lines).  Everything is CSS:
   panel pages run no script.  A line chart's day columns, the bars,
   the donut segments and the shift-bar pieces answer hover, tap and
   keyboard focus; legend checkboxes switch series off and on. ---- */
.bb-dash .card-pad{padding:14px 16px}
.bb-dash .card h3{font-size:14px;letter-spacing:-.1px}
.bb-dash .card .sub{font-size:12px}
.bb-dash .mt{margin-top:12px}
.bb-dash .grid{gap:12px;margin-top:12px;align-items:start}
.bb-dash .grid>.card{margin-top:0}
.bb-dash .bb-grid-3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:12px;align-items:start}
.bb-dash .bb-grid-3>.card{margin-top:0}
.bb-dash .bb-grid-21{display:grid;grid-template-columns:minmax(0,1.85fr) minmax(0,1fr);gap:12px;margin-top:12px}
.bb-dash .bb-grid-21>.card{margin-top:0}
.bb-dash h2{font-size:15px;color:var(--navy);margin:22px 0 0;display:flex;align-items:center;gap:9px;letter-spacing:-.1px}
.bb-dash h2::before{content:"";width:3px;height:15px;border-radius:2px;background:var(--gold)}
.bb-dash h2+.bb-kpis{margin-top:10px}
.bb-dash .attn{margin-top:12px;padding:9px 13px;font-size:13px;border-radius:10px}
.bb-dash table{font-size:13px;font-variant-numeric:tabular-nums}
.bb-dash th{padding:6px 10px;font-size:11.5px;line-height:1.3}
.bb-dash td{padding:7px 10px}
.bb-dash th:not(:first-child),.bb-dash td:not(:first-child){text-align:right}
.bb-dash tbody tr:hover td{background:#f7f9fc}
.bb-dash ul.plain{margin:0;padding-left:17px;font-size:12.5px;color:var(--muted);display:grid;gap:5px}
.bb-dash ul.plain b{color:var(--ink)}
.bb-dash .ptabs{margin-top:12px}
.bb-empty{border:1px dashed #c3cedf;border-radius:10px;padding:18px 14px;text-align:center;color:var(--muted);font-size:13px;background:#fbfcfe}

/* period picker: one calm strip, the calendar opens under it */
.bb-period{display:flex;flex-direction:column;gap:9px;padding:11px 13px}
.bb-period .bb-chips{display:flex;gap:5px;flex-wrap:wrap;align-items:center}
.bb-dates{display:flex;gap:14px;align-items:center;flex-wrap:wrap}
.bb-dates .field{margin:0;display:flex;align-items:center;gap:7px}
.bb-dates .field label{font-size:11.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--faint)}
.bb-period input[type=date]{padding:6px 8px;font-size:13px}
.bb-period details>summary{display:inline-flex;list-style:none;cursor:pointer}
.bb-period details>summary::-webkit-details-marker{display:none}

/* KPI strip: one card, hairline dividers, even rows for 4/6/8/12 */
.bb-kpis{display:grid;background:var(--panel);border:1px solid var(--line);border-radius:var(--radius);box-shadow:var(--shadow);overflow:hidden;margin-top:12px;grid-template-columns:repeat(auto-fit,minmax(150px,1fr))}
.bb-kpis[data-n="4"]{grid-template-columns:repeat(4,minmax(0,1fr))}
.bb-kpis[data-n="5"]{grid-template-columns:repeat(5,minmax(0,1fr))}
.bb-kpis[data-n="6"],.bb-kpis[data-n="12"]{grid-template-columns:repeat(6,minmax(0,1fr))}
.bb-kpis[data-n="8"]{grid-template-columns:repeat(4,minmax(0,1fr))}
.bb-kpis[data-n="9"]{grid-template-columns:repeat(5,minmax(0,1fr))}
.bb-kpi{background:var(--panel);padding:11px 13px 10px;min-width:0;box-shadow:0 0 0 1px var(--line-soft)}
.bb-kpi-l{font-size:11.5px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:var(--muted);line-height:1.3}
.bb-kpi-v{font-size:21px;font-weight:700;color:var(--navy);line-height:1.2;margin-top:2px;font-variant-numeric:tabular-nums;letter-spacing:-.3px;overflow-wrap:anywhere}
.bb-kpi-n{font-size:12.5px;color:var(--muted);margin-top:1px;line-height:1.35}

/* the tooltip: dark navy, exact figures, never in the way of a click */
.bb-tip{position:absolute;z-index:40;width:232px;max-width:80vw;background:#12264d;color:#fff;border-radius:10px;padding:10px 12px;box-shadow:0 10px 28px rgba(13,33,73,.32),0 2px 6px rgba(13,33,73,.22);font-size:12.5px;line-height:1.35;pointer-events:none;opacity:0;visibility:hidden;transform:translateY(3px);transition:opacity .12s ease,transform .12s ease,visibility .12s}
.bb-tip-t{display:block;font-weight:700;font-size:12px;letter-spacing:.02em;color:#e8edf7;margin-bottom:6px;overflow-wrap:anywhere}
.bb-tip-row{display:flex;align-items:center;gap:7px;padding:1.5px 0}
.bb-tip-row i{width:8px;height:8px;border-radius:3px;flex:none;box-shadow:0 0 0 1px rgba(255,255,255,.4)}
.bb-tip-nm{flex:1;min-width:0;color:#c3cee2;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bb-tip-row b{font-variant-numeric:tabular-nums;white-space:nowrap}
.bb-tip-note{display:block;border-top:1px solid rgba(255,255,255,.16);margin-top:7px;padding-top:6px;color:#9fb0cc;font-size:12.5px}
.bb-col:hover .bb-tip,.bb-col:focus .bb-tip,.bb-bar:hover .bb-tip,.bb-bar:focus .bb-tip,.bb-segbar:hover .bb-tip,.bb-segbar:focus .bb-tip{opacity:1;visibility:visible;transform:none}

/* line charts: HTML axes (real text at every width), SVG lines */
.bb-chart{margin-top:6px}
.bb-plot{position:relative;height:162px;margin-left:38px;container-type:inline-size}
.bb-tall .bb-plot{height:198px}
.bb-plot>svg{position:absolute;inset:0;width:100%;height:100%;overflow:visible}
.bb-grid{position:absolute;left:0;right:0;border-top:1px solid #edf1f7;pointer-events:none}
.bb-grid-0{border-top-color:#d7deea}
.bb-grid span{position:absolute;right:calc(100% + 8px);top:-7px;width:30px;text-align:right;font-size:11.5px;color:var(--faint);font-variant-numeric:tabular-nums}
.bb-ref{position:absolute;left:0;right:0;border-top:1px dashed #aebbd2;pointer-events:none}
.bb-ref{z-index:2}
.bb-ref span{position:absolute;left:4px;top:-9px;font-size:11.5px;line-height:16px;font-weight:600;color:#55627a;background:#fff;border:1px dashed #aebbd2;border-radius:999px;padding:0 7px;box-shadow:0 1px 2px rgba(31,42,68,.08)}
.bb-pt{position:absolute;width:7px;height:7px;border-radius:50%;transform:translate(-50%,-50%);box-shadow:0 0 0 2px #fff;pointer-events:none}
.bb-col{position:absolute;top:0;bottom:0;outline:none;cursor:crosshair}
.bb-guide{position:absolute;left:var(--cx);top:1%;bottom:1%;border-left:1px dashed #93a3bd;opacity:0;pointer-events:none}
.bb-mark{position:absolute;left:var(--cx);width:10px;height:10px;border-radius:50%;background:#fff;border:2.5px solid;transform:translate(-50%,-50%);box-shadow:0 1px 4px rgba(13,33,73,.3);opacity:0;pointer-events:none;z-index:5}
.bb-col:hover .bb-guide,.bb-col:focus .bb-guide,.bb-col:hover .bb-mark,.bb-col:focus .bb-mark{opacity:1}
.bb-col .bb-tip{top:6px;left:calc(clamp(0px,calc(var(--f)*100cqw + var(--to,14px)),calc(100cqw - 232px)) - var(--cl)*100cqw)}
.bb-xaxis{position:relative;height:20px;margin-left:38px}
.bb-xaxis span{position:absolute;top:4px;transform:translateX(-50%);font-size:11.5px;color:var(--faint);white-space:nowrap;font-variant-numeric:tabular-nums}
.bb-xaxis .bb-x0{transform:none}
.bb-xaxis .bb-xn{transform:translateX(-100%)}
.bb-legend{display:flex;flex-wrap:wrap;gap:2px 8px;margin:6px 0 0 34px}
.bb-leg{position:relative;display:inline-flex;align-items:center;gap:6px;font-size:12px;color:var(--muted);cursor:pointer;padding:3px 6px;border-radius:7px;user-select:none}
.bb-leg:hover{background:#f2f5fa}
.bb-leg i{width:14px;height:3px;border-radius:2px;flex:none}
.bb-leg b{color:var(--navy);font-variant-numeric:tabular-nums}
.bb-leg input{position:absolute;opacity:0;width:1px;height:1px;margin:0}
.bb-leg:has(input:not(:checked)){opacity:.36}
.bb-leg:has(input:focus-visible){outline:2px solid var(--navy-2);outline-offset:1px}
.bb-chart:has(.bb-tgl-0:not(:checked)) .bb-s-0{display:none!important}
.bb-chart:has(.bb-tgl-1:not(:checked)) .bb-s-1{display:none!important}
.bb-chart:has(.bb-tgl-2:not(:checked)) .bb-s-2{display:none!important}
.bb-chart:has(.bb-tgl-3:not(:checked)) .bb-s-3{display:none!important}
.bb-chart:has(.bb-tgl-4:not(:checked)) .bb-s-4{display:none!important}
.bb-chart:has(.bb-tgl-5:not(:checked)) .bb-s-5{display:none!important}
.bb-chart:has(.bb-tgl-6:not(:checked)) .bb-s-6{display:none!important}
.bb-chart:has(.bb-tgl-7:not(:checked)) .bb-s-7{display:none!important}
.bb-chart:has(.bb-tgl-8:not(:checked)) .bb-s-8{display:none!important}
.bb-chart:has(.bb-tgl-9:not(:checked)) .bb-s-9{display:none!important}
.bb-chart:has(.bb-tgl-10:not(:checked)) .bb-s-10{display:none!important}
.bb-chart:has(.bb-tgl-11:not(:checked)) .bb-s-11{display:none!important}

/* bars */
.bb-bars{container-type:inline-size;display:flex;flex-direction:column;gap:1px;margin-top:2px}
.bb-bar{position:relative;display:grid;grid-template-columns:minmax(80px,36%) minmax(0,1fr) auto;gap:10px;align-items:center;padding:4.5px 6px;margin:0 -6px;border-radius:7px;outline:none}
.bb-bar:hover,.bb-bar:focus{background:#f4f7fb}
.bb-bar-nm{font-size:12.5px;font-weight:600;color:var(--ink);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bb-bar-tr{height:8px;background:#edf0f5;border-radius:99px;overflow:hidden}
.bb-bar-fl{display:block;height:100%;border-radius:99px;box-shadow:inset 0 1px 0 rgba(255,255,255,.38);min-width:0}
.bb-bar-vl{font-size:12.5px;font-weight:700;color:var(--navy);font-variant-numeric:tabular-nums;min-width:46px;text-align:right;white-space:nowrap}
.bb-bar .bb-tip{width:205px;bottom:calc(100% + 4px);left:clamp(0px,calc(var(--f)*100cqw - 102px),calc(100cqw - 205px))}
.bb-bar:first-child .bb-tip{bottom:auto;top:calc(100% + 4px)}

/* donut */
.bb-donut{display:flex;gap:18px;align-items:center;margin-top:4px}
.bb-donut-fig{position:relative;flex:none;line-height:0}
.bb-donut-c{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;pointer-events:none;line-height:1.15}
.bb-donut-c b{font-size:22px;color:var(--navy);font-variant-numeric:tabular-nums;letter-spacing:-.3px}
.bb-donut-c span{font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--faint)}
.bb-seg{transition:opacity .15s;cursor:pointer;outline:none}
.bb-donut-rows{flex:1;min-width:0;display:flex;flex-direction:column;gap:1px}
.bb-drow{display:grid;grid-template-columns:auto minmax(0,1fr) auto 40px;gap:8px;align-items:center;padding:6px 8px;border-radius:7px;font-size:13px;outline:none}
.bb-drow i{width:9px;height:9px;border-radius:3px}
.bb-drow-nm{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:var(--ink);font-weight:500}
.bb-drow b{font-variant-numeric:tabular-nums;color:var(--navy)}
.bb-drow-pc{color:var(--muted);text-align:right;font-variant-numeric:tabular-nums;font-size:12px}
.bb-dtip{position:absolute;left:50%;top:-6px;transform:translate(-50%,-100%);z-index:40;opacity:0;visibility:hidden;transition:opacity .12s,visibility .12s;pointer-events:none}
.bb-dtip .bb-tip{position:static;width:195px;opacity:1;visibility:visible;transform:none}
.bb-donut:has(.bb-seg:hover) .bb-seg,.bb-donut:has(.bb-seg:focus) .bb-seg,.bb-donut:has(.bb-drow:hover) .bb-seg,.bb-donut:has(.bb-drow:focus) .bb-seg{opacity:.22}
.bb-donut:has(.bb-seg-0:hover) .bb-seg-0,.bb-donut:has(.bb-seg-0:focus) .bb-seg-0,.bb-donut:has(.bb-drow-0:hover) .bb-seg-0,.bb-donut:has(.bb-drow-0:focus) .bb-seg-0{opacity:1}
.bb-donut:has(.bb-seg-0:hover) .bb-drow-0,.bb-donut:has(.bb-seg-0:focus) .bb-drow-0,.bb-drow-0:hover,.bb-drow-0:focus{background:#f4f7fb}
.bb-donut:has(.bb-seg-0:hover) .bb-dtip-0,.bb-donut:has(.bb-seg-0:focus) .bb-dtip-0,.bb-donut:has(.bb-drow-0:hover) .bb-dtip-0,.bb-donut:has(.bb-drow-0:focus) .bb-dtip-0{opacity:1;visibility:visible}
.bb-donut:has(.bb-seg-1:hover) .bb-seg-1,.bb-donut:has(.bb-seg-1:focus) .bb-seg-1,.bb-donut:has(.bb-drow-1:hover) .bb-seg-1,.bb-donut:has(.bb-drow-1:focus) .bb-seg-1{opacity:1}
.bb-donut:has(.bb-seg-1:hover) .bb-drow-1,.bb-donut:has(.bb-seg-1:focus) .bb-drow-1,.bb-drow-1:hover,.bb-drow-1:focus{background:#f4f7fb}
.bb-donut:has(.bb-seg-1:hover) .bb-dtip-1,.bb-donut:has(.bb-seg-1:focus) .bb-dtip-1,.bb-donut:has(.bb-drow-1:hover) .bb-dtip-1,.bb-donut:has(.bb-drow-1:focus) .bb-dtip-1{opacity:1;visibility:visible}
.bb-donut:has(.bb-seg-2:hover) .bb-seg-2,.bb-donut:has(.bb-seg-2:focus) .bb-seg-2,.bb-donut:has(.bb-drow-2:hover) .bb-seg-2,.bb-donut:has(.bb-drow-2:focus) .bb-seg-2{opacity:1}
.bb-donut:has(.bb-seg-2:hover) .bb-drow-2,.bb-donut:has(.bb-seg-2:focus) .bb-drow-2,.bb-drow-2:hover,.bb-drow-2:focus{background:#f4f7fb}
.bb-donut:has(.bb-seg-2:hover) .bb-dtip-2,.bb-donut:has(.bb-seg-2:focus) .bb-dtip-2,.bb-donut:has(.bb-drow-2:hover) .bb-dtip-2,.bb-donut:has(.bb-drow-2:focus) .bb-dtip-2{opacity:1;visibility:visible}
.bb-donut:has(.bb-seg-3:hover) .bb-seg-3,.bb-donut:has(.bb-seg-3:focus) .bb-seg-3,.bb-donut:has(.bb-drow-3:hover) .bb-seg-3,.bb-donut:has(.bb-drow-3:focus) .bb-seg-3{opacity:1}
.bb-donut:has(.bb-seg-3:hover) .bb-drow-3,.bb-donut:has(.bb-seg-3:focus) .bb-drow-3,.bb-drow-3:hover,.bb-drow-3:focus{background:#f4f7fb}
.bb-donut:has(.bb-seg-3:hover) .bb-dtip-3,.bb-donut:has(.bb-seg-3:focus) .bb-dtip-3,.bb-donut:has(.bb-drow-3:hover) .bb-dtip-3,.bb-donut:has(.bb-drow-3:focus) .bb-dtip-3{opacity:1;visibility:visible}
.bb-donut:has(.bb-seg-4:hover) .bb-seg-4,.bb-donut:has(.bb-seg-4:focus) .bb-seg-4,.bb-donut:has(.bb-drow-4:hover) .bb-seg-4,.bb-donut:has(.bb-drow-4:focus) .bb-seg-4{opacity:1}
.bb-donut:has(.bb-seg-4:hover) .bb-drow-4,.bb-donut:has(.bb-seg-4:focus) .bb-drow-4,.bb-drow-4:hover,.bb-drow-4:focus{background:#f4f7fb}
.bb-donut:has(.bb-seg-4:hover) .bb-dtip-4,.bb-donut:has(.bb-seg-4:focus) .bb-dtip-4,.bb-donut:has(.bb-drow-4:hover) .bb-dtip-4,.bb-donut:has(.bb-drow-4:focus) .bb-dtip-4{opacity:1;visibility:visible}
.bb-donut:has(.bb-seg-5:hover) .bb-seg-5,.bb-donut:has(.bb-seg-5:focus) .bb-seg-5,.bb-donut:has(.bb-drow-5:hover) .bb-seg-5,.bb-donut:has(.bb-drow-5:focus) .bb-seg-5{opacity:1}
.bb-donut:has(.bb-seg-5:hover) .bb-drow-5,.bb-donut:has(.bb-seg-5:focus) .bb-drow-5,.bb-drow-5:hover,.bb-drow-5:focus{background:#f4f7fb}
.bb-donut:has(.bb-seg-5:hover) .bb-dtip-5,.bb-donut:has(.bb-seg-5:focus) .bb-dtip-5,.bb-donut:has(.bb-drow-5:hover) .bb-dtip-5,.bb-donut:has(.bb-drow-5:focus) .bb-dtip-5{opacity:1;visibility:visible}
.bb-donut:has(.bb-seg-6:hover) .bb-seg-6,.bb-donut:has(.bb-seg-6:focus) .bb-seg-6,.bb-donut:has(.bb-drow-6:hover) .bb-seg-6,.bb-donut:has(.bb-drow-6:focus) .bb-seg-6{opacity:1}
.bb-donut:has(.bb-seg-6:hover) .bb-drow-6,.bb-donut:has(.bb-seg-6:focus) .bb-drow-6,.bb-drow-6:hover,.bb-drow-6:focus{background:#f4f7fb}
.bb-donut:has(.bb-seg-6:hover) .bb-dtip-6,.bb-donut:has(.bb-seg-6:focus) .bb-dtip-6,.bb-donut:has(.bb-drow-6:hover) .bb-dtip-6,.bb-donut:has(.bb-drow-6:focus) .bb-dtip-6{opacity:1;visibility:visible}
.bb-donut:has(.bb-seg-7:hover) .bb-seg-7,.bb-donut:has(.bb-seg-7:focus) .bb-seg-7,.bb-donut:has(.bb-drow-7:hover) .bb-seg-7,.bb-donut:has(.bb-drow-7:focus) .bb-seg-7{opacity:1}
.bb-donut:has(.bb-seg-7:hover) .bb-drow-7,.bb-donut:has(.bb-seg-7:focus) .bb-drow-7,.bb-drow-7:hover,.bb-drow-7:focus{background:#f4f7fb}
.bb-donut:has(.bb-seg-7:hover) .bb-dtip-7,.bb-donut:has(.bb-seg-7:focus) .bb-dtip-7,.bb-donut:has(.bb-drow-7:hover) .bb-dtip-7,.bb-donut:has(.bb-drow-7:focus) .bb-dtip-7{opacity:1;visibility:visible}

/* one worked day, one slim bar */
.bb-days{display:flex;flex-direction:column}
.bb-day{padding:7px 0 6px;border-bottom:1px solid var(--line-soft)}
.bb-day:last-child{border-bottom:0}
.bb-day-h{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;margin-bottom:4px}
.bb-day-h b{font-size:12.5px;color:var(--navy);white-space:nowrap;font-variant-numeric:tabular-nums}
.bb-day-h span{font-size:12.5px;color:var(--muted)}
.bb-daybar{display:flex;gap:1px;height:12px;border-radius:4px;background:#e2e8f1;container-type:inline-size}
.bb-segbar{position:relative;min-width:2px;height:100%;outline:none;cursor:pointer}
.bb-segbar:first-child{border-radius:4px 0 0 4px}
.bb-segbar:last-child{border-radius:0 4px 4px 0}
.bb-segbar:hover,.bb-segbar:focus{filter:brightness(1.14);z-index:6}
.bb-segbar .bb-tip{width:215px;bottom:calc(100% + 6px);left:calc(clamp(0px,calc(var(--f)*100cqw - 107px),calc(100cqw - 215px)) - var(--cl)*100cqw)}
.bb-day:first-child .bb-segbar .bb-tip{bottom:auto;top:calc(100% + 6px)}
.bb-swatches{display:flex;flex-wrap:wrap;gap:3px 14px;font-size:12.5px;color:var(--muted);margin:2px 0 8px}
.bb-more{margin-top:10px;border-top:1px solid var(--line-soft);padding-top:9px}
.bb-more>summary{cursor:pointer;font-size:12.5px;font-weight:600;color:var(--navy-2);list-style:none;display:inline-flex;align-items:center;gap:6px;padding:3px 6px;margin-left:-6px;border-radius:7px}
.bb-more>summary:hover{background:#f2f5fa}
.bb-more>summary::before{content:"›";font-size:15px;line-height:1;color:var(--faint);transition:transform .15s}
.bb-more[open]>summary::before{transform:rotate(90deg)}
.bb-more>summary::-webkit-details-marker{display:none}
/* a whole card folded away (owner, 11.12): the summary is the card
   header itself, one quiet meta line says what is inside, the
   chevron turns while it is open and a closed card leaves no tail */
.bb-fold>summary{list-style:none;cursor:pointer;display:flex;align-items:flex-start;gap:12px;border-radius:8px}
.bb-fold>summary::-webkit-details-marker{display:none}
.bb-fold>summary:focus-visible{outline:2px solid var(--navy-2);outline-offset:3px}
.bb-fold-t{flex:1 1 auto;min-width:0}
.bb-fold-t h3{margin-bottom:2px}
.bb-fold-m{flex:none;font-size:12px;color:var(--muted);padding-top:3px;white-space:nowrap;font-variant-numeric:tabular-nums}
.bb-fold-c{flex:none;font-size:19px;line-height:1;color:var(--faint);padding-top:1px;transition:transform .15s}
.bb-fold[open]>summary>.bb-fold-c{transform:rotate(90deg)}
.bb-fold-b{margin-top:10px}
media (max-width:640px){.bb-fold-m{white-space:normal;text-align:right}}
.bb-swatches i{display:inline-block;width:9px;height:9px;border-radius:3px;margin-right:5px;vertical-align:-1px}
/* the parts of a score: one tile each, never lines laid over lines
   (owner, 10.12 late).  The figure and its bar carry the state
   colour, the sparkline stays calm slate on the same 0-100 scale
   for every tile, so the weak part is found by scanning, not by
   untangling a legend */
.bb-kpi-note{font-size:12.5px;color:var(--faint);margin-top:5px;text-align:right}
.bb-team-h{display:flex;align-items:flex-start;justify-content:space-between;gap:14px;margin-bottom:8px}
.bb-team-v{text-align:right;flex:none;line-height:1.1}
.bb-team-v b{display:block;font-size:27px;font-weight:700;font-variant-numeric:tabular-nums;letter-spacing:-.5px}
.bb-team-v span{font-size:11.5px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--faint)}
.bb-parts-h{display:flex;align-items:baseline;justify-content:space-between;gap:6px 14px;flex-wrap:wrap;margin-top:14px;border-top:1px solid var(--line-soft);padding-top:12px}
.bb-parts-h b{font-size:13px;color:var(--navy)}
.bb-parts-h span{font-size:12.5px;color:var(--muted)}
.bb-tiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-top:9px}
.bb-tile{position:relative;border:1px solid var(--line-soft);border-radius:12px;background:#fbfcfe;padding:10px 12px 9px;outline:none}
.bb-tile:hover,.bb-tile:focus-within{z-index:30;border-color:#c9d4e6}
.bb-tile:focus-visible{outline:2px solid var(--navy-2);outline-offset:1px}
.bb-t-warn{background:#fdfaf1;border-color:#eee0bd}
.bb-t-bad{background:#fdf5f4;border-color:#efcfca}
.bb-tile-h{display:flex;align-items:baseline;justify-content:space-between;gap:8px;min-height:24px}
.bb-tile-h span{font-size:12.5px;font-weight:600;color:var(--ink);line-height:1.25}
.bb-tile-h b{font-size:20px;font-weight:700;color:var(--navy);font-variant-numeric:tabular-nums;letter-spacing:-.3px;white-space:nowrap}
.bb-t-good .bb-tile-h b,.bb-part .c-good{color:var(--green)}
.bb-t-warn .bb-tile-h b{color:var(--amber)}
.bb-t-bad .bb-tile-h b{color:var(--red)}
.bb-t-none .bb-tile-h b{color:var(--faint)}
.bb-tile-tr{height:6px;background:#e8edf4;border-radius:99px;overflow:hidden;margin:6px 0 8px}
.bb-tile-tr span{display:block;height:100%;border-radius:99px;background:var(--gray)}
.bb-t-good .bb-tile-tr span{background:var(--green)}
.bb-t-warn .bb-tile-tr span{background:#c79a2e}
.bb-t-bad .bb-tile-tr span{background:#c4554c}
.bb-tile-n{font-size:12.5px;color:var(--muted);line-height:1.35;margin-top:7px}
.bb-spark{position:relative;height:42px;container-type:inline-size;background:linear-gradient(#dfe7f1,#dfe7f1) 0 7%/100% 1px no-repeat,linear-gradient(#edf1f7,#edf1f7) 0 50%/100% 1px no-repeat,linear-gradient(#dfe7f1,#dfe7f1) 0 93%/100% 1px no-repeat}
.bb-spark>svg{position:absolute;inset:0;width:100%;height:100%;overflow:visible}
.bb-spark .bb-pt{width:6px;height:6px}
.bb-spark-0{background:linear-gradient(#e3e9f2,#e3e9f2) 0 93%/100% 1px no-repeat}
.bb-scol{position:absolute;top:0;bottom:0;outline:none;cursor:crosshair}
.bb-scol:hover .bb-guide,.bb-scol:focus .bb-guide,.bb-scol:hover .bb-mark,.bb-scol:focus .bb-mark{opacity:1}
.bb-scol:hover .bb-tip,.bb-scol:focus .bb-tip{opacity:1;visibility:visible;transform:none}
.bb-scol .bb-tip{width:182px;bottom:calc(100% + 7px);left:calc(clamp(var(--tmin,0px),calc(var(--f)*100cqw - 91px),calc(100cqw - 182px + var(--troom,0px))) - var(--cl)*100cqw)}
/* small multiples: each part its own chart, one shared percent scale */
.bb-dash .bb-grid-4{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-top:12px;align-items:start}
.bb-dash .bb-grid-4>.card{margin-top:0}
.bb-small .bb-plot{height:110px}
.bb-part .bb-tile-h b{font-size:19px}
.bb-tile-h b.c-good{color:var(--green)}.bb-tile-h b.c-warn{color:var(--amber)}
.bb-tile-h b.c-bad{color:var(--red)}.bb-tile-h b.c-grey{color:var(--faint)}
.bb-dash h2+.sub{color:var(--muted);font-size:12px;margin-top:2px}
.bb-dash .bb-how ul.plain{grid-template-columns:1fr 1fr;gap:5px 28px}
.bb-part-n{font-size:12.5px;color:var(--muted);line-height:1.35;min-height:16px;margin:1px 0 2px}
media (max-width:1180px){
.bb-tiles{grid-template-columns:repeat(2,minmax(0,1fr))}
.bb-dash .bb-grid-4{grid-template-columns:repeat(2,minmax(0,1fr))}
}
media (max-width:860px){
/* a tile tooltip may lean over its neighbour, never off the phone */
.bb-tile:nth-child(odd){--troom:42vw}
.bb-tile:nth-child(even){--tmin:-42vw}
.bb-spark{height:40px}
}
media (max-width:640px){
.bb-dash .bb-grid-4{grid-template-columns:minmax(0,1fr)}
.bb-tile{padding:9px 10px 8px}
.bb-tile-h b{font-size:18px}
.bb-tile-h span{font-size:12px}
.bb-dash .bb-how ul.plain{grid-template-columns:minmax(0,1fr)}
/* a phone axis keeps the ends and the middle, not a crowd */
.bb-xaxis span:nth-child(2):not(.bb-xn),.bb-xaxis span:nth-child(4):not(.bb-xn){display:none}
}
@media (max-width:1320px){
.bb-kpis[data-n="6"]{grid-template-columns:repeat(3,minmax(0,1fr))}
.bb-kpis[data-n="12"]{grid-template-columns:repeat(4,minmax(0,1fr))}
.bb-dash .bb-grid-3{grid-template-columns:repeat(2,minmax(0,1fr))}
}
@media (max-width:1100px){
.bb-kpis[data-n="5"],.bb-kpis[data-n="9"]{grid-template-columns:repeat(3,minmax(0,1fr))}
.bb-dash .bb-grid-21{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}
}
@media (max-width:860px){
.bb-dash .bb-grid-3,.bb-dash .bb-grid-21{grid-template-columns:minmax(0,1fr)}
.bb-kpis,.bb-kpis[data-n="4"],.bb-kpis[data-n="5"],.bb-kpis[data-n="6"],.bb-kpis[data-n="8"],.bb-kpis[data-n="9"],.bb-kpis[data-n="12"]{grid-template-columns:repeat(2,minmax(0,1fr))}
.bb-kpi{padding:10px 12px 9px}
.bb-kpi-v{font-size:19px}
.bb-plot{height:150px;margin-left:34px}
.bb-tall .bb-plot{height:178px}
.bb-xaxis{margin-left:34px}
.bb-legend{margin-left:0}
.bb-dash .card-pad{padding:13px 14px}
.bb-donut{gap:13px}
.bb-donut-fig svg{width:116px;height:116px}
.bb-bar{grid-template-columns:minmax(72px,34%) minmax(0,1fr) auto;gap:8px}
.bb-dash table:not(.keep-table)>tbody>tr{display:grid !important;grid-template-columns:1fr 1fr;gap:2px 14px;padding:9px 12px;margin:0 0 8px}
.bb-dash table:not(.keep-table)>tbody>tr>td{display:block !important;text-align:left;padding:2px 0 !important;font-size:13px}
.bb-dash table:not(.keep-table)>tbody>tr>td[data-label]::before{display:block;margin-bottom:1px}
.bb-dash table:not(.keep-table)>tbody>tr>td:first-child{grid-column:1/-1;font-size:14.5px}
.bb-dash tbody tr:hover td{background:none}
}
/* Dark theme last, so it wins over every light rule above (owner,
   13.12: the edit panels opened white in the dark theme). */
@media (prefers-color-scheme: dark){
:root{--bg:#0e1420;--panel:#172031;--ink:#e4e9f2;--muted:#a3afc2;--faint:#8e9bb1;--line:#2a3549;--line-soft:#222c3e;--navy:#dfe7f6;--navy-2:#c5d3ee;
--green-bg:#163525;--amber-bg:#3a2f16;--blue-bg:#1c2b47;--violet-bg:#2a2244;--gray-bg:#232c3b;--red-bg:#3a1d1b;--green:#6fd39b;--amber:#f0c060;--blue:#8fb0ec;--violet:#b9a2ee;--red:#ff8a7e;--gray:#aab5c7;
--shadow:none}
body{background:var(--bg);color:var(--ink)}
.topbar,.sidebar,.card,.bb-kpis,.attn-box,.view .card,.invite-card{background:var(--panel) !important}
.hotel-chip,.btn,.field select,.field input,.field textarea,input,select,textarea,.empty-note,.compare-hero,.seg,.role-switch{background:#1b2537 !important;color:var(--ink) !important;border-color:#33405a !important}
.btn.navy{background:#3557a0 !important;border-color:#3557a0 !important;color:#fff !important}
.btn.gold{background:#a37a25 !important;border-color:#a37a25 !important;color:#fff !important}
.btn.soft{background:#222e44 !important;color:#d3ddef !important}
.btn.danger{color:#ff8a7e !important}
.nav-item{color:var(--ink)}.nav-item:hover,.nav-item.active{background:#22304a !important}
.subtabs a:not(.btn):hover{background:#22304a}.subtabs a.on{background:#2a3a5a !important;color:#fff !important}
.monogram{border-color:#33405a;background:#24365e !important}
.row-edit[open] summary,.tabs-more[open] summary{background:#3557a0 !important;color:#fff !important}
.attn-box{border-color:#2a3549 !important}.attn-title{color:#9aa7bc !important}
.view-head h1,.card h3,.brand-name{color:#eef2f8}
th{color:var(--faint)}td{border-color:var(--line-soft)}
table.cards>tbody>tr:nth-child(even)>td{background:#1a2436}
table.cards>tbody>tr:hover>td{background:#1f2b40}
table.cards>thead>tr>th{background:var(--panel)}
@media (max-width:860px){table:not(.keep-table)>tbody>tr{background:var(--panel) !important}}
.room{background:#1b2537}.room .rt,.room .rb{color:#a3afc2}
.room.st-ready{background:#163525;border-color:#245b3c}.room.st-toclean{background:#3a2f16;border-color:#5d4a1f}
.room.st-cleaning{background:#1c2b47;border-color:#2f4a7c}.room.st-stayover{background:#2a2244;border-color:#463a73}
.room.st-dnd{background:#232c3b;border-color:#36425a}.room.st-oos{background:#3a1d1b;border-color:#6a312c}
.room.st-toclean .rn{color:#f0c060}
.status-tile.green{border-color:#245b3c}.status-tile.amber{border-color:#5d4a1f}.status-tile.blue{border-color:#2f4a7c}
.status-tile.violet{border-color:#463a73}.status-tile.gray{border-color:#36425a}.status-tile.red{border-color:#6a312c}
.attn{background:#3a2f16;border-color:#5d4a1f}.attn b{color:#f0c060}
.bb-tip,.bb-tooltip{background:#0b1220 !important}
[data-tip]::after{background:#e8eef8 !important;color:#14234a !important}
.bb-wkd{background:rgba(255,255,255,.035)}.bb-band{background:rgba(111,211,155,.09)}
.bb-ref span{background:#1b2537;color:#c5d0e2}
.row-edit-body,.more-body{background:#131c2b;border-color:#2a3549}
.btn.danger{background:#2a1a1c !important;border-color:#5a2a2a !important;color:#ff9b90 !important}
.tabs-more summary{background:#1b2537}
.tip-i{border-color:#4a5873;color:#a3afc2}
.flash.ok{background:#163525;color:#86e0ab}.flash.err{background:#3a1d1b;color:#ff9b90}
.invite-qr svg,.invite-qr{background:#fff;border-radius:8px}
.attn-row{border-color:#253045}.attn-row.red{color:#ff8f84}
table.cards>tbody>tr:nth-child(even)>td{background:#1a2436 !important}
table.cards>tbody>tr:hover>td{background:#1f2b40 !important}
table.cards>thead>tr>th{background:var(--panel) !important}
.bb-tile{background:#1b2537 !important;border-color:#2c384d !important}
.bb-chart path[stroke="#1f2a44"],.bb-chart path[stroke="#0d2149"]{stroke:#c5d3ee}
.bb-chart .bb-pt[style*="#1f2a44"]{background:#c5d3ee !important}
.main a:not(.btn):not(.nav-item):not(.attn-row):not(.room){color:#8fb0ec}
.tabs-more summary{background:#1b2537 !important;color:var(--ink) !important;border-color:#33405a !important}
.day-rooms tr.group td{background:#1d2738 !important;color:#a3afc2 !important}
.seg input:checked+span{background:#3557a0 !important;color:#fff !important}
.seg span{border-color:#33405a !important}
.mobile-nav{background:#131b29 !important;border-color:#2a3549 !important}
.mobile-nav a{color:#a3afc2 !important}.mobile-nav a.active{background:#22304a !important;color:#fff !important}
.me-link{background:#3557a0 !important;color:#fff !important}
.bell{background:none !important}
@media (max-width:860px){.topbar .hotel-chip{background:none !important;border:0 !important}}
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
    ("/day", "Plan the day", "day.manage", "fom-today", "Operations"),
    ("/plans", "Housekeepers' plans", "rooms.assign", "fom-today",
     "Operations"),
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
    # the whole statistics row lives in the section tabs (owner,
    # 10.12 evening: no floating buttons in the page head)
    ("/stats", "Overview", "stats.view", "gm-analytics", "Management"),
    ("/stats/team", "Team efficiency", "stats.view", "gm-analytics",
     "Management"),
    ("/stats/housekeepers", "Housekeepers", "stats.person", "gm-analytics",
     "Management"),
    ("/stats/rooms", "Rooms", "stats.view", "gm-analytics", "Management"),
    ("/stats/ops", "Operations", "stats.view", "gm-analytics",
     "Management"),
    ("/stats/maintenance", "Maintenance", "stats.view", "gm-analytics",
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
    ("/operator/move", "Server move", "platform.tech", "owner-system",
     "Platform"),
    ("/operator/mail", "Mail server", "platform.mail", "mail", "Platform"),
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
    # regrouped by purpose (client remark via the owner, 12.12): what
    # happens today, the rooms, proof of the work, repairs, what a shift
    # leaves for the next -- then stock and people, then the numbers,
    # then the setup.  The first four stay the phone's bottom bar.
    # owner, 13.12: Today and Rooms were half the same page -- one
    # section now: the live board first, planning the day next to it
    ("Today", "fom-today", ["/rooms", "/plans", "/day", "/floorplan",
                            "/guest-requests", "/alerts", "/announcements",
                            "/hk-setup", "/lost-found"]),
    # owner, 09.12: housekeepers' photos must be easy to find; checks
    # and photo remarks are the same kind of thing -- proof of the work
    ("Photos", "fom-evidence", ["/photos", "/room-inspections",
                                "/remarks"]),
    ("Repairs", "fom-maintenance", ["/tickets", "/maintenance-plan",
                                    "/rounds"]),
    ("Shift log", "fom-handover", ["/handover", "/day-log", "/incidents",
                                   "/night-audit"]),
    ("Stock", "owner-defs", ["/supplies", "/supplies/requests",
                             "/supplies/purchase", "/supplies/orders",
                             "/supplies/count", "/supplies/suppliers",
                             "/room-stock"]),
    ("People", "gm-people", ["/staff", "/staffing", "/training",
                             "/timesheets", "/payroll"]),
    ("Statistics", "gm-analytics", ["/stats", "/stats/team",
                                    "/stats/housekeepers", "/stats/rooms",
                                    "/stats/ops", "/stats/maintenance"]),
    ("Reports", "gm-reports", ["/reports", "/history"]),
    ("Settings", "gm-settings", ["/settings"]),
    ("Chain", "owner-hotels", ["/admin/hotels", "/admin/connect",
                               "/admin/operators"]),
    ("System", "owner-system", ["/operator", "/operator/hotel-checks",
                                "/operator/hotels", "/operator/errors",
                                "/operator/audit", "/operator/move",
                                "/operator/mail"]),
    ("Profile", "gm-settings", ["/profile"]),
]

# the sidebar's quiet headings: which zone each section sits in
NAV_ZONES = {
    "Today": "Work now", "Photos": "Work now",
    "Repairs": "Work now", "Shift log": "Work now",
    "Stock": "Supplies and people", "People": "Supplies and people",
    "Statistics": "Analysis", "Reports": "Analysis",
    "Settings": "Setup", "Chain": "Setup", "System": "Setup",
    "Profile": "Setup",
}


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


def section_tabs(account, groups, group, page, period=""):
    """The section's pages as one quiet row of tabs.  `period` is the
    from/to the page is looking at: the statistics and history tabs
    carry it, so walking the section never loses the dates."""
    if group is None:
        return ""
    if len(group[3]) < 2:
        return ""
    tabs, extra = [], []
    for i, (path, label) in enumerate(group[3]):
        href = path + period if period and (
            path.startswith("/stats") or path == "/history") else path
        on = path == page
        # on a phone a long row (Statistics has eight) filled the
        # screen before the first number: the first three and the open
        # one stay, the rest fold under More (owner remark, 12.12)
        # 12.12 late: past four pages a phone shows the open page and
        # More -- always one row, never a half-wrapped second line
        far = not on and len(group[3]) > PHONE_TABS
        tabs.append('<a class="%s" href="%s"%s>%s</a>' % (
            " ".join(c for c in ("on" if on else "", "far" if far else "")
                     if c), esc(href), helptips.attr(helptips.tab(path)),
            esc(_(label))))
        if far:
            extra.append('<a href="%s"%s>%s</a>' % (
                esc(href), helptips.attr(helptips.tab(path)),
                esc(_(label))))
    more = ('<details class="tabs-more"><summary>%s</summary><div>%s</div>'
            '</details>' % (esc(_("More")), "".join(extra))) if extra else ""
    return ('<nav class="subtabs" aria-label="%s">%s%s</nav>'
            % (esc(_(group[0])), "".join(tabs), more))


PHONE_TABS = 4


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
    return ('<div class="page-back"%s><a class="btn small back-button" '
            'href="%s"><span aria-hidden="true">←</span> %s</a></div>'
            % (helptips.attr(helptips.top("back")), esc(href),
               esc(_("Back"))))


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
           head_actions="", back="auto", period=""):
    lang = i18n.get_lang()
    links, mobile = [], []
    groups = nav_groups(account) if account else []
    group, page = current_group(groups, active or "")
    zone = None
    for n, (label, ico, first, _pages) in enumerate(groups):
        on = group is not None and group[0] == label
        if NAV_ZONES.get(label) != zone and len(groups) > 4:
            zone = NAV_ZONES.get(label)
            links.append('<div class="side-label">%s</div>' % esc(_(zone)))
        links.append('<a class="%s" href="%s"%s>%s<span>%s</span></a>'
                     % ("nav-item active" if on else "nav-item", first,
                        helptips.attr(helptips.tip(label), "side"),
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
    tabs = section_tabs(account, groups, group, page, period)
    if back == "auto":
        back = back_target(account, active or "")
    back_html = back_button(back)
    who = ""
    if account is not None:
        hotel = account.get("hotel_name") or ""
        platform = not account["hotel_id"]
        unread = account.get("_unread") or 0
        # one bell with its count, on the desktop as on the phone
        # (review 12.12: a word-button among four other word-buttons
        # read as one more control, not as "you have messages")
        bell = ('<a class="btn small bell" href="/notifications" aria-label='
                '"%s"%s><span aria-hidden="true" style="display:'
                'inline-flex">%s</span>%s</a>'
                % (esc(_("Notifications")),
                   helptips.attr(helptips.top("bell"), "end"),
                   _BELL, (' <b class="count">%d</b>' % unread)
                   if unread else "")) \
            if account.get("hotel_id") else ""
        phone_view = ('<a class="btn small desk-only" href="/m"%s>%s</a>'
                      % (helptips.attr(helptips.top("phone"), "end"),
                         esc(_("Phone view"))))
        me = ('<a class="me-link mob-only" href="/me" aria-label="%s">%s</a>'
              % (esc(_("Account")), esc((account["full_name"] or "?")[:1]
                                        .upper())))
        who = bell + phone_view + me + (
            '%s<div class="date-chip">%s</div>'
            '<div class="person"><span class="avatar">%s</span>'
            '<span><span class="p-role">%s</span><br>%s</span></div>'
            '<form method="post" action="/logout" class="inline desk-only">%s'
            '<button class="btn small" type="submit"%s>%s</button></form>'
            % ('' if platform else
               '<div class="hotel-chip"%s><span class="dot"></span>%s</div>'
               % (helptips.attr(helptips.top("hotel"), "end"), esc(hotel)),
               esc(account.get("_today_label", "")),
               esc((account["full_name"] or "?")[:1]),
               esc(roles_mod.title(account["role"])),
               esc(account["full_name"]), csrf_field(account),
               helptips.attr(helptips.top("signout"), "end"),
               esc(_("Sign out"))))
    flash_html = ""
    if flash:
        kind, text = flash
        flash_html = '<div class="flash %s">%s</div>' % (
            "err" if kind == "err" else "ok", esc(text))
    body = tip_buttons(body)
    head_actions = tip_buttons(head_actions)
    title = human_dates(title)
    sub = '<p>%s</p>' % esc(human_dates(subtitle)) if subtitle else ""
    brand_sub = _("Platform administration") if account and \
        not account["hotel_id"] else _("Hotel operations panel")
    return (
        '<!doctype html><html lang="%s"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, '
        'initial-scale=1, viewport-fit=cover">'
        '<title>%s · BellmanBoard</title><style>%s</style></head>'
        '<body><div class="app">'
        '%s<header class="topbar"><a class="brand" href="/" aria-label="%s">'
        '<div class="monogram" aria-hidden="true"%s>BB</div>'
        '<div class="brand-text"><div class="brand-name">BellmanBoard</div>'
        '<div class="brand-sub">%s</div></div></a>'
        '<div class="spacer"></div>%s</header>'
        '<nav class="mobile-nav">%s</nav>'
        '<div class="shell"><aside class="sidebar">%s</aside>'
        '<main class="main"><section class="view active">%s'
        '<div class="view-head"><div><h1>%s</h1>%s</div>'
        '<div class="spacer"></div>%s</div>%s%s%s'
        '</section></main></div></div></body></html>'
        % (lang, esc(title), css(), notice_banner(), esc(_("Home")),
           helptips.attr(helptips.top("logo")), esc(brand_sub), who,
           "".join(mobile),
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
        '<div class="card card-pad login-card">'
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


def post_button(account, action, fields, label, cls="btn small"):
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
    tip = helptips.field(label)
    return '<div class="field"><label%s>%s%s</label>%s%s</div>' % (
        helptips.attr(tip), esc(label),
        ' <i class="tip-i" aria-hidden="true">i</i>' if tip else "",
        inner, h)


_BTN = re.compile(r'<(button|a)\b((?:(?!data-tip)[^>])*)>([^<>]{2,60})</\1>')


# Buttons that only change what the page shows -- never what is stored.
# They step back to the quiet "soft" style, so a page has one clear main
# action (gold), its other actions (navy) and its view controls (soft)
# -- one rule everywhere (owner, 13.12).
_VIEW_BUTTONS = ("Show", "Filter", "Search", "Reset", "Refresh", "Older",
                 "Newer", "Show done")
_BTN_CLASS = re.compile(r'class="btn( small)? (navy|gold)"')


def _soften(attrs, label):
    if html.unescape(label.strip()) not in {_(k) for k in _VIEW_BUTTONS}:
        return attrs
    return _BTN_CLASS.sub(lambda m: 'class="btn%s soft"' % (m.group(1) or ""),
                          attrs)


def tip_buttons(html_text):
    """Action buttons explain themselves on hover (12.12): a button or
    a button-styled link whose words are in helptips.BUTTONS gets the
    bubble -- one pass over the page, no change at every call site."""
    def put(m):
        tag, attrs, label = m.groups()
        if tag == "a" and 'class="btn' not in attrs:
            return m.group(0)
        attrs = _soften(attrs, label)
        tip = helptips.button(html.unescape(label.strip()))
        return "<%s%s%s>%s</%s>" % (tag, attrs, helptips.attr(tip), label,
                                    tag)
    return _BTN.sub(put, html_text)


def card(inner, title="", sub="", extra_cls=""):
    head = ""
    if title:
        help_text = helptips.tip(title)
        title, sub = human_dates(title), human_dates(sub)
        head = '<h3>%s%s</h3>' % (esc(title), ' <i class="tip-i" aria-hidden'
                                  '="true">i</i>' if help_text else "")
        if sub:
            head += '<div class="sub">%s</div>' % esc(sub)
        head = '<div class="card-head" style="margin-bottom:10px"%s>%s</div>' \
            % (helptips.attr(help_text, "block"), head)
    return '<div class="card card-pad mt %s">%s%s</div>' % (
        extra_cls, head, inner)


_ISO_CELL = re.compile(r"^\d{4}-\d{2}-\d{2}( \d{2}:\d{2})?$")
_EMPTY_CELL = ("", "—", "-", "&mdash;")
_TAGS = re.compile(r"<[^>]+>")
_CONTROLS = re.compile(r"<(form|details|input|select|textarea|button)\b|"
                       r'class="btn')


_ISO_IN_TEXT = re.compile(r"(?<![\d-])(\d{4}-\d{2}-\d{2})(?![\d:T])")


def human_dates(text):
    """'2026-11-09 — 2026-12-08' -> '9 Nov — 8 Dec' in titles, subtitles
    and card heads (review 12.12: ISO dates read like code)."""
    if not text:
        return text
    return _ISO_IN_TEXT.sub(lambda m: clock.human(None, None, m.group(1)),
                            str(text))


def _cell(c):
    """A bare ISO date or 'date time' cell reads as '7 Dec' / '7 Dec
    17:20' and never wraps (review 12.12: four date styles in one
    panel, and dates broken over two lines in narrow columns)."""
    text = str(c)
    if _ISO_CELL.match(text):
        when = clock.human(None, None, text.replace(" ", "T"))
        return when, ' class="nw"'
    # on a phone a row is a card of two columns; a long text or a cell
    # with controls takes the whole width
    plain = _TAGS.sub("", text)
    if len(plain) > 30 or _CONTROLS.search(text):
        return c, ' class="wide"'
    return c, ""


def table(headers, rows, empty=None):
    if not rows:
        return '<div class="empty-note">%s</div>' % esc(
            empty or _("Nothing here yet."))
    # a column that is empty in every row says nothing: it is left out
    # (review 12.12: "Category —" down a whole stock list)
    keep = [i for i in range(len(headers))
            if len(rows) < 3 or any(
                i < len(r) and str(r[i]).strip() not in _EMPTY_CELL
                for r in rows)]
    if len(keep) < len(headers):
        width = len(headers)
        headers = [headers[i] for i in keep]
        rows = [[r[i] for i in keep if i < len(r)] + list(r[width:])
                for r in rows]
    head = "".join('<th>%s</th>' % esc(h) for h in headers)
    # data-label: on a phone each row becomes a card and every cell shows
    # its column name (owner, 09.12: no sideways scrolling anywhere)
    labels = [esc(h) for h in headers]
    out = []
    for r in rows:
        cells = []
        for i, c in enumerate(r):
            c, cls = _cell(c)
            cells.append('<td%s%s>%s</td>' % (
                (' data-label="%s"' % labels[i])
                if i < len(labels) and labels[i] else "", cls, c))
        out.append('<tr>%s</tr>' % "".join(cells))
    return ('<div class="table-wrap"><table class="cards"><thead><tr>%s'
            '</tr></thead><tbody>%s</tbody></table></div>'
            % (head, "".join(out)))


_STATUS_PATHS = {
    "ready": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "toclean": '<path d="M15 4l-5 5"/><path d="M8.5 10.5l5 5L10 21H5l-1.5-6z"/>',
    "cleaning": '<circle cx="12" cy="12" r="8"/><path d="M12 8v4.5l3 2"/>',
    "stayover": '<path d="M3 18V7M3 14h18v4M21 14a4 4 0 0 0-4-4h-7v4"/>',
    "dnd": '<circle cx="12" cy="12" r="8"/><path d="M8 12h8"/>',
    "oos": '<rect x="5.5" y="11" width="13" height="9" rx="1.5"/>'
           '<path d="M8.5 11V8.5a3.5 3.5 0 0 1 7 0V11"/>',
}


def status_icon(state, size=12):
    """A status told by shape as well as colour (owner, 13.12): a tick,
    a brush, a clock, a bed, a no-entry sign, a lock -- readable in
    bright sun and by people who do not tell red from green."""
    path = _STATUS_PATHS.get(state)
    if not path:
        return '<span class="dot"></span>'
    return ('<svg class="st-ico" aria-hidden="true" width="%d" height="%d" '
            'viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            'stroke-width="2.6" stroke-linecap="round" stroke-linejoin='
            '"round">%s</svg>' % (size, size, path))


def row_edit(label, *parts):
    """A row's controls folded under one button (review 12.12 / owner
    13.12): the list stays readable, the controls open in a small panel
    under the row.  parts: (title or "", html) pairs."""
    inner = "".join('<div>%s%s</div>' % (('<b>%s</b>' % esc(t)) if t else "",
                                          h) for t, h in parts if h)
    if not inner:
        return ""
    return ('<details class="row-edit"><summary class="btn small">%s'
            '</summary><div class="row-edit-body">%s</div></details>'
            % (esc(label), inner))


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
        from . import insightpages, mobilepages, statspages, stockpages
        statspages.register(self)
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
            down, notice = maintenance.state(app.db_path)
            _NOTICE.value = ((down or _(MAINTENANCE_TEXT), "down")
                             if down is not None else (notice, "plan"))
            if down is not None and method == "POST" and not (
                    path in ("/login", "/logout") or
                    path.startswith("/operator/move/")):
                # (signing in and the owner's move buttons -- among them
                # "maintenance off" -- keep working)
                # read-only while the data moves: the phone's queue keeps
                # its photos (it retries on 503); a form says so calmly
                if self.headers.get("X-BB-Queue") == "1":
                    return self._queue_answer(503, "retry",
                                              down or _(MAINTENANCE_TEXT))
                body = auth_card(_("Short maintenance"), (
                    '<p>%s</p>%s' % (esc(down or _(MAINTENANCE_TEXT)),
                                     back_button("/"))))
                return self._send(body, 503, headers={"Retry-After": "120"})
            route, params = app.match("GET" if method == "HEAD" else method,
                                      path)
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
                if not getattr(_NOTICE, "value", (None,))[0] or \
                        _NOTICE.value[1] == "plan":
                    # a planned move is announced a week ahead, in the
                    # reader's own hotel time (owner, 13.12)
                    planned = maintenance.plan_notice(
                        app.db_path, clock.hotel_tz(
                            conn, account["hotel_id"] if account else None),
                        translate=_)
                    if planned:
                        _NOTICE.value = (planned, "plan")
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
        # the dates this page looks at, for the section tabs
        dates = [self.query.get(k, "") for k in ("from", "to")]
        period = ("?from=%s&to=%s" % tuple(dates)
                  if all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", d or "")
                         for d in dates) else "")
        return layout(self.account, title, body, active or self.path,
                      subtitle, self.flash(), head_actions, back=back,
                      period=period)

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
