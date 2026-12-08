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
The service makes an integrity-checked backup every 24 h into
`/opt/bellmanboard/data/backups/` (14 kept). Copy that folder off the server daily
(e.g. `rclone`/`rsync` to object storage). Manual backup:
`python3 -m bellmanboard backup --db ../data/bellmanboard.db --dir ../data/backups` (from `app/`).
The Operator console shows the age of the last backup.

## Restore
```bash
sudo systemctl stop bellmanboard
cd /opt/bellmanboard/app
sudo -u bellman python3 -m bellmanboard restore --db ../data/bellmanboard.db --from ../data/backups/<file>.db
sudo systemctl start bellmanboard
```
The restore refuses a backup that fails the integrity check and keeps the
replaced file as `bellmanboard.db.before-restore`.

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
