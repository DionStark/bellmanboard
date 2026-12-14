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

Owner, 10.12: this module also holds what every report shares -- the
automatic slots and upserts, delivery up the hotel's own pyramid,
the archive with filters and pagination, per-person read marks and
the one content cut per reader (visible_data).  The department
builders and the daily cycle live in dailyreports.py.
"""
import csv
import io
import json
import os
import re
import secrets

from . import clock, mailer, roles as roles_mod, services, stats, xlsxio

NO_DATA = "no data"

# What a line of a hotel's own report is about, by its words (13.12:
# End of Day, House Status, housekeeping reports).  The most specific
# words first; short words (OOO, DND, VC) only as whole words.
KEYWORDS = [
    ("occupancy_pct_end", ("occupancy", "occ %", "occ%", "% occupied")),
    ("rooms_vacant_clean_end", ("vacant clean", "vacant ready",
                                "clean vacant", "ready vacant", "vc",
                                "vacant & clean", "vacant and clean")),
    ("rooms_dirty_end", ("vacant dirty", "dirty", "not ready", "vd",
                         "to be cleaned", "rooms to clean")),
    ("rooms_out_of_order_end", ("out of order", "out-of-order", "ooo",
                                "out of service", "oos", "blocked room")),
    ("dnd_rooms", ("do not disturb", "dnd", "refused service",
                   "service refused", "no service")),
    ("within_standard_pct", ("within standard", "within std", "on time")),
    ("avg_clean_minutes", ("average clean", "avg clean", "average time",
                           "avg time", "minutes per room", "min/room",
                           "mins per room")),
    ("over_standard", ("over standard", "late")),
    ("rooms_returned", ("returned", "re-clean", "reclean", "rejected",
                        "failed inspection")),
    ("rooms_checked", ("inspected", "inspections done", "rooms checked")),
    ("rooms_occupied_end", ("occupied", "in house", "in-house",
                            "rooms sold", "sold rooms")),
    ("rooms_departures", ("departure", "check-out", "checkout",
                          "check out", "due out")),
    ("rooms_arrivals", ("arrival", "due in", "check-in", "check in")),
    ("rooms_stayovers", ("stayover", "stay-over", "stay over",
                         "stay overs")),
    ("rooms_total", ("total rooms", "rooms in hotel", "room inventory",
                     "rooms available", "total inventory")),
    ("staff_on_duty", ("room attendants", "housekeepers", "staff on duty",
                       "attendants", "ra's", "employees")),
    ("tickets_opened", ("tickets opened", "repairs opened",
                        "new tickets", "work orders opened",
                        "new work orders")),
    ("tickets_closed", ("tickets closed", "repairs closed", "repairs done",
                        "fixed", "work orders closed",
                        "work orders completed")),
    ("tickets_urgent_open_end", ("urgent repairs", "urgent work orders")),
    ("tickets_open_now", ("open tickets", "open repairs", "pending repairs",
                          "open work orders", "maintenance issues")),
    ("guest_requests_late", ("late requests", "overdue requests")),
    ("guest_requests_total", ("guest request", "requests", "complaint")),
    ("lost_found_new", ("lost and found", "lost & found", "lost/found")),
    ("laundry_loads", ("laundry loads", "loads")),
    ("laundry_minutes", ("laundry time", "laundry minutes", "laundry")),
    ("public_area_minutes", ("public area", "lobby", "zones")),
    ("spot_checks_done", ("spot checks done", "spot check")),
    ("spot_checks_missed", ("missed",)),
    ("incidents", ("incident",)),
    ("minibar_revenue", ("minibar", "mini-bar", "mini bar")),
    ("stock_below_par_end", ("below par", "low stock")),
    ("cleans_total", ("rooms cleaned", "total cleans", "cleaned",
                      "rooms serviced", "serviced", "cleans")),
]
# lines a hotel report carries that BellmanBoard does not keep (money,
# reservations): said plainly, never filled with an invented number
NOT_TRACKED = ("revenue", "adr", "revpar", "rate", "cash", "deposit",
               "payment", "balance", "no show", "no-show", "cancellation",
               "forecast", "budget", "tax", "folio", "credit card")


def _has(low, word):
    if len(word) <= 4 and word.isalpha():
        return re.search(r"(?<![a-z])%s(?![a-z])" % re.escape(word),
                         low) is not None
    return word in low


def guess_metric(label):
    low = " ".join((label or "").lower().replace("_", " ").split())
    for metric, words in KEYWORDS:
        if any(_has(low, w) for w in words):
            return metric
    return ""


def not_tracked(label):
    low = (label or "").lower()
    return any(_has(low, w) for w in NOT_TRACKED)


def _rows_from_upload(filename, data):
    name = (filename or "").lower()
    if name.endswith(".xlsx"):
        return xlsxio.read_rows(data)
    text = data.decode("utf-8-sig", "replace")
    if name.endswith(".csv") or text.count(",") >= text.count("\n") > 0:
        return [row for row in csv.reader(io.StringIO(text))][:2000]
    return [[line] for line in text.splitlines()][:2000]


def _learn_cells(data):
    """A hotel workbook, cell by cell: every text cell that names a figure
    gets the cell beside it (right, else below) as the place to write the
    number -- tables with several label/value pairs in a row included.
    A cell with the hotel's own formula is left to the formula."""
    cells = xlsxio.read_cells(data)
    used, layout = set(xlsxio.merged_cells(data)), []
    for ref in sorted(cells, key=lambda r: (xlsxio.split_ref(r)[1],
                                            xlsxio.split_ref(r)[0])):
        text, _f = cells[ref]
        text = (text or "").strip()
        if not text or _is_number(text) or ref in used:
            continue
        col, row = xlsxio.split_ref(ref)
        target = None
        for cand in (xlsxio.ref_of(col + 1, row), xlsxio.ref_of(col, row + 1)):
            value, formula = cells.get(cand, ("", False))
            if cand in used:
                continue
            if formula or value == "" or _is_number(value):
                target = cand
                break
        metric = guess_metric(text)
        # "Date", "Report date", "Business day:" -- a short label, not a
        # title such as "End of Day Report"
        is_date = not metric and len(text) <= 24 and re.fullmatch(
            r"(report |business |audit |hotel )?(date|day)\s*:?",
            text.lower()) is not None
        if target is None or (not metric and not is_date and not
                              _is_number(cells.get(target, ("",))[0])
                              and not not_tracked(text)):
            if col == 0 and len(text) <= 120:
                layout.append({"label": text[:120], "metric": "",
                               "heading": True})
            continue
        used.add(target)
        entry = {"label": text[:120], "metric": metric, "heading": False,
                 "cell": target}
        if cells.get(target, ("", False))[1]:
            entry["formula"] = True
        if is_date:
            entry["fill"] = "date"
        elif not metric and not_tracked(text):
            entry["outside"] = True
        layout.append(entry)
    if not any(not e.get("heading") for e in layout):
        raise ValueError("the sample has no rows the system can read")
    return layout[:300]


def learn_layout(filename, data):
    """Learn the report's rows: each row keeps its label; a row whose
    other cells were numbers becomes a metric row with a guessed
    metric; a row with only text is a heading.  An .xlsx is learned cell
    by cell so the hotel's own file can be filled in place."""
    if (filename or "").lower().endswith(".xlsx"):
        try:
            return _learn_cells(data)
        except ValueError:
            pass                    # an odd workbook: learn it as rows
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
    sample = data if any(r.get("cell") for r in layout) else None
    cur = conn.execute(
        "INSERT INTO report_templates(hotel_id, name, source_name, layout, "
        "created_by, created_at, sample) VALUES (?,?,?,?,?,?,?)",
        (account["hotel_id"], services._text(name, 120, "name"),
         os.path.basename(filename or "")[:120], json.dumps(layout),
         account["id"], clock.iso(), sample))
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



def visible_templates(conn, account):
    # the archive right, not the managers' reports.view: a template
    # the GM assigned to the Housekeeping Supervisor is hers to open
    services.require_cap(account, "reports.archive")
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
    sample = data if any(r.get("cell") for r in layout) else None
    conn.execute(
        "UPDATE report_templates SET layout=?, source_name=?, sample=? "
        "WHERE id=?",
        (json.dumps(layout), os.path.basename(filename or "")[:120],
         sample, tpl["id"]))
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
    """Kept as a thin wrapper: there is ONE automatic mechanism now
    (dailyreports.run_due_reports -- the night audit or the morning
    fallback builds the department reports and fills every assigned
    or scheduled template).  The old path generated a scheduled
    template at 00:00, before the audit, in its creator's name, and
    the assigned roles never received it."""
    from . import dailyreports
    return dailyreports.run_due_reports(conn, storage_dir)


def template_roles(conn, template_id):
    return [r["role"] for r in conn.execute(
        "SELECT role FROM report_template_roles WHERE template_id=?",
        (template_id,))]


# ------------------------------------------------------------- audiences

GM_CONTOUR = ("GM", "AGM", "OM")
# Rows a reader without timers.view never sees, on the screen or in a
# downloaded file (the Housekeeping Supervisor, the Room Checker, the
# Night Auditor and the Storekeeper see no time anywhere).
TIME_METRICS = {"avg_clean_minutes", "within_standard_pct",
                "over_standard", "laundry_minutes",
                "public_area_minutes", "help_minutes"}


def _chains(conn, hotel_id, seeds):
    enabled = services.hotel_enabled_roles(conn, hotel_id)
    overrides = services.hotel_superiors(conn, hotel_id)
    out = set()
    for role in seeds:
        if role:
            out.update(roles_mod.superior_chain(role, enabled, overrides))
    return out, set(enabled)


def manager_roles(conn, hotel_id, participants, anchor=None):
    """Who stands above a department in THIS hotel: the reporting
    chains of its anchor and participants (the hotel's own constructor,
    disabled steps skipped), the GM contour and the GM's vacation
    deputy.  Never a hard-coded list of managers."""
    out, enabled = _chains(conn, hotel_id,
                           [anchor] + list(participants))
    out.update(r for r in GM_CONTOUR if r in enabled)
    deputy = services.vacation_deputy(conn, hotel_id)
    if deputy:
        out.add(deputy)
    out.discard("HOUSEKEEPER")
    return out


def audience_roles(conn, hotel_id, participants, anchor=None):
    """Who receives a report: the enabled participants themselves plus
    everybody above them (manager_roles).  Housekeepers and platform
    roles never receive hotel reports."""
    enabled = set(services.hotel_enabled_roles(conn, hotel_id))
    out = {r for r in participants if r in enabled}
    out.update(manager_roles(conn, hotel_id, participants, anchor))
    out = {r for r in out if r in enabled and r != "HOUSEKEEPER"
           and roles_mod.scope(r) == "hotel"
           and "reports.archive" in roles_mod.caps_for(r)}
    order = list(roles_mod.ROLES)
    return sorted(out, key=order.index)


# ------------------------------------------------- runs, slots, delivery

def upsert_run(conn, hotel_id, slot_key, *, kind, period_from, period_to,
               data, title="", department="", author_role="",
               trigger="manual", template_id=None, generated_by=None,
               stored_name=""):
    """Insert a run, or update the run that already holds this
    automatic slot (same id, revision + 1) -- a rebuild never makes a
    second copy of one day.  No commit: the caller owns the
    transaction.  Returns (run_id, created)."""
    now = clock.iso()
    if slot_key:
        row = conn.execute(
            "SELECT id, stored_name FROM report_runs WHERE hotel_id=? AND "
            "slot_key=?", (hotel_id, slot_key)).fetchone()
        if row:
            conn.execute(
                "UPDATE report_runs SET template_id=?, generated_by=?, "
                "period_from=?, period_to=?, data=?, stored_name=?, "
                "kind=?, department=?, author_role=?, trigger=?, "
                "title=?, updated_at=?, revision=revision+1 WHERE id=?",
                (template_id, generated_by, period_from, period_to,
                 json.dumps(data), stored_name or row["stored_name"],
                 kind, department, author_role, trigger, title, now,
                 row["id"]))
            return row["id"], False
    cur = conn.execute(
        "INSERT INTO report_runs(hotel_id, template_id, generated_by, "
        "period_from, period_to, data, stored_name, created_at, kind, "
        "department, author_role, trigger, slot_key, title, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (hotel_id, template_id, generated_by, period_from, period_to,
         json.dumps(data), stored_name, now, kind, department,
         author_role, trigger, slot_key or "", title, now))
    return cur.lastrowid, True


def deliver_run(conn, hotel_id, run_id, role_keys, sent_by=None):
    """Make the run's deliveries exactly these roles: a role that lost
    the report (disabled, reporting line changed, template
    unassigned) is revoked, a new role is added.  Returns the roles
    added by this call.  No commit."""
    want = set(role_keys)
    have = {r["to_role"] for r in conn.execute(
        "SELECT to_role FROM report_deliveries WHERE run_id=?", (run_id,))}
    for role in have - want:
        conn.execute("DELETE FROM report_deliveries WHERE run_id=? AND "
                     "to_role=?", (run_id, role))
    added = sorted(want - have)
    for role in added:
        conn.execute(
            "INSERT OR IGNORE INTO report_deliveries(hotel_id, run_id, "
            "to_role, sent_by, sent_at) VALUES (?,?,?,?,?)",
            (hotel_id, run_id, role, sent_by, clock.iso()))
    return added


# ------------------------------------------------------- template filling

def template_snapshot(conn, hotel_id, tpl, period_from, period_to):
    """A template's rows filled with the hotel's real numbers for the
    period.  The core without a person: the manual Generate checks
    rights and calls this, the automatic cycle calls it as the system,
    so a deactivated creator stops nothing.  Every row keeps its
    metric key, so a reader without timers can be cut exactly."""
    values = stats.metric_values(conn, hotel_id, period_from, period_to)
    data = []
    for row in json.loads(tpl["layout"]):
        if row.get("heading"):
            data.append({"label": row["label"], "value": "",
                         "metric": "", "heading": True})
            continue
        metric = row.get("metric") or ""
        value = values.get(metric) if metric else None
        if row.get("fill") == "date":
            value = period_to if period_from == period_to else \
                "%s — %s" % (period_from, period_to)
        item = {"label": row["label"],
                "value": NO_DATA if value is None else value,
                "metric": metric, "heading": False}
        if row.get("cell"):
            item["cell"] = row["cell"]
            if row.get("formula"):
                item["formula"] = True
        data.append(item)
    return data


def template_sheet(conn, hotel_id, title, period_from, period_to, data,
                   made_by=""):
    hotel = conn.execute("SELECT name FROM hotels WHERE id=?",
                         (hotel_id,)).fetchone()
    sheet = [[title],
             ["%s — %s to %s" % (hotel["name"] if hotel else "",
                                 period_from, period_to)],
             []]
    for row in data:
        if row.get("heading") or row.get("value") == "":
            sheet.append([row["label"]])
        else:
            sheet.append([row["label"], row["value"]])
    if made_by:
        sheet += [[], [made_by]]
    return sheet


def write_template_file(conn, hotel_id, tpl, period_from, period_to, data,
                        storage_dir, stored_name="", made_by=""):
    """The template's .xlsx.  A rebuild replaces the same file name
    atomically, so a download never reads half a file and the archive
    keeps one file per run."""
    stored = stored_name or "report-%s.xlsx" % secrets.token_hex(12)
    path = os.path.join(storage_dir, os.path.basename(stored))
    tmp = path + ".tmp-%s" % secrets.token_hex(6)
    sample = tpl["sample"] if "sample" in tpl.keys() else None
    if sample and any(d.get("cell") for d in data):
        # the hotel's own workbook, its numbers written in place (a line
        # BellmanBoard has no data for stays as the hotel left it)
        # a figure BellmanBoard has no data for is left blank: the
        # sample's own old number must never pass for today's
        blob = xlsxio.fill_cells(bytes(sample), {
            d["cell"]: ("" if d["value"] in (NO_DATA, None) else d["value"])
            for d in data if d.get("cell") and not d.get("formula")})
    else:
        blob = xlsxio.write_rows(
            template_sheet(conn, hotel_id, tpl["name"], period_from,
                           period_to, data, made_by), tpl["name"])
    with open(tmp, "wb") as fh:
        fh.write(blob)
    os.replace(tmp, path)
    return stored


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
    data = template_snapshot(conn, account["hotel_id"], tpl, period_from,
                             period_to)
    stored = write_template_file(
        conn, account["hotel_id"], tpl, period_from, period_to, data,
        storage_dir,
        made_by="Generated by %s (%s), %s UTC" % (
            account["full_name"], roles_mod.title(account["role"]),
            clock.iso()[:16].replace("T", " ")))
    run_id, _created = upsert_run(
        conn, account["hotel_id"], "", kind="template",
        period_from=period_from, period_to=period_to, data=data,
        title=tpl["name"], author_role=account["role"], trigger="manual",
        template_id=tpl["id"], generated_by=account["id"],
        stored_name=stored)
    conn.commit()
    return run_id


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
    services.require_cap(account, "reports.archive")
    run = services._row(conn, "report_runs", run_id, account["hotel_id"])
    if run["generated_by"] != account["id"] and \
            not roles_mod.has_cap(account, "reports.manage_templates"):
        raise PermissionError("not your report")
    targets = recipients(conn, account)
    if not targets:
        raise ValueError("there is nobody above you to send to")
    for role in targets:
        cur = conn.execute(
            "INSERT OR IGNORE INTO report_deliveries(hotel_id, run_id, "
            "to_role, sent_by, sent_at) VALUES (?,?,?,?,?)",
            (account["hotel_id"], run["id"], role, account["id"],
             clock.iso()))
        if not cur.rowcount:
            continue                    # already there: no second mail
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


# ------------------------------------------------------------ the archive

_RUN_COLS = ("rr.*, t.name AS template_name, a.full_name AS author, "
             "(SELECT read_at FROM report_reads WHERE run_id=rr.id AND "
             "account_id=?) AS my_read_at")


def _runs_where(conn, account, date=None, department=None, kind=None):
    services.require_cap(account, "reports.archive")
    services.require_hotel_account(account)
    where = ["rr.hotel_id=?"]
    args = [account["hotel_id"]]
    if not roles_mod.has_cap(account, "reports.manage_templates"):
        # its own runs and the ones delivered to its role; the GM
        # contour (manage_templates) has every report of the hotel
        where.append("(rr.generated_by=? OR rr.id IN (SELECT run_id FROM "
                     "report_deliveries WHERE hotel_id=? AND to_role=?))")
        args += [account["id"], account["hotel_id"], account["role"]]
    if date:
        where.append("rr.period_to=?")
        args.append(services._date(date))
    if department:
        if department == "template":
            where.append("rr.kind='template'")
        else:
            where.append("rr.department=?")
            args.append(department)
    if kind:
        where.append("rr.kind=?")
        args.append(kind)
    return " AND ".join(where), args


def runs_for(conn, account, date=None, department=None, kind=None,
             limit=None, offset=0):
    """The archive this account may open, newest period first, with
    filters and pagination.  No fixed ceiling: the archive is kept for
    good, so LIMIT 200 must never be its end."""
    where, args = _runs_where(conn, account, date, department, kind)
    sql = ("SELECT " + _RUN_COLS + " FROM report_runs rr "
           "LEFT JOIN report_templates t ON t.id=rr.template_id "
           "LEFT JOIN accounts a ON a.id=rr.generated_by WHERE " + where
           + " ORDER BY rr.period_to DESC, rr.period_from DESC, "
             "rr.id DESC")
    args = [account["id"]] + args
    if limit is not None:
        sql += " LIMIT ? OFFSET ?"
        args += [int(limit), int(offset)]
    return conn.execute(sql, args).fetchall()


def count_runs(conn, account, date=None, department=None, kind=None):
    where, args = _runs_where(conn, account, date, department, kind)
    return conn.execute("SELECT COUNT(*) FROM report_runs rr WHERE "
                        + where, args).fetchone()[0]


def visible_run(conn, account, run_id):
    """One run by id, only when this account may open it.  Another
    department's or another hotel's id is a plain not-found."""
    where, args = _runs_where(conn, account)
    row = conn.execute(
        "SELECT " + _RUN_COLS + " FROM report_runs rr "
        "LEFT JOIN report_templates t ON t.id=rr.template_id "
        "LEFT JOIN accounts a ON a.id=rr.generated_by WHERE " + where
        + " AND rr.id=?",
        [account["id"]] + args + [int(run_id)]).fetchone()
    if row is None:
        raise LookupError("not found")
    return row


def mark_read(conn, account, run_id):
    conn.execute(
        "INSERT OR IGNORE INTO report_reads(run_id, account_id, read_at) "
        "VALUES (?,?,?)", (int(run_id), account["id"], clock.iso()))
    conn.commit()


def inbox_count(conn, account):
    """New for this person: delivered to the role, not read by this
    account.  Backfilled history never lands as an unread pile."""
    if not account.get("hotel_id") or \
            not roles_mod.has_cap(account, "reports.archive"):
        return 0
    return conn.execute(
        "SELECT COUNT(*) AS n FROM report_deliveries d JOIN report_runs rr "
        "ON rr.id=d.run_id WHERE d.hotel_id=? AND d.to_role=? AND "
        "d.read_at='' AND rr.trigger<>'backfill' AND NOT EXISTS "
        "(SELECT 1 FROM report_reads r WHERE r.run_id=rr.id AND "
        "r.account_id=?)",
        (account["hotel_id"], account["role"], account["id"])
    ).fetchone()["n"]


def get_run_for_download(conn, account, run_id):
    run = visible_run(conn, account, run_id)
    mark_read(conn, account, run["id"])
    return run


# ------------------------------------------------- content cut to the reader

def _template_rows_for(conn, account, run, data):
    if roles_mod.has_cap(account, "timers.view"):
        return data
    # runs made before the metric key was stored: restore it from the
    # template's layout when the rows still line up; a row that cannot
    # be identified is dropped rather than risk showing time silently
    if any("metric" not in row for row in data) and run["template_id"]:
        tpl = conn.execute("SELECT layout FROM report_templates WHERE "
                           "id=?", (run["template_id"],)).fetchone()
        layout = json.loads(tpl["layout"]) if tpl else []
        if len(layout) == len(data):
            for row, lay in zip(data, layout):
                row.setdefault("metric", lay.get("metric") or "")
                row.setdefault("heading", bool(lay.get("heading")))
    out = []
    for row in data:
        if row.get("heading") or row.get("value") == "":
            out.append(row)
        elif "metric" not in row:
            continue                    # unidentified: never guess
        elif row["metric"] not in TIME_METRICS:
            out.append(row)
    return out


def visible_data(conn, account, run):
    """The run's snapshot as THIS reader may see it -- the one cut used
    by the phone screen, the panel and the downloaded file alike.

    scope 'dept' goes to every recipient; 'timers' only with
    timers.view; a 'detail' list needs the department's own right,
    and a person's own rows are always theirs.  Maintenance lists
    without tickets.manage are his own and the unassigned ones (the
    ticket list's own rule); the aggregates stay whole.  In the
    people table a person always has his own line, the others only
    for the computed manager level above the department."""
    data = json.loads(run["data"] or "[]")
    if run["kind"] != "standard" or not isinstance(data, dict):
        return _template_rows_for(conn, account, run,
                                  data if isinstance(data, list) else [])
    from . import dailyreports
    dept = dailyreports.DEPARTMENTS.get(run["department"], {})
    timers = roles_mod.has_cap(account, "timers.view")
    me = account["id"]

    def scope_ok(scope):
        return scope != "timers" or timers

    data["kpis"] = [k for k in data.get("kpis", [])
                    if scope_ok(k.get("scope", "dept"))]
    detail_cap = dept.get("detail_cap", "")
    lists = []
    for lst in data.get("lists", []):
        if not scope_ok(lst.get("scope", "dept")):
            continue
        rows = lst.get("rows", [])
        if run["department"] == "maintenance" and \
                lst.get("scope") == "detail" and \
                not roles_mod.has_cap(account, "tickets.manage"):
            rows = [r for r in rows
                    if r.get("assignee_id") in (me, None)
                    or r.get("owner_id") == me]
        elif lst.get("scope") == "detail" and detail_cap and \
                not roles_mod.has_cap(account, detail_cap):
            rows = [r for r in rows if me in (r.get("owner_id"),
                                             r.get("assignee_id"))]
        if lst.get("scope") == "detail" and not rows and \
                lst.get("total"):
            continue            # a list cut to nothing is not shown empty
        lst = dict(lst, rows=rows)
        lists.append(lst)
    data["lists"] = lists
    people = data.get("people") or {}
    if people.get("rows"):
        cols = people.get("columns", [])
        keep = [i for i, c in enumerate(cols)
                if scope_ok(c.get("scope", "dept"))]
        managers = manager_roles(conn, run["hotel_id"],
                                 dept.get("participants", ()),
                                 dept.get("anchor"))
        rows = people["rows"] if account["role"] in managers or \
            roles_mod.has_cap(account, "reports.manage_templates") else \
            [r for r in people["rows"] if r.get("id") == me]
        data["people"] = {
            "columns": [cols[i] for i in keep],
            "rows": [dict(r, cells=[r["cells"][i] for i in keep
                                    if i < len(r["cells"])])
                     for r in rows]}
    return data


def run_title(run):
    return run["title"] or run["template_name"] or "Report"
