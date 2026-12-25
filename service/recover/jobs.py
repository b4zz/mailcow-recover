"""How the backup jobs are doing, from systemd and, where jobs.json says so, from a small status file or page."""
import calendar
import json
import os
import re
import subprocess
import time
import urllib.request

FIELDS = "ActiveState,SubState,Result,ExecMainStatus,ExecMainStartTimestamp,ExecMainExitTimestamp,LoadState,NextElapseUSecRealtime"


def show(unit):
    r = subprocess.run(["systemctl", "show", "--timestamp=unix", "-p", FIELDS, "--", unit], capture_output=True, text=True, timeout=20, env={**os.environ, "LC_ALL": "C", "TZ": "UTC"})
    return dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)


def stamp(v):
    """systemd's "@1700000000", or "Tue 2023-11-14 22:13:20 UTC" for the fields where it ignores --timestamp=unix."""
    v = (v or "").strip()
    if m := re.fullmatch(r"@(\d+)", v):
        return int(m[1]) or None
    if m := re.fullmatch(r"\w{3} (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) UTC", v):
        return calendar.timegm(time.strptime(m[1], "%Y-%m-%d %H:%M:%S"))
    return None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


def number(v):
    return float(v) if type(v) in (int, float) and 0 <= v < 1e18 else None       # NaN is neither


def facts(data):
    """What a copy may tell about itself; anything else is left out."""
    out = {k: number(data.get(k)) for k in ("checked", "size_bytes", "free_bytes")}
    m = re.fullmatch(r"(\d{1,6})/(\d{1,6})", str(data.get("sample") or ""), re.A)
    return {**{k: v for k, v in out.items() if v is not None}, **({"same": int(m[1]), "compared": int(m[2])} if m else {})}


def outside(job):
    """(age in hours, problem, all of it) from the job's own status file or page."""
    if job.get("url"):
        with urllib.request.build_opener(NoRedirect, urllib.request.ProxyHandler({})).open(job["url"], timeout=5) as r:
            data = json.loads(r.read(100_000))
    else:
        with open(job["file"]) as f:
            data = json.loads(f.read(100_000))
    age = number(data.get(job.get("age_hours", "age_hours")))
    if age is None and number(data.get("last_success")):
        age = max(0, (time.time() - data["last_success"]) / 3600)
    problem = " ".join("".join(c if c.isprintable() else " " for c in str(data.get(job.get("problem", "problem")) or "")).split())[:200]
    return age, problem, data


def state(job, now=None):
    """state is ok, running, failed, late or unknown."""
    now = time.time() if now is None else now
    out = {k: job[k] for k in ("id", "name", "description", "place")}
    out.update(state="unknown", last=None, seconds=None, next=None, problem="", facts={}, can_start=bool(job.get("unit")))
    if job.get("unit"):
        u = show(job["unit"])
        start, end = stamp(u.get("ExecMainStartTimestamp")), stamp(u.get("ExecMainExitTimestamp"))
        if u.get("LoadState") != "loaded":
            out.update(problem="not installed", can_start=False)
        elif u.get("ActiveState") in ("activating", "active", "reloading"):
            out.update(state="running", last=start)
        elif end:
            out.update(state="ok" if u.get("Result") == "success" else "failed", last=end, seconds=end - start if start else None,
                       problem="" if u.get("Result") == "success" else u.get("Result", ""))
    if job.get("timer"):
        out["next"] = stamp(show(job["timer"]).get("NextElapseUSecRealtime"))
    if job.get("unit") and (job.get("url") or job.get("file")):
        # systemd knows how the run went; the file only says it in words.
        try:
            _, problem, data = outside(job)
            out["facts"] = facts(data)
            if out["state"] == "failed" and problem:
                out["problem"] = problem
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    elif job.get("url") or job.get("file"):
        try:
            age, problem, data = outside(job)
            out["facts"] = facts(data)
            for k in ("seconds", "next"):
                if number(data.get(k)) is not None:
                    out[k] = int(data[k])
            if age is not None:
                out["last"] = int(now - age * 3600)
            if out["state"] != "running":
                out.update(state="failed" if problem else "ok" if age is not None else "unknown", problem=problem)
        except (OSError, ValueError, TypeError, AttributeError):
            out.update(state="unknown", problem="no answer")
    if out["state"] == "ok" and out["last"] and now - out["last"] > job["max_age_hours"] * 3600:
        out["state"] = "late"
    return out


def start(job):
    subprocess.run(["systemctl", "start", "--no-block", "--", job["unit"]], check=True, capture_output=True, timeout=20)
