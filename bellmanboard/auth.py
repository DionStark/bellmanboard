"""Accounts, passwords and sessions.

Rules (owner, 2026-11-19):
- One account = one person.  A role is assigned to a person.
- A person signs in only with their own login and password; the panel
  opens the workspace of their role.  Nobody can pick or raise their
  own role, and there is no view-as role switcher in the product.
- The server re-checks the account (active flag, role, hotel) on every
  request.  Changing a role, deactivating an account or changing its
  password bumps `session_version`, which immediately invalidates the
  rights of already-open sessions.
"""
import hashlib
import hmac
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from . import roles as roles_mod

SESSION_DAYS = 7
_PBKDF2_ROUNDS = 240_000


def _now():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.replace(microsecond=0).isoformat()


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, _PBKDF2_ROUNDS)
    return "pbkdf2$%d$%s$%s" % (_PBKDF2_ROUNDS, salt.hex(), digest.hex())


def verify_password(password, stored):
    try:
        scheme, rounds, salt_hex, digest_hex = stored.split("$")
        if scheme != "pbkdf2":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"),
            bytes.fromhex(salt_hex), int(rounds))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, AttributeError):
        return False


def _security_version(conn, account_id):
    row = conn.execute(
        "SELECT session_version FROM account_security WHERE account_id=?",
        (account_id,)).fetchone()
    return row["session_version"] if row else 1


def _bump_security_version(conn, account_id):
    conn.execute(
        "INSERT INTO account_security(account_id, session_version) "
        "VALUES (?, 2) ON CONFLICT(account_id) DO UPDATE SET "
        "session_version = session_version + 1", (account_id,))


def create_account(conn, *, email, full_name, role, password, hotel_id=None,
                   created_by=None, color="#2f5aa8", lang="en"):
    """Create a personal account.  Hotel roles require the role to be
    enabled for that hotel."""
    if role not in roles_mod.ROLES:
        raise ValueError("unknown role: %s" % role)
    if roles_mod.scope(role) == "hotel":
        if hotel_id is None:
            raise ValueError("hotel role requires a hotel")
        enabled = {r["role"] for r in conn.execute(
            "SELECT role FROM hotel_roles WHERE hotel_id=?", (hotel_id,))}
        if role not in enabled:
            raise ValueError("role %s is not enabled for this hotel" % role)
    cur = conn.execute(
        "INSERT INTO accounts(hotel_id, email, full_name, role, "
        "password_hash, color, lang, active, created_at, created_by) "
        "VALUES (?,?,?,?,?,?,?,1,?,?)",
        (hotel_id, email.strip().lower(), full_name, role,
         hash_password(password), color, lang, _iso(_now()), created_by))
    conn.execute(
        "INSERT INTO account_security(account_id, session_version) "
        "VALUES (?, 1)", (cur.lastrowid,))
    conn.commit()
    return cur.lastrowid


def authenticate(conn, email, password):
    row = conn.execute(
        "SELECT * FROM accounts WHERE email=?",
        (email.strip().lower(),)).fetchone()
    if row is None or not row["active"]:
        return None
    if not verify_password(password, row["password_hash"]):
        return None
    return row


def create_session(conn, account_id):
    token = secrets.token_urlsafe(32)
    now = _now()
    conn.execute(
        "INSERT INTO sessions(token, account_id, security_version, "
        "created_at, expires_at) VALUES (?,?,?,?,?)",
        (token, account_id, _security_version(conn, account_id),
         _iso(now), _iso(now + timedelta(days=SESSION_DAYS))))
    conn.commit()
    return token


def get_account_by_session(conn, token):
    """Resolve a session token to the account, re-checking everything:
    expiry, active flag and the security version (role changes and
    deactivation kill the rights of an open session at once)."""
    if not token:
        return None
    row = conn.execute(
        "SELECT s.expires_at AS exp, s.security_version AS sver, a.* "
        "FROM sessions s JOIN accounts a ON a.id = s.account_id "
        "WHERE s.token=?", (token,)).fetchone()
    if row is None:
        return None
    if row["exp"] <= _iso(_now()):
        return None
    if not row["active"]:
        return None
    if row["sver"] != _security_version(conn, row["id"]):
        return None
    return row


def destroy_session(conn, token):
    conn.execute("DELETE FROM sessions WHERE token=?", (token,))
    conn.commit()


def set_role(conn, account_id, new_role, *, hotel_id):
    """Assign a new role to a person (GM action).  Old rights end
    immediately, including in already-open sessions."""
    if new_role not in roles_mod.ROLES:
        raise ValueError("unknown role")
    if roles_mod.scope(new_role) != "hotel":
        raise ValueError("only hotel roles can be assigned here")
    enabled = {r["role"] for r in conn.execute(
        "SELECT role FROM hotel_roles WHERE hotel_id=?", (hotel_id,))}
    if new_role not in enabled:
        raise ValueError("role not enabled for this hotel")
    conn.execute("UPDATE accounts SET role=? WHERE id=?",
                 (new_role, account_id))
    _bump_security_version(conn, account_id)
    conn.commit()


def set_active(conn, account_id, active):
    conn.execute("UPDATE accounts SET active=? WHERE id=?",
                 (1 if active else 0, account_id))
    if not active:
        _bump_security_version(conn, account_id)
    conn.commit()


def set_password(conn, account_id, new_password):
    conn.execute("UPDATE accounts SET password_hash=? WHERE id=?",
                 (hash_password(new_password), account_id))
    _bump_security_version(conn, account_id)
    conn.commit()


def log_access(conn, account_id, action, detail=""):
    try:
        conn.execute(
            "INSERT INTO access_log(account_id, action, detail, created_at) "
            "VALUES (?,?,?,?)", (account_id, action, detail, _iso(_now())))
        conn.commit()
    except sqlite3.Error:
        pass
