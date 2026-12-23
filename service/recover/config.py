"""Settings from .env, jobs.json and mailcow.conf. All of these are written by the server's administrator."""
import json
import os
import re
import subprocess

BASE = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))
WEB_GID = 101       # group of the web app and of mailcow's nginx


def read_env(path):
    """KEY=value lines. Nothing is executed or expanded, unlike sourcing the file in a shell."""
    out = {}
    with open(path) as f:
        for line in f:
            m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line.rstrip("\n"))
            if m:
                v = m[2].strip()
                out[m[1]] = v[1:-1] if len(v) > 1 and v[0] == v[-1] and v[0] in "\"'" else v
    return out


class Config:
    def __init__(self, base=BASE):
        self.base = base
        env = read_env(f"{base}/.env") if os.path.exists(f"{base}/.env") else {}
        get = lambda k, d="": env.get(k) or d
        self.mailcow_dir = get("MAILCOW_DIR", "/opt/mailcow-dockerized")
        conf = read_env(f"{self.mailcow_dir}/mailcow.conf")
        self.project = conf.get("COMPOSE_PROJECT_NAME") or "mailcowdockerized"
        self.hostname = conf.get("MAILCOW_HOSTNAME", "localhost")
        self.db = {k: conf.get(k, "") for k in ("DBUSER", "DBPASS", "DBNAME")}
        self.language = get("LANGUAGE", "en")
        self.timezone = get("TIMEZONE") or conf.get("TZ") or "UTC"
        self.restic_env = get("RESTIC_ENV_FILE")
        self.restic_password = get("RESTIC_PASSWORD_FILE")
        self.restic_host, self.restic_tag = get("RESTIC_HOST"), get("RESTIC_TAG")
        self.backup_mail_root = get("BACKUP_MAIL_ROOT")
        self.backup_name = get("BACKUP_NAME", "Offsite backup")
        self.data, self.run = f"{base}/data", f"{base}/run"
        self.jobs = load_jobs(f"{base}/jobs.json")

    @property
    def has_backup(self):
        return bool(self.restic_env)

    def container(self, name):
        return f"{self.project}-{name}-1"

    def volume(self, name):
        if name not in (cache := self.__dict__.setdefault("_volumes", {})):
            cache[name] = subprocess.run(["docker", "volume", "inspect", "-f", "{{.Mountpoint}}", f"{self.project}_{name}"],
                                         capture_output=True, text=True, check=True, timeout=30).stdout.strip()
        return cache[name]


OWN_JOBS = [
    {"id": "index", "name": "Search index", "unit": "recover-index.service", "timer": "recover-index.timer"},
    {"id": "clean", "name": "Clean-up of deleted mail", "unit": "recover-clean.service", "timer": "recover-clean.timer"},
]
UNIT = re.compile(r"[A-Za-z0-9:_.@-]+\.(service|timer)")


def load_jobs(path):
    try:
        with open(path) as f:
            extra = json.load(f)
    except FileNotFoundError:
        extra = []
    jobs = []
    for n, j in enumerate(extra):
        job = {"id": f"job{n}", "name": str(j["name"]), "description": str(j.get("description", "")), "place": str(j.get("place", ""))}
        for k in ("unit", "timer"):
            if j.get(k):
                if not UNIT.fullmatch(j[k]) or j[k].startswith("-"):
                    raise ValueError(f"jobs.json: {j[k]!r} is not a systemd unit name")
                job[k] = j[k]
        for k in ("url", "file", "age_hours", "problem"):
            if j.get(k):
                job[k] = str(j[k])
        if job.get("url") and not re.match(r"https?://", job["url"]):
            raise ValueError("jobs.json: url must start with http:// or https://")
        job["max_age_hours"] = float(j.get("max_age_hours", 26))
        jobs.append(job)
    return jobs + [dict(j, description="", place="", max_age_hours=3) for j in OWN_JOBS]
