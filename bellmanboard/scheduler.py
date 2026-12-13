"""Background scheduler (a daemon thread inside the server process).

Every minute it runs the due jobs; each job records its last run in
`job_runs` so the Operator console shows whether it is alive:

  spot_checks   -- fire random spot-check triggers (every minute)
  day_close     -- yesterday's unfinished spot checks become MISSED
  pms_sync      -- pull each hotel's PMS on its interval (default 60 min)
  pm_tickets    -- preventive-maintenance tickets that fell due
  webhooks      -- deliver queued webhook messages
  mail          -- send queued e-mail over SMTP (retries with backoff)
  web_push      -- empty Web Push to phones (also a 5-second loop)
  day_report    -- the GM's daily summary at each hotel's set time
  report_schedules -- the automatic daily reports: departments and
                      assigned/scheduled templates, up the pyramid
  demo_sim      -- the test hotel's living day (demosim.py); a no-op
                      for every real hotel, and off until switched on
  housekeeping  -- purge expired sessions / challenges / reset links
  backup        -- daily backup of database + photos/reports (rotation 14)
  backup_check  -- daily full restore check of the newest backup
  hotel_checks  -- nightly read-only check of each hotel at 3-5 hotel time
  contract_reminders -- owner e-mail 60 days before a hotel contract ends
  disk_watch    -- e-mail when free disk space falls under 20 % / 10 %
  cleanup       -- nightly safe clean-up (old photos, logs, technical copies)

A job that fails is recorded in the error log and the others go on.
"""
import os
import threading
import time
from datetime import timedelta

from . import auth, backup as backup_mod, clock, db, hk, integrations
from . import diskcare, hotelcheck, hotelinfo, mailer, modules, opsconsole, pms, services
from . import dailyreports, demosim, guestreq, insights, staffing, webpush


def _mark(conn, job, status, detail=""):
    prev = conn.execute("SELECT last_status FROM job_runs WHERE job=?",
                        (job,)).fetchone()
    prev = prev["last_status"] if prev else ""
    now = clock.iso()
    conn.execute(
        "INSERT INTO job_runs(job, last_started_at, last_finished_at, "
        "last_status, last_detail) VALUES (?,?,?,?,?) ON CONFLICT(job) DO "
        "UPDATE SET last_finished_at=excluded.last_finished_at, "
        "last_status=excluded.last_status, last_detail=excluded.last_detail",
        (job, now, now, status, str(detail)[:300]))
    conn.commit()
    # The Owner's service journal hears about the turns, not every
    # tick: a job failing, the same job healthy again, and the daily
    # backup / restore check / clean-up landing well.
    if status == "error" and prev != "error":
        opsconsole.system_event(conn, "job_failed",
                                "%s — %s" % (job, str(detail)[:300]))
    elif status == "ok" and prev == "error":
        opsconsole.system_event(conn, "job_recovered", job)
    elif status == "ok" and job in ("backup", "backup_check", "cleanup"):
        opsconsole.system_event(conn, job + "_done", str(detail)[:300])


def _last(conn, job):
    row = conn.execute("SELECT last_finished_at FROM job_runs WHERE job=?",
                       (job,)).fetchone()
    return row["last_finished_at"] if row else ""


def _older_than(conn, job, minutes):
    last = _last(conn, job)
    if not last:
        return True
    return last <= clock.iso(clock.now_utc() - timedelta(minutes=minutes))


def run_once(db_path, backup_dir, storage_dir=None):
    conn = db.connect(db_path)
    try:
        hotels = [r["id"] for r in conn.execute("SELECT id FROM hotels")]
        jobs = [
            ("spot_checks", 0, lambda: sum(
                len(services.run_spot_check_triggers(conn, h))
                for h in hotels)),
            ("day_close", 30, lambda: sum(
                services.close_day_spot_checks(
                    conn, h, (clock.hotel_now(conn, h).date()
                              - timedelta(days=1)).isoformat())
                for h in hotels)),
            ("pms_sync", 0, lambda: _pms_all(conn)),
            ("pms_writeback", 0, lambda: pms.send_outbox(conn)),
            ("hk_plan", 0, lambda: sum(
                hk.rebalance(conn, h) or 0 for h in hotels)),
            ("pm_tickets", 60, lambda: sum(
                modules.generate_due_tickets(conn, h) for h in hotels)),
            ("webhooks", 0, lambda: integrations.deliver_pending(conn)),
            ("day_report", 0, lambda: staffing.run_day_reports(conn)),
            ("mail", 0, lambda: mailer.deliver_pending(conn)),
            ("web_push", 0, lambda: webpush.deliver_pending(conn)),
            ("housekeeping", 60, lambda: auth.purge_expired(conn) or 0),
            ("photo_retention", 60, lambda: services.purge_old_photos(
                conn, storage_dir) if storage_dir else 0),
            # before the late alerts and the reports: the test hotel
            # alerts its own requests without mail, and a night audit
            # it just closed is reported in this same round
            ("demo_sim", 0, lambda: demosim.run_due(conn, storage_dir)),
            ("guest_requests_late", 0, lambda: guestreq.alert_overdue(conn)),
            ("report_schedules", 0, lambda: dailyreports.run_due_reports(
                conn, storage_dir) if storage_dir else 0),
            ("long_pauses", 0, lambda: insights.alert_long_pauses(conn)),
            ("idle_shifts", 0, lambda: sum(
                hk.close_idle_shifts(conn, h) for h in hotels)),
            ("backup", 24 * 60, lambda: backup_mod.make_backup(
                db_path, backup_dir, storage_dir=storage_dir)),
            ("backup_check", 24 * 60, lambda: backup_mod.check_latest(
                backup_dir)),
            ("hotel_checks", 15, lambda: hotelcheck.nightly(
                conn, db_path, storage_dir, backup_dir)),
            ("contract_reminders", 12 * 60, lambda:
                hotelinfo.remind_contracts(conn)),
            ("disk_watch", 60, lambda: diskcare.watch(
                conn, os.path.dirname(os.path.abspath(db_path)))),
            ("cleanup", 24 * 60, lambda: _cleanup_line(diskcare.cleanup(
                conn, db_path, storage_dir, backup_dir))),
        ]
        for name, every, fn in jobs:
            if every and not _older_than(conn, name, every):
                continue
            try:
                result = fn()
                if isinstance(result, tuple):     # (status, detail)
                    _mark(conn, name, result[0], result[1])
                else:
                    _mark(conn, name, "ok", result)
            except Exception as exc:  # recorded, never kills the loop
                opsconsole.record_error(conn, exc, path="job:" + name)
                _mark(conn, name, "error", "%s: %s" % (
                    type(exc).__name__, opsconsole.scrub(str(exc))[:200]))
    finally:
        conn.close()


def _pms_all(conn):
    done = 0
    for c in conn.execute("SELECT * FROM pms_connections").fetchall():
        if pms.due(conn, c):
            pms.sync(conn, c["hotel_id"])
            done += 1
    return done


def start(db_path, backup_dir, interval=60, storage_dir=None):
    from . import maintenance

    def loop():
        while True:
            if maintenance.is_on(db_path):
                # read-only while the data moves: the old server writes
                # nothing after the final export (owner, 13.12)
                time.sleep(interval)
                continue
            try:
                run_once(db_path, backup_dir, storage_dir)
            except Exception:  # pragma: no cover
                pass
            time.sleep(interval)
    thread = threading.Thread(target=loop, name="bb-scheduler",
                              daemon=True)
    thread.start()

    def push_loop():
        # A notification is only useful while it is news.  The queue's
        # claims make this safe beside the minute job and another
        # process; the network never runs in the action's transaction.
        while True:
            time.sleep(5)
            if maintenance.is_on(db_path):
                continue
            try:
                conn = db.connect(db_path)
                try:
                    webpush.deliver_pending(conn)
                finally:
                    conn.close()
            except Exception:  # pragma: no cover - the minute job logs it
                pass
    threading.Thread(target=push_loop, name="bb-web-push",
                     daemon=True).start()
    return thread


def _cleanup_line(res):
    return "freed %s: %s" % (diskcare.human(res["freed"]), ", ".join(
        "%s %d" % (k, v) for k, v in res["items"].items() if v) or
        "nothing to remove")
