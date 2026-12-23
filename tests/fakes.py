"""A pretend mailcow and backup, so the access rules can be tested without a mail server."""
import base64
import collections
import contextlib
import email
import email.policy
import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "service"))
from recover.orders import Orders  # noqa: E402
from recover.store import Store  # noqa: E402

KEY = b"k" * 64
DAY = 86400


def b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def ticket(order, user="anna@one.example", role="user", domains=("one.example",), key=KEY, **more):
    body = b64(json.dumps({"user": user, "role": role, "domains": list(domains), "lang": "en", "via": "", "exp": time.time() + 60,
                           "method": "POST", "path": f"/recover/api/{order}", **more}).encode())
    return body + "." + b64(hmac.new(key, body.encode(), hashlib.sha256).digest())


class FakeMailcow:
    def __init__(self):
        self.boxes = {u: {"user": u, "name": u.split("@")[0].title(), "domain": u.split("@")[1], "quota": 10**9, "bytes": 5000, "messages": 7, "created": 0}
                      for u in ("anna@one.example", "bo@one.example", "cy@two.example")}
        now = int(time.time())
        self.mail = {u: [{"box": f"{i:032x}", "mailbox": ".EXPUNGED/INBOX", "folder": f, "uid": i, "size": 1000 * i, "saved": now - i * DAY, "received": now - 40 * DAY,
                          "sender": f"secret-sender-{i}", "subject": f"secret-subject-{u}-{i}"} for i, f in ((1, "INBOX"), (3, "Trash"), (9, "Private folder"))] for u in self.boxes}
        self.admins = {("admin", "root"): None, ("domainadmin", "manager"): {"one.example"}}
        self.restored, self.delivered, self.fail_delivery, self.webmail = [], [], False, {}

    def mailboxes(self):
        return self.boxes

    def deleted(self, user, headers=True):
        return [{k: v for k, v in m.items() if headers or k not in ("sender", "subject")} for m in self.mail[user]]

    def restore(self, user, mails):
        self.restored.append((user, sorted(m["uid"] for m in mails)))
        self.mail[user] = [m for m in self.mail[user] if m["uid"] not in {x["uid"] for x in mails}]
        for m in mails:
            m["placed"] = m["to"]
        return dict(collections.Counter(m["to"] for m in mails))

    def domains(self):
        return sorted({b["domain"] for b in self.boxes.values()})

    def webmail_languages(self):
        return self.webmail

    def managers(self):
        return self.admins

    def in_trash(self, folder):
        return folder == "Trash"

    def snippet(self, user, mail):
        return "secret-text"

    def deliver(self, user, message):
        if self.fail_delivery:
            from recover.mailcow import MailError
            raise MailError("no")
        m = email.message_from_bytes(message, policy=email.policy.default)
        self.delivered.append((user, m.get_body(("plain",)).get_content()))

    def home(self, user):
        return "/".join(reversed(user.split("@")))

    def import_files(self, user, folder, mails, places):
        self.restored.append((user, "backup"))
        for m in mails:
            m["placed"] = m["to"]
        return dict(collections.Counter(m["to"] for m in mails))

    def snippet_of_file(self, folder):
        return "secret-old-text"


class FakeBackup:
    def __init__(self, store):
        self.store, self.asked = store, []

    def snapshots(self):
        return [(r["id"], r["time"]) for r in self.store.rows("select * from snapshots order by time")]

    def last(self):
        return max((t for _, t in self.snapshots()), default=None)

    @contextlib.contextmanager
    def fetch(self, home, mails):
        self.asked.append((home, [m["key"] for m in mails]))
        yield "/nowhere", mails


def world():
    folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)     # a restore may still write its last line to the log
    config = types.SimpleNamespace(has_backup=True, language="en", timezone="Europe/Berlin", hostname="mail.example.org", backup_name="Backup", volume=lambda n: "/",
                                   jobs=[{"id": "job0", "name": "Own", "unit": "x.service", "description": "", "place": "", "max_age_hours": 3}])
    store = Store(f"{folder.name}/c.db")
    mc = FakeMailcow()
    o = Orders(config, store, mc, FakeBackup(store), KEY)
    o.folder = folder
    return o


def finish(orders, who, answer, tries=200):
    for _ in range(tries):
        got = orders.handle("op", ticket("op", **who), {"op": answer["op"]})
        if got["state"] != "running":
            return got
        time.sleep(0.02)
    raise AssertionError("never finished")
