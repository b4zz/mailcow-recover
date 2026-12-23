"""The hourly clean-up: removes permanently deleted mail that is past its limits."""
import shutil
import sys
import time

from . import index, rules
from .mailcow import MailError


def run(config, store, mc, backup, dry=False, now=None):
    now, s = time.time() if now is None else now, store.settings()
    last = None
    if config.has_backup:
        try:
            backup.refresh()
        except Exception as e:
            print(f"backups: {e}", file=sys.stderr)
        last = backup.last()
    low = shutil.disk_usage(config.volume("vmail-vol-1")).free < s["low_disk_gb"] * 1_000_000_000
    if low:
        print(f"The disk is nearly full: only the last {s['least_days']} days are kept.")
    elif config.has_backup and (last is None or now - last > 3600 * s["backup_max_hours"]):
        print("No recent backup: nothing is removed.")
    failed, count, size = False, 0, 0
    for user in sorted(mc.mailboxes()):
        try:
            gone = rules.to_remove(mc.deleted(user, headers=False), s, now, last, config.has_backup, low)
            if gone and not dry:
                mc.remove(user, gone)
                index.kept_stats(store, mc, user)
            if gone:
                print(f"{user}: {'would remove' if dry else 'removed'} {len(gone)}")
            count, size = count + len(gone), size + sum(m["size"] for m in gone)
        except (MailError, ValueError) as e:
            failed = True
            print(f"{user}: {e}", file=sys.stderr)
    if not dry:
        store.set("clean", {"time": int(now), "count": count, "bytes": size, "low_disk": low})
    return 1 if failed else 0
