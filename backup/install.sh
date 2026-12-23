#!/bin/sh
# Sets up the backup of this mail server. The first run makes the settings in /etc/mailcow-backup and stops; fill in where the
# backups go, and run it again. Safe to run at any time. Does not touch mailcow, and does not need Recover.
#   ./install.sh            set up or refresh
#   ./install.sh --remove   stop the timers; settings and backups stay
set -eu
BASE=$(cd "$(dirname "$0")" && pwd -P)
CONF=/etc/mailcow-backup
die() { echo "backup/install.sh: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "run as root"

if [ "${1:-}" = --remove ]; then
  systemctl disable --now -q mailcow-backup.timer mailcow-backup-maintain.timer 2>/dev/null || true
  rm -f /etc/systemd/system/mailcow-backup.* /etc/systemd/system/mailcow-backup-maintain.*
  for c in mailcow-backup mail-restore; do [ "$(readlink /usr/local/sbin/$c)" != "$BASE/$c" ] || rm -f /usr/local/sbin/$c; done
  systemctl daemon-reload
  echo "No more backups are made. Your settings in $CONF and the backups themselves are still there."
  exit 0
fi

case "$BASE" in *[!A-Za-z0-9/._-]*) die "use a folder without spaces or special characters" ;; esac
for c in docker python3 systemctl curl flock restic; do command -v $c >/dev/null || die "$c is required"; done
restic help restore | grep -q -- --include-file || die "restic 0.17 or newer is required (this is $(restic version | cut -d' ' -f2))"

mkdir -p "$CONF" && chmod 700 "$CONF"
umask 077
for f in env include exclude; do [ -e "$CONF/$f" ] || cp "$BASE/$f.example" "$CONF/$f"; done
if [ ! -s "$CONF/password" ]; then
  python3 -c 'import secrets; print("-".join("".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(5)) for _ in range(6)))' > "$CONF/password"
fi
chmod 600 "$CONF"/env "$CONF"/password
if ! grep -q '^RESTIC_REPOSITORY=.' "$CONF/env"; then
  echo "1. Fill in where the backups go:    $CONF/env"
  echo "2. Look at what is backed up:       $CONF/include"
  echo "3. Write the password on paper:     $CONF/password   (without it, no backup can ever be opened)"
  echo "4. Run this again."
  exit 0
fi

"$BASE/mailcow-backup" init
for f in "$BASE"/systemd/*; do sed "s|__BASE__|$BASE|g" "$f" > "/etc/systemd/system/$(basename "$f")"; chmod 644 "/etc/systemd/system/$(basename "$f")"; done
mkdir -p /usr/local/sbin
for c in mailcow-backup mail-restore; do ln -sf "$BASE/$c" /usr/local/sbin/$c; done
systemctl daemon-reload
systemctl enable -q --now mailcow-backup.timer mailcow-backup-maintain.timer
systemctl start --no-block mailcow-backup.service

echo "Backups are made every hour. The first one is running now: journalctl -fu mailcow-backup"
echo "Is the password in $CONF/password also somewhere outside this server?"
if [ -f "$BASE/../.env" ] && ! grep -q '^RESTIC_ENV_FILE=.' "$BASE/../.env"; then
  echo "To use the backups in Recover, set these in $(dirname "$BASE")/.env and run its install.sh:"
  echo "  RESTIC_ENV_FILE=$CONF/env"
  echo "  RESTIC_PASSWORD_FILE=$CONF/password"
fi
