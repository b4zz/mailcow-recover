"""Reads mail back from a restic repository. Recover never writes to it."""
import contextlib
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time

from .config import read_env
from .mailcow import slots

BUSY = threading.Lock()     # one restic at a time: it can use a lot of memory
VMAIL = 5000
MEASURE = 6 * 3600        # seconds between looks at the size, which takes restic a while


class BackupError(Exception):
    pass


def escape(path):
    return re.sub(r"([\\*?\[\]])", r"\\\1", path)


def moment(text):
    return int(dt.datetime.fromisoformat(re.sub(r"\.\d+", "", text).replace("Z", "+00:00")).timestamp())


class Backup:
    def __init__(self, config, store):
        self.c, self.store = config, store

    def restic(self, *args, timeout=1800):
        env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/root", "RESTIC_CACHE_DIR": f"{self.c.data}/restic-cache", "GOMAXPROCS": "2"}
        env.update(read_env(self.c.restic_env))
        if self.c.restic_password:
            env["RESTIC_PASSWORD_FILE"] = self.c.restic_password
        try:
            r = subprocess.run(["restic", "--no-lock", *args], capture_output=True, stdin=subprocess.DEVNULL, env=env, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise BackupError("restic took too long")
        if r.returncode:
            raise BackupError(f"restic {args[0]}: {r.stderr.decode(errors='replace').strip()[-300:]}")
        return r.stdout

    def refresh(self):
        """Remembers which snapshots exist, and since when."""
        args = [x for k, v in (("--host", self.c.restic_host), ("--tag", self.c.restic_tag)) if v for x in (k, v)]
        with BUSY:
            snaps = [(s["id"], moment(s["time"])) for s in json.loads(self.restic("snapshots", "--json", *args, timeout=300))]
        with self.store.open() as db:
            db.execute("delete from snapshots")
            db.executemany("insert into snapshots values(?, ?)", snaps)
        return len(snaps)

    def measure(self):
        """Remembers how much the whole repository takes up."""
        now = time.time()
        if now - (self.store.get("size") or {}).get("time", 0) < MEASURE:
            return
        with BUSY:
            size = json.loads(self.restic("stats", "--mode", "raw-data", "--json", timeout=600))["total_size"]
        self.store.set("size", {"time": int(now), "bytes": int(size)})

    def snapshots(self):
        return [(r["id"], r["time"]) for r in self.store.rows("select id, time from snapshots order by time")]

    def last(self):
        r = self.store.rows("select max(time) t from snapshots")
        return r[0]["t"]

    @contextlib.contextmanager
    def fetch(self, home, mails):
        """Gets mail files from the backups into a Maildir. Gives (its path, the mails that were found). Each mail has key, dir,
        snapshots (the ones it should be in, best first) and to, the folder it belongs in: see mailcow.slots."""
        root = self.c.backup_mail_root or self.c.volume("vmail-vol-1")
        os.makedirs(f"{self.c.data}/work", mode=0o700, exist_ok=True)
        work = tempfile.mkdtemp(dir=f"{self.c.data}/work")
        try:
            boxes = {to: f"{work}/box/.{slot}" for to, slot in slots(mails).items()}
            for box in boxes.values():
                for sub in ("cur", "new", "tmp"):
                    os.makedirs(f"{box}/{sub}")
            found, left = [], list(mails)
            for attempt in range(3):        # a mail that was moved during a backup may be in the next one
                groups = {}
                for m in left:
                    if attempt < len(m["snapshots"]):
                        groups.setdefault(m["snapshots"][attempt], []).append(m)
                for snap, group in groups.items():
                    with open(f"{work}/include", "w") as f:
                        for m in group:
                            folder = escape("/".join((root, home, m["dir"])))
                            f.writelines(f"{folder}/{sub}/{escape(m['key'])}*\n" for sub in ("cur", "new"))
                    with BUSY:
                        self.restic("restore", snap, "--target", f"{work}/files", "--include-file", f"{work}/include", "--quiet")
                    for m in group:
                        path = self._find("/".join((f"{work}/files{root}", home, m["dir"])), m["key"])
                        if path:
                            # A name of our own, unread. The size stays in it, as Dovecot relies on it for encrypted files.
                            sizes = "".join(re.findall(r",[SW]=\d+", os.path.basename(path)))
                            to = f"{boxes[m['to']]}/cur/{m['received']}.M{len(found)}P{os.getpid()}.recover{sizes}:2,"
                            os.rename(path, to)
                            os.utime(to, (m["received"], m["received"]))
                            found.append(m)
                            left.remove(m)
                    shutil.rmtree(f"{work}/files", ignore_errors=True)
                if not left:
                    break
            for path, _, files in os.walk(work):
                for name in [path, *(os.path.join(path, f) for f in files)]:
                    os.lchown(name, VMAIL, VMAIL)
            yield work, found
        finally:
            shutil.rmtree(work, ignore_errors=True)

    @staticmethod
    def _find(folder, key):
        for sub in ("cur", "new"):
            with contextlib.suppress(FileNotFoundError, NotADirectoryError):
                for e in os.scandir(f"{folder}/{sub}"):
                    if e.name.split(":")[0] == key and e.is_file(follow_symlinks=False):
                        return e.path
        return None
