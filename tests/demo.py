#!/usr/bin/env python3
"""Recover with invented people and mail, to look at the pages without a mail server:

  python3 tests/demo.py      then open http://127.0.0.1:8026/as/user, /as/domainadmin or /as/admin
                                (/as/archive and /as/mixed: users with long lists)

The rules are the real ones; only mailcow and the backup are pretend. Listens on this computer only."""
import http.server
import json
import pathlib
import random
import re
import time

from fakes import DAY, FakeMailcow, ticket, world
from recover import index, jobs
from recover.ticket import Refused

STATIC = pathlib.Path(__file__).parent.parent / "web" / "static"
CSP = eval(re.search(r"^CSP = (\(.*?\)|.*?)$", (STATIC.parent / "server.py").read_text(), re.M | re.S)[1])      # the real one  # nosec B307
PEOPLE = {"user": ("nora@example.org", ("example.org",)), "archive": ("ida@example.org", ("example.org",)), "mixed": ("oskar@example.org", ("example.org",)), "domainadmin": ("office", ("example.org",)), "admin": ("admin", ())}
MAIL = [("Your booking: 14 to 17 May", "Hotel Lindenhof <booking@lindenhof.example>", "INBOX", 0.1, 84), ("Minutes from Monday", "Emil Holt <emil@example.org>", "Projects/Harbour", 0.4, 31),
        ("Offer 2041: windows and doors", "Glas & Rahmen <sales@glasrahmen.example>", "INBOX", 1.2, 412), ("Photos from the summer party", "Ida Winther <ida@example.org>", "Trash", 2.1, 8400),
        ("Invoice 88214", "Nordic Paper <invoice@nordicpaper.example>", "INBOX", 3.3, 96), ("Re: Keys for the new office", "Oskar Lund <oskar@example.org>", "Sent", 5.6, 12),
        ("Password for the guest network", "IT <it@example.org>", "INBOX", 8.0, 9), ("Lunch on Thursday?", "Selma Berg <selma@friends.example>", "Trash", 13.2, 6), ("Contract, signed copy", "Emil Holt <emil@example.org>", "Projects/Harbour", 27.2, 640)]
NOW = int(time.time())


class Demo(FakeMailcow):
    def __init__(self):
        super().__init__()
        self.admins = {("admin", "admin"): None, ("domainadmin", "office"): {"example.org"}}
        rnd, self.mail = random.Random(4), {}
        self.boxes = {f"{u}@example.org": {"user": f"{u}@example.org", "name": n, "domain": "example.org", "quota": 5 * 10**9, "bytes": rnd.randrange(3 * 10**8, 45 * 10**8), "messages": rnd.randrange(900, 21000), "created": 0}
                      for u, n in (("nora", "Nora Dahl"), ("emil", "Emil Holt"), ("ida", "Ida Winther"), ("oskar", "Oskar Lund"), ("office", "Front office"))}
        for i, u in enumerate(self.boxes):
            rows = MAIL if not i else [rnd.choice(MAIL)[:3] + (rnd.random() * 29, rnd.randrange(5, 900)) for _ in range(rnd.randrange(15, 140))]
            self.mail[u] = [{"box": "0" * 32, "mailbox": "", "folder": f, "uid": k, "size": s * 1000, "saved": int(NOW - d * DAY), "received": int(NOW - (d + 9) * DAY), "sender": w, "subject": t} for k, (t, w, f, d, s) in enumerate(rows)]

        # A Trash that was emptied after many years: a few senders with much mail in one, nearly all different in the other.
        names = ["Hotel Lindenhof <booking@lindenhof.example>"] * 300 + ["Nordic Paper <invoice@nordicpaper.example>"] * 110 + ["Nordic Paper, support <help@nordicpaper.example>"] * 37 + ["Glas & Rahmen <sales@glasrahmen.example>"] * 123 + \
                ["Harbour Club <news@harbourclub.example>"] * 112 + ["Emil Holt <emil@example.org>"] * 63 + ["Nora Dahl <nora@example.org>"] * 39 + ["Selma Berg <selma@gmail.com>"] * 16 + ["Bo Frost <bo@gmail.com>"] * 9 + \
                [f"{a} {b} <{a}.{b}@{b}.example>".replace("@", "@", 1) for a in ("Alma", "Jonas", "Clara", "Viggo", "Freja", "Karl", "Agnes", "Otto") for b in ("Lind", "Krogh", "Bach", "Friis", "Moe", "Vang", "Juhl", "Dam", "Bang", "Riis")]
        what = ["Your booking is confirmed", "Invoice {n}", "Minutes from Monday", "Photos from the summer party", "Re: Keys for the new office", "Offer {n}: windows and doors", "Newsletter no. {n}", "Lunch on Thursday?"]
        for u, senders, folders, times in (("ida", names, ["Trash"] * 40 + ["Junk"], (0.05,)), ("oskar", names[-80:] * 6, ["Trash", "INBOX", "Projects/Harbour", "Travel"], (0.2, 3.1, 11.4, 25))):
            self.mail[f"{u}@example.org"] = [{"box": "0" * 32, "mailbox": "", "folder": rnd.choice(folders), "uid": k, "size": int(rnd.choice((8, 30, 90, 700, 7000 if k % 9 == 0 else 60)) * 1000 * (0.5 + rnd.random())),
                "saved": int(NOW - rnd.choice(times) * DAY), "received": int(NOW - rnd.random() ** 2 * 365 * 21 * DAY - 2 * DAY), "sender": w, "subject": rnd.choice(what).format(n=1000 + k)} for k, w in enumerate(senders)]

    def snippet(self, user, mail):
        return "Hello Nora,\n\nthank you for your message. You will find everything you asked for below.\n\nKind regards"

    def restore(self, user, mails):
        time.sleep(0.6)
        return super().restore(user, mails)


o = world()
o.mc = Demo()
o.c.backup_name = "Offsite backup"
o.c.jobs = [{"id": "job0", "name": "Hourly backup", "unit": "x", "description": "Mail, database and settings", "place": "Offsite backup"}, {"id": "job1", "name": "Second copy", "description": "Every day, on another computer", "place": "Second copy"},
            {"id": "index", "name": "Search index", "unit": "x", "description": "", "place": ""}, {"id": "clean", "name": "Clean-up of deleted mail", "unit": "x", "description": "", "place": ""}]
LAST = {"job0": (1500, 18, 2100), "job1": (9 * 3600, 95, 15 * 3600), "index": (240, 2, 360), "clean": (2400, 3, 1200)}
jobs.state = lambda j, now=None: {**{k: j[k] for k in ("id", "name", "description", "place")}, "state": "ok", "last": int(time.time()) - LAST[j["id"]][0], "seconds": LAST[j["id"]][1],
                                  "next": LAST[j["id"]][2] and int(time.time()) + LAST[j["id"]][2], "problem": "", "can_start": "unit" in j, "facts": {"checked": NOW - 2 * DAY, "same": 25, "compared": 25, "size_bytes": 22 * 10**9, "free_bytes": 410 * 10**9} if j["id"] == "job1" else {}, "can_start": bool(j.get("unit"))}
jobs.start = lambda j: None
with o.store.open() as db:
    db.executemany("insert into snapshots values(?, ?)", [(f"s{h}", NOW - 1500 - h * 3600) for h in [*range(48), *range(72, 24 * 180, 24)]])
    db.executemany("insert into mail values('nora@example.org', ?, 'Maildir', ?, 1, ?, ?, ?, ?, ?, 0, ?, ?, ?, null)", [
        (f"k{i}", f, w, t, int(NOW - d * DAY - 9 * DAY), int(NOW - (d + 9) * DAY), 90000 + i, int(NOW - (d + 9) * DAY), int(NOW - d * DAY), int(NOW - d * DAY)) for i, (t, w, f, d) in enumerate((
            ("Tax papers for the accountant", "Bo Frost <bo@frost.example>", "INBOX", 41), ("Warranty, dishwasher", "Kitchen Shop <service@kitchen.example>", "INBOX", 66), ("Rental contract, draft 3", "Emil Holt <emil@example.org>", "Projects/Harbour", 97)))])
o.store.set("size", {"time": NOW, "bytes": 23 * 10**9})
o.store.set("alert_to", "office@example.org")
for u in o.mc.boxes:
    index.kept_stats(o.store, o.mc, u)
for ago, *row in ((90000, "ida@example.org", "user", "restored", "ida@example.org", 2, ""), (52000, "oskar@example.org", "user", "restored_backup", "oskar@example.org", 1, ""), (9000, "admin", "admin", "opened", "emil@example.org", 0, "Lost invoice, phone call"), (8800, "admin", "admin", "restored", "emil@example.org", 1, "")):
    o.store.run("insert into activity(time, actor, role, action, mailbox, count, note) values(?, ?, ?, ?, ?, ?, ?)", NOW - ago, *row)
o.handle("ask", ticket("ask", user="office", role="domainadmin", domains=("example.org",)), {"mailbox": "nora@example.org", "days": 7, "folder": "trash", "how": "ask"})


class Page(http.server.BaseHTTPRequestHandler):
    def say(self, status, body, kind="application/json", **headers):
        self.send_response(status)
        for k, v in {"Content-Type": kind, "Content-Length": str(len(body)), "Cache-Control": "no-store", "Content-Security-Policy": CSP, **headers}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith("/as/") and path[4:] in PEOPLE:
            return self.say(302, b"", Location="/recover/", **{"Set-Cookie": f"as={path[4:]}; Path=/; SameSite=Strict"})
        name = {"/recover/": "index.html", "/recover/signin": "signin.html"}.get(path, path.rsplit("/", 1)[-1])
        files = {p.name: p for p in STATIC.iterdir()}
        if name not in files:
            return self.say(404, b"")
        kind = {"js": "text/javascript", "css": "text/css", "html": "text/html; charset=utf-8", "svg": "image/svg+xml", "woff2": "font/woff2"}.get(name.rsplit(".", 1)[-1], "text/plain")
        self.say(200, files[name].read_bytes(), kind)

    def do_POST(self):
        role = next((r for r in PEOPLE if f"as={r}" in (self.headers["Cookie"] or "").split("; ")), "user")
        order, args = self.path.rsplit("/", 1)[-1], json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        try:
            out = {"ok": o.handle(order, ticket(order, user=PEOPLE[role][0], role=role if role in ("domainadmin", "admin") else "user", domains=PEOPLE[role][1]), args)}
        except Refused as e:
            out = {"error": e.code}
        self.say(200, json.dumps(out).encode())

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    print(__doc__)
    http.server.ThreadingHTTPServer(("127.0.0.1", 8026), Page).serve_forever()
