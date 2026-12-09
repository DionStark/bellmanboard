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

## Automatic updates from GitHub
Simplest way (no GitHub secrets): the server checks `main` every 5 minutes.
```bash
sudo cp deploy/bellmanboard-update.service deploy/bellmanboard-update.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now bellmanboard-update.timer
journalctl -u bellmanboard-update -n 30     # what the last update did
```
It needs the read-only deploy key and the sudoers line below; the
GitHub Actions SSH key is then not needed.

The other way, push-triggered:
Every push to `main` runs the tests on GitHub and then calls the server
over SSH. The key may only run `deploy/update.sh` (forced command), which:
backs up and verifies -> fetches `main` -> runs the tests on the server ->
restarts -> checks that the site answers. A failed step before the restart
leaves the old version running; a site that does not answer after the
restart gets the old version and the step-1 backup back.

Server side, once (as root):
```bash
# read-only access to the private repo for the server
sudo -u bellman ssh-keygen -t ed25519 -N '' -f /opt/bellmanboard/.ssh/github
#   -> add /opt/bellmanboard/.ssh/github.pub to GitHub: repo Settings ->
#      Deploy keys -> Add (read-only)
printf 'Host github.com\n  IdentityFile ~/.ssh/github\n' | sudo -u bellman tee /opt/bellmanboard/.ssh/config
# GitHub Actions may call only the update script
ssh-keygen -t ed25519 -N '' -f /root/bb-actions        # private half -> secret DEPLOY_KEY
echo "command=\"/opt/bellmanboard/app/deploy/update.sh\",no-pty,no-port-forwarding,no-agent-forwarding,no-X11-forwarding $(cat /root/bb-actions.pub)" \
  | sudo -u bellman tee -a /opt/bellmanboard/.ssh/authorized_keys
chmod 600 /opt/bellmanboard/.ssh/authorized_keys
# the script may restart the service, nothing else
echo 'bellman ALL=(root) NOPASSWD: /usr/bin/systemctl restart bellmanboard, /usr/bin/systemctl stop bellmanboard, /usr/bin/systemctl start bellmanboard' > /etc/sudoers.d/bellmanboard
chmod 440 /etc/sudoers.d/bellmanboard && visudo -c
```
GitHub secrets: `DEPLOY_HOST`, `DEPLOY_USER` (bellman), `DEPLOY_KEY`
(contents of `/root/bb-actions`, then delete that file), `DEPLOY_KNOWN_HOSTS`
(`ssh-keyscan <server>`), optional `DEPLOY_PORT`.
Run by hand: `sudo -u bellman /opt/bellmanboard/app/deploy/update.sh`.


## Disk space and the watchdog
- System -> Health shows "Disk space"; under 20 % / 10 % free the owner,
  operators and the addresses in `BB_ALERT_EMAILS` (env.production,
  comma-separated) get an e-mail once a day.
- Every night (and System -> "Free up space", or
  `python3 -m bellmanboard cleanup --db ... --storage ... --dir ...`) a
  safe clean-up removes cleaning photos older than 7 days, technical
  pre-update copies beyond the newest 5, logs older than 90 days (hotel
  checks: 180), expired sessions and upload files no record points to.
  Daily backups and hotel data are never removed.
- Watchdog (root, every 5 minutes, separate from the site): fixes owner
  and mode of the database and data folders, runs the clean-up under 5 %
  free, restarts the site after two failed answers in a row.
  ```bash
  sudo cp deploy/bellmanboard-watchdog.service deploy/bellmanboard-watchdog.timer /etc/systemd/system/
  sudo systemctl daemon-reload && sudo systemctl enable --now bellmanboard-watchdog.timer
  journalctl -t bb-watchdog -n 30      # what it did
  ```
- Outside check: an uptime service (e.g. UptimeRobot, free) opens
  https://bellmanboard.com/login every minute and sends SMS / e-mail to the
  owner and Miko when it does not answer -- this works even when the whole
  server is off.
