#!/bin/bash
# BellmanBoard: bring the server to the newest main from GitHub.
# Run by the bellmanboard-update timer every 5 minutes, by GitHub Actions
# over SSH, or by hand. Nothing new on main: it stops at once (no backup).
# Order: fetch -> backup -> tests -> restart -> check the site answers.
# Anything fails before the restart: the old code keeps running.
# The site does not answer after the restart: old code and the backup
# taken in step 2 come back, and the script exits with an error.
set -euo pipefail

BASE=/opt/bellmanboard
APP=$BASE/app
DATA=$BASE/data
DB=$DATA/bellmanboard.db
LOCK=$DATA/update.lock
PORT=${BB_PORT:-8080}

exec 9>"$LOCK"
flock -n 9 || { echo "Another update is running."; exit 1; }

cd "$APP"
PREV=$(git rev-parse HEAD)
echo "== now running $(git log -1 --format='%h %s')"

echo "== 1. fetch main"
git fetch --quiet origin main
NEW=$(git rev-parse origin/main)
if [ "$NEW" = "$PREV" ]; then
    echo "Already up to date."
    exit 0
fi

echo "== 2. backup (own folder: the daily backups are not rotated out)"
BACKUP=$(python3 -m bellmanboard backup --db "$DB" --dir "$DATA/pre-update" \
         --storage "$DATA/uploads" | tail -n 1)
echo "$BACKUP"
BUNDLE=$(ls -t "$DATA"/pre-update/bellmanboard-*.bbk | head -n 1)
python3 -m bellmanboard verify --from "$BUNDLE"
git checkout --quiet --detach "$NEW"
echo "   new: $(git log -1 --format='%h %s')"

echo "== 3. tests"
if ! BB_PBKDF2_ROUNDS=1000 python3 -m unittest discover -s tests -q; then
    echo "Tests failed: the old version keeps running."
    git checkout --quiet --detach "$PREV"
    exit 1
fi

echo "== 4. restart"
sudo /usr/bin/systemctl restart bellmanboard

echo "== 5. check"
for i in $(seq 1 20); do
    if curl -fsS -o /dev/null "http://127.0.0.1:$PORT/login"; then
        echo "OK: $(git log -1 --format='%h %s') is live."
        exit 0
    fi
    sleep 1
done

echo "The site does not answer: rolling back to $PREV and the backup."
sudo /usr/bin/systemctl stop bellmanboard
git checkout --quiet --detach "$PREV"
python3 -m bellmanboard restore --db "$DB" --from "$BUNDLE" \
        --storage "$DATA/uploads"
sudo /usr/bin/systemctl start bellmanboard
exit 1
