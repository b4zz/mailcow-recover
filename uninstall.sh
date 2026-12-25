#!/bin/sh
# Takes Recover out of mailcow and stops it. Leaves this folder (settings, search index, activity log) in place, and
# also the deleted mail that is still kept: see the end of the output.
set -eu
BASE=$(cd "$(dirname "$0")" && pwd -P)
cd "$BASE"
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
MAILCOW=$(sed -n 's/^MAILCOW_DIR=//p' .env 2>/dev/null | tail -1); MAILCOW=${MAILCOW:-/opt/mailcow-dockerized}
mc() { (cd "$MAILCOW" && docker compose "$@"); }

for u in recover-index.timer recover-clean.timer recover-watch.timer recover.service; do systemctl disable --now -q $u 2>/dev/null || true; done
rm -f /etc/systemd/system/recover.service /etc/systemd/system/recover-index.* /etc/systemd/system/recover-clean.* /etc/systemd/system/recover-watch.*
systemctl daemon-reload

rm -f "$MAILCOW/data/conf/nginx/site.recover.custom"
[ ! -f "$MAILCOW/data/web/inc/vars.local.inc.php" ] || sed -i '/BEGIN recover/,/END recover/d' "$MAILCOW/data/web/inc/vars.local.inc.php"
RC=0; ./mailcow/override.py remove "$MAILCOW/docker-compose.override.yml" || RC=$?
[ $RC = 0 ] || [ $RC = 3 ] || exit $RC
[ -s "$MAILCOW/docker-compose.override.yml" ] || rm -f "$MAILCOW/docker-compose.override.yml"
mc up -d --no-deps php-fpm-mailcow nginx-mailcow
mc restart php-fpm-mailcow
mc exec -T nginx-mailcow nginx -s reload
# So that browsers fetch SOGo's theme.js again, without our button.
[ ! -f "$MAILCOW/data/conf/sogo/custom-theme.js" ] || touch "$MAILCOW/data/conf/sogo/custom-theme.js"
[ -z "$(mc ps -q sogo-mailcow 2>/dev/null)" ] || mc restart sogo-mailcow
rm -f data/sogo-refreshed

DOVECOT=$MAILCOW/data/conf/dovecot/extra.conf
if grep -q 'BEGIN recover' "$DOVECOT" 2>/dev/null; then
  sed -i '/BEGIN recover/,/END recover/d' "$DOVECOT"
  mc exec -T dovecot-mailcow doveadm reload
fi
docker compose down
echo "Recover is removed from mailcow."
echo "Deleted mail that was still kept is in the folder Expunged of each mailbox, and nothing cleans it up any more."
