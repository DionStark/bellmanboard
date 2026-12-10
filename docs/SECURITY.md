# Security controls

Reference: OWASP Top 10:2025 and the OWASP Password Storage Cheat Sheet.

| Area (OWASP 2025) | Control in BellmanBoard | Where / test |
|---|---|---|
| A01 Broken access control | Every route declares a capability; unknown paths 404, missing capability 403. Services re-check capability, hotel ownership of every record (`_row`), personal assignment (technicians), and the cleaning state machine. Only the GM manages staff; nobody changes their own role. Platform Owner never sees hotel operational data; Operator reads it with every look audited. | `web.py`, `services.py`; `test_security_http` (568 role × route refusals with unchanged data), hotel A/B isolation tests |
| A02 Security misconfiguration | CSP (no scripts), X-Frame-Options DENY, nosniff, Referrer-Policy, Permissions-Policy, no-store, HSTS with Secure cookies; server banner hidden; refuses to start without a 32+ char secret; systemd hardening | `web.py`, `deploy/` |
| A03 Supply chain | No third-party packages | — |
| A04 Cryptographic failures | PBKDF2-HMAC-SHA256, 600 000 iterations, per-user salt, auto-rehash; session, reset and API tokens stored only as SHA-256; constant-time comparisons | `auth.py`, `integrations.py` |
| A05 Injection | Parameterised SQL everywhere; HTML escaped on output; LIKE wildcards escaped; uploads sniffed (JPEG/PNG/WebP only) and stored under random names | `services.py`, `web.py` |
| A06 Insecure design | Hotel-local business day; idempotent PMS import never overwrites work in progress; soft deletes; vacation delegation time-boxed and audited | — |
| A07 Authentication failures | Lockout (5 per e-mail, 30 per address, 15 min); equal timing for unknown accounts; password policy (10+, not common, not the e-mail); current password required to change; temporary passwords must be changed; no two-factor sign-in (owner decision 09.12; a chain wanting more uses its own company sign-in, SSO); one-hour single-use reset links without account enumeration; sessions 12 h absolute / 4 h idle; role, password and block changes end open sessions | `auth.py`; auth tests |
| A08 Integrity failures | CSRF token on every POST + Origin check; SameSite=Lax HttpOnly cookies; webhook bodies signed (HMAC-SHA256); SSO ID tokens verified (RS256, issuer, audience, nonce, expiry, PKCE, state) | `web.py`, `integrations.py` |
| A09 Logging & alerting | Audit log of sign-ins, failures, role/staff changes, deletes, settings, PMS, API calls, Operator views; error log grouped by cause with plain-language remedy; secrets scrubbed from logs | `auth.audit`, `opsconsole.py` |
| A10 Exceptional conditions | Every unexpected error → neutral page with request ID, recorded for the Operator; body size limits (1 MB forms, 25 MB uploads); zip-bomb limits on .xlsx; SQLite busy timeout + WAL | `web.py`, `xlsxio.py`, `db.py` |
| SSRF | Webhook and PMS URLs: HTTPS only, must resolve to public addresses, no redirects, timeouts; PMS folder confined to `BB_PMS_DROP_DIR` | `integrations.py`, `pms.py` |

## Residual risks and what still needs doing before sale

- An independent penetration test (buyers usually require one).
- Off-site copies of the daily backups (see RUNBOOK).
- SSO and webhooks were verified against simulated providers; verify
  with the buyer's real identity provider and endpoints.
- `http.server` is fine behind Caddy at the pilot's scale (5 hotels);
  for dozens of hotels move to a production WSGI server and consider
  PostgreSQL (the service layer is SQL-portable).
