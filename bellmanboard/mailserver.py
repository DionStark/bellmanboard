"""BellmanBoard's own mail server, seen from the panel (owner, 13.12).

The service itself is Postfix + Dovecot + OpenDKIM on this server, built
by deploy/mail/setup-mail.sh.  The panel (running as the `bellman` user,
never root) does three things here:

1. Checks, honestly: is the service installed and running, are its ports
   open here, can this server reach other mail servers on port 25 (many
   hosts -- Vultr among them -- block it until asked), does the reverse
   DNS of the IP name the mail host, is there a real TLS certificate.
2. DNS: the records bellmanboard.com must carry (MX, SPF, DKIM, DMARC,
   the mail host's A record, the PTR at the server host) -- each with its
   live state from real DNS and the exact value to set if it is wrong.
3. Mailboxes: create, reset the password, delete.  The password is typed
   twice, hashed at once (PBKDF2, the format Dovecot verifies) and written
   only to the Dovecot password file; it never reaches the database, a
   log, a backup export or the page.

Files (in BB_MAIL_DIR, written by the panel, read by Postfix / Dovecot):
  users      address:{PBKDF2}hash        (mode 640, group dovecot)
  mailboxes  address OK                  (Postfix: which addresses exist)
  senders    address address             (who may send as whom)
  aliases    postmaster@ abuse@ dmarc@ -> the service mailbox
  dkim.txt   the DKIM public key (from setup-mail.sh)
"""
import hashlib
import os
import re
import secrets
import socket
import ssl
import string
import subprocess
import time
from datetime import datetime, timezone

from . import clock, dnsquery
from . import roles as roles_mod

SELECTOR = "mail"
SERVICE_ALIASES = ("postmaster", "abuse", "dmarc")
RESERVED = set(SERVICE_ALIASES) | {"no-reply", "noreply", "mailer-daemon",
                                    "root", "hostmaster", "webmaster"}
PBKDF2_ROUNDS = 100000
MIN_PASSWORD = 12
_LOCAL = re.compile(r"^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$")


class MailError(ValueError):
    pass


def require(actor):
    """The service layer checks again, whatever route called it: only the
    platform owner and the system administrator touch the mail server."""
    if actor is None or not roles_mod.has_cap(actor, "platform.mail"):
        raise PermissionError("not allowed")


def config():
    """The mail server's settings from env.production."""
    domain = (os.environ.get("BB_MAIL_DOMAIN") or "").strip().lower()
    return {
        "domain": domain,
        "host": (os.environ.get("BB_MAIL_HOST") or
                 ("mail." + domain if domain else "")).strip().lower(),
        "ip": (os.environ.get("BB_MAIL_IP") or "").strip(),
        "dir": (os.environ.get("BB_MAIL_DIR") or "").strip(),
    }


def installed(cfg):
    return bool(cfg["dir"]) and os.path.isfile(
        os.path.join(cfg["dir"], "users"))


# ------------------------------------------------------------ passwords

def hash_password(password):
    """Dovecot's {PBKDF2} scheme: $1$salt$rounds$hex(sha1)."""
    salt = "".join(secrets.choice(string.ascii_letters + string.digits)
                   for _ in range(16))
    digest = hashlib.pbkdf2_hmac("sha1", password.encode("utf-8"),
                                 salt.encode(), PBKDF2_ROUNDS, 20).hex()
    return "{PBKDF2}$1$%s$%d$%s" % (salt, PBKDF2_ROUNDS, digest)


def verify_password(password, stored):
    try:
        _s, _one, salt, rounds, digest = stored.split("$")
    except ValueError:
        return False
    got = hashlib.pbkdf2_hmac("sha1", password.encode("utf-8"),
                              salt.encode(), int(rounds), 20).hex()
    return secrets.compare_digest(got, digest)


def check_password(password, again):
    if password != again:
        raise MailError("The two passwords are not the same.")
    if len(password) < MIN_PASSWORD:
        raise MailError("At least 12 characters.")
    if password.strip() != password or ":" in password or "\n" in password:
        raise MailError("No spaces at the ends, no colon.")


# ------------------------------------------------------------- mailboxes

def _read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return [ln.rstrip("\n") for ln in fh if ln.strip()]
    except FileNotFoundError:
        return []


def _write(path, lines):
    """Rewrite in place (keeps owner, group and mode that setup-mail.sh
    gave the file), flushed to disk."""
    data = "".join(ln + "\n" for ln in lines)
    with open(path, "a+", encoding="utf-8") as fh:
        fh.seek(0)
        fh.truncate()
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())


def address_of(cfg, local):
    local = (local or "").strip().lower()
    if not _LOCAL.match(local) or ".." in local:
        raise MailError("Use letters, digits, dot, dash or underscore.")
    if local in RESERVED:
        raise MailError("This name is reserved for the mail service.")
    return "%s@%s" % (local, cfg["domain"])


def list_boxes(conn):
    return conn.execute("SELECT * FROM mail_boxes WHERE deleted_at='' "
                        "ORDER BY address").fetchall()


def service_box(conn):
    """The mailbox that receives postmaster@, abuse@ and dmarc@."""
    row = conn.execute("SELECT * FROM mail_boxes WHERE deleted_at='' AND "
                       "service=1").fetchone()
    return row


def _sync_maps(cfg, conn):
    boxes = [b["address"] for b in list_boxes(conn)]
    d = cfg["dir"]
    _write(os.path.join(d, "mailboxes"), ["%s OK" % a for a in boxes])
    _write(os.path.join(d, "senders"), ["%s %s" % (a, a) for a in boxes])
    svc = service_box(conn)
    _write(os.path.join(d, "aliases"),
           ["%s@%s %s" % (n, cfg["domain"], svc["address"])
            for n in SERVICE_ALIASES] if svc else [])


RELOAD_FILE = "reload"


def reload_postfix(runner=None, cfg=None):
    """Postfix reads its address tables at start.  The panel runs with
    NoNewPrivileges and a read-only system, so it cannot call sudo: it
    writes a time into <mail dir>/reload, and the root-owned systemd path
    unit bellmanboard-mail-reload.path runs `postfix reload` when that
    file changes (setup-mail.sh installs it).  Dovecot sees a changed
    password file by itself."""
    cfg = cfg or config()
    try:
        _write(os.path.join(cfg["dir"], RELOAD_FILE),
               ["%d" % time.time()])
        return True
    except OSError:
        return False


def writable(cfg):
    """Can the panel write the mail files?  False on a read-only mount
    (the service's ProtectSystem) as much as on file modes."""
    return all(os.access(os.path.join(cfg["dir"], f), os.W_OK)
               for f in ("users", "mailboxes", "senders", "aliases"))


def _need_writable(cfg):
    if not writable(cfg):
        raise MailError(
            "The panel cannot write the mail files. System administrator: "
            "run deploy/mail/setup-mail.sh again (it gives the panel write "
            "access to the mail folder only), then restart bellmanboard.")


def create_box(conn, cfg, actor, local, display_name, password, again,
               runner=None):
    require(actor)
    if not installed(cfg):
        raise MailError("The mail service is not installed on this server.")
    address = address_of(cfg, local)
    check_password(password, again)
    _need_writable(cfg)
    if conn.execute("SELECT 1 FROM mail_boxes WHERE address=? AND "
                    "deleted_at=''", (address,)).fetchone():
        raise MailError("This mailbox exists already.")
    users = os.path.join(cfg["dir"], "users")
    lines = [ln for ln in _read(users) if not ln.startswith(address + ":")]
    lines.append("%s:%s::::::" % (address, hash_password(password)))
    _write(users, lines)
    first = service_box(conn) is None
    conn.execute(
        "INSERT INTO mail_boxes(address, display_name, service, created_by, "
        "created_at) VALUES (?,?,?,?,?)",
        (address, (display_name or "").strip()[:120], 1 if first else 0,
         actor["id"], clock.iso()))
    conn.commit()
    _sync_maps(cfg, conn)
    return address, reload_postfix(runner, cfg)


def reset_password(conn, cfg, actor, box_id, password, again):
    require(actor)
    box = _box(conn, box_id)
    check_password(password, again)
    _need_writable(cfg)
    users = os.path.join(cfg["dir"], "users")
    lines = [ln for ln in _read(users)
             if not ln.startswith(box["address"] + ":")]
    lines.append("%s:%s::::::" % (box["address"], hash_password(password)))
    _write(users, lines)
    return box["address"]


def delete_box(conn, cfg, actor, box_id, runner=None):
    """The address stops existing at once; the messages already stored
    stay on the server (owned by the mail system, not the panel)."""
    require(actor)
    box = _box(conn, box_id)
    if box["service"] and len(list_boxes(conn)) > 1:
        raise MailError("This mailbox receives postmaster@ and abuse@: "
                        "make another one the service mailbox first.")
    _need_writable(cfg)
    users = os.path.join(cfg["dir"], "users")
    _write(users, [ln for ln in _read(users)
                   if not ln.startswith(box["address"] + ":")])
    conn.execute("UPDATE mail_boxes SET deleted_at=?, service=0 WHERE id=?",
                 (clock.iso(), box["id"]))
    conn.commit()
    _sync_maps(cfg, conn)
    return box["address"], reload_postfix(runner, cfg)


def make_service(conn, cfg, actor, box_id, runner=None):
    require(actor)
    _need_writable(cfg)
    box = _box(conn, box_id)
    conn.execute("UPDATE mail_boxes SET service=0")
    conn.execute("UPDATE mail_boxes SET service=1 WHERE id=?", (box["id"],))
    conn.commit()
    _sync_maps(cfg, conn)
    return box["address"], reload_postfix(runner, cfg)


def _box(conn, box_id):
    box = conn.execute("SELECT * FROM mail_boxes WHERE id=? AND "
                       "deleted_at=''", (int(box_id),)).fetchone()
    if box is None:
        raise LookupError("not found")
    return box


# ------------------------------------------------------------------ DNS

def dkim_value(cfg):
    """The TXT value of the DKIM key setup-mail.sh generated, or None."""
    path = os.path.join(cfg["dir"] or "", "dkim.txt")
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
    except OSError:
        return None
    parts = re.findall(r'"([^"]*)"', raw)
    value = "".join(parts).strip()
    return value or None


def expected_records(cfg):
    """[(key, type, Porkbun host field, full name, value, priority, where)]"""
    d, host, ip = cfg["domain"], cfg["host"], cfg["ip"]
    sub = host[:-len(d) - 1] if host.endswith("." + d) else host
    recs = [
        ("a", "A", sub, host, ip, None, "porkbun"),
        ("mx", "MX", "", d, host, 10, "porkbun"),
        ("spf", "TXT", "", d, "v=spf1 mx ip4:%s -all" % ip, None, "porkbun"),
        ("dkim", "TXT", "%s._domainkey" % SELECTOR,
         "%s._domainkey.%s" % (SELECTOR, d), dkim_value(cfg), None,
         "porkbun"),
        ("dmarc", "TXT", "_dmarc", "_dmarc." + d,
         "v=DMARC1; p=quarantine; rua=mailto:dmarc@%s; adkim=r; aspf=r" % d,
         None, "porkbun"),
        ("ptr", "PTR", ip, dnsquery.ptr_name(ip) if ip else "", host, None,
         "host"),
    ]
    return recs


def _norm(v):
    return " ".join((v or "").replace('"', "").split()).rstrip(".").lower()


def _kv(value):
    out = {}
    for part in value.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip().lower()] = v.strip()
    return out


def dns_state(cfg, lookup=None):
    """For every expected record: state 'ok' | 'missing' | 'wrong' |
    'unknown' (DNS did not answer), what DNS holds now, and the value to
    set.  lookup(name, type) -> dnsquery.Answer (tests pass a fake)."""
    lookup = lookup or dnsquery.query
    out = []
    for key, rtype, field, name, want, prio, where in expected_records(cfg):
        if not name or not want:
            out.append({"key": key, "type": rtype, "host_field": field,
                        "name": name, "want": want, "priority": prio,
                        "where": where, "state": "unknown", "found": [],
                        "note": "the DKIM key is not generated yet"
                        if key == "dkim" else "not configured"})
            continue
        ans = lookup(name, "TXT" if rtype == "TXT" else rtype)
        found = list(ans.records)
        note = ""
        if ans.rcode in ("timeout", "error"):
            state = "unknown"
            note = "DNS did not answer"
        elif key == "spf":
            spf = [r for r in found if _norm(r).startswith("v=spf1")]
            found = spf
            if not spf:
                state = "missing"
            elif len(spf) > 1:
                state, note = "wrong", "more than one SPF record"
            else:
                terms = _norm(spf[0]).split()
                ok = ("ip4:%s" % cfg["ip"] in terms or "mx" in terms or
                      "a:%s" % cfg["host"] in terms)
                state = "ok" if ok and terms[-1] in ("-all", "~all") \
                    else "wrong"
                if not ok:
                    note = "this server is not allowed to send"
        elif key == "dkim":
            got = [r for r in found if "p=" in r.replace(" ", "")]
            found = got
            want_p = _kv(want).get("p", "").replace(" ", "")
            if not got:
                state = "missing"
            elif any(_kv(r).get("p", "").replace(" ", "") == want_p
                     for r in got):
                state = "ok"
            else:
                state, note = "wrong", "a different key"
        elif key == "dmarc":
            got = [r for r in found if _norm(r).startswith("v=dmarc1")]
            found = got
            if not got:
                state = "missing"
            else:
                policy = _kv(got[0]).get("p", "").lower()
                state = "ok" if policy in ("quarantine", "reject") \
                    else "wrong"
                if policy == "none":
                    note = "p=none only watches; use quarantine"
        elif key == "mx":
            hosts = [r.split(" ", 1)[1] if " " in r else r for r in found]
            if not found:
                state = "missing"
            elif all(_norm(h) == cfg["host"] for h in hosts):
                state = "ok"
            else:
                state = "wrong"
                note = "remove the other MX records (e.g. a forwarding " \
                       "service): mail must come only to this server"
        else:                                   # A, PTR
            if not found:
                state = "missing"
            elif [_norm(r) for r in found] == [_norm(want)]:
                state = "ok"
            else:
                state = "wrong"
        out.append({"key": key, "type": rtype, "host_field": field,
                    "name": name, "want": want, "priority": prio,
                    "where": where, "state": state, "found": found,
                    "note": note})
    return out


# ---------------------------------------------------------------- checks

def _connect(host, port, timeout):
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.settimeout(timeout)
            banner = s.recv(200).decode("ascii", "replace")
        return True, banner.strip()[:120]
    except OSError as exc:
        return False, exc.__class__.__name__


def outbound_25(lookup=None, connect=None):
    """Can this server open a connection to another mail server on port
    25?  Tried against the MX of two big providers; a timeout means the
    hosting company blocks it."""
    lookup = lookup or dnsquery.query
    connect = connect or _connect
    tried = []
    for domain in ("gmail.com", "outlook.com"):
        mx = sorted(lookup(domain, "MX").records,
                    key=lambda r: int(r.split()[0]) if r[0].isdigit() else 0)
        for rec in mx[:1]:
            host = rec.split(" ", 1)[-1]
            ok, banner = connect(host, 25, 8)
            tried.append(host)
            if ok and banner.startswith("220"):
                return {"state": "ok", "detail": "%s answered" % host}
    if not tried:
        return {"state": "unknown", "detail": "DNS did not answer"}
    return {"state": "blocked", "detail": "no answer from %s on port 25"
            % ", ".join(tried)}


def service_states(runner=None):
    run = runner or subprocess.run
    out = {}
    for unit in ("postfix", "dovecot", "opendkim"):
        try:
            r = run(["systemctl", "is-active", unit], capture_output=True,
                    text=True, timeout=10)
            out[unit] = (r.stdout or "").strip() or "unknown"
        except (OSError, subprocess.SubprocessError):
            out[unit] = "unknown"
    return out


# 465 (SMTP) and 993 (IMAP) are encrypted from the first byte: a plain
# connection waits for a greeting that never comes (Miko, live 13.12:
# both were shown closed while they answered).  They are checked with a
# TLS handshake, then the greeting inside it.
TLS_PORTS = (465, 993)
GREETING = {25: "220", 587: "220", 465: "220", 993: "* OK"}


def _tls_connect(host, port, timeout):
    """TLS handshake without judging the certificate (tls_state does
    that), then the greeting."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection((host, port), timeout=timeout) as raw:
            with ctx.wrap_socket(raw) as s:
                s.settimeout(timeout)
                banner = s.recv(200).decode("ascii", "replace")
        return True, banner.strip()[:120]
    except (OSError, ssl.SSLError) as exc:
        return False, exc.__class__.__name__


def local_ports(connect=None, tls_connect=None):
    """{port: True when the service answers with its greeting}."""
    connect = connect or _connect
    tls_connect = tls_connect or _tls_connect
    out = {}
    for port in (25, 465, 587, 993):
        ok, banner = (tls_connect if port in TLS_PORTS else connect)(
            "127.0.0.1", port, 4)
        out[port] = bool(ok and banner.startswith(GREETING[port]))
    return out


def tls_state(cfg, port=993, timeout=6):
    """Does the server present a valid certificate for the mail name?"""
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection(("127.0.0.1", port),
                                      timeout=timeout) as raw:
            with ctx.wrap_socket(raw, server_hostname=cfg["host"]) as s:
                cert = s.getpeercert()
        end = datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z") \
            .replace(tzinfo=timezone.utc)
        days = (end - datetime.now(timezone.utc)).days
        return {"state": "ok" if days > 14 else "expiring",
                "detail": "valid %d more days" % days}
    except ssl.SSLCertVerificationError as exc:
        return {"state": "invalid", "detail": exc.verify_message or
                "not a trusted certificate for this name"}
    except (OSError, ValueError, KeyError) as exc:
        return {"state": "unknown", "detail": exc.__class__.__name__}


def queue_size(runner=None):
    run = runner or subprocess.run
    try:
        r = run(["mailq"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    text = r.stdout or ""
    if "is empty" in text:
        return 0
    m = re.search(r"in (\d+) Request", text)
    return int(m.group(1)) if m else None
