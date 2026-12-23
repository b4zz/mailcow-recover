#!/bin/sh
# Updates Recover from its git repository and applies the new version.
#   ./update.sh          update and apply
#   ./update.sh --check  only say whether there is something new (exit 0: no, 3: yes)
# .env, jobs.json, secrets/ and data/ are never touched.
set -eu
cd "$(dirname "$0")"
[ -d .git ] || { echo "not a git checkout; install with git clone to use update.sh" >&2; exit 1; }
BRANCH=$(git rev-parse --abbrev-ref HEAD)
git fetch -q origin
BEHIND=$(git rev-list --count "HEAD..origin/$BRANCH")
if [ "$BEHIND" = 0 ]; then echo "Recover is up to date."; exit 0; fi
git log --format='  %h %cs %s' "HEAD..origin/$BRANCH"
[ "${1:-}" != --check ] || exit 3
[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
[ -z "$(git status --porcelain --untracked-files=no)" ] || { echo "Changed files would be overwritten; commit or revert them first." >&2; exit 1; }
git merge -q --ff-only "origin/$BRANCH"
docker compose pull -q
./install.sh
docker compose restart web
