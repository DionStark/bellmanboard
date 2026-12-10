"""Real Web Push, standard library only (owner, 10.12).

Python's standard library has no ECDSA or AES-GCM, and the project does
not take pip dependencies.  So a push carries **no payload** (RFC 8030
allows an empty message): this module signs the VAPID token (RFC 8292),
the push service wakes the service worker, and the worker reads the
person's own newest unread notification from BellmanBoard over the
signed-in connection.  No hotel text ever reaches Apple, Google or
Mozilla, and there is no payload encryption to get wrong.

The one piece of hand-written cryptography is ES256 signing: P-256
arithmetic plus RFC 6979 deterministic nonces.  Deterministic nonces
matter here -- a repeated or biased random nonce would give the VAPID
key away.  ``tests/test_webpush.py`` pins the RFC 6979 Appendix A.2.5
vector, a rejection-sampling vector, public-key derivation and
signature verification.

The VAPID private key is generated once and kept in the server
database's ``schema_meta`` (or supplied as ``BB_VAPID_PRIVATE_KEY``);
it is never in git and never printed.  A fresh server therefore needs
no manual key step.  Keeping the same key matters: browser
subscriptions are tied to it.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

from . import clock

# NIST P-256 (secp256r1), FIPS 186-4.
_P = int("ffffffff00000001000000000000000000000000ffffffffffffffffffffffff", 16)
_A = _P - 3
_B = int("5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b", 16)
_G = (int("6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296", 16),
      int("4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5", 16))
_N = int("ffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551", 16)

TTL_SECONDS = 12 * 60 * 60
MAX_ATTEMPTS = 5
BACKOFF_MINUTES = (1, 5, 15, 60)
CLAIM_MINUTES = 2
_META_KEY = "vapid_private_key"


def b64url(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def unb64url(text):
    text = (text or "").strip()
    if not text or any(c not in
                       "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
                       "0123456789-_=" for c in text):
        raise ValueError("bad base64url")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


# ------------------------------------------------------------- P-256

def _add(one, two):
    if one is None:
        return two
    if two is None:
        return one
    x1, y1 = one
    x2, y2 = two
    if x1 == x2 and (y1 + y2) % _P == 0:
        return None
    if one == two:
        slope = (3 * x1 * x1 + _A) * pow(2 * y1, -1, _P) % _P
    else:
        slope = (y2 - y1) * pow((x2 - x1) % _P, -1, _P) % _P
    x3 = (slope * slope - x1 - x2) % _P
    return x3, (slope * (x1 - x3) - y1) % _P


def _mul(number, point=_G):
    out = None
    while number:
        if number & 1:
            out = _add(out, point)
        point = _add(point, point)
        number >>= 1
    return out


def public_point(private_key):
    if not 1 <= int(private_key) < _N:
        raise ValueError("bad P-256 private key")
    return _mul(int(private_key))


def public_key_bytes(private_key):
    x, y = public_point(private_key)
    return b"\x04" + x.to_bytes(32, "big") + y.to_bytes(32, "big")


def _rfc6979_candidates(private_key, digest):
    """RFC 6979 section 3.2 for P-256/SHA-256, rejection loop included."""
    key = int(private_key).to_bytes(32, "big")
    reduced = (int.from_bytes(digest, "big") % _N).to_bytes(32, "big")
    v = b"\x01" * 32
    k = b"\x00" * 32
    for marker in (b"\x00", b"\x01"):
        k = hmac.new(k, v + marker + key + reduced, hashlib.sha256).digest()
        v = hmac.new(k, v, hashlib.sha256).digest()
    while True:
        v = hmac.new(k, v, hashlib.sha256).digest()
        candidate = int.from_bytes(v, "big")
        if 1 <= candidate < _N:
            yield candidate
        k = hmac.new(k, v + b"\x00", hashlib.sha256).digest()
        v = hmac.new(k, v, hashlib.sha256).digest()


def sign_es256(private_key, data):
    """A raw JWS ES256 signature: 32 bytes of r, then 32 bytes of s."""
    private_key = int(private_key)
    if not 1 <= private_key < _N:
        raise ValueError("bad P-256 private key")
    digest = hashlib.sha256(data).digest()
    z = int.from_bytes(digest, "big")
    for nonce in _rfc6979_candidates(private_key, digest):
        r = _mul(nonce)[0] % _N
        if not r:
            continue
        s = pow(nonce, -1, _N) * (z + r * private_key) % _N
        if s:
            return r.to_bytes(32, "big") + s.to_bytes(32, "big")


def verify_es256(public_key, data, signature):
    """Verification, for tests and for checking our own tokens."""
    if len(public_key) != 65 or public_key[:1] != b"\x04" or \
            len(signature) != 64:
        return False
    point = (int.from_bytes(public_key[1:33], "big"),
             int.from_bytes(public_key[33:], "big"))
    x, y = point
    if not (0 <= x < _P and 0 <= y < _P and
            (y * y - (x * x * x + _A * x + _B)) % _P == 0):
        return False
    r = int.from_bytes(signature[:32], "big")
    s = int.from_bytes(signature[32:], "big")
    if not (1 <= r < _N and 1 <= s < _N):
        return False
    z = int.from_bytes(hashlib.sha256(data).digest(), "big")
    w = pow(s, -1, _N)
    out = _add(_mul(z * w % _N), _mul(r * w % _N, point))
    return out is not None and out[0] % _N == r


# ------------------------------------------------------------- VAPID

def _private_from_text(text):
    raw = unb64url(text)
    if len(raw) != 32:
        raise ValueError("the VAPID private key must be 32 bytes")
    value = int.from_bytes(raw, "big")
    if not 1 <= value < _N:
        raise ValueError("bad VAPID private key")
    return value


def private_key(conn):
    supplied = (os.environ.get("BB_VAPID_PRIVATE_KEY") or "").strip()
    if supplied:
        return _private_from_text(supplied)
    row = conn.execute("SELECT value FROM schema_meta WHERE key=?",
                       (_META_KEY,)).fetchone()
    if row is None:
        value = secrets.randbelow(_N - 1) + 1
        conn.execute(
            "INSERT OR IGNORE INTO schema_meta(key, value) VALUES (?,?)",
            (_META_KEY, b64url(value.to_bytes(32, "big"))))
        conn.commit()
        row = conn.execute("SELECT value FROM schema_meta WHERE key=?",
                           (_META_KEY,)).fetchone()
    return _private_from_text(row[0])


def public_key(conn):
    return b64url(public_key_bytes(private_key(conn)))


def vapid_authorization(conn, endpoint, now=None):
    parsed = urllib.parse.urlparse(endpoint)
    origin = "%s://%s" % (parsed.scheme, parsed.netloc)
    now = now or clock.now_utc()
    header = {"typ": "JWT", "alg": "ES256"}
    claims = {
        "aud": origin,
        "exp": int((now + timedelta(hours=12)).timestamp()),
        "sub": (os.environ.get("BB_VAPID_SUBJECT") or
                "https://bellmanboard.com").strip(),
    }
    signing = ".".join(
        b64url(json.dumps(part, separators=(",", ":"),
                          sort_keys=True).encode())
        for part in (header, claims))
    key = private_key(conn)
    token = signing + "." + b64url(sign_es256(key, signing.encode()))
    return "vapid t=%s, k=%s" % (token, b64url(public_key_bytes(key)))


# --------------------------------------------------------- subscriptions

def _public_host(url):
    # The webhook SSRF rule, reused: https, no credentials, and every
    # resolved address public.
    from .integrations import _public_host as check
    return check(url)


def _endpoint(url, check_dns=True):
    url = (url or "").strip()
    if len(url) > 2000:
        raise ValueError("the push address is too long")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or \
            parsed.username or parsed.password or parsed.fragment:
        raise ValueError("bad push address")
    if parsed.port not in (None, 443):
        raise ValueError("bad push address")
    if check_dns:
        _public_host(url)
    return url


def subscribe(conn, account, endpoint, p256dh, auth, check_dns=True):
    if not account.get("hotel_id"):
        raise PermissionError("hotel accounts only")
    endpoint = _endpoint(endpoint, check_dns)
    if len(unb64url(p256dh)) != 65 or unb64url(p256dh)[:1] != b"\x04":
        raise ValueError("bad push subscription key")
    if not 16 <= len(unb64url(auth)) <= 64:
        raise ValueError("bad push subscription key")
    now = clock.iso()
    # The same browser may be handed to another person: the endpoint
    # follows the account that subscribed it last, never both.
    conn.execute(
        "INSERT INTO push_subscriptions(hotel_id, account_id, endpoint, "
        "p256dh, auth, created_at, last_ok_at) VALUES (?,?,?,?,?,?,?) "
        "ON CONFLICT(endpoint) DO UPDATE SET "
        "hotel_id=excluded.hotel_id, account_id=excluded.account_id, "
        "p256dh=excluded.p256dh, auth=excluded.auth, "
        "last_ok_at=excluded.last_ok_at",
        (account["hotel_id"], account["id"], endpoint, p256dh.strip(),
         auth.strip(), now, now))
    row = conn.execute("SELECT id FROM push_subscriptions WHERE endpoint=?",
                       (endpoint,)).fetchone()
    conn.commit()
    return row[0]


def unsubscribe(conn, account, endpoint):
    row = conn.execute(
        "SELECT id FROM push_subscriptions WHERE endpoint=? AND "
        "account_id=?", ((endpoint or "").strip(), account["id"])).fetchone()
    if row is None:
        return False
    conn.execute("DELETE FROM push_outbox WHERE subscription_id=?", (row[0],))
    conn.execute("DELETE FROM push_subscriptions WHERE id=?", (row[0],))
    conn.commit()
    return True


def queue_notification(conn, hotel_id, account_id, notification_id):
    """Queue one empty push per device.  The caller commits this with
    the notification itself; no network happens in that transaction."""
    now = clock.iso()
    cur = conn.execute(
        "INSERT OR IGNORE INTO push_outbox(hotel_id, notification_id, "
        "subscription_id, next_at, created_at) "
        "SELECT ?, ?, id, ?, ? FROM push_subscriptions "
        "WHERE hotel_id=? AND account_id=?",
        (hotel_id, notification_id, now, now, hotel_id, account_id))
    return cur.rowcount


# -------------------------------------------------------------- delivery

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _transport(endpoint, headers, body):
    _public_host(endpoint)       # again at send time, as webhooks do
    request = urllib.request.Request(endpoint, data=body, method="POST",
                                     headers=headers)
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=10) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


def _claim(conn, row_id):
    now = clock.iso()
    until = clock.iso(clock.now_utc() + timedelta(minutes=CLAIM_MINUTES))
    cur = conn.execute(
        "UPDATE push_outbox SET status='sending', claimed_until=? "
        "WHERE id=? AND (status='queued' OR "
        "(status='sending' AND claimed_until<?))", (until, row_id, now))
    conn.commit()
    return cur.rowcount == 1


def deliver_pending(conn, transport=None, limit=100):
    """Send due empty pushes.  404/410 deletes the dead device; 429,
    5xx and network trouble retry with back-off; another 4xx is a
    request the push service will never accept."""
    transport = transport or _transport
    now = clock.iso()
    rows = conn.execute(
        "SELECT o.*, s.endpoint, a.active AS account_active "
        "FROM push_outbox o "
        "JOIN push_subscriptions s ON s.id=o.subscription_id "
        "JOIN notifications n ON n.id=o.notification_id "
        "JOIN accounts a ON a.id=s.account_id "
        "WHERE (o.status='queued' AND o.next_at<=?) OR "
        "(o.status='sending' AND o.claimed_until<?) "
        "ORDER BY o.id LIMIT ?", (now, now, limit)).fetchall()
    sent = retry = failed = gone = 0
    for row in rows:
        if not _claim(conn, row["id"]):
            continue
        attempts = (row["attempts"] or 0) + 1
        if not row["account_active"]:
            conn.execute("DELETE FROM push_outbox WHERE subscription_id=?",
                         (row["subscription_id"],))
            conn.execute("DELETE FROM push_subscriptions WHERE id=?",
                         (row["subscription_id"],))
            gone += 1
            conn.commit()
            continue
        status, error = None, ""
        try:
            headers = {
                "Authorization": vapid_authorization(conn, row["endpoint"]),
                "TTL": str(TTL_SECONDS),
                "Urgency": "high",
                "Topic": "bb",
                "Content-Length": "0",
                "User-Agent": "BellmanBoard-WebPush/1",
            }
            status = int(transport(row["endpoint"], headers, b""))
        except Exception as exc:  # network/DNS: temporary, scrubbed below
            error = type(exc).__name__
        if status is not None and 200 <= status < 300:
            at = clock.iso()
            conn.execute(
                "UPDATE push_outbox SET status='sent', attempts=?, "
                "sent_at=?, error='', claimed_until='' WHERE id=?",
                (attempts, at, row["id"]))
            conn.execute("UPDATE push_subscriptions SET last_ok_at=? "
                         "WHERE id=?", (at, row["subscription_id"]))
            sent += 1
        elif status in (404, 410):
            conn.execute("DELETE FROM push_outbox WHERE subscription_id=?",
                         (row["subscription_id"],))
            conn.execute("DELETE FROM push_subscriptions WHERE id=?",
                         (row["subscription_id"],))
            gone += 1
        elif status is not None and status != 429 and status < 500:
            conn.execute(
                "UPDATE push_outbox SET status='failed', attempts=?, "
                "error=?, claimed_until='' WHERE id=?",
                (attempts, "HTTP %d" % status, row["id"]))
            failed += 1
        else:
            final = attempts >= MAX_ATTEMPTS
            wait = BACKOFF_MINUTES[min(attempts - 1,
                                       len(BACKOFF_MINUTES) - 1)]
            conn.execute(
                "UPDATE push_outbox SET status=?, attempts=?, error=?, "
                "next_at=?, claimed_until='' WHERE id=?",
                ("failed" if final else "queued", attempts,
                 error or "HTTP %s" % status,
                 clock.iso(clock.now_utc() + timedelta(minutes=wait)),
                 row["id"]))
            failed += bool(final)
            retry += not final
        conn.commit()
    return "sent %d, retry later %d, failed %d, devices gone %d" % (
        sent, retry, failed, gone)
