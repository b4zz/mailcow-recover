#!/bin/sh
# Installs or refreshes mailcow-recover. Safe to run again; changes nothing it has already done.
#
# Touches mailcow only through its documented extension points (all ignored by mailcow's git):
#   data/conf/nginx/site.recover.custom   nginx include
#                                          (also adds the button in SOGo, see that file)
#   data/web/inc/vars.local.inc.php        the Recover entry in the Apps menu
#   docker-compose.override.yml            three mounts
#   data/conf/dovecot/extra.conf           keeps permanently deleted mail in a hidden place for a while
set -eu

BASE=$(cd "$(dirname "$0")" && pwd -P)
cd "$BASE"
die() { echo "install.sh: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "run as root"
umask 022      # mailcow's containers read some of the files made here; secrets get their own mode
case "$BASE" in *[!A-Za-z0-9/._-]*) die "install Recover in a folder without spaces or special characters" ;; esac
for cmd in docker python3 systemctl; do command -v $cmd >/dev/null || die "$cmd is required"; done
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || die "Python 3.11 or newer is required"

# ------------------------------------------------------------ settings
[ -f .env ] || { cp .env.example .env; echo "Created $BASE/.env with the defaults."; }
chown 0:0 .env && chmod 600 .env
setting() { sed -n "s/^$1=//p" .env | tail -1 | tr -d "\"'"; }
MAILCOW=$(setting MAILCOW_DIR); MAILCOW=${MAILCOW:-/opt/mailcow-dockerized}
[ -f "$MAILCOW/mailcow.conf" ] || die "no mailcow found in $MAILCOW (MAILCOW_DIR in .env)"
RESTIC_ENV=$(setting RESTIC_ENV_FILE); RESTIC_PASS=$(setting RESTIC_PASSWORD_FILE)
if [ -n "$RESTIC_ENV" ]; then
  command -v restic >/dev/null || die "RESTIC_ENV_FILE is set, but restic is not installed"
  [ -r "$RESTIC_ENV" ] || die "cannot read $RESTIC_ENV (RESTIC_ENV_FILE in .env)"
  [ -z "$RESTIC_PASS" ] || [ -r "$RESTIC_PASS" ] || die "cannot read $RESTIC_PASS (RESTIC_PASSWORD_FILE in .env)"
fi
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=service python3 -c 'from recover.config import Config; Config()' || die "the settings in .env or jobs.json are not right"

NGINX=$MAILCOW/data/conf/nginx/site.recover.custom
VARS=$MAILCOW/data/web/inc/vars.local.inc.php
OVERRIDE=$MAILCOW/docker-compose.override.yml
DOVECOT=$MAILCOW/data/conf/dovecot/extra.conf
mc() { (cd "$MAILCOW" && docker compose "$@"); }

# ------------------------------------------------------------ key and folders
mkdir -p secrets data run/web run/service
chown 0:0 secrets data run run/service && chmod 711 secrets && chmod 700 data && chmod 755 run
# The web app makes its socket here; mailcow's nginx (gid 101) opens it. The service's own socket is for the web app only.
chown 101:101 run/web && chmod 750 run/web
chown 0:101 run/service && chmod 750 run/service
if [ ! -s secrets/ticket_key ]; then
  (umask 077; python3 -c 'import secrets; print(secrets.token_hex(48))' > secrets/ticket_key)
fi
chown 0:82 secrets/ticket_key && chmod 440 secrets/ticket_key     # 82: php-fpm in mailcow's container
# The containers run as users of their own and must be able to read these, also where root's umask is strict.
chmod -R u+rwX,go+rX,go-w web mailcow

# ------------------------------------------------------------ the service and its timers
UNITS=0
SANDBOX=$(mktemp); grep -v '^#' systemd/sandbox.conf > "$SANDBOX"
for f in systemd/recover*.service systemd/recover*.timer; do
  TMP=$(mktemp)
  sed -e "/__SANDBOX__/{r $SANDBOX" -e 'd}' "$f" | sed "s|__BASE__|$BASE|g" > "$TMP"
  if ! cmp -s "$TMP" "/etc/systemd/system/$(basename "$f")"; then install -m 644 "$TMP" "/etc/systemd/system/$(basename "$f")"; UNITS=1; fi
  rm -f "$TMP"
done
rm -f "$SANDBOX"
[ $UNITS = 0 ] || systemctl daemon-reload
systemctl enable -q recover.service recover-index.timer recover-clean.timer recover-watch.timer
systemctl restart recover.service
docker compose up -d --remove-orphans

# ------------------------------------------------------------ Dovecot: keep deleted mail
[ -f "$DOVECOT" ] || : > "$DOVECOT"
NEW=$(mktemp); sed "s|__BASE__|$BASE|g" mailcow/dovecot-extra.conf > "$NEW"
if ! grep -q 'BEGIN recover' "$DOVECOT" && grep -qE '^[^#]*lazy_expunge[[:space:]]*=' "$DOVECOT"; then
  grep -qE '^[^#]*lazy_expunge[[:space:]]*=[[:space:]]*\.EXPUNGED/' "$DOVECOT" ||
    die "$DOVECOT already uses lazy_expunge with another place; Recover needs .EXPUNGED/ (see mailcow/dovecot-extra.conf)"
  echo "Dovecot already keeps deleted mail; its settings are left as they are."
elif [ "$(sed -n '/BEGIN recover/,/END recover/p' "$DOVECOT")" != "$(cat "$NEW")" ]; then
  cp -p "$DOVECOT" "$DOVECOT.before-recover"
  sed -i '/BEGIN recover/,/END recover/d' "$DOVECOT"
  [ -z "$(tail -c1 "$DOVECOT")" ] || echo >> "$DOVECOT"
  cat "$NEW" >> "$DOVECOT"
  if ! mc exec -T dovecot-mailcow doveconf -n >/dev/null 2>&1; then
    cat "$DOVECOT.before-recover" > "$DOVECOT"
    die "Dovecot does not accept the new settings; $DOVECOT is as it was"
  fi
  mc exec -T dovecot-mailcow doveadm reload
  echo "Dovecot now keeps permanently deleted mail."
fi
rm -f "$NEW"

# ------------------------------------------------------------ web server, Apps menu, mounts
HOST=$(sed -n 's/^MAILCOW_HOSTNAME=//p' "$MAILCOW/mailcow.conf" | tr -dc 'A-Za-z0-9.-')
TMP=$(mktemp)
sed -e "s|__BASE__|$BASE|g" -e "s|__MAIL_HOSTNAME__|${HOST:-the mail server}|g" mailcow/site.recover.custom > "$TMP"
NGINX_CHANGED=0
if ! cmp -s "$TMP" "$NGINX"; then
  [ ! -f "$NGINX" ] || cp -p "$NGINX" "$BASE/data/site.recover.previous"
  install -m 644 "$TMP" "$NGINX"; NGINX_CHANGED=1
fi
rm -f "$TMP"

[ -f "$VARS" ] || printf '<?php\n' > "$VARS"
PHP_CHANGED=0
if ! grep -q 'BEGIN recover' "$VARS"; then
  [ -z "$(tail -c1 "$VARS")" ] || echo >> "$VARS"
  cat >> "$VARS" <<'PHP'
// BEGIN recover (mailcow-recover/install.sh)
$MAILCOW_APPS[] = array(
  'name' => 'Recover',
  'link' => '/recover/',
  'user_link' => '/recover/',
  'description' => 'Find and restore deleted emails',
);
// END recover
PHP
  PHP_CHANGED=1
fi
SUM=$(cat mailcow/auth.php secrets/ticket_key | sha256sum)
[ "$SUM" = "$(cat data/auth.sum 2>/dev/null || true)" ] || PHP_CHANGED=1

mc config -q || die "mailcow's docker-compose files have a mistake; nothing was changed there"
[ ! -f "$OVERRIDE" ] || cp -p "$OVERRIDE" "$BASE/data/override.previous"
RC=0; ./mailcow/override.py add "$OVERRIDE" "$BASE" || RC=$?
case $RC in
  0) ;;
  3)
    if ! mc config -q; then
      if [ -f "$BASE/data/override.previous" ]; then cp -p "$BASE/data/override.previous" "$OVERRIDE"; else rm -f "$OVERRIDE"; fi
      die "could not add the mounts to $OVERRIDE; it is as it was"
    fi
    mc up -d --no-deps php-fpm-mailcow nginx-mailcow
    PHP_CHANGED=0; NGINX_CHANGED=0 ;;
  *) die "could not add the mounts to $OVERRIDE" ;;
esac
# mailcow's opcache never rechecks files, so PHP changes need a restart of php-fpm.
[ $PHP_CHANGED = 0 ] || mc restart php-fpm-mailcow
if [ $NGINX_CHANGED = 1 ]; then
  if ! mc exec -T nginx-mailcow nginx -t; then
    if [ -f data/site.recover.previous ]; then cp -p data/site.recover.previous "$NGINX"; else rm -f "$NGINX"; fi
    die "nginx does not accept the new settings; they are taken out again"
  fi
  mc exec -T nginx-mailcow nginx -s reload
fi
# SOGo puts this file's time in the address of theme.js. A new time makes browsers fetch it again, now with our button.
# SOGo remembers the address until it restarts; webmail is away for some seconds, mail itself is not affected.
THEME=$MAILCOW/data/conf/sogo/custom-theme.js
if [ -f "$THEME" ] && [ ! -e data/sogo-refreshed ]; then
  touch "$THEME"
  [ -z "$(mc ps -q sogo-mailcow 2>/dev/null)" ] || mc restart sogo-mailcow
  : > data/sogo-refreshed
fi
echo "$SUM" > data/auth.sum

systemctl start recover-index.timer recover-clean.timer recover-watch.timer
systemctl start --no-block recover-index.service
echo "Recover is installed: https://$HOST/recover/"
echo "The search index is being built; for large mailboxes that takes a while the first time."
