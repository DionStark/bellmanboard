"""Report screens (owner, 10.12): the archive every hotel role except
the housekeeper has, on the phone and on the desktop.

/m/reports and the top of /reports are the same archive -- the
department reports the system built by itself, the filled templates
and a person's own runs -- with a date and department filter and
pagination (the archive is kept for good, it has no ceiling).
Reading a report marks it read for that person only.  What a reader
sees is reports.visible_data, on the screen and in the download
alike: no time without timers.view, a technician's ticket lists are
his own and the unassigned ones, other people's lines only above the
department.
"""
import os
from urllib.parse import urlencode

from . import dailyreports, reports, services, xlsxio
from . import roles as roles_mod
from .i18n import _
from .mobilepages import _empty, _row, _screen
from .web import (Redirect, Response, card, csrf_field, esc, field,
                  human_dates, options, pill, post_button, table)

G, P = "GET", "POST"
PER_PAGE = 25
XLSX = ("application/vnd.openxmlformats-officedocument."
        "spreadsheetml.sheet")


def _filters(req):
    date = (req.query.get("date") or "").strip()
    if date:
        try:
            date = services._date(date)
        except ValueError:
            date = ""
    dept = req.query.get("dept") or ""
    if dept not in dailyreports.DEPARTMENTS and dept != "template":
        dept = ""
    try:
        page = max(1, int(req.query.get("page") or 1))
    except ValueError:
        page = 1
    return date, dept, page


def _page_runs(req, date, dept, page):
    total = reports.count_runs(req.conn, req.account, date or None,
                               dept or None)
    pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
    page = min(page, pages)
    rows = reports.runs_for(req.conn, req.account, date or None,
                            dept or None, limit=PER_PAGE,
                            offset=(page - 1) * PER_PAGE)
    return rows, total, page, pages


def _dept_options(dept):
    items = [(k, _(v["label"]))
             for k, v in dailyreports.DEPARTMENTS.items()]
    items.append(("template", _("Templates")))
    return options(items, dept, blank=_("All departments"))


def _title(run):
    title = reports.run_title(run)
    return _(title) if run["kind"] == "standard" else title


def _period(run):
    return run["period_to"] if run["period_from"] == run["period_to"] \
        else "%s — %s" % (run["period_from"], run["period_to"])


def _made_by(run):
    if run["generated_by"] and run["author"]:
        return run["author"]
    return _("BellmanBoard, by itself")


def _is_new(run, acc):
    return not run["my_read_at"] and run["trigger"] != "backfill" \
        and run["generated_by"] != acc["id"]


def _pager(action, date, dept, page, pages):
    if pages <= 1:
        return ""
    def link(n, label):
        q = {k: v for k, v in (("date", date), ("dept", dept),
                               ("page", n)) if v}
        return '<a class="btn small" href="%s?%s">%s</a>' % (
            action, esc(urlencode(q)), esc(label))
    out = ['<div class="mt" style="display:flex;gap:8px;flex-wrap:wrap;'
           'align-items:center">']
    if page > 1:
        out.append(link(page - 1, _("Newer")))
    out.append('<span class="sub">%s</span>'
               % esc(_("Page %d of %d") % (page, pages)))
    if page < pages:
        out.append(link(page + 1, _("Older")))
    out.append("</div>")
    return "".join(out)


def _value(value):
    if value is None:
        return _(reports.NO_DATA)
    if isinstance(value, str):
        return _(value)
    return str(value)


# ------------------------------------------------------------- the phone

def page_mobile_reports(req):
    acc = req.account
    date, dept, page = _filters(req)
    rows, total, page, pages = _page_runs(req, date, dept, page)
    form = ('<form method="get" action="/m/reports" class="card">%s%s'
            '<button class="btn navy" type="submit" style="width:100%%">'
            '%s</button></form>'
            % (field(_("Date"), '<input type="date" name="date" '
                     'value="%s">' % esc(date)),
               field(_("Department"), '<select name="dept">%s</select>'
                     % _dept_options(dept)), esc(_("Show"))))
    body, current = [], None
    for run in rows:
        if run["period_to"] != current:
            if current is not None:
                body.append("</div>")
            current = run["period_to"]
            body.append('<h3 class="mt">%s</h3><div class="card list">'
                        % esc(current))
        body.append(_row(
            "/m/reports/%d" % run["id"], esc(_title(run)),
            esc("%s · %s" % (_period(run), _made_by(run))),
            pill(_("new"), "green") if _is_new(run, acc) else ""))
    if current is not None:
        body.append("</div>")
    listing = "".join(body) or ('<div class="card">%s</div>' % _empty(_(
        "No reports yet. The day's reports are built by themselves "
        "after the night audit, or in the morning.")))
    return _screen(req, form + listing
                   + _pager("/m/reports", date, dept, page, pages),
                   _("Reports"))


def _snapshot_phone(data):
    out = []
    if data.get("empty"):
        out.append('<div class="card pad">%s</div>'
                   % esc(_("Nothing was recorded in this period.")))
    kv = "".join(
        '<span>%s</span><b>%s%s</b>' % (
            esc(_(k["label"])), esc(_value(k["value"])),
            ' <span class="muted small">n=%d</span>' % k["n"]
            if k.get("n") is not None else "")
        for k in data.get("kpis", []))
    if kv:
        out.append('<div class="card pad"><div class="kv">%s</div></div>'
                   % kv)
    people = data.get("people") or {}
    if people.get("rows"):
        lines = []
        for r in people["rows"]:
            cells = " · ".join(
                "%s: %s" % (_(c["label"]), _value(v))
                for c, v in zip(people["columns"], r["cells"]))
            lines.append('<div class="item"><b>%s</b><div class="muted '
                         'small">%s</div></div>'
                         % (esc(r["name"]), esc(cells)))
        out.append('<h3 class="mt">%s</h3><div class="card">%s</div>'
                   % (esc(_("By person")), "".join(lines)))
    for lst in data.get("lists", []):
        if not lst["rows"]:
            continue
        lines = ['<div class="item">%s</div>'
                 % esc(" · ".join(_value(c) for c in r["cells"]
                                  if c not in ("", None)))
                 for r in lst["rows"]]
        if lst.get("truncated"):
            lines.append('<div class="item muted">%s</div>' % esc(
                _("Showing %d of %d.") % (len(lst["rows"]),
                                          lst["total"])))
        out.append('<h3 class="mt">%s</h3><div class="card">%s</div>'
                   % (esc(_(lst["title"])), "".join(lines)))
    for note in data.get("notes", []):
        out.append('<div class="pad muted small">%s</div>' % esc(_(note)))
    return "".join(out)


def _template_phone(rows):
    lines = []
    for r in rows:
        if r.get("heading") or r.get("value") == "":
            lines.append('<div class="item"><b>%s</b></div>'
                         % esc(r["label"]))
        else:
            lines.append('<div class="item"><div class="kv"><span>%s'
                         '</span><b>%s</b></div></div>'
                         % (esc(r["label"]), esc(_value(r["value"]))))
    return '<div class="card">%s</div>' % "".join(lines)


def page_mobile_report(req):
    run = reports.visible_run(req.conn, req.account, req.int_param("id"))
    reports.mark_read(req.conn, req.account, run["id"])
    data = reports.visible_data(req.conn, req.account, run)
    body = ('<div class="pad muted">%s · %s</div>'
            % (esc(_period(run)), esc(_made_by(run))))
    body += _snapshot_phone(data) if isinstance(data, dict) \
        else _template_phone(data)
    body += ('<a class="btn navy mt" style="width:100%%" '
             'href="/reports/file/%d">%s</a>'
             % (run["id"], esc(_("Download"))))
    return _screen(req, body, _title(run), back="/m/reports")


# ----------------------------------------------------------- the desktop

RP_CSS = (
    ".rp-own{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(0,1fr)"
    ";gap:16px;align-items:center;background:var(--panel);border:1px solid "
    "var(--gold);border-radius:14px;padding:16px 18px;margin-bottom:16px}"
    ".rp-own h3{margin:0 0 6px;font-size:16px}.rp-own ol{margin:0;padding-"
    "left:18px;font-size:13px;color:var(--muted);line-height:1.5}.rp-own "
    "form{display:flex;flex-direction:column;gap:8px}.rp-own input{padding:"
    "8px 10px;border-radius:8px;border:1px solid var(--line);background:"
    "var(--panel);color:var(--ink);font:inherit;font-size:13px}.rp-own "
    ".btn{align-self:flex-start}@media (max-width:760px){.rp-own{grid-"
    "template-columns:1fr}}"
    ".rp-top{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,"
    "1fr));gap:12px;margin-bottom:16px}.rp-act{background:var(--panel);border"
    ":1px solid var(--line);border-radius:14px;padding:14px 16px;display:flex"
    ";flex-direction:column;gap:8px}.rp-act h4{margin:0;font-size:15px;color:"
    "var(--ink)}.rp-act p{margin:0;font-size:12.5px;color:var(--muted);line-"
    "height:1.4}.rp-act form{display:flex;flex-wrap:wrap;gap:8px;align-items:"
    "end;margin-top:auto}.rp-act .field{margin:0}.rp-act .btn{margin-top:auto"
    ";align-self:flex-start}.rp-act input,.rp-act select,.rp-head input,"
    ".rp-head select{padding:7px 9px;border-radius:8px;border:1px solid "
    "var(--line);font:inherit;font-size:13px;background:var(--panel);color:"
    "var(--ink)}.rp-act .btn{margin-top:0}"
    ".rp-arch{background:var(--panel);border:1px solid var(--line);border-"
    "radius:14px;overflow:hidden;margin-bottom:16px}.rp-head{display:flex;"
    "flex-wrap:wrap;gap:10px;align-items:center;padding:12px 16px;border-"
    "bottom:1px solid var(--line)}.rp-head h3{margin:0;font-size:16px}.rp-"
    "head form{display:flex;gap:8px;align-items:center;margin-left:auto;flex-"
    "wrap:wrap}.rp-head input,.rp-head select{padding:6px 9px;font-size:13px}"
    ".rp-day{padding:8px 16px 4px;font-size:12px;font-weight:700;letter-"
    "spacing:.05em;text-transform:uppercase;color:var(--muted);background:"
    "var(--line-soft)}.rp-row{display:grid;grid-template-columns:minmax(0,1fr"
    ") 150px 160px auto;gap:12px;align-items:center;padding:9px 16px;border-"
    "top:1px solid var(--line-soft);font-size:13.5px}.rp-row:hover{"
    "background:var(--line-soft)}.rp-row a.t{font-weight:600;color:var(--ink"
    ");text-decoration:none}.rp-row a.t:hover{text-decoration:underline}.rp-"
    "row .sub{font-size:12px}.rp-row .acts{display:flex;gap:6px;justify-"
    "content:flex-end}.rp-dept{display:inline-block;font-size:11.5px;padding:"
    "2px 8px;border-radius:999px;background:var(--blue-bg);color:var(--blue)"
    "}.rp-empty{padding:22px 16px;color:var(--muted);text-align:center}.rp-"
    "pager{padding:10px 16px}"
    ".rp-tpls{display:grid;grid-template-columns:repeat(auto-fill,minmax("
    "320px,1fr));gap:12px;margin-bottom:16px}.rp-tpl{background:var(--panel)"
    ";border:1px solid var(--line);border-radius:14px;padding:14px 16px;"
    "display:flex;flex-direction:column;gap:10px}.rp-tpl h4{margin:0;font-"
    "size:15px}.rp-tpl .gen{display:flex;gap:8px;flex-wrap:wrap;align-items:"
    "center}.rp-tpl .gen select{padding:6px 9px;font-size:13px}.rp-tpl "
    "details>summary{cursor:pointer;font-size:13px;color:var(--muted)}"
    ".rp-fold{background:var(--panel);border:1px solid var(--line);border-"
    "radius:14px;padding:12px 16px;margin-bottom:12px}.rp-fold>summary{"
    "cursor:pointer;font-weight:700}.rp-fold[open]>summary{margin-bottom:"
    "12px}"
    "@media (max-width:760px){.rp-row{grid-template-columns:minmax(0,1fr) "
    "auto}.rp-row .p,.rp-row .who{display:none}.rp-head form{margin-left:0}}")


def archive_card(req):
    """The report archive: one list grouped by day, the filters in its
    header (owner, 13.12: the old page was a pile of forms)."""
    acc, conn = req.account, req.conn
    date, dept, page = _filters(req)
    rows, total, page, pages = _page_runs(req, date, dept, page)
    form = ('<form method="get" action="/reports"><input type="date" name='
            '"date" value="%s" aria-label="%s"><select name="dept" aria-label'
            '="%s">%s</select><button class="btn small navy" type="submit">%s'
            '</button>%s</form>' % (
                esc(date), esc(_("Date")), esc(_("Department")),
                _dept_options(dept), esc(_("Show")),
                ' <a class="btn small" href="/reports">%s</a>' % esc(
                    _("Reset")) if date or dept else ""))
    above = reports.recipients(conn, acc)
    lines, day = [], None
    for run in rows:
        made = (run["created_at"] or "")[:10]
        if made != day:
            day = made
            lines.append('<div class="rp-day">%s</div>' % esc(
                human_dates(made) if made else ""))
        acts = ('<a class="btn small" href="/reports/file/%d" title="%s">'
                '%s</a>' % (run["id"], esc(_("Download")), esc(_("Download"))))
        if run["generated_by"] == acc["id"] and above:
            acts += post_button(
                acc, "/reports/send", {"id": run["id"]},
                _("Send to %s") % ", ".join(roles_mod.title(x)
                                            for x in above))
        lines.append(
            '<div class="rp-row"><div><a class="t" href="/reports/run/%d">%s'
            '</a>%s<span class="sub" style="display:block">%s</span></div>'
            '<div class="p"><span class="rp-dept">%s</span></div><div class='
            '"who sub">%s</div><div class="acts">%s</div></div>' % (
                run["id"], esc(_title(run)),
                " " + pill(_("new"), "green") if _is_new(run, acc) else "",
                esc(_period(run)),
                esc(_(dailyreports.DEPARTMENTS[run["department"]]["label"])
                    if run["department"] in dailyreports.DEPARTMENTS
                    else _("Template")), esc(_made_by(run)), acts))
    inbox = reports.inbox_count(conn, acc)
    return (
        '<section class="rp-arch"><div class="rp-head"><h3>%s</h3><span '
        'class="sub">%s</span>%s</div>%s<div class="rp-pager">%s</div>'
        '</section>' % (
            esc(_("Report archive")),
            esc((_("%d new for you") % inbox + " · " if inbox else "")
                + _("%d reports") % total), form,
            "".join(lines) or '<div class="rp-empty">%s</div>' % esc(_(
                "No reports yet. The day's reports are built by themselves "
                "after the night audit, or in the morning.")),
            _pager("/reports", date, dept, page, pages)))


def quick_actions(req):
    """The two or three things people come to Reports for, side by side."""
    acc, conn = req.account, req.conn
    today = req.today()
    out = []
    if roles_mod.has_cap(acc, "reports.view"):
        out.append(
            '<div class="rp-act"><h4>%s</h4><p>%s</p><a class="btn gold" '
            'href="/reports/daily">%s</a></div>' % (
                esc(_("Daily summary")), esc(_(
                    "Cleaned, not ready, DND and refused service, checks, "
                    "repairs, overtime, shifts closed by the system — with "
                    "charts and an xlsx file.")), esc(_("Open"))))
    mine = [(k, _(v["label"]))
            for k, v in dailyreports.DEPARTMENTS.items()
            if acc["role"] in dailyreports.department_audience(
                conn, acc["hotel_id"], k)
            or roles_mod.has_cap(acc, "reports.manage_templates")]
    if mine:
        out.append(
            '<div class="rp-act"><h4>%s</h4><p>%s</p><form method="post" '
            'action="/reports/standard">%s<select name="department" aria-'
            'label="%s">%s</select><input type="date" name="from" value="%s"'
            ' aria-label="%s"><input type="date" name="to" value="%s" aria-'
            'label="%s"><button class="btn navy" type="submit">%s</button>'
            '</form></div>' % (
                esc(_("A department report for a period")), esc(_(
                    "Up to 366 days, from the real data. Yours until you "
                    "send it up.")), csrf_field(acc), esc(_("Department")),
                options(mine), esc(today[:8] + "01"), esc(_("From")),
                esc(today), esc(_("To")), esc(_("Generate"))))
    return '<div class="rp-top">%s</div>' % "".join(out) if out else ""


def tools_fold(req):
    """Rarely used: rebuilding a day."""
    acc = req.account
    if not roles_mod.has_cap(acc, "reports.manage_templates"):
        return ""
    return (
        '<details class="rp-fold"><summary>%s</summary><form method="post" '
        'action="/reports/rebuild" style="display:flex;gap:8px;align-items:'
        'end;flex-wrap:wrap">%s%s<button class="btn small" type="submit">%s'
        '</button></form><p class="sub">%s</p></details>' % (
            esc(_("Rebuild one day")), csrf_field(acc),
            field(_("Date"), '<input type="date" name="date" value="%s">'
                  % esc(req.today())), esc(_("Rebuild the day")),
            esc(_("The same reports, counted again from the data as it "
                  "stands now."))))

def _snapshot_desktop(data):
    out = []
    if data.get("empty"):
        out.append(card('<div class="empty-note">%s</div>' % esc(
            _("Nothing was recorded in this period."))))
    out.append(card(table(
        [_("Figure"), _("Value"), ""],
        [[esc(_(k["label"])), esc(_value(k["value"])),
          "n=%d" % k["n"] if k.get("n") is not None else ""]
         for k in data.get("kpis", [])])))
    people = data.get("people") or {}
    if people.get("rows"):
        out.append(card(table(
            [_("Person")] + [_(c["label"]) for c in people["columns"]],
            [[esc(r["name"])] + [esc(_value(c)) for c in r["cells"]]
             for r in people["rows"]]), _("By person")))
    for lst in data.get("lists", []):
        if not lst["rows"]:
            continue
        sub = _("Showing %d of %d.") % (len(lst["rows"]), lst["total"]) \
            if lst.get("truncated") else ""
        out.append(card(table(
            [_(c) for c in lst["columns"]],
            [[esc(_value(c)) for c in r["cells"]] for r in lst["rows"]]),
            _(lst["title"]), sub))
    for note in data.get("notes", []):
        out.append('<div class="sub mt">%s</div>' % esc(_(note)))
    return "".join(out)


def page_run(req):
    run = reports.visible_run(req.conn, req.account, req.int_param("id"))
    reports.mark_read(req.conn, req.account, run["id"])
    data = reports.visible_data(req.conn, req.account, run)
    if isinstance(data, dict):
        body = _snapshot_desktop(data)
    else:
        body = card(table(
            [_("Row"), _("Value")],
            [[esc(r["label"]),
              "" if r.get("heading") else esc(_value(r.get("value")))]
             for r in data]))
    acts = ('<a class="btn navy" href="/reports/file/%d">%s</a>'
            % (run["id"], esc(_("Download"))))
    above = reports.recipients(req.conn, req.account)
    if run["generated_by"] == req.account["id"] and above:
        acts += " " + post_button(
            req.account, "/reports/send", {"id": run["id"]},
            _("Send to %s") % ", ".join(roles_mod.title(x)
                                        for x in above))
    return req.page(_title(run), acts + body, active="/reports",
                    subtitle="%s · %s" % (_period(run), _made_by(run)))


def act_standard(req):
    run_id = dailyreports.manual_standard(
        req.conn, req.account, req.f("department"), req.f("from"),
        req.f("to"))
    raise Redirect("/reports/run/%d" % run_id,
                   ("ok", _("Report generated.")))


def act_rebuild(req):
    dailyreports.rebuild_day(req.conn, req.account, req.f("date"),
                             req.h.server.app.storage_dir)
    raise Redirect("/reports?date=%s" % req.f("date"),
                   ("ok", _("The day was rebuilt.")))


def report_file(req):
    """One download for every kind: a standard report is made on the
    fly from the snapshot cut to this reader; a template serves its
    stored file only to a reader who may see all of it, otherwise the
    same cut is written fresh."""
    run = reports.get_run_for_download(req.conn, req.account,
                                       req.int_param("id"))
    data = reports.visible_data(req.conn, req.account, run)
    if isinstance(data, dict):
        blob = xlsxio.write_rows(dailyreports.standard_rows(run, data),
                                 _title(run)[:30])
    else:
        path = os.path.join(req.h.server.app.storage_dir,
                            os.path.basename(run["stored_name"] or ""))
        if roles_mod.has_cap(req.account, "timers.view") and \
                run["stored_name"] and os.path.isfile(path):
            with open(path, "rb") as fh:
                blob = fh.read()
        else:
            blob = xlsxio.write_rows(
                reports.template_sheet(
                    req.conn, run["hotel_id"], _title(run),
                    run["period_from"], run["period_to"],
                    [dict(r, value=_value(r.get("value"))
                          if not r.get("heading") else "")
                     for r in data]),
                _title(run)[:30])
    name = "report-%s-%s.xlsx" % (run["period_from"], run["period_to"])
    return Response(blob, 200, XLSX,
                    {"Content-Disposition":
                     'attachment; filename="%s"' % name})


def register(app):
    app.add(G, "/m/reports", "HOTEL:reports.archive",
            page_mobile_reports)
    app.add(G, r"/m/reports/(?P<id>\d+)", "HOTEL:reports.archive",
            page_mobile_report)
    app.add(G, r"/reports/run/(?P<id>\d+)", "HOTEL:reports.archive",
            page_run)
    app.add(P, "/reports/standard", "HOTEL:reports.archive",
            act_standard)
    app.add(P, "/reports/rebuild", "HOTEL:reports.manage_templates",
            act_rebuild)
