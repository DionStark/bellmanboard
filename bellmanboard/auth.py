"""Accounts, passwords, sessions, lockout and two-factor sign-in.

Rules:
- One account = one person; the role is assigned to the person and only
  the General Manager (staff.manage) changes it.  Nobody raises their
  own role and there is no role switcher.
- Housekeepers are staff records without a web login.
- Passwords: PBKDF2-HMAC-SHA256 at the OWASP Password Storage Cheat
  Sheet work factor (600 000 iterations); older hashes are upgraded at
  the next successful sign-in.  Minimum length 10.
- Sessions: the cookie carries a random token; the database stores only
  its SHA-256, so a copy of the database does not hand out sessions.
  Role, password or active-flag changes bump `session_version`, which
  kills the rights of already-open sessions immediately.
- Lockout: 5 failed sign-ins for one e-mail, or 30 from one address,
  lock that key for 15 minutes.
- Two-factor (TOTP, RFC 6238) for any account that enrols; mandatory
  enrolment for Owner, Operator and General Manager when
  BB_REQUIRE_2FA=1.
"""
import base64
import hashlib
import hmac
import os
import secrets
import sqlite3
import struct
import time
from datetime import timedelta

from . import clock, roles as roles_mod

SESSION_HOURS = 12
SESSION_IDLE_HOURS = 4
PBKDF2_ROUNDS = int(os.environ.get("BB_PBKDF2_ROUNDS", "600000"))
MIN_PASSWORD = 10
LOCK_EMAIL_AFTER = 5
LOCK_IP_AFTER = 30
LOCK_MINUTES = 15
TWOFA_ROLES = {"OWNER", "OPERATOR", "GM"}

_COMMON = {
    "password12", "password123", "1234567890", "qwertyuiop",
    "12345678910", "administrator", "letmein123", "welcome123",
    "hotel12345", "bellmanboard",
}


class PasswordPolicyError(ValueError):
    pass


def _now():
    return clock.now_utc()


def _iso(dt):
    return clock.iso(dt)


def _sha(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


# ------------------------------------------------------------ passwords

def check_password_policy(password, email=""):
    if len(password or "") < MIN_PASSWORD:
        raise PasswordPolicyError(
            "The password must be at least %d characters long."
            % MIN_PASSWORD)
    low = password.lower()
    if low in _COMMON or (email and low == email.strip().lower()):
        raise PasswordPolicyError("This password is too easy to guess.")
    if len(set(password)) < 4:
        raise PasswordPolicyError("This password is too easy to guess.")


def hash_password(password, rounds=None):
    rounds = rounds or PBKDF2_ROUNDS
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                 salt, rounds)
    return "pbkdf2$%d$%s$%s" % (rounds, salt.hex(), digest.hex())


def verify_password(password, stored):
    try:
        scheme, rounds, salt_hex, digest_hex = stored.split("$")
        if scheme != "pbkdf2":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex),
            int(rounds))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, AttributeError):
        return False


def _needs_rehash(stored):
    try:
        return int(stored.split("$")[1]) < PBKDF2_ROUNDS
    except (IndexError, ValueError):
        return True


_DUMMY_HASH = None


def _dummy_hash():
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_hex(8))
    return _DUMMY_HASH


# ------------------------------------------------------------- accounts

def _security_version(conn, account_id):
    row = conn.execute(
        "SELECT session_version FROM account_security WHERE account_id=?",
        (account_id,)).fetchone()
    return row["session_version"] if row else 1


def bump_security_version(conn, account_id):
    conn.execute(
        "INSERT INTO account_security(account_id, session_version) "
        "VALUES (?, 2) ON CONFLICT(account_id) DO UPDATE SET "
        "session_version = session_version + 1", (account_id,))


def create_account(conn, *, email, full_name, role, password=None,
                   hotel_id=None, created_by=None, color="#2f5aa8",
                   lang="en", phone="", must_change=False,
                   hourly_rate=0.0, username=""):
    """Create a personal account.  Hotel roles require the role to be
    enabled for that hotel.  Everyone signs in with a password, by
    e-mail or -- for staff without e-mail -- by a login name."""
    if role not in roles_mod.ROLES:
        raise ValueError("unknown role: %s" % role)
    if roles_mod.scope(role) == "hotel":
        if hotel_id is None:
            raise ValueError("hotel role requires a hotel")
        enabled = {r["role"] for r in conn.execute(
            "SELECT role FROM hotel_roles WHERE hotel_id=?", (hotel_id,))}
        if role not in enabled:
            raise ValueError("role %s is not enabled for this hotel" % role)
    elif hotel_id is not None:
        raise ValueError("platform roles do not belong to a hotel")
    phone = normalise_phone(phone)
    email_value = (email or "").strip().lower() or None
    user_value = normalise_username(username) or None
    if email_value is not None and ("@" not in email_value
                                    or len(email_value) > 254):
        raise ValueError("a valid e-mail is required")
    if email_value is None and user_value is None:
        raise ValueError("an e-mail or a login name is required")
    check_password_policy(password or "", email_value or user_value)
    pw_hash = hash_password(password)
    try:
        cur = conn.execute(
            "INSERT INTO accounts(hotel_id, email, username, phone, "
            "full_name, role, password_hash, must_change_password, "
            "hourly_rate, color, lang, active, created_at, created_by) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,1,?,?)",
            (hotel_id, email_value, user_value, phone,
             full_name.strip()[:120], role,
             pw_hash, 1 if must_change else 0, float(hourly_rate or 0),
             color, lang, _iso(_now()), created_by))
    except sqlite3.IntegrityError:
        raise ValueError("an account with this e-mail or login exists")
    conn.execute(
        "INSERT INTO account_security(account_id, session_version) "
        "VALUES (?, 1)", (cur.lastrowid,))
    conn.commit()
    return cur.lastrowid


def normalise_phone(phone):
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if digits and not 8 <= len(digits) <= 15:
        raise ValueError("the phone number must have 8-15 digits")
    return digits


def normalise_username(name):
    """Login names: 3-40 of a-z 0-9 . _ - (case-insensitive), never an
    e-mail address (that goes in the e-mail field)."""
    name = (name or "").strip().lower()
    if not name:
        return ""
    if "@" in name or not 3 <= len(name) <= 40 or any(
            not (ch.isalnum() and ch.isascii()) and ch not in "._-"
            for ch in name):
        raise ValueError("a login name has 3-40 letters, digits, dots, "
                         "dashes or underscores")
    return name


# -------------------------------------------------------------- lockout

def _attempt_row(conn, key):
    return conn.execute("SELECT * FROM login_attempts WHERE key=?",
                        (key,)).fetchone()


def is_locked(conn, email, ip=""):
    now = _iso(_now())
    for key in ("email:" + (email or "").strip().lower(), "ip:" + ip):
        row = _attempt_row(conn, key)
        if row and row["locked_until"] and row["locked_until"] > now:
            return True
    return False


def _record_failure(conn, key, limit):
    now = _now()
    row = _attempt_row(conn, key)
    failures = (row["failures"] if row else 0) + 1
    locked = ""
    if failures >= limit:
        locked = _iso(now + timedelta(minutes=LOCK_MINUTES))
        failures = 0
    conn.execute(
        "INSERT INTO login_attempts(key, failures, locked_until, last_at) "
        "VALUES (?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
        "failures=excluded.failures, locked_until=CASE WHEN "
        "excluded.locked_until<>'' THEN excluded.locked_until ELSE "
        "login_attempts.locked_until END, last_at=excluded.last_at",
        (key, failures, locked, _iso(now)))


def _clear_failures(conn, email):
    conn.execute("DELETE FROM login_attempts WHERE key=?",
                 ("email:" + email,))


def authenticate(conn, email, password, ip=""):
    """Return the account row, or None.  Applies lockout and spends the
    same hashing time whether or not the account exists."""
    email = (email or "").strip().lower()
    if is_locked(conn, email, ip):
        return None
    row = conn.execute(
        "SELECT * FROM accounts WHERE email=?" if "@" in email else
        "SELECT * FROM accounts WHERE username=?", (email,)).fetchone()
    ok = False
    if row is not None and row["password_hash"]:
        ok = verify_password(password or "", row["password_hash"])
    else:
        verify_password(password or "", _dummy_hash())
    if ok and (not row["active"] or row["role"] in roles_mod.NO_WEB_LOGIN):
        ok = False
    if ok and row["hotel_id"] is not None:
        enabled = conn.execute(
            "SELECT 1 FROM hotel_roles WHERE hotel_id=? AND role=?",
            (row["hotel_id"], row["role"])).fetchone()
        ok = enabled is not None
    if not ok:
        _record_failure(conn, "email:" + email, LOCK_EMAIL_AFTER)
        if ip:
            _record_failure(conn, "ip:" + ip, LOCK_IP_AFTER)
        conn.commit()
        return None
    _clear_failures(conn, email)
    if _needs_rehash(row["password_hash"]):
        conn.execute("UPDATE accounts SET password_hash=? WHERE id=?",
                     (hash_password(password), row["id"]))
    conn.commit()
    return row


# ------------------------------------------------------------- sessions

def create_session(conn, account_id, ip=""):
    token = secrets.token_urlsafe(32)
    now = _now()
    conn.execute(
        "INSERT INTO sessions(token, account_id, security_version, "
        "created_at, last_seen_at, expires_at, ip) VALUES (?,?,?,?,?,?,?)",
        (_sha(token), account_id, _security_version(conn, account_id),
         _iso(now), _iso(now), _iso(now + timedelta(hours=SESSION_HOURS)),
         ip[:64]))
    conn.commit()
    return token


def get_account_by_session(conn, token):
    """Resolve a cookie token to the account, re-checking everything:
    absolute and idle expiry, active flag, enabled role, and the
    security version."""
    if not token or len(token) > 128:
        return None
    hashed = _sha(token)
    row = conn.execute(
        "SELECT s.expires_at AS exp, s.last_seen_at AS seen, "
        "s.security_version AS sver, a.* FROM sessions s "
        "JOIN accounts a ON a.id = s.account_id WHERE s.token=?",
        (hashed,)).fetchone()
    if row is None:
        return None
    now = _now()
    if row["exp"] <= _iso(now):
        return None
    if row["seen"] and row["seen"] <= _iso(
            now - timedelta(hours=SESSION_IDLE_HOURS)):
        return None
    if not row["active"] or row["role"] in roles_mod.NO_WEB_LOGIN:
        return None
    if row["sver"] != _security_version(conn, row["id"]):
        return None
    if row["hotel_id"] is not None and conn.execute(
            "SELECT 1 FROM hotel_roles WHERE hotel_id=? AND role=?",
            (row["hotel_id"], row["role"])).fetchone() is None:
        return None
    if not row["seen"] or row["seen"] <= _iso(now - timedelta(minutes=5)):
        conn.execute("UPDATE sessions SET last_seen_at=? WHERE token=?",
                     (_iso(now), hashed))
        conn.commit()
    return row


def destroy_session(conn, token):
    if token:
        conn.execute("DELETE FROM sessions WHERE token=?", (_sha(token),))
        conn.commit()


def destroy_all_sessions(conn, account_id):
    conn.execute("DELETE FROM sessions WHERE account_id=?", (account_id,))
    bump_security_version(conn, account_id)
    conn.commit()


def purge_expired(conn):
    now = _iso(_now())
    conn.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
    conn.execute("DELETE FROM login_challenges WHERE expires_at<=?", (now,))
    conn.execute("DELETE FROM password_resets WHERE expires_at<=?", (now,))
    conn.commit()


# ------------------------------------------------- role / active / pass

def set_role(conn, account_id, new_role, *, hotel_id):
    if new_role not in roles_mod.ROLES:
        raise ValueError("unknown role")
    if roles_mod.scope(new_role) != "hotel":
        raise ValueError("only hotel roles can be assigned here")
    enabled = {r["role"] for r in conn.execute(
        "SELECT role FROM hotel_roles WHERE hotel_id=?", (hotel_id,))}
    if new_role not in enabled:
        raise ValueError("role not enabled for this hotel")
    row = conn.execute("SELECT * FROM accounts WHERE id=?",
                       (account_id,)).fetchone()
    if not row["password_hash"]:
        raise ValueError("create a sign-in for this person first")
    conn.execute("UPDATE accounts SET role=? WHERE id=?",
                 (new_role, account_id))
    bump_security_version(conn, account_id)
    conn.commit()


def set_active(conn, account_id, active):
    conn.execute("UPDATE accounts SET active=? WHERE id=?",
                 (1 if active else 0, account_id))
    if not active:
        conn.execute("DELETE FROM sessions WHERE account_id=?",
                     (account_id,))
        bump_security_version(conn, account_id)
    conn.commit()


def set_password(conn, account_id, new_password, *, must_change=False):
    row = conn.execute("SELECT email FROM accounts WHERE id=?",
                       (account_id,)).fetchone()
    check_password_policy(new_password, row["email"] if row else "")
    conn.execute(
        "UPDATE accounts SET password_hash=?, must_change_password=? "
        "WHERE id=?", (hash_password(new_password),
                       1 if must_change else 0, account_id))
    conn.execute("DELETE FROM sessions WHERE account_id=?", (account_id,))
    bump_security_version(conn, account_id)
    conn.commit()


def change_own_password(conn, account, current, new_password):
    row = conn.execute("SELECT * FROM accounts WHERE id=?",
                       (account["id"],)).fetchone()
    if not verify_password(current or "", row["password_hash"]):
        raise PermissionError("current password is wrong")
    if current == new_password:
        raise PasswordPolicyError("Choose a new password.")
    set_password(conn, account["id"], new_password)


# ---------------------------------------------------------- reset links

RESET_HOURS = 1


def create_password_reset(conn, email):
    """Queue a reset link for an existing, active, web-login account.
    Always behaves the same for unknown addresses (no enumeration)."""
    email = (email or "").strip().lower()
    row = conn.execute(
        "SELECT * FROM accounts WHERE email=? AND active=1",
        (email,)).fetchone()
    if row is None or row["role"] in roles_mod.NO_WEB_LOGIN:
        return None
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO password_resets(token, account_id, expires_at) "
        "VALUES (?,?,?)", (_sha(token), row["id"],
                           _iso(_now() + timedelta(hours=RESET_HOURS))))
    conn.commit()
    return token


def consume_password_reset(conn, token, new_password):
    row = conn.execute(
        "SELECT * FROM password_resets WHERE token=?",
        (_sha(token or ""),)).fetchone()
    if row is None or row["used_at"] or row["expires_at"] <= _iso(_now()):
        raise PermissionError("this link is no longer valid")
    set_password(conn, row["account_id"], new_password)
    conn.execute("UPDATE password_resets SET used_at=? WHERE token=?",
                 (_iso(_now()), row["token"]))
    conn.commit()
    return row["account_id"]


# ----------------------------------------------------------------- TOTP

def new_totp_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii")


def _totp_at(secret, step):
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", step), "sha1").digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset:offset + 4])[0]
            & 0x7FFFFFFF) % 1000000
    return "%06d" % code


def totp_now(secret, at=None):
    return _totp_at(secret, int((at or time.time()) // 30))


def verify_totp(conn, account_id, code, secret=None):
    """Accept the current code or one step either side; a code is
    accepted once (replay protection)."""
    row = conn.execute("SELECT * FROM accounts WHERE id=?",
                       (account_id,)).fetchone()
    secret = secret or row["totp_secret"]
    code = (code or "").strip().replace(" ", "")
    if not secret or not code.isdigit() or len(code) != 6:
        return False
    step_now = int(time.time() // 30)
    for step in (step_now - 1, step_now, step_now + 1):
        if hmac.compare_digest(_totp_at(secret, step), code):
            if step <= row["totp_last_step"]:
                return False
            conn.execute(
                "UPDATE accounts SET totp_last_step=? WHERE id=?",
                (step, account_id))
            conn.commit()
            return True
    return False


def totp_uri(account, secret):
    from urllib.parse import quote
    label = quote("BellmanBoard:%s" % (account["email"] or ""))
    return ("otpauth://totp/%s?secret=%s&issuer=BellmanBoard"
            % (label, secret))


def reset_2fa(conn, account_id):
    """Forget the account's authenticator: at the next sign-in a role that
    needs two-factor gets the set-up screen with a new key.  Every open
    session of the account ends."""
    conn.execute("UPDATE accounts SET totp_enabled=0, totp_secret='', "
                 "totp_last_step=0 WHERE id=?", (int(account_id),))
    bump_security_version(conn, account_id)
    conn.commit()


def requires_2fa_enrolment(account):
    return (os.environ.get("BB_REQUIRE_2FA") == "1"
            and account["role"] in TWOFA_ROLES
            and not account["totp_enabled"])


def create_challenge(conn, account_id, purpose):
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO login_challenges(token, account_id, purpose, "
        "expires_at) VALUES (?,?,?,?)",
        (_sha(token), account_id, purpose,
         _iso(_now() + timedelta(minutes=10))))
    conn.commit()
    return token


def get_challenge(conn, token):
    if not token:
        return None
    row = conn.execute(
        "SELECT * FROM login_challenges WHERE token=?",
        (_sha(token),)).fetchone()
    if row is None or row["expires_at"] <= _iso(_now()):
        return None
    return row


def drop_challenge(conn, token):
    conn.execute("DELETE FROM login_challenges WHERE token=?",
                 (_sha(token or ""),))
    conn.commit()


# ---------------------------------------------------------------- audit

_SENSITIVE_KEYS = {"password", "current_password", "new_password",
                   "csrf", "code", "secret", "token"}


def audit(conn, actor, action, *, target="", detail="", hotel_id=None,
          ip=""):
    """Write one audit line.  `actor` is an account mapping or None."""
    try:
        conn.execute(
            "INSERT INTO audit_log(at, actor_id, actor_role, hotel_id, "
            "action, target, detail, ip) VALUES (?,?,?,?,?,?,?,?)",
            (_iso(_now()), actor["id"] if actor else None,
             actor["role"] if actor else "",
             hotel_id if hotel_id is not None else
             (actor["hotel_id"] if actor else None),
             action[:80], str(target)[:200], str(detail)[:1000], ip[:64]))
        conn.commit()
    except sqlite3.Error:
        pass


def safe_form_summary(form):
    parts = []
    for key in sorted(form):
        if key in _SENSITIVE_KEYS:
            continue
        parts.append("%s=%s" % (key, str(form[key])[:60]))
    return ", ".join(parts)[:900]


# Backwards-compatible name used by older call sites.
def log_access(conn, account_id, action, detail=""):
    row = conn.execute("SELECT * FROM accounts WHERE id=?",
                       (account_id,)).fetchone() if account_id else None
    audit(conn, row, action, detail=detail)
