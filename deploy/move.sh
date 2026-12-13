#!/usr/bin/env bash
# Copy BellmanBoard to a new server and prove the copy (owner, 13.12).
# Run on the OLD server after the final export (the "Server move" page
# runs it for you).  Nothing on the old server is changed.
#
#   deploy/move.sh --host NEW --from /opt/bellmanboard/data/move/final \
#                  [--user bellman] [--port 22] [--remote /opt/bellmanboard] \
#                  [--env /opt/bellmanboard/env.production]
#
# On the new server it needs: the app installed in $REMOTE/app (same or
# newer version), this server's SSH key in ~bellman/.ssh/authorized_keys,
# and the sudoers line from RUNBOOK ("bellman may start bellmanboard").
# Exit code 0 only when the new server holds exactly the old data and
# answers on /login.
set -euo pipefail

HOST="" USER_NAME="bellman" PORT="22" REMOTE="/opt/bellmanboard" FROM="" ENV=""
while [ $# -gt 0 ]; do
  case "$1" in
    --host) HOST="$2"; shift 2 ;;
    --user) USER_NAME="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --remote) REMOTE="$2"; shift 2 ;;
    --from) FROM="$2"; shift 2 ;;
    --env) ENV="$2"; shift 2 ;;
    *) echo "unknown option $1"; exit 64 ;;
  esac
done
[ -n "$HOST" ] && [ -n "$FROM" ] || { echo "need --host and --from"; exit 64; }
[ -f "$FROM/migration.json" ] || { echo "no export in $FROM"; exit 65; }

SSH=(ssh -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new -p "$PORT" "$USER_NAME@$HOST")
step() { echo; echo "== $(date -u +%H:%M:%S) $*"; }

step "1/6 The new server answers"
"${SSH[@]}" "test -d '$REMOTE/app' && test ! -s '$REMOTE/data/bellmanboard.db'" || {
  echo "FAIL: $REMOTE/app missing, or a database already exists there."
  echo "      This script never overwrites data on the new server."; exit 10; }

step "2/6 Copy the export ($(du -sh "$FROM" | cut -f1))"
"${SSH[@]}" "mkdir -p '$REMOTE/move' '$REMOTE/data'"
rsync -a --partial --checksum -e "ssh -o BatchMode=yes -p $PORT" \
      "$FROM/" "$USER_NAME@$HOST:$REMOTE/move/"

ENV_ARG=""
if [ -n "$ENV" ]; then
  step "3/6 Copy the settings (env.production, private)"
  rsync -a --chmod=F600 -e "ssh -o BatchMode=yes -p $PORT" \
        "$ENV" "$USER_NAME@$HOST:$REMOTE/env.production"
  ENV_ARG="--env '$REMOTE/env.production'"
else
  step "3/6 Settings: not given -- copy env.production by hand"
fi

step "4/6 Import on the new server and compare with the old"
"${SSH[@]}" "cd '$REMOTE/app' && python3 -m bellmanboard migrate-import \
   --from '$REMOTE/move' --db '$REMOTE/data/bellmanboard.db' \
   --storage '$REMOTE/data/uploads' $ENV_ARG" || {
  echo "FAIL: the copy does not match. Do not switch the address."; exit 20; }

step "5/6 Start the service on the new server"
"${SSH[@]}" "sudo systemctl start bellmanboard" || {
  echo "FAIL: could not start the service (sudoers line from RUNBOOK?)"; exit 30; }
sleep 4

step "6/6 It answers"
"${SSH[@]}" "curl -fsS -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/login" \
  | grep -q 200 || { echo "FAIL: /login does not answer on the new server"; exit 40; }

echo
echo "DONE: the new server holds exactly the old data and answers."
echo "Next: switch the DNS record to $HOST. Keep the old server in maintenance 48 h."
