#!/usr/bin/env bash
# Copy Caddy's Let's Encrypt certificate for the mail name to Postfix and
# Dovecot, and reload them when it changed (daily timer). Root only.
set -euo pipefail
HOST="${1:-$(grep -E '^BB_MAIL_HOST=' /opt/bellmanboard/env.production | cut -d= -f2-)}"
CONF=/etc/bellmanboard-mail/tls
SRC=$(find /var/lib/caddy -type d -path "*certificates*" -name "$HOST" 2>/dev/null | head -1)
[ -n "$SRC" ] && [ -f "$SRC/$HOST.crt" ] || { echo "no certificate for $HOST in Caddy yet"; exit 3; }
if ! cmp -s "$SRC/$HOST.crt" "$CONF/fullchain.pem"; then
  install -m 0644 "$SRC/$HOST.crt" "$CONF/fullchain.pem"
  install -m 0600 "$SRC/$HOST.key" "$CONF/privkey.pem"
  systemctl reload postfix dovecot
  echo "certificate for $HOST installed"
else
  echo "certificate for $HOST unchanged"
fi
