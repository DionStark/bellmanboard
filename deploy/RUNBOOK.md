# BellmanBoard — runbook (install, update, back up, restore)

Server: any Linux with Python 3.11+ and Caddy. No other dependencies.

## First install
```bash
sudo useradd --system --home /opt/bellmanboard bellman
sudo mkdir -p /opt/bellmanboard/data/pms-drop && sudo chown -R bellman: /opt/bellmanboard
sudo -u bellman git clone <repo> /opt/bellmanboard/app   # or unpack the release
cd /opt/bellmanboard/app
sudo -u bellman cp deploy/env.example ../env.production && sudo chmod 600 ../env.production
# edit /opt/bellmanboard/env.production: BB_SECRET, BB_PUBLIC_URL
sudo -u bellman env BB_OWNER_PASSWORD='<12+ chars>' python3 -m bellmanboard init-owner \
     --db /opt/bellmanboard/data/bellmanboard.db --email owner@yourcompany --name "Owner Name"
sudo cp deploy/bellmanboard.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now bellmanboard
sudo cp deploy/Caddyfile /etc/caddy/Caddyfile   # set the domain
sudo systemctl reload caddy
```
Sign in as the Owner, turn on two-factor sign-in in Profile, connect the
first hotel in "Our hotels", and invite its General Manager.

## Backups
Every 24 h the service writes one backup file
`/opt/bellmanboard/data/backups/bellmanboard-<time>.bbk` (14 kept). It holds
the database AND every photo and generated report the database points to
(cleaning, room checks, repairs, Lost & Found), with a manifest of SHA-256
checksums. Right after it, the `backup_check` job unpacks the newest backup
in a temporary folder and checks every checksum and the database: this is
the "Restore check" line in the Operator console.

Copy the backups folder off the server daily (e.g. `rclone`/`rsync` to
object storage) — a backup on the same disk does not survive a lost disk.

Manual backup and check (from `app/`):
```bash
python3 -m bellmanboard backup --db ../data/bellmanboard.db --dir ../data/backups --storage ../data/uploads
python3 -m bellmanboard verify --from ../data/backups/<file>.bbk
```
`verify` names one of three states (the operator console's "Restore
check" line shows the same):
- **Complete backup** -- check passed, all files present; restore allowed.
- **Incomplete backup: N files missing** -- the archive is sound, but N
  files were already gone from disk when it was made. Restore is allowed
  and repeats this warning; those files stay missing.
- **Damaged backup** -- unreadable, a listed file absent or a checksum
  wrong. Exit code 2; `restore` stops before touching live data.

## Restore (a hotel's data with its photos)
```bash
sudo systemctl stop bellmanboard
cd /opt/bellmanboard/app
sudo -u bellman python3 -m bellmanboard verify  --from ../data/backups/<file>.bbk
sudo -u bellman python3 -m bellmanboard restore --db ../data/bellmanboard.db \
     --from ../data/backups/<file>.bbk --storage ../data/uploads
sudo systemctl start bellmanboard
```
The restore checks everything first and refuses a damaged backup without
touching the live data. On success the previous database and photo folder
are kept next to them as `*.before-restore-<time>`. Restoring onto a new,
empty server works the same way: only the `.bbk` file is needed.

After a restore the usual 7-day rule applies again: photos older than 7 days
are removed by the hourly job (Lost & Found photos stay with their item).
Old `.db` backups from earlier versions still restore, without photos.

## Mail
Password resets, reports sent to a manager and shift notices are queued in
the database and sent by the `mail` job every minute (and immediately after
a reset request). Set in `env.production`:
`BB_SMTP_HOST`, `BB_SMTP_PORT` (587), `BB_SMTP_USER`, `BB_SMTP_PASSWORD`,
`BB_SMTP_FROM`, `BB_SMTP_SECURITY` (`starttls` | `ssl` | `none`).
Without `BB_SMTP_HOST` mail stays queued (offline build).

Check: Operator console → "Mail queue" line (waiting, oldest age, failures,
last error) and Operator → Mail (each message: Waiting / Sending / Accepted
by mail server / Failed, attempts, next try). A failure is retried after 1,
5, 15, 60, 240 minutes...; an address the server refuses fails at once.
To test: request a password reset for your own account and watch the line
turn to "Accepted by mail server".

## Update / roll back
1. Back up (above). 2. `git pull` (or unpack the release) into `app/`.
3. `python3 -m unittest discover -s tests` — must be green.
4. `sudo systemctl restart bellmanboard`. Schema migrations run on start.
Roll back: check out the previous release and restore the backup taken in step 1.

## Health
Operator console → System: database integrity, last backup, background
jobs, PMS sync per hotel, webhook and mail queues, error rate. Every
error page shows a request ID; Operator → System → "Find by request ID"
opens the recorded error with a plain cause and what to do.
