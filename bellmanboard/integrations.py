"""Integrations with a chain's own systems: read-only API, outgoing
webhooks and single sign-on (OpenID Connect).

Each is OFF by default and switched on per hotel by the platform Owner
(hotels.api_enabled / webhooks_enabled / sso_enabled).  Once on, the
hotel's GM contour (integrations.manage) issues API keys and webhook
endpoints for its own hotel.

Security:
- API keys: random 40-byte tokens shown once; only SHA-256 stored;
  read-only; one hotel each; revocable; every call audited.
- Webhooks: HMAC-SHA256 signature header; HTTPS only; the target host
  must resolve to public addresses (no SSRF into the server's network);
  no redirects followed; 5 s timeout; retries with back-off.
- SSO: authorization-code flow with PKCE, state and nonce; the ID token
  signature is verified against the provider's JWKS (RS256); the e-mail
  must belong to an existing, active account of that hotel -- SSO never
  creates accounts or grants roles.
"""
import base64
import hashlib
import hmac
import ipaddress
import json
import secrets
import socket
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

from . import clock, roles as roles_mod, services

EVENTS = {
    "room.ready": "A room was checked and is ready for guests",
    "room.cleaning_started": "Cleaning of a room started",
    "ticket.created": "A repair ticket was created",
    "ticket.closed": "A repair ticket was closed",
    "room.out_of_order": "A room went out of order or back in service",
}


def _hotel_flag(conn, hotel_id, flag):
    row = conn.execute("SELECT %s FROM hotels WHERE id=?" % flag,
                       (hotel_id,)).fetchone()
    return bool(row and row[0])


def set_hotel_integration(conn, account, hotel_id, kind, enabled):
    services.require_cap(account, "hotels.manage")
    column = {"api": "api_enabled", "webhooks": "webhooks_enabled",
              "sso": "sso_enabled"}.get(kind)
    if column is None:
        raise ValueError("unknown integration")
    conn.execute("UPDATE hotels SET %s=? WHERE id=?" % column,
                 (1 if enabled else 0, int(hotel_id)))
    if kind == "api" and not enabled:
        conn.execute("UPDATE api_tokens SET revoked_at=? WHERE hotel_id=? "
                     "AND revoked_at=''", (clock.iso(), int(hotel_id)))
    conn.commit()


def _require(conn, account, flag):
    services.require_cap(account, "integrations.manage")
    services.require_hotel_account(account)
    if not _hotel_flag(conn, account["hotel_id"], flag):
        raise PermissionError("integration is not enabled for this hotel")


# ------------------------------------------------------------------- API

def create_api_token(conn, account, name):
    _require(conn, account, "api_enabled")
    token = "bbk_" + secrets.token_urlsafe(40)
    conn.execute(
        "INSERT INTO api_tokens(hotel_id, name, token_hash, prefix, "
        "created_by, created_at) VALUES (?,?,?,?,?,?)",
        (account["hotel_id"], services._text(name, 60, "name"),
         hashlib.sha256(token.encode()).hexdigest(), token[:10],
         account["id"], clock.iso()))
    conn.commit()
    return token


def revoke_api_token(conn, account, token_id):
    services.require_cap(account, "integrations.manage")
    row = services._row(conn, "api_tokens", token_id, account["hotel_id"])
    conn.execute("UPDATE api_tokens SET revoked_at=? WHERE id=?",
                 (clock.iso(), row["id"]))
    conn.commit()


def list_api_tokens(conn, account):
    services.require_cap(account, "integrations.manage")
    return conn.execute(
        "SELECT id, name, prefix, created_at, last_used_at, revoked_at FROM "
        "api_tokens WHERE hotel_id=? ORDER BY id DESC",
        (account["hotel_id"],)).fetchall()


def resolve_api_token(conn, raw):
    if not raw or not raw.startswith("bbk_") or len(raw) > 100:
        return None
    row = conn.execute(
        "SELECT t.*, h.api_enabled FROM api_tokens t JOIN hotels h ON "
        "h.id=t.hotel_id WHERE t.token_hash=?",
        (hashlib.sha256(raw.encode()).hexdigest(),)).fetchone()
    if row is None or row["revoked_at"] or not row["api_enabled"]:
        return None
    conn.execute("UPDATE api_tokens SET last_used_at=? WHERE id=?",
                 (clock.iso(), row["id"]))
    conn.commit()
    return row


def api_reader(hotel_id):
    """A synthetic read-only account for API calls of one hotel."""
    caps = {"rooms.view", "tickets.view", "stats.view", "history.view"}
    return {"id": None, "role": "API", "hotel_id": hotel_id,
            "full_name": "API", "_caps": caps}


def api_payload(conn, token_row, resource, query):
    hid = token_row["hotel_id"]
    reader = api_reader(hid)
    if resource == "rooms":
        day = query.get("date") or clock.hotel_today(conn, hid)
        return {"date": day, "rooms": [
            {"number": r["number"], "building": r["building"],
             "kind": r["kind"], "status": r["status"], "dnd": bool(r["dnd"]),
             "occupied": bool(r["occupied"]),
             "out_of_order": bool(r["out_of_order"])}
            for r in services.day_board(conn, reader, day)]}
    if resource == "tickets":
        rows = conn.execute(
            "SELECT t.id, t.title, t.urgency, t.triage, t.status, "
            "t.created_at, t.closed_at, r.number AS room FROM tickets t "
            "LEFT JOIN rooms r ON r.id=t.room_id WHERE t.hotel_id=? AND "
            "t.deleted_at='' ORDER BY t.id DESC LIMIT 500", (hid,)).fetchall()
        return {"tickets": [dict(r) for r in rows]}
    if resource == "stats":
        from . import stats
        d_from = services._date(query.get("from")
                                or clock.hotel_today(conn, hid))
        d_to = services._date(query.get("to")
                              or clock.hotel_today(conn, hid))
        return {"from": d_from, "to": d_to,
                "metrics": stats.metric_values(conn, hid, d_from, d_to)}
    raise LookupError("unknown resource")


# -------------------------------------------------------------- webhooks

def _public_host(url):
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("the address must start with https://")
    if parsed.username or parsed.password:
        raise ValueError("credentials in the address are not allowed")
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or 443)
    except socket.gaierror:
        raise ValueError("the host name does not resolve")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_multicast or ip.is_reserved or ip.is_unspecified):
            raise ValueError("the address points into a private network")
    return parsed


def create_webhook(conn, account, url, events, check_dns=True):
    _require(conn, account, "webhooks_enabled")
    url = (url or "").strip()[:500]
    if check_dns:
        _public_host(url)
    elif not url.startswith("https://"):
        raise ValueError("the address must start with https://")
    chosen = [e for e in events if e in EVENTS]
    if not chosen:
        raise ValueError("choose at least one event")
    secret = secrets.token_hex(32)
    conn.execute(
        "INSERT INTO webhooks(hotel_id, url, secret, events, created_by, "
        "created_at) VALUES (?,?,?,?,?,?)",
        (account["hotel_id"], url, secret, json.dumps(chosen),
         account["id"], clock.iso()))
    conn.commit()
    return secret


def set_webhook_active(conn, account, webhook_id, active):
    services.require_cap(account, "integrations.manage")
    row = services._row(conn, "webhooks", webhook_id, account["hotel_id"])
    conn.execute("UPDATE webhooks SET active=? WHERE id=?",
                 (1 if active else 0, row["id"]))
    conn.commit()


def list_webhooks(conn, account):
    services.require_cap(account, "integrations.manage")
    return conn.execute(
        "SELECT w.id, w.url, w.events, w.active, w.created_at, "
        "(SELECT COUNT(*) FROM webhook_deliveries d WHERE d.webhook_id=w.id "
        " AND d.status='failed') AS failed FROM webhooks w WHERE "
        "w.hotel_id=? ORDER BY w.id DESC", (account["hotel_id"],)).fetchall()


def emit(conn, hotel_id, event, data):
    """Queue an event for the hotel's active webhooks (no network here;
    the scheduler delivers)."""
    if event not in EVENTS or not _hotel_flag(conn, hotel_id,
                                              "webhooks_enabled"):
        return 0
    n = 0
    payload = json.dumps({"event": event, "hotel_id": hotel_id,
                          "at": clock.iso(), "data": data})
    for hook in conn.execute(
            "SELECT id, events FROM webhooks WHERE hotel_id=? AND active=1",
            (hotel_id,)).fetchall():
        if event in json.loads(hook["events"]):
            conn.execute(
                "INSERT INTO webhook_deliveries(hotel_id, webhook_id, event, "
                "payload, created_at, next_attempt_at) VALUES (?,?,?,?,?,?)",
                (hotel_id, hook["id"], event, payload, clock.iso(),
                 clock.iso()))
            n += 1
    return n


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def sign(secret, body):
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def deliver_pending(conn, opener=None, limit=50):
    """Deliver due webhook messages.  Back-off: 1, 5, 30, 120, 720 min;
    after 6 attempts a message is marked failed (visible to Operator)."""
    opener = opener or urllib.request.build_opener(_NoRedirect)
    backoff = [1, 5, 30, 120, 720]
    rows = conn.execute(
        "SELECT d.*, w.url, w.secret FROM webhook_deliveries d JOIN webhooks "
        "w ON w.id=d.webhook_id WHERE d.status='pending' AND "
        "d.next_attempt_at<=? AND w.active=1 ORDER BY d.id LIMIT ?",
        (clock.iso(), limit)).fetchall()
    sent = 0
    for row in rows:
        body = row["payload"].encode()
        error = ""
        try:
            _public_host(row["url"])
            req = urllib.request.Request(
                row["url"], data=body, method="POST", headers={
                    "Content-Type": "application/json",
                    "User-Agent": "BellmanBoard-Webhook/1",
                    "X-BellmanBoard-Event": row["event"],
                    "X-BellmanBoard-Signature":
                        "sha256=" + sign(row["secret"], body)})
            with opener.open(req, timeout=5) as resp:
                if not 200 <= resp.status < 300:
                    error = "HTTP %s" % resp.status
        except (urllib.error.URLError, ValueError, OSError) as exc:
            error = str(exc)[:300]
        attempts = row["attempts"] + 1
        if not error:
            conn.execute("UPDATE webhook_deliveries SET status='sent', "
                         "attempts=? WHERE id=?", (attempts, row["id"]))
            sent += 1
        elif attempts > len(backoff):
            conn.execute(
                "UPDATE webhook_deliveries SET status='failed', attempts=?, "
                "last_error=? WHERE id=?", (attempts, error, row["id"]))
        else:
            nxt = clock.iso(clock.now_utc() + timedelta(
                minutes=backoff[attempts - 1]))
            conn.execute(
                "UPDATE webhook_deliveries SET attempts=?, last_error=?, "
                "next_attempt_at=? WHERE id=?",
                (attempts, error, nxt, row["id"]))
    conn.commit()
    return sent


# ------------------------------------------------------------------- SSO

def save_sso_config(conn, account, hotel_id, *, issuer, client_id,
                    client_secret, authorize_url, token_url, jwks_url,
                    email_domain=""):
    services.require_cap(account, "hotels.manage")
    for url in (authorize_url, token_url, jwks_url):
        if not (url or "").startswith("https://"):
            raise ValueError("SSO addresses must start with https://")
    conn.execute(
        "INSERT INTO sso_configs(hotel_id, issuer, client_id, client_secret, "
        "authorize_url, token_url, jwks_url, email_domain, active) "
        "VALUES (?,?,?,?,?,?,?,?,1) ON CONFLICT(hotel_id) DO UPDATE SET "
        "issuer=excluded.issuer, client_id=excluded.client_id, "
        "client_secret=CASE WHEN excluded.client_secret<>'' THEN "
        "excluded.client_secret ELSE sso_configs.client_secret END, "
        "authorize_url=excluded.authorize_url, token_url=excluded.token_url,"
        " jwks_url=excluded.jwks_url, email_domain=excluded.email_domain",
        (int(hotel_id), issuer.strip()[:300], client_id.strip()[:300],
         (client_secret or "").strip()[:500], authorize_url.strip()[:500],
         token_url.strip()[:500], jwks_url.strip()[:500],
         (email_domain or "").strip().lower()[:120]))
    conn.commit()


def sso_config(conn, hotel_id):
    row = conn.execute(
        "SELECT c.*, h.sso_enabled FROM sso_configs c JOIN hotels h ON "
        "h.id=c.hotel_id WHERE c.hotel_id=?", (hotel_id,)).fetchone()
    if row is None or not row["sso_enabled"] or not row["active"]:
        return None
    return row


def _b64u(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64u_dec(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sso_start(conn, hotel_id, redirect_uri):
    cfg = sso_config(conn, hotel_id)
    if cfg is None:
        raise PermissionError("single sign-on is not enabled")
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    challenge = _b64u(hashlib.sha256(verifier.encode()).digest())
    conn.execute(
        "INSERT INTO sso_states(state, hotel_id, nonce, verifier, "
        "expires_at) VALUES (?,?,?,?,?)",
        (state, hotel_id, nonce, verifier,
         clock.iso(clock.now_utc() + timedelta(minutes=10))))
    conn.commit()
    params = urllib.parse.urlencode({
        "response_type": "code", "client_id": cfg["client_id"],
        "redirect_uri": redirect_uri, "scope": "openid email",
        "state": state, "nonce": nonce, "code_challenge": challenge,
        "code_challenge_method": "S256"})
    return cfg["authorize_url"] + ("&" if "?" in cfg["authorize_url"]
                                   else "?") + params


def _rsa_verify(n, e, message, signature):
    """RS256 (PKCS#1 v1.5 + SHA-256) verification with integers only."""
    k = (n.bit_length() + 7) // 8
    if len(signature) != k:
        return False
    m = pow(int.from_bytes(signature, "big"), e, n).to_bytes(k, "big")
    digest_info = bytes.fromhex(
        "3031300d060960864801650304020105000420") + \
        hashlib.sha256(message).digest()
    expected = b"\x00\x01" + b"\xff" * (k - len(digest_info) - 3) + \
        b"\x00" + digest_info
    return hmac.compare_digest(m, expected)


def verify_id_token(id_token, jwks, issuer, client_id, nonce):
    try:
        head_b, body_b, sig_b = id_token.split(".")
        header = json.loads(_b64u_dec(head_b))
        claims = json.loads(_b64u_dec(body_b))
        signature = _b64u_dec(sig_b)
    except (ValueError, json.JSONDecodeError):
        raise PermissionError("malformed sign-in token")
    if header.get("alg") != "RS256":
        raise PermissionError("unsupported token algorithm")
    key = next((k for k in jwks.get("keys", [])
                if k.get("kid") == header.get("kid")
                and k.get("kty") == "RSA"), None)
    if key is None:
        raise PermissionError("unknown signing key")
    n = int.from_bytes(_b64u_dec(key["n"]), "big")
    e = int.from_bytes(_b64u_dec(key["e"]), "big")
    if not _rsa_verify(n, e, ("%s.%s" % (head_b, body_b)).encode(),
                       signature):
        raise PermissionError("bad token signature")
    now = clock.now_utc().timestamp()
    aud = claims.get("aud")
    if claims.get("iss") != issuer or (
            client_id not in (aud if isinstance(aud, list) else [aud])):
        raise PermissionError("token is for another application")
    if claims.get("exp", 0) < now - 60 or claims.get("nonce") != nonce:
        raise PermissionError("token expired or replayed")
    if claims.get("email_verified") is False:
        raise PermissionError("e-mail is not verified")
    return claims


def sso_finish(conn, state, code, redirect_uri, http_post=None,
               http_get=None):
    """Exchange the code, verify the ID token and return the matching
    active account of that hotel (never creates one)."""
    row = conn.execute("SELECT * FROM sso_states WHERE state=?",
                       (state or "",)).fetchone()
    conn.execute("DELETE FROM sso_states WHERE state=?", (state or "",))
    conn.commit()
    if row is None or row["expires_at"] <= clock.iso():
        raise PermissionError("the sign-in link expired")
    cfg = sso_config(conn, row["hotel_id"])
    if cfg is None:
        raise PermissionError("single sign-on is not enabled")
    http_post = http_post or _http_post
    http_get = http_get or _http_get
    tokens = http_post(cfg["token_url"], {
        "grant_type": "authorization_code", "code": code,
        "redirect_uri": redirect_uri, "client_id": cfg["client_id"],
        "client_secret": cfg["client_secret"],
        "code_verifier": row["verifier"]})
    claims = verify_id_token(tokens.get("id_token", ""),
                             http_get(cfg["jwks_url"]), cfg["issuer"],
                             cfg["client_id"], row["nonce"])
    email = (claims.get("email") or "").strip().lower()
    if cfg["email_domain"] and not email.endswith("@" + cfg["email_domain"]):
        raise PermissionError("this e-mail domain is not allowed")
    account = conn.execute(
        "SELECT * FROM accounts WHERE email=? AND hotel_id=? AND active=1",
        (email, row["hotel_id"])).fetchone()
    if account is None or account["role"] in roles_mod.NO_WEB_LOGIN:
        raise PermissionError("no active account with this e-mail here")
    return account


def _http_post(url, form):
    req = urllib.request.Request(
        url, data=urllib.parse.urlencode(form).encode(), method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.build_opener(_NoRedirect).open(req, timeout=10) as r:
        return json.loads(r.read(1_000_000))


def _http_get(url):
    with urllib.request.build_opener(_NoRedirect).open(url, timeout=10) as r:
        return json.loads(r.read(1_000_000))

