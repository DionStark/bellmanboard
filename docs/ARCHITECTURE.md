# Architecture — BellmanBoard clean v2

## Shape

A single Python package, standard library only, served by
`http.server.ThreadingHTTPServer`. State lives in one SQLite file.
Uploaded photos and report samples live in a storage directory.

```
browser ──HTTP──> webpanel.py (routing, CSRF, page rendering)
                     │
                     ├─ auth.py     sessions, passwords, role changes
                     ├─ services.py business logic + ALL permission
                     │              checks (capability, hotel, record)
                     ├─ stats.py    statistics and report metrics
                     ├─ roles.py    role catalogue, permission matrix,
                     │              reporting pyramid
                     └─ db.py       schema + migrations (SQLite)
```

## Security model

- One account = one person; the role is assigned to the person by
  the hotel's General Manager (or by the Owner for a hotel's first
  GM). Nobody can choose or raise their own role; there is no
  view-as switcher anywhere in the product.
- Passwords: PBKDF2-HMAC-SHA256, 240k rounds, per-account salt.
- Sessions: random token cookie (HttpOnly, SameSite=Lax), 7 days.
  Every request re-resolves the account from the session row.
- `account_security.session_version` is bumped on role change,
  password change and deactivation; a session stored with an older
  version stops resolving immediately — old rights die in an
  already-open session.
- Every POST requires a per-session CSRF token.
- The service layer checks, for every read and write: capability
  (roles.ROLE_CAPS), hotel isolation (`hotel_id` match) and record
  ownership (e.g. Maintenance sees/works only tasks assigned to
  them personally; a housekeeper only their own rooms).
- The web layer adds a route-level capability gate as defence in
  depth; a 403/404 never reveals records of another hotel.

## Design

The visual layer is the owner-approved prototype: the stylesheet is
the prototype's own CSS shipped verbatim
(`bellmanboard/assets/panel.css`, extracted byte-for-byte from the
approved desktop prototype), and pages are rendered with the
prototype's frame and classes (topbar, sidebar, KPI cards, coloured
status tiles, room grid). Job titles are always shown in full.

## Data

One code base serves every hotel; hotels differ only by data and
configuration (enabled roles, standards, supply categories, spot
check settings). Historical rows are never deleted by age — the
statistics archive is unbounded and queried by free date ranges.
Backups use the SQLite backup API with a mandatory integrity check
and rotation (`bellmanboard/backup.py`, CLI `backup` command).
