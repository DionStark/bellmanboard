"""Outgoing mail: queue first, then delivery by the scheduler.

Every e-mail (password reset, report sent to a manager, shift change) is
written to mail_outbox in the same transaction as the action that caused
it, so nothing is lost if the mail server is down or the app restarts.
The `mail` job (every minute, and right after something is queued) sends
what is due:

  queued   -- waiting; `next_at` says when the next attempt may happen
  sending  -- claimed by one worker until `claimed_until` (two workers
              never send the same message; a crashed worker's claim
              expires and the message goes back to the queue)
  sent     -- accepted by the SMTP server (`sent_at`)
  failed   -- given up: the server refused the address, or MAX_ATTEMPTS
              temporary failures; `error` keeps the last reason

Retries wait 1, 5, 15, 60, 240 minutes... SMTP settings come from the
environment (never from the database or the logs):

  BB_SMTP_HOST, BB_SMTP_PORT (587), BB_SMTP_USER, BB_SMTP_PASSWORD,
  BB_SMTP_FROM, BB_SMTP_SECURITY = starttls (default) | ssl | none

Without BB_SMTP_HOST the build is offline: mail stays queued and the
Operator console says so.
"""
import os
import smtplib
import ssl
import threading
from datetime import timedelta
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from . import clock

MAX_ATTEMPTS = 8
BACKOFF_MINUTES = (1, 5, 15, 60, 240, 480, 720, 1440)
CLAIM_MINUTES = 5
DEFAULT_FROM = "BellmanBoard <no-reply@bellmanboard.com>"


def settings():
    host = (os.environ.get("BB_SMTP_HOST") or "").strip()
    if not host:
        return None
    try:
        port = int(os.environ.get("BB_SMTP_PORT") or 587)
    except ValueError:
        port = 587
    return {"host": host, "port": port,
            "user": (os.environ.get("BB_SMTP_USER") or "").strip(),
            "password": os.environ.get("BB_SMTP_PASSWORD") or "",
            "from": (os.environ.get("BB_SMTP_FROM") or "").strip()
            or DEFAULT_FROM,
            "security": (os.environ.get("BB_SMTP_SECURITY") or "starttls")
            .strip().lower()}


def queue(conn, to_addr, subject, body, kind="mail", hotel_id=None):
    """Put one message in the queue.  The caller commits together with
    the action that caused it."""
    to_addr = (to_addr or "").strip().lower()
    if not to_addr or "@" not in to_addr:
        return None
    cur = conn.execute(
        "INSERT INTO mail_outbox(to_addr, subject, body, created_at, kind, "
        "hotel_id, status, next_at) VALUES (?,?,?,?,?,?, 'queued', ?)",
        (to_addr, subject[:200], body[:20000], clock.iso(), kind, hotel_id,
         clock.iso()))
    return cur.lastrowid


def _claim(conn, row_id):
    now = clock.iso()
    until = clock.iso(clock.now_utc() + timedelta(minutes=CLAIM_MINUTES))
    cur = conn.execute(
        "UPDATE mail_outbox SET status='sending', claimed_until=? WHERE id=? "
        "AND (status='queued' OR (status='sending' AND claimed_until<?))",
        (until, row_id, now))
    conn.commit()
    return cur.rowcount == 1


def _message(row, cfg):
    msg = EmailMessage()
    msg["From"] = cfg["from"]
    msg["To"] = row["to_addr"]
    msg["Subject"] = row["subject"]
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain="bellmanboard")
    msg.set_content(row["body"])
    return msg


def _transmit(msg, cfg):
    context = ssl.create_default_context()
    if cfg["security"] == "ssl":
        smtp = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=20,
                                context=context)
    else:
        smtp = smtplib.SMTP(cfg["host"], cfg["port"], timeout=20)
    try:
        smtp.ehlo()
        if cfg["security"] == "starttls":
            smtp.starttls(context=context)
            smtp.ehlo()
        if cfg["user"]:
            smtp.login(cfg["user"], cfg["password"])
        smtp.send_message(msg)
    finally:
        try:
            smtp.quit()
        except Exception:  # noqa: BLE001 - the message is already handed over
            pass


def _scrub(text):
    """Error text without credentials or reset links."""
    text = str(text)
    cfg = settings() or {}
    for secret in (cfg.get("password"),):
        if secret:
            text = text.replace(secret, "***")
    import re
    return re.sub(r"token=[A-Za-z0-9_\-]+", "token=***", text)[:300]


def deliver_pending(conn, limit=30):
    """Send what is due.  Returns a short summary for the job log."""
    cfg = settings()
    if cfg is None:
        return "offline: %d queued" % conn.execute(
            "SELECT COUNT(*) FROM mail_outbox WHERE status IN ('queued', "
            "'sending')").fetchone()[0]
    now = clock.iso()
    rows = conn.execute(
        "SELECT * FROM mail_outbox WHERE (status='queued' AND next_at<=?) OR "
        "(status='sending' AND claimed_until<?) ORDER BY id LIMIT ?",
        (now, now, limit)).fetchall()
    sent = retry = failed = 0
    for row in rows:
        if not _claim(conn, row["id"]):
            continue                         # another worker has it
        attempts = (row["attempts"] or 0) + 1
        try:
            _transmit(_message(row, cfg), cfg)
        except smtplib.SMTPRecipientsRefused as exc:
            conn.execute(
                "UPDATE mail_outbox SET status='failed', attempts=?, error=?, "
                "claimed_until='' WHERE id=?",
                (attempts, "address refused: %s" % _scrub(exc), row["id"]))
            failed += 1
        except Exception as exc:  # noqa: BLE001 - temporary: try later
            final = attempts >= MAX_ATTEMPTS
            wait = BACKOFF_MINUTES[min(attempts - 1,
                                       len(BACKOFF_MINUTES) - 1)]
            conn.execute(
                "UPDATE mail_outbox SET status=?, attempts=?, error=?, "
                "next_at=?, claimed_until='' WHERE id=?",
                ("failed" if final else "queued", attempts,
                 "%s: %s" % (type(exc).__name__, _scrub(exc)),
                 clock.iso(clock.now_utc() + timedelta(minutes=wait)),
                 row["id"]))
            failed += final
            retry += not final
        else:
            conn.execute(
                "UPDATE mail_outbox SET status='sent', sent_at=?, attempts=?, "
                "error='', claimed_until='' WHERE id=?",
                (clock.iso(), attempts, row["id"]))
            sent += 1
        conn.commit()
    return "sent %d, retry later %d, failed %d" % (sent, retry, failed)


def kick(db_path):
    """Try the queue now in the background (right after a reset request),
    instead of waiting for the next scheduler minute."""
    if settings() is None or not db_path:
        return

    def run():
        from . import db
        conn = db.connect(db_path)
        try:
            deliver_pending(conn)
        except Exception:  # noqa: BLE001 - the scheduler will try again
            pass
        finally:
            conn.close()
    threading.Thread(target=run, name="bb-mail-kick", daemon=True).start()


def queue_state(conn):
    """For the Operator console."""
    row = conn.execute(
        "SELECT COUNT(*) AS n, MIN(created_at) AS oldest FROM mail_outbox "
        "WHERE status IN ('queued', 'sending')").fetchone()
    last_err = conn.execute(
        "SELECT error, created_at FROM mail_outbox WHERE error<>'' ORDER BY "
        "id DESC LIMIT 1").fetchone()
    failed = conn.execute("SELECT COUNT(*) FROM mail_outbox WHERE "
                          "status='failed'").fetchone()[0]
    age = None
    if row["oldest"]:
        age = clock.minutes_between(row["oldest"], clock.iso())
    return {"pending": row["n"], "oldest_minutes": age, "failed": failed,
            "last_error": last_err["error"] if last_err else "",
            "configured": settings() is not None}
