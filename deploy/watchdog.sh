#!/bin/sh
# BellmanBoard watchdog: runs every 5 minutes as root, separately from the
# site (owner decision 09.12).  It repairs what it safely can by itself:
#   1. database / photo folder permissions back to the service user;
#   2. low disk (under 5 % free) -> the safe clean-up;
#   3. the site does not answer twice in a row -> restart it.
# Each action is written to the system log: journalctl -t bb-watchdog
set -u
BASE=/opt/bellmanboard
DATA=$BASE/data
DB=$DATA/bellmanboard.db
USER_NAME=bellman
URL=http://127.0.0.1:8080/login
STATE=/run/bb-watchdog.fail
log() { logger -t bb-watchdog "$*"; }

# 1. permissions
for f in "$DB" "$DB-wal" "$DB-shm"; do
    [ -e "$f" ] || continue
    if [ "$(stat -c %U "$f")" != "$USER_NAME" ] || [ ! -w "$f" ] || \
       [ "$(stat -c %a "$f")" != "600" ]; then
        chown "$USER_NAME:$USER_NAME" "$f"; chmod 600 "$f"
        log "fixed owner/mode of $f"
    fi
done
for d in "$DATA" "$DATA/uploads" "$DATA/backups"; do
    [ -d "$d" ] || continue
    if [ "$(stat -c %U "$d")" != "$USER_NAME" ]; then
        chown -R "$USER_NAME:$USER_NAME" "$d"; log "fixed owner of $d"
    fi
done

# 2. disk
FREE=$(df -P "$DATA" | awk 'NR==2 {print 100 - $5}' | tr -d '%')
if [ "${FREE:-100}" -lt 5 ]; then
    log "disk ${FREE}% free: running clean-up"
    cd "$BASE/app" && sudo -u "$USER_NAME" python3 -m bellmanboard cleanup \
        --db "$DB" --storage "$DATA/uploads" --dir "$DATA/backups" 2>&1 | \
        logger -t bb-watchdog
fi

# 3. the site answers?
CODE=$(curl -s -o /dev/null -m 10 -w '%{http_code}' "$URL" || echo 000)
if [ "$CODE" = "200" ]; then
    rm -f "$STATE"
    exit 0
fi
N=$(( $(cat "$STATE" 2>/dev/null || echo 0) + 1 ))
echo "$N" > "$STATE"
log "site answered $CODE (time $N in a row)"
if [ "$N" -ge 2 ]; then
    log "restarting bellmanboard"
    systemctl restart bellmanboard
    rm -f "$STATE"
fi
