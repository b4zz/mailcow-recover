"""Every ten minutes: emails the administrator when a backup job fails or stays away, once a day while it lasts, and when it is over."""
import time

from . import jobs
from .mailcow import MailError
from .orders import Orders
from .ticket import Refused

WAIT = 1800         # a hiccup that is over by the next run is no news
REMIND = 86400


def look(config, store, backup, now):
    """{job id: None when it is fine, "running", or what is wrong}"""
    out = {}
    for job in config.jobs:
        s = jobs.state(job, now)
        bad = s["state"] in ("failed", "late") or s["state"] == "unknown" and s["problem"]
        out[job["id"]] = {k: s[k] for k in ("name", "state", "problem", "last")} if bad else "running" if s["state"] == "running" else None
    if config.has_backup:
        last = backup.last()
        old = last is None or now - last > 3600 * store.settings()["backup_max_hours"]
        out["backup"] = {"name": config.backup_name, "state": "late", "problem": "", "last": last} if old else None
    return out


def run(config, store, mc, backup, now=None):
    now, orders = int(time.time() if now is None else now), Orders(config, store, mc, backup, b"")
    known, to = store.get("alerts") or {}, orders.alert_box()
    found = look(config, store, backup, now)
    for key, bad in found.items():
        if bad == "running":            # its last result still counts
            continue
        if bad:
            old = known.get(key) or {}
            known[key] = {**bad, "since": old.get("since", now), "told": old.get("told"), "over": False}
        elif key in known:
            known[key]["over"] = True
    # Forget what nobody was told about, and jobs that are no longer in jobs.json.
    known = {k: v for k, v in known.items() if k in found and (v["told"] or not v["over"])}
    if not to:
        store.set("alerts", {k: {**v, "told": None} for k, v in known.items() if not v["over"]})
        return 0
    try:
        bad = {k: v for k, v in known.items() if not v["over"] and now - v["since"] >= WAIT}
        if any(not v["told"] or now - v["told"] >= REMIND for v in bad.values()):
            orders.alert(to, "backup_bad", list(bad.values()))
            for k in bad:
                known[k]["told"] = now
        over = [k for k, v in known.items() if v["over"]]
        if over:
            orders.alert(to, "backup_good", [known[k] for k in over])
            for k in over:
                del known[k]
        return 0
    except (MailError, Refused, OSError, ValueError) as e:
        print(f"backup alert: {e}", flush=True)
        return 1                        # not told, so the next run tries again
    finally:
        store.set("alerts", known)
