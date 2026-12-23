"""End-to-end check against a THROWAWAY mailcow. Never run this on a server with real mail.

Needs the mailboxes anna@one.example, bo@one.example, cy@two.example and the domain admin "manager" (for one.example),
all with the password in PASS, and mailcow's first-install admin. Deletes mail, restores it and changes settings.
"""
import email
import email.message
import email.policy
import http.cookies
import imaplib
import json
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

PASS, HOST = "Test-Pass-123", "mail.example.org"
TLS = ssl._create_unverified_context()  # nosec B323: a throwaway mailcow has no real certificate
EVIL = '<img src=x onerror=alert(1)> "\'`$(id) ÆØÅ'
failures = []


def check(what, ok, more=""):
    print(("ok    " if ok else "FAIL  ") + what, "" if ok else more)
    if not ok:
        failures.append(what)


class Browser:
    def __init__(self):
        self.jar = http.cookies.SimpleCookie()

    def ask(self, path, data=None, headers=None, method=None):
        req = urllib.request.Request("https://127.0.0.1" + path, data, {"Host": HOST, "Cookie": "; ".join(f"{k}={v.value}" for k, v in self.jar.items()), **(headers or {})}, method=method)

        class Stay(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a):
                return None
        try:
            r = urllib.request.build_opener(urllib.request.HTTPSHandler(context=TLS), Stay).open(req, timeout=60)
        except urllib.error.HTTPError as e:
            r = e
        with r:
            for c in r.headers.get_all("Set-Cookie") or []:
                self.jar.load(c)
            return r.status, r.read()

    def login(self, user, page="/", password=PASS):
        self.ask(page)
        self.ask(page, urllib.parse.urlencode({"login_user": user, "pass_user": password}).encode())
        return self

    def api(self, order, **args):
        s, b = self.ask("/recover/api/" + order, json.dumps(args).encode(), {"Content-Type": "application/json", "X-Recover": "1"})
        try:
            a = json.loads(b)
        except ValueError:
            return s
        return a.get("ok", a.get("error"))

    def wait(self, answer):
        if not isinstance(answer, dict) or "op" not in answer:
            return {"state": f"not started: {answer}"}
        for _ in range(200):
            o = self.api("op", op=answer["op"])
            if not isinstance(o, dict) or o["state"] != "running":
                return o
            time.sleep(0.3)


def imap(user):
    m = imaplib.IMAP4_SSL("127.0.0.1", ssl_context=TLS, timeout=20)
    m.login(user, PASS)
    return m


def message(subject, body, size=0, to="anna@one.example"):
    m = email.message.EmailMessage()
    m["From"], m["To"], m["Subject"] = '"Ann, Bée" <ann@shop.example>', to, subject
    m["Date"], m["Message-ID"] = "Mon, 07 Dec 2026 09:30:00 +0100", f"<{time.time_ns()}@shop.example>"
    m.set_content(body)
    if size:
        m.add_attachment(b"x" * size, maintype="application", subtype="octet-stream", filename="a.bin")
    return m.as_bytes()


def put(m, folder, subject, body="Hello from the test", size=0):
    folder = f'"{folder}"'
    if folder != '"INBOX"':
        m.create(folder)
    m.append(folder, None, '"07-Dec-2026 09:30:00 +0100"', message(subject, body, size))


def wipe(m, folder):
    if m.select(folder)[1][0] == b"0":
        return
    m.store("1:*", "+FLAGS", r"\Deleted")
    m.expunge()


def run(*args):
    return subprocess.run(args, capture_output=True, text=True)


def job(name):
    r = run("systemctl", "start", name)
    check(f"{name} runs", r.returncode == 0, r.stderr)


anna, bo, cy, manager = Browser().login("anna@one.example"), Browser().login("bo@one.example"), Browser().login("cy@two.example"), Browser().login("manager", "/domainadmin/")
root = Browser().login("admin", "/admin/", "moohoo")
for b, role in ((anna, "user"), (bo, "user"), (manager, "domainadmin"), (root, "admin")):
    me = b.api("me")
    check(f"mailcow's sign-in gives role {role}", isinstance(me, dict) and me["role"] == role, me)

# ---- deleted lately
m = imap("anna@one.example")
wipe(m, "INBOX")
start = anna.api("recent")["total"]
put(m, "INBOX", EVIL, "Body <script>alert(1)</script>")
put(m, "INBOX", "to the trash")
put(m, "Projects/Secret plan", "own folder")
put(m, "L&APg-n", "danish")
m.select("INBOX")
wipe(m, '"Projects/Secret plan"')
wipe(m, '"L&APg-n"')
m.select("INBOX")
wipe(m, "INBOX")
m.logout()
got = anna.api("recent")
check("four deleted emails are kept", got["total"] == start + 4, got["total"])
evil = next((x for x in got["mails"] if x["subject"] == EVIL), None)
check("strange subject arrives unchanged", evil is not None, [x["subject"] for x in got["mails"]])
check("sender, folder, dates", evil and evil["sender"] == "Ann, Bée <ann@shop.example>" and evil["folder"] == "INBOX" and time.time() - evil["deleted"] < 300 and evil["received"] == 1796632200, evil)
check("other letters in a folder name", any(x["folder"] == "Løn" == x["to"] for x in got["mails"]), {x["folder"] for x in got["mails"]})
check("own folder is named", any(x["folder"] == "Projects/Secret plan" for x in got["mails"]), {x["folder"] for x in got["mails"]})
check("preview", "alert(1)" in str(anna.api("preview", source="recent", id=evil["id"])), anna.api("preview", source="recent", id=evil["id"]))
check("bo sees nothing of it", all(x["subject"] != EVIL for x in bo.api("recent")["mails"]))
check("bo cannot restore it", bo.api("restore", source="recent", ids=[evil["id"]]) == "gone")
check("bo cannot name anna's mailbox", bo.api("recent", mailbox="anna@one.example") == "refused")
check("an outside sender is refused", root.api("sender", address="post@shop.example", name="") == "bad_sender")
check("only the administrator sets the sender", manager.api("sender", address="post@one.example", name="") == "refused")
check("sender is saved", root.api("sender", address="post@one.example", name="Løn") == {"sender": {"address": "post@one.example", "name": "Løn"}})
o = anna.wait(anna.api("restore", source="recent", ids=[evil["id"]]))
check("restore", o.get("count") == 1, o)
m = imap("anna@one.example")
n = int(m.select("INBOX")[1][0] or 0)
# The notice is the newest message, and the restored one is just before it.
d = m.fetch(str(n - 1), "(FLAGS INTERNALDATE)")[1] if n > 1 else [b""]
notice = email.message_from_bytes(m.fetch(str(n), "(BODY.PEEK[])")[1][0][1], policy=email.policy.default) if n else {}
check("the notice comes from the chosen sender", str(notice.get("From")) == "Løn <post@one.example>", notice.get("From"))
check("the notice links to the app", "/recover/" in notice.get_body(("plain",)).get_content() if n else False)
check("restored mail is back in the inbox with its own date", o.get("folders") == {"INBOX": 1} and b"07-Dec-2026" in d[0] and b"Deleted" not in d[0], d)
check("it has left the deleted ones", all(x["id"] != evil["id"] for x in anna.api("recent")["mails"]))
check("mail apps do not list the hidden folders", b"EXPUNGED" not in b"".join(m.list()[1]))
m.logout()

# ---- the domain admin
rows = manager.api("overview")
job("recover-index.service")
rows = manager.api("overview")
check("domain admin sees own domain only", {r["user"] for r in rows["rows"]} == {"anna@one.example", "bo@one.example"}, rows)
check("kept mail is counted", next(r for r in rows["rows"] if r["user"].startswith("anna"))["kept"] >= 2, rows)
check("other domain is refused", manager.api("count", mailbox="cy@two.example", days=7, folder="all") == "refused")
check("lists are refused", manager.api("recent", mailbox="anna@one.example") == "refused")
c = manager.api("count", mailbox="anna@one.example", days=1, folder="own")
check("count by folder group", isinstance(c, dict) and c["count"] >= 1, c)
check("at once is refused by default", manager.api("ask", mailbox="anna@one.example", days=1, folder="own", how="now") == "policy")
a = manager.api("ask", mailbox="anna@one.example", days=1, folder="own", how="ask")
check("asked", isinstance(a, dict) and a.get("asked"), a)
m = imap("anna@one.example")
m.select("INBOX")
check("the user got an email about it", bool(m.search(None, "TEXT", "manager")[1][0]))
m.logout()
req = anna.api("me")["requests"]
check("request is shown to the user", len(req) == 1 and "Secret plan" not in json.dumps(manager.api("activity")), req)
check("approval restores", anna.wait(anna.api("decide", id=req[0]["id"], yes=True)).get("count", 0) >= 1)

# ---- the administrator
job("test-backup.service")
check("admin needs a reason", root.api("recent", mailbox="bo@one.example") == "reason_needed")
check("admin opens with a reason", isinstance(root.api("open", mailbox="cy@two.example", reason="check of the test"), dict))
check("then sees the list", isinstance(root.api("recent", mailbox="cy@two.example"), dict))
s = root.api("status")
check("status", isinstance(s, dict) and s["backup"]["on"] and s["backup"]["count"] >= 1 and s["server"]["free"] > 0, s)
check("jobs have a last run", all(j["state"] in ("ok", "running") and j["last"] for j in s["jobs"] if j["id"] == "index") and all(j["next"] or j["state"] == "running" for j in s["jobs"] if j["id"] != "job0"), s["jobs"])
check("a job can be started", isinstance(root.api("start", job="job0"), dict))

# ---- older, from the backup
m = imap("bo@one.example")
stamp = f"Contract {int(time.time())}"
put(m, "INBOX", stamp, "Signed copy")
job("recover-index.service")
time.sleep(1.5)
job("test-backup.service")
time.sleep(1.5)
job("recover-index.service")
wipe(m, "INBOX")
m.logout()
first = bo.api("recent")["mails"][0]
check("deleted a moment ago", first["subject"] == stamp, first)
run("docker", "exec", "mailcowdockerized-dovecot-mailcow-1", "doveadm", "expunge", "-u", "bo@one.example", "mailbox", ".EXPUNGED/INBOX", "all")
check("cleaned out of the hidden folder", bo.api("recent")["total"] == 0, bo.api("recent")["total"])
job("recover-index.service")
old = bo.api("older", q=stamp.lower())
check("found in the backup", isinstance(old, dict) and len(old["mails"]) == 1, old)
if isinstance(old, dict) and old["mails"]:
    i = old["mails"][0]["id"]
    check("preview from the backup", "Signed copy" in str(bo.api("preview", source="older", id=i)))
    check("anna cannot get it", anna.api("restore", source="older", ids=[i]) == "gone")
    o = bo.wait(bo.api("restore", source="older", ids=[i]))
    check("restore from the backup", o.get("count") == 1 and not o.get("missing"), o)
    m = imap("bo@one.example")
    m.select("INBOX")
    hit = m.search(None, "SUBJECT", f'"{stamp}"')[1][0].split()
    d = m.fetch(hit[-1], "(INTERNALDATE)")[1] if hit else []
    check("it is back with its own date", bool(hit) and b"07-Dec-2026" in d[0], d)
    m.logout()

# ---- the clean-up
r = run("/opt/mailcow-recover/service/recover-service", "clean", "--dry-run")
check("clean-up dry run", r.returncode == 0, r.stdout + r.stderr)
before = anna.api("recent")["total"]
job("recover-clean.service")
check("clean-up leaves new mail alone", anna.api("recent")["total"] == before)

# ---- nginx and the session
nobody = Browser()
for path in ("/recover/", "/recover/api/me", "/recover//api/me", "/recover/%2e%2e/recover/api/me"):
    s, _ = nobody.ask(path, b"{}" if "api" in path else None, {"X-Recover": "1", "X-Recover-Ticket": "a.b", "Content-Type": "application/json"})
    check(f"not signed in: {path}", s in (401, 404), s)
s, b = anna.ask("/recover/api/me", b"{}", {"X-Recover": "1", "X-Recover-Ticket": "a.b", "X-Recover-User": "admin", "Content-Type": "application/json"})
check("a ticket sent by the browser is ignored", json.loads(b)["ok"]["user"] == "anna@one.example")
check("without the header", anna.ask("/recover/api/me", b"{}")[0] == 403)
s, b = anna.ask("/recover/")
check("page has no inline script", s == 200 and not re.search(rb"<script(?![^>]*src=)|style=|\son\w+=", b))
s, b = nobody.ask("/recover/auth")
check("sign-in helper is internal", s in (401, 404), s)
print(f"\n{len(failures)} failed")
sys.exit(bool(failures))
