#!/usr/bin/env bash
# BellmanBoard's own mail server for the product's domain (owner, 13.12):
# Postfix (SMTP, server to server and submission), Dovecot (IMAP and
# delivery), OpenDKIM (signature) -- the standard Ubuntu packages, nothing
# external: no mail host, no relay, no forwarding.
#
# Run ONCE as root on the app server, after the app is installed:
#   sudo bash /opt/bellmanboard/app/deploy/mail/setup-mail.sh
# Safe to run again (it keeps mailboxes, passwords, the DKIM key, mail).
#
# Needs in /opt/bellmanboard/env.production:
#   BB_MAIL_DOMAIN=bellmanboard.com
#   BB_MAIL_HOST=mail.bellmanboard.com
#   BB_MAIL_IP=137.220.38.112
# The panel (System -> Mail server) then shows the DNS records to set and
# manages the mailboxes; this script only builds the service.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }

APP=/opt/bellmanboard
ENVF=$APP/env.production
get() { grep -E "^$1=" "$ENVF" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '"'"'" ; }
DOMAIN=$(get BB_MAIL_DOMAIN); HOST=$(get BB_MAIL_HOST); IP=$(get BB_MAIL_IP)
[ -n "$DOMAIN" ] && [ -n "$HOST" ] && [ -n "$IP" ] || {
  echo "Set BB_MAIL_DOMAIN, BB_MAIL_HOST and BB_MAIL_IP in $ENVF first."; exit 2; }
CONF=/etc/bellmanboard-mail
SELECTOR=mail
say() { echo; echo "== $*"; }

say "1. Packages"
export DEBIAN_FRONTEND=noninteractive
echo "postfix postfix/main_mailer_type select No configuration" | debconf-set-selections
apt-get update -q
apt-get install -y -q postfix dovecot-imapd dovecot-lmtpd opendkim opendkim-tools ssl-cert

say "2. Mail storage user"
id vmail >/dev/null 2>&1 || useradd --system --uid 5000 --home /var/vmail --shell /usr/sbin/nologin vmail
install -d -o vmail -g vmail -m 0750 /var/vmail

say "3. The panel's files ($CONF)"
# bellman (the panel) writes them; dovecot reads the password file; the
# set-group-id bit keeps every new file in the dovecot group.
install -d -o bellman -g dovecot -m 2755 "$CONF"
for f in mailboxes senders aliases; do
  [ -f "$CONF/$f" ] || install -o bellman -g dovecot -m 0644 /dev/null "$CONF/$f"
done
[ -f "$CONF/users" ] || install -o bellman -g dovecot -m 0640 /dev/null "$CONF/users"
[ -f "$CONF/reload" ] || install -o bellman -g bellman -m 0644 /dev/null "$CONF/reload"
# files from an earlier run keep their owner: the panel must own them
chown bellman "$CONF/mailboxes" "$CONF/senders" "$CONF/aliases" "$CONF/users" "$CONF/reload"
install -d -o root -g root -m 0750 "$CONF/tls"
if [ ! -f "$CONF/tls/fullchain.pem" ]; then
  # until the real certificate arrives (step 8) -- the panel says so
  cp /etc/ssl/certs/ssl-cert-snakeoil.pem "$CONF/tls/fullchain.pem"
  cp /etc/ssl/private/ssl-cert-snakeoil.key "$CONF/tls/privkey.pem"
  chmod 600 "$CONF/tls/privkey.pem"
fi

say "4. DKIM key (kept if it exists)"
install -d -o opendkim -g opendkim -m 0750 /etc/opendkim/keys/$DOMAIN
if [ ! -f /etc/opendkim/keys/$DOMAIN/$SELECTOR.private ]; then
  opendkim-genkey -b 2048 -d "$DOMAIN" -s "$SELECTOR" -D /etc/opendkim/keys/$DOMAIN
  chown opendkim:opendkim /etc/opendkim/keys/$DOMAIN/$SELECTOR.*
fi
install -o bellman -g dovecot -m 0644 /etc/opendkim/keys/$DOMAIN/$SELECTOR.txt "$CONF/dkim.txt"
cat > /etc/opendkim.conf <<CONFEOF
Syslog                  yes
UMask                   007
Domain                  $DOMAIN
Selector                $SELECTOR
KeyFile                 /etc/opendkim/keys/$DOMAIN/$SELECTOR.private
Socket                  inet:8891@127.0.0.1
Mode                    sv
MTA                     ORIGINATING
InternalHosts           127.0.0.1
Canonicalization        relaxed/simple
OversignHeaders         From
SubDomains              no
PidFile                 /run/opendkim/opendkim.pid
UserID                  opendkim
CONFEOF

say "5. Postfix"
[ -f /etc/postfix/main.cf ] || cp /usr/share/postfix/main.cf.debian /etc/postfix/main.cf
postconf -e \
  "myhostname = $HOST" "mydomain = $DOMAIN" "myorigin = \$mydomain" \
  "mydestination = localhost" "inet_interfaces = all" "inet_protocols = ipv4" \
  "mynetworks = 127.0.0.0/8" "smtpd_banner = \$myhostname ESMTP" \
  "biff = no" "append_dot_mydomain = no" "readme_directory = no" \
  "virtual_mailbox_domains = $DOMAIN" \
  "virtual_mailbox_maps = texthash:$CONF/mailboxes" \
  "virtual_alias_maps = texthash:$CONF/aliases" \
  "virtual_transport = lmtp:unix:private/dovecot-lmtp" \
  "smtpd_tls_cert_file = $CONF/tls/fullchain.pem" \
  "smtpd_tls_key_file = $CONF/tls/privkey.pem" \
  "smtpd_tls_security_level = may" "smtp_tls_security_level = may" \
  "smtpd_tls_mandatory_protocols = >=TLSv1.2" "smtpd_tls_protocols = >=TLSv1.2" \
  "smtp_tls_loglevel = 1" "smtpd_tls_loglevel = 1" \
  "smtpd_sasl_type = dovecot" "smtpd_sasl_path = private/auth" \
  "smtpd_sasl_auth_enable = no" \
  "smtpd_helo_required = yes" "disable_vrfy_command = yes" \
  "smtpd_relay_restrictions = permit_mynetworks permit_sasl_authenticated defer_unauth_destination" \
  "smtpd_recipient_restrictions = permit_mynetworks permit_sasl_authenticated reject_unauth_destination reject_unknown_recipient_domain" \
  "smtpd_sender_login_maps = texthash:$CONF/senders" \
  "message_size_limit = 26214400" "mailbox_size_limit = 0" \
  "smtpd_milters = inet:127.0.0.1:8891" "non_smtpd_milters = inet:127.0.0.1:8891" \
  "milter_default_action = accept" "milter_protocol = 6" \
  "alias_maps = hash:/etc/aliases" "alias_database = hash:/etc/aliases"
newaliases
for svc in submission submissions; do
  postconf -M "$svc/inet=$svc inet n - y - - smtpd"
  postconf -P "$svc/inet/syslog_name=postfix/$svc" \
    "$svc/inet/smtpd_sasl_auth_enable=yes" \
    "$svc/inet/smtpd_client_restrictions=permit_sasl_authenticated,reject" \
    "$svc/inet/smtpd_sender_restrictions=reject_sender_login_mismatch" \
    "$svc/inet/smtpd_relay_restrictions=permit_sasl_authenticated,reject" \
    "$svc/inet/milter_macro_daemon_name=ORIGINATING"
done
postconf -P "submission/inet/smtpd_tls_security_level=encrypt"
postconf -P "submissions/inet/smtpd_tls_wrappermode=yes"

say "6. Dovecot"
sed -i 's/^!include auth-system.conf.ext/#!include auth-system.conf.ext/' /etc/dovecot/conf.d/10-auth.conf
cat > /etc/dovecot/conf.d/99-bellmanboard.conf <<CONFEOF
# BellmanBoard mail (deploy/mail/setup-mail.sh) -- mailboxes come from
# $CONF/users, which the panel writes.
protocols = imap lmtp
listen = *
ssl = required
ssl_cert = <$CONF/tls/fullchain.pem
ssl_key = <$CONF/tls/privkey.pem
ssl_min_protocol = TLSv1.2
disable_plaintext_auth = yes
auth_mechanisms = plain login
mail_location = maildir:/var/vmail/%d/%n/Maildir
mail_uid = vmail
mail_gid = vmail
first_valid_uid = 5000
last_valid_uid = 5000
passdb {
  driver = passwd-file
  args = scheme=PBKDF2 username_format=%u $CONF/users
}
userdb {
  driver = static
  args = uid=vmail gid=vmail home=/var/vmail/%d/%n
}
service lmtp {
  unix_listener /var/spool/postfix/private/dovecot-lmtp {
    mode = 0600
    user = postfix
    group = postfix
  }
}
service auth {
  unix_listener /var/spool/postfix/private/auth {
    mode = 0660
    user = postfix
    group = postfix
  }
}
protocol lmtp {
  postmaster_address = postmaster@$DOMAIN
}
namespace inbox {
  inbox = yes
  mailbox Drafts {
    special_use = \Drafts
    auto = subscribe
  }
  mailbox Sent {
    special_use = \Sent
    auto = subscribe
  }
  mailbox Junk {
    special_use = \Junk
    auto = subscribe
  }
  mailbox Trash {
    special_use = \Trash
    auto = subscribe
  }
}
CONFEOF

say "7. Firewall"
if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
  for p in 25 465 587 993; do ufw allow $p/tcp; done
fi

say "8. TLS certificate for $HOST (Caddy obtains it, a timer copies it)"
if ! grep -q "^$HOST" /etc/caddy/Caddyfile; then
  printf '\n%s {\n\trespond "BellmanBoard mail server" 200\n}\n' "$HOST" >> /etc/caddy/Caddyfile
  systemctl reload caddy || true
fi
install -m 0755 $APP/app/deploy/mail/sync-cert.sh /usr/local/sbin/bellmanboard-mail-cert
install -m 0644 $APP/app/deploy/mail/bellmanboard-mail-cert.service /etc/systemd/system/
install -m 0644 $APP/app/deploy/mail/bellmanboard-mail-cert.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now bellmanboard-mail-cert.timer
/usr/local/sbin/bellmanboard-mail-cert "$HOST" || echo "(no certificate yet: set the A record of $HOST first, then it arrives by itself)"

say "9. The panel may write its mail folder, and Postfix reloads after a change"
# The panel runs with ProtectSystem=strict and NoNewPrivileges: it gets
# write access to $CONF only (a drop-in), and a root path unit reloads
# Postfix when the panel touches $CONF/reload -- no sudo.
install -d -m 0755 /etc/systemd/system/bellmanboard.service.d
sed "s|/etc/bellmanboard-mail|$CONF|" $APP/app/deploy/mail/bellmanboard-mail.conf > /etc/systemd/system/bellmanboard.service.d/mail.conf
sed "s|/etc/bellmanboard-mail|$CONF|" $APP/app/deploy/mail/bellmanboard-mail-reload.path > /etc/systemd/system/bellmanboard-mail-reload.path
install -m 0644 $APP/app/deploy/mail/bellmanboard-mail-reload.service /etc/systemd/system/
rm -f /etc/sudoers.d/bellmanboard-mail          # the earlier sudo way
systemctl daemon-reload
systemctl enable --now bellmanboard-mail-reload.path

say "10. The product's own outgoing mail goes through this server"
setenv() { if grep -qE "^$1=" "$ENVF"; then sed -i "s|^$1=.*|$1=$2|" "$ENVF"; else echo "$1=$2" >> "$ENVF"; fi; }
setenv BB_MAIL_DIR "$CONF"
setenv BB_SMTP_HOST 127.0.0.1
setenv BB_SMTP_PORT 25
setenv BB_SMTP_SECURITY none
setenv BB_SMTP_USER ""
setenv BB_SMTP_PASSWORD ""
setenv BB_SMTP_FROM "BellmanBoard <no-reply@$DOMAIN>"

say "11. Start"
systemctl enable opendkim postfix dovecot
systemctl restart opendkim postfix dovecot
systemctl restart bellmanboard
postfix check && doveconf -n >/dev/null && echo "configuration OK"

echo
echo "Done. Open the panel: System -> Mail server. It shows the DNS records"
echo "to set at Porkbun, the reverse DNS to set at Vultr, whether outbound"
echo "port 25 is open, and creates the mailboxes."
