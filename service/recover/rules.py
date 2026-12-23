"""How long permanently deleted mail stays. Pure functions, shared by the clean-up and by what people see."""
DAY, MB = 86400, 1_000_000

# name: (default, lowest, highest)
LIMITS = {
    "normal_days": (30, 1, 365),
    "large_days": (7, 1, 365),
    "large_mb": (5, 1, 1000),
    "per_user_mb": (100, 1, 1_000_000),
    "least_days": (2, 0, 30),           # nothing goes sooner, so the backup has it first
    "low_disk_gb": (10, 0, 10_000),     # below this, only least_days are kept
    "backup_max_hours": (6, 1, 168),    # an older backup than this pauses the clean-up
}
POLICIES = ("ask", "choose", "off")


def defaults():
    return {**{k: v[0] for k, v in LIMITS.items()}, "policy": "ask"}


def valid(settings):
    """The settings when they make sense, else None."""
    out = {}
    for k, (_, low, high) in LIMITS.items():
        v = settings.get(k)
        if type(v) is not int or not low <= v <= high:
            return None
        out[k] = v
    if settings.get("policy") not in POLICIES or out["least_days"] > min(out["normal_days"], out["large_days"]):
        return None
    return {**out, "policy": settings["policy"]}


def leaves(mails, s):
    """When each mail is due to go, as a list in the same order."""
    due = [m["saved"] + DAY * (s["large_days"] if m["size"] > s["large_mb"] * MB else s["normal_days"]) for m in mails]
    total = sum(m["size"] for m in mails)
    for i in sorted(range(len(mails)), key=lambda i: mails[i]["saved"]):
        if total <= s["per_user_mb"] * MB:
            break
        due[i] = min(due[i], mails[i]["saved"] + DAY * s["least_days"])
        total -= mails[i]["size"]
    return due


def to_remove(mails, s, now, backup=None, needs_backup=True, low_disk=False):
    """What the clean-up may remove now. backup: time of the last good backup, None when unknown."""
    old = [m for m in mails if now - m["saved"] > DAY * s["least_days"]]
    if low_disk:
        return old          # receiving mail matters more than keeping deleted mail
    if needs_backup:
        if backup is None or now - backup > 3600 * s["backup_max_hours"]:
            return []
        old = [m for m in old if m["saved"] < backup]
    allowed = {id(m) for m in old}
    # Mail past its own limit no longer counts towards the user's total.
    fresh = [m for m in mails if now <= m["saved"] + DAY * (s["large_days"] if m["size"] > s["large_mb"] * MB else s["normal_days"])]
    rest = {id(m) for m, t in zip(fresh, leaves(fresh, s)) if t < now}
    kept = {id(m) for m in fresh}
    return [m for m in mails if id(m) in allowed and (id(m) not in kept or id(m) in rest)]
