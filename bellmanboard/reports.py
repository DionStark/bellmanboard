"""Report templates (GM) and the reporting pyramid.

1. The GM uploads an existing, finished report (.xlsx, .csv or text).
2. The system learns its shape: the rows in order, each with its label.
   Every label is matched to a known metric by keywords; the GM can
   correct any row's metric.  Rows that are headings stay headings.
3. The GM assigns the template to roles.
4. A role generates the report for a free period: an .xlsx of the SAME
   rows, filled with the hotel's real numbers.  A row without a metric
   says "no data" -- numbers are never invented.
5. Sending delivers it to the nearest superior enabled in the hotel
   (the pyramid); the GM has every report.  A copy is queued by e-mail
   to the superior accounts.
"""
import csv
import io
import json
import os
import secrets

from . import clock, mailer, roles as roles_mod, services, stats, xlsxio

NO_DATA = "no data"

KEYWORDS = [
    ("within_standard_pct", ("within standard", "within std", "on time")),
    ("avg_clean_minutes", ("average clean", "avg clean", "average time",
                           "avg time")),
    ("over_standard", ("over standard", "late")),
    ("cleans_checkout", ("check-out", "checkout", "departure")),
    ("cleans_stayover", ("stayover", "stay-over", "stay over")),
    ("cleans_arrival", ("arrival",)),
    ("rooms_returned", ("returned", "re-clean", "reclean")),
    ("tickets_opened", ("tickets opened", "repairs opened",
                        "new tickets")),
    ("tickets_closed", ("tickets closed", "repairs closed", "repairs done",
                        "fixed")),
    ("tickets_open_now", ("open tickets", "open repairs", "pending repairs",
                          "out of order")),
    ("guest_requests_total", ("guest request", "requests", "complaint")),
    ("laundry_loads", ("laundry loads", "loads")),
    ("laundry_minutes", ("laundry time", "laundry minutes", "laundry")),
    ("public_area_minutes", ("public area", "lobby", "zones")),
    ("spot_checks_done", ("spot checks done", "spot check", "inspections")),
    ("spot_checks_missed", ("missed",)),
    ("incidents", ("incident",)),
    ("minibar_revenue", ("minibar", "mini-bar", "mini bar")),
    ("cleans_total", ("rooms cleaned", "total cleans", "cleaned",
                      "total rooms", "cleans")),
]


def guess_metric(label):
    low = (label or "").lower()
    for metric, words in KEYWORDS:
        if any(w in low for w in words):
            return metric
    return ""


def _rows_from_upload(filename, data):
    name = (filename or "").lower()
    if name.endswith(".xlsx"):
        return xlsxio.read_rows(data)
    text = data.decode("utf-8-sig", "replace")
    if name.endswith(".csv") or text.count(",") >= text.count("\n") > 0:
        return [row for row in csv.reader(io.StringIO(text))][:2000]
    return [[line] for line in text.splitlines()][:2000]


def learn_layout(filename, data):
    """Learn the report's rows: each row keeps its label; a row whose
    other cells were numbers becomes a metric row with a guessed
    metric; a row with only text is a heading."""
    layout = []
    for row in _rows_from_upload(filename, data):
        cells = [str(c).strip() for c in row]
        if not any(cells):
            continue
        label = next((c for c in cells if c and not _is_number(c)), "")
        has_number = any(_is_number(c) for c in cells if c)
        metric = guess_metric(label)
        if not label:
            continue
        layout.append({"label": label[:120],
                       "metric": metric if (has_number or metric) else "",
                       "heading": not has_number and not metric})
    if not layout:
        raise ValueError("the sample has no rows the system can read")
    return layout[:300]


def _is_number(value):
    try:
        float(str(value).replace(",", "").replace("%", "").replace("$", ""))
        return True
    except ValueError:
        return False


def create_template(conn, account, name, filename, data):
    services.require_cap(account, "reports.manage_templates")
    layout = learn_layout(filename, data)
    cur = conn.execute(
        "INSERT INTO report_templates(hotel_id, name, source_name, layout, "
        "created_by, created_at) VALUES (?,?,?,?,?,?)",
        (account["hotel_id"], services._text(name, 120, "name"),
         os.path.basename(filename or "")[:120], json.dumps(layout),
         account["id"], clock.iso()))
    conn.commit()
    return cur.lastrowid


def set_row_metric(conn, account, template_id, row_index, metric):
    services.require_cap(account, "reports.manage_templates")
    tpl = services._row(conn, "report_templates", template_id,
                        account["hotel_id"])
    if metric and metric not in stats.METRIC_LABELS:
        raise ValueError("unknown metric")
    layout = json.loads(tpl["layout"])
    idx = int(row_index)
    if not 0 <= idx < len(layout):
        raise ValueError("bad row")
    layout[idx]["metric"] = metric
    layout[idx]["heading"] = not metric
    conn.execute("UPDATE report_templates SET layout=? WHERE id=?",
                 (json.dumps(layout), tpl["id"]))
    conn.commit()


def assign_template(conn, account, template_id, role, assigned=True):
    services.require_cap(account, "reports.manage_templates")
    tpl = services._row(conn, "report_templates", template_id,
                        account["hotel_id"])
    if role not in services.hotel_enabled_roles(conn, account["hotel_id"]):
        raise ValueError("role not enabled for this hotel")
    if role in roles_mod.NO_PANEL:
        raise ValueError("this role has no panel")
    if assigned:
        conn.execute("INSERT OR IGNORE INTO report_template_roles("
                     "template_id, role) VALUES (?,?)", (tpl["id"], role))
    else:
        conn.execute("DELETE FROM report_template_roles WHERE "
                     "template_id=? AND role=?", (tpl["id"], role))
    conn.commit()


def set_template_active(conn, account, template_id, active):
    services.require_cap(account, "reports.manage_templates")
    tpl = services._row(conn, "report_templates", template_id,
                        account["hotel_id"])
    conn.execute("UPDATE report_templates SET active=? WHERE id=?",
                 (1 if active else 0, tpl["id"]))
    conn.commit()


def visible_templates(conn, account):
    services.require_cap(account, "reports.view")
    if roles_mod.has_cap(account, "reports.manage_templates"):
        return conn.execute(
            "SELECT * FROM report_templates WHERE hotel_id=? AND "
            "deleted_at='' ORDER BY active DESC, name",
            (account["hotel_id"],)).fetchall()
    return conn.execute(
        "SELECT t.* FROM report_templates t JOIN report_template_roles r "
        "ON r.template_id = t.id WHERE t.hotel_id=? AND t.active=1 "
        "AND t.deleted_at='' AND r.role=? ORDER BY t.name",
        (account["hotel_id"], account["role"])).fetchall()


def rename_template(conn, account, template_id, name):
    services.require_cap(account, "reports.manage_templates")
    tpl = services._row(conn, "report_templates", template_id,
                        account["hotel_id"])
    conn.execute("UPDATE report_templates SET name=? WHERE id=?",
                 (services._text(name, 120, "name"), tpl["id"]))
    conn.commit()


def replace_sample(conn, account, template_id, filename, data):
    """Learn the layout again from a new sample; the name, the role
    assignments and the past reports stay as they are."""
    services.require_cap(account, "reports.manage_templates")
    tpl = services._row(conn, "report_templates", template_id,
                        account["hotel_id"])
    layout = learn_layout(filename, data)
    conn.execute(
        "UPDATE report_templates SET layout=?, source_name=? WHERE id=?",
        (json.dumps(layout), os.path.basename(filename or "")[:120],
         tpl["id"]))
    conn.commit()


SCHEDULES = ("", "daily", "weekly", "monthly")


def set_template_schedule(conn, account, template_id, schedule):
    services.require_cap(account, "reports.manage_templates")
    tpl = services._row(conn, "report_templates", template_id,
                        account["hotel_id"])
    if schedule not in SCHEDULES:
        raise ValueError("unknown schedule")
    conn.execute("UPDATE report_templates SET schedule=? WHERE id=?",
                 (schedule, tpl["id"]))
    conn.commit()


def delete_template(conn, account, template_id):
    """Soft delete: the template leaves every list, its past reports
    stay and stay downloadable (owner decision 09.12, item 7)."""
    services.require_cap(account, "reports.manage_templates")
    tpl = services._row(conn, "report_templates", template_id,
                        account["hotel_id"])
    conn.execute("UPDATE report_templates SET deleted_at=? WHERE id=?",
                 (clock.iso(), tpl["id"]))
    conn.commit()


def run_scheduled(conn, storage_dir):
    """Scheduler job: generate every due scheduled template for the
    period that just ended, as its creator, and send it up the
    pyramid.  Idempotent per slot (the slot key is stored on the
    template before the run is made)."""
    from datetime import timedelta
    made = 0
    for tpl in conn.execute(
            "SELECT * FROM report_templates WHERE active=1 AND "
            "deleted_at='' AND schedule!=''").fetchall():
        today = clock.hotel_now(conn, tpl["hotel_id"]).date()
        if tpl["schedule"] == "daily":
            slot = today.isoformat()
            period = (today - timedelta(days=1), today - timedelta(days=1))
        elif tpl["schedule"] == "weekly":
            monday = today - timedelta(days=today.weekday())
            slot = "w" + monday.isoformat()
            period = (monday - timedelta(days=7), monday - timedelta(days=1))
        else:                                   # monthly
            first = today.replace(day=1)
            slot = "m" + first.isoformat()
            last = first - timedelta(days=1)
            period = (last.replace(day=1), last)
        if tpl["schedule_slot"] == slot:
            continue
        conn.execute("UPDATE report_templates SET schedule_slot=? "
                     "WHERE id=?", (slot, tpl["id"]))
        conn.commit()
        creator = conn.execute("SELECT * FROM accounts WHERE id=?",
                               (tpl["created_by"],)).fetchone()
        if creator is None or not creator["active"]:
            continue
        run_id = generate(conn, dict(creator), tpl["id"],
                          period[0].isoformat(), period[1].isoformat(),
                          storage_dir)
        try:
            send(conn, dict(creator), run_id)
        except ValueError:
            pass            # nobody above the author: the run still stays
        made += 1
    return made


def template_roles(conn, template_id):
    return [r["role"] for r in conn.execute(
        "SELECT role FROM report_template_roles WHERE template_id=?",
        (template_id,))]


def generate(conn, account, template_id, period_from, period_to,
             storage_dir):
    tpl = None
    for t in visible_templates(conn, account):
        if t["id"] == int(template_id) and t["active"]:
            tpl = t
            break
    if tpl is None:
        raise PermissionError("template is not assigned to your role")
    period_from = services._date(period_from)
    period_to = services._date(period_to)
    if period_to < period_from:
        raise ValueError("the end is before the start")
    values = stats.metric_values(conn, account["hotel_id"], period_from,
                                 period_to)
    hotel = conn.execute("SELECT name FROM hotels WHERE id=?",
                         (account["hotel_id"],)).fetchone()
    data = []
    sheet = [[tpl["name"]],
             ["%s — %s to %s" % (hotel["name"], period_from, period_to)],
             []]
    for row in json.loads(tpl["layout"]):
        if row.get("heading"):
            data.append({"label": row["label"], "value": ""})
            sheet.append([row["label"]])
            continue
        value = values.get(row.get("metric")) if row.get("metric") \
            else None
        shown = NO_DATA if value is None else value
        data.append({"label": row["label"], "value": shown})
        sheet.append([row["label"], shown])
    sheet += [[], ["Generated by %s (%s), %s UTC" % (
        account["full_name"], roles_mod.title(account["role"]),
        clock.iso()[:16].replace("T", " "))]]
    stored = "report-%s.xlsx" % secrets.token_hex(12)
    with open(os.path.join(storage_dir, stored), "wb") as fh:
        fh.write(xlsxio.write_rows(sheet, tpl["name"]))
    cur = conn.execute(
        "INSERT INTO report_runs(hotel_id, template_id, generated_by, "
        "period_from, period_to, data, stored_name, created_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (account["hotel_id"], tpl["id"], account["id"], period_from,
         period_to, json.dumps(data), stored, clock.iso()))
    conn.commit()
    return cur.lastrowid


def recipients(conn, account):
    """Nearest enabled superior of the author's role; the GM when no
    step is enabled in between."""
    enabled = services.hotel_enabled_roles(conn, account["hotel_id"])
    chain = roles_mod.superior_chain(
        account["role"], enabled,
        services.hotel_superiors(conn, account["hotel_id"]))
    return chain[:1] if chain else (["GM"] if account["role"] != "GM"
                                    else [])


def send(conn, account, run_id):
    run = services._row(conn, "report_runs", run_id, account["hotel_id"])
    if run["generated_by"] != account["id"] and \
            not roles_mod.has_cap(account, "reports.manage_templates"):
        raise PermissionError("not your report")
    targets = recipients(conn, account)
    if not targets:
        raise ValueError("there is nobody above you to send to")
    for role in targets:
        conn.execute(
            "INSERT INTO report_deliveries(hotel_id, run_id, to_role, "
            "sent_by, sent_at) VALUES (?,?,?,?,?)",
            (account["hotel_id"], run["id"], role, account["id"],
             clock.iso()))
        for person in conn.execute(
                "SELECT email FROM accounts WHERE hotel_id=? AND role=? AND "
                "active=1 AND email IS NOT NULL", (account["hotel_id"], role)):
            mailer.queue(
                conn, person["email"], "BellmanBoard report",
                "%s sent you a report for %s to %s. Open BellmanBoard → "
                "Reports to read it." % (account["full_name"],
                                         run["period_from"],
                                         run["period_to"]),
                kind="report", hotel_id=account["hotel_id"])
    conn.commit()
    return targets


def runs_for(conn, account):
    """Reports this account may open: its own, those delivered to its
    role, and -- for the GM contour -- every report of the hotel."""
    services.require_cap(account, "reports.view")
    base = ("SELECT rr.*, t.name AS template_name, a.full_name AS author, "
            "a.role AS author_role FROM report_runs rr JOIN report_templates "
            "t ON t.id=rr.template_id JOIN accounts a ON a.id=rr.generated_by "
            "WHERE rr.hotel_id=?")
    if roles_mod.has_cap(account, "reports.manage_templates"):
        return conn.execute(base + " ORDER BY rr.created_at DESC LIMIT 200",
                            (account["hotel_id"],)).fetchall()
    return conn.execute(
        base + " AND (rr.generated_by=? OR rr.id IN (SELECT run_id FROM "
        "report_deliveries WHERE hotel_id=? AND to_role=?)) "
        "ORDER BY rr.created_at DESC LIMIT 200",
        (account["hotel_id"], account["id"], account["hotel_id"],
         account["role"])).fetchall()


def get_run_for_download(conn, account, run_id):
    for run in runs_for(conn, account):
        if run["id"] == int(run_id):
            conn.execute(
                "UPDATE report_deliveries SET read_at=? WHERE run_id=? AND "
                "to_role=? AND read_at=''",
                (clock.iso(), run["id"], account["role"]))
            conn.commit()
            return run
    raise LookupError("not found")


def inbox_count(conn, account):
    return conn.execute(
        "SELECT COUNT(*) AS n FROM report_deliveries WHERE hotel_id=? AND "
        "to_role=? AND read_at=''",
        (account["hotel_id"], account["role"])).fetchone()["n"]
