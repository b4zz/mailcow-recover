"""The orders Recover knows, and who may give them. This is the only way in: anything not listed in ORDERS does not exist.

  user         their own mailbox
  domainadmin  numbers for the mailboxes of their domains, never a sender, subject, content or own folder name
  admin        everything; a user's list only with a reason, which is logged and which the user is told"""
import collections
import contextlib
import hashlib
import re
import secrets
import shutil
import threading
import time

from . import index, jobs, notices, rules
from .backup import BackupError
from .mailcow import MailError, STANDARD, USER, slots
from .ticket import Refused, check

DAY = 86400
LIST_MAX = 10_000           # listed at once; the page groups them
PICK_MAX = 2000             # restored at once: their ids must fit in one order, see BODY_MAX in web/server.py
GRANT = 1800                # how long an administrator's look at a mailbox lasts
PER_MINUTE = 120
AT_ONCE = 4                 # orders of one person at the same time, so that the others always find a free place
GROUPS = ("all", "inbox", "sent", "trash", "junk", "drafts", "archive", "own")


def group(folder):
    return STANDARD.get(folder, "own")


def short(*parts):
    return hashlib.sha256("\0".join(map(str, parts)).encode()).hexdigest()[:24]


SENDER = re.compile(r"[a-z0-9][a-z0-9._+-]{0,63}@[a-z0-9.-]{1,250}")


def need(ok, code="refused"):
    if not ok:
        raise Refused(code)


class Orders:
    def __init__(self, config, store, mc, backup, key):
        self.c, self.store, self.mc, self.backup, self.key = config, store, mc, backup, key
        self.ops, self.rate, self.lock = {}, {}, threading.Lock()
        self.here, self.looking = collections.Counter(), collections.Counter()

    def handle(self, order, ticket, args):
        """Returns the answer. Raises Refused for anything that is not allowed."""
        need(order in ORDERS, "unknown")
        who = check(ticket, self.key, order)
        roles, method = ORDERS[order]
        need(who["role"] in roles)
        self._slow_down(who)
        need(isinstance(args, dict), "invalid")
        with self._only(self.here, who, AT_ONCE):
            return method(self, who, args)

    @contextlib.contextmanager
    def _only(self, count, who, most):
        """Refuses when this person has that many of these going on already."""
        name = (who["role"], who["user"])
        with self.lock:
            need(count[name] < most, "slow")
            count[name] += 1
        try:
            yield
        finally:
            with self.lock:
                count[name] -= 1
                if not count[name]:
                    del count[name]

    def _slow_down(self, who):
        now, name = time.time(), (who["role"], who["user"])
        with self.lock:
            if len(self.rate) > 5000:
                self.rate.clear()
            start, n = self.rate.get(name, (now, 0))
            start, n = (now, 0) if now - start > 60 else (start, n)
            self.rate[name] = (start, n + 1)
        need(n < PER_MINUTE, "slow")

    # ------------------------------------------------------------ scope

    def _own_view(self, who, args):
        """The mailbox whose senders and subjects may be shown to this person."""
        if who["role"] == "user":
            need(args.get("mailbox") in (None, "", who["user"]))
            return who["user"]
        need(who["role"] == "admin")
        box = self._mailbox(args)
        ok = self.store.rows("select 1 from grants where actor = ? and mailbox = ? and until > ?", who["user"], box, int(time.time()))
        need(ok, "reason_needed")
        return box

    def _mailbox(self, args):
        box = args.get("mailbox")
        need(isinstance(box, str) and USER.fullmatch(box.lower()), "invalid")
        return box.lower()

    def _managed(self, who, args):
        box, all_boxes = self._mailbox(args), self.mc.mailboxes()
        # The same answer for a mailbox that does not exist and one of somebody else's domain.
        need(box in all_boxes and (who["role"] == "admin" or all_boxes[box]["domain"] in who["domains"]))
        return box

    def _language(self, role, name):
        """The language that somebody chose on the pages, or None."""
        r = self.store.rows("select lang from languages where role = ? and name = ?", role, name)
        return r[0]["lang"] if r else None

    def _mail_language(self, box, kind, who):
        """Their own choice, else the one of the webmail. None: the server's."""
        return (kind == "done" and self._language(who["role"], who["user"])) or self._language("user", box) or self.mc.webmail_languages().get(box)

    def _tell(self, user, kind, who, **kw):
        name = who["user"] if who["role"] != "admin" else f"{who['user']} (administrator)"
        try:
            self.mc.deliver(user, notices.message(self.c, user, kind, name, chosen=self._sender(), lang=self._mail_language(user, kind, who), **kw))
        except MailError as e:
            print(f"notice to {user}: {e}", flush=True)
            raise Refused("not_told")

    def _sender(self):
        """What the administrator chose, without an address in a domain that has left the server since."""
        s = self.store.get("sender") or {}
        return s if not s.get("address") or s["address"].rsplit("@", 1)[1] in self.mc.domains() else {**s, "address": ""}

    def _contact(self, role, name):
        """The mailbox where an admin gets notices, when it is one that they manage at this moment. Else None."""
        r = self.store.rows("select mailbox from contacts where role = ? and name = ?", role, name)
        box = self.mc.mailboxes().get(r[0]["mailbox"]) if r else None
        if not box:
            return None
        domains = self.mc.managers().get((role, name), ())
        return box["user"] if domains is None or box["domain"] in domains else None

    def notify(self, who, args):
        """Sets where an admin gets the notices about restores they started; empty for nowhere."""
        box = self._managed(who, args) if args.get("mailbox") != "" else ""
        if box:
            self.store.run("insert or replace into contacts values(?, ?, ?)", who["role"], who["user"], box)
        else:
            self.store.run("delete from contacts where role = ? and name = ?", who["role"], who["user"])
        return {"notify": box}

    def alert_box(self):
        """The mailbox for emails about failing backups, while it exists. Else empty."""
        box = self.store.get("alert_to") or ""
        return box if box in self.mc.mailboxes() else ""

    def alert(self, box, kind, about=()):
        self.mc.deliver(box, notices.message(self.c, box, kind, "", chosen=self._sender(), lang=self._language("user", box) or self.mc.webmail_languages().get(box), jobs=about))

    def alerts(self, who, args):
        """Sets where emails about failing backups go; empty for nowhere. The first one is sent at once, which shows that they arrive."""
        box = self._managed(who, args) if args.get("mailbox") != "" else ""
        if box:
            try:
                self.alert(box, "backup_on")
            except MailError as e:
                print(f"backup alert: {e}", flush=True)
                raise Refused("not_sent")
        if box != self.alert_box():
            self.store.log(who["user"], who["role"], "settings", note=f"backup emails: {box or '-'}")
        self.store.set("alert_to", box)
        return {"alerts": box}

    def _report(self, who, box, mails, op, action="restored", missing=0):
        """After every restore: the log, an email to the user that lists the mail, and one with numbers only to the admin who
        started it. What was restored stays restored, so an email that cannot be delivered is no failure of the job."""
        done = [m for m in mails if m.get("placed")]
        if not done:
            return
        self.store.log(who["user"], who["role"], action, box, len(done))
        kind = {"user": "own", "domainadmin": "restored", "admin": "restored_admin"}[who["role"]]
        op["told"] = self._try_tell(box, kind, who, n=len(done), missing=missing, mails=done)
        if who["role"] != "user":
            try:
                to = self._contact(who["role"], who["user"])
            except (MailError, OSError, ValueError) as e:
                print(f"notice to {who['user']}: {e}", flush=True)
                to = None
            if to and to != box:
                self._try_tell(to, "done", who, n=len(done), missing=missing, box=box)

    def _try_tell(self, *args, **kw):
        try:
            self._tell(*args, **kw)
            return True
        except Refused:
            return False
        except Exception as e:      # never let a strange mail header undo the answer about a finished restore
            print(f"notice: {type(e).__name__}: {e}", flush=True)
            return False

    # ------------------------------------------------------------ everyone

    def me(self, who, args):
        s = self.store.settings()
        out = {"user": who["user"], "role": who["role"], "domains": who["domains"], "lang": next((x for x in (self._language(who["role"], who["user"]), who["lang"], self.c.language) if x in notices.TEXTS), "en"), "backup": self.c.has_backup,
               "last_backup": self.backup.last() if self.c.has_backup else None, "limits": {k: s[k] for k in ("normal_days", "large_days", "large_mb", "least_days")}}
        if who["role"] == "user":
            out["requests"] = self.store.rows("select id, actor, folder, since, until, count, created from requests where mailbox = ? and state = 'waiting' "
                                              "order by id", who["user"])
        else:
            out["policy"], out["notify"] = s["policy"], self._contact(who["role"], who["user"]) or ""
        return out

    def language(self, who, args):
        """Kept here and not in the browser: it goes along to other devices, and the emails follow it."""
        need(isinstance(args.get("lang"), str) and args["lang"] in notices.TEXTS, "invalid")
        self.store.run("insert or replace into languages values(?, ?, ?)", who["role"], who["user"], args["lang"])
        return {"lang": args["lang"]}

    def activity(self, who, args):
        cols = "time, actor, role, action, mailbox, count, note"
        if who["role"] == "admin":
            return {"rows": self.store.rows(f"select {cols} from activity order by id desc limit 300")}
        if who["role"] == "user":
            # Not from before the mailbox was made: the address may have been somebody else's.
            made = self.mc.mailboxes().get(who["user"], {}).get("created", 0)
            return {"rows": self.store.rows(f"select {cols} from activity where mailbox = ? and time >= ? order by id desc limit 100", who["user"], made)}
        if not who["domains"]:
            return {"rows": []}
        marks = ",".join("?" * len(who["domains"]))
        # A reason that an administrator gave may be about the mail itself, so it stays between them and the user.
        return {"rows": self.store.rows(f"select time, actor, role, action, mailbox, count, '' note from activity where substr(mailbox, instr(mailbox, '@') + 1) "
                                        f"in ({marks}) order by id desc limit 300", *who["domains"])}

    # ------------------------------------------------------------ one mailbox, with senders and subjects

    def _recent(self, box):
        mails, s = self.mc.deleted(box), self.store.settings()
        for m, due in zip(mails, rules.leaves(mails, s)):
            m["id"], m["due"] = short(box, m["box"], m["uid"]), due
        self._homes(box, mails)
        return sorted(mails, key=lambda m: (-m["saved"], m["uid"]))

    def _homes(self, box, mails):
        """Sets "to", where a mail goes when it is restored: the folder it was in. Mail from the Trash goes to the folder
        it was in before that, if the index has seen it there, and else to the inbox."""
        with self.store.open() as db:
            for m in mails:
                m["to"] = m["folder"] or "INBOX"
                if self.mc.in_trash(m["to"]):
                    before = db.execute("select folder from mail indexed by mail_same where user = ? and size = ? and received = ? and subject is ? and sender is ? order by last_seen desc",
                                        (box, m["size"], m["received"], m["subject"], m["sender"]))
                    m["to"] = next((r["folder"] for r in before if r["folder"] and not self.mc.in_trash(r["folder"])), "INBOX")

    def recent(self, who, args):
        mails = self._recent(self._own_view(who, args))
        return {"total": len(mails), "more": len(mails) > LIST_MAX, "mails": [{"id": m["id"], "subject": m["subject"], "sender": m["sender"], "folder": m["folder"], "to": m["to"], "deleted": m["saved"],
                                              "received": m["received"], "size": m["size"], "due": int(m["due"])} for m in mails[:LIST_MAX]]}

    def _older(self, box, words=(), limit=LIST_MAX):
        """Mail that is in no folder and not among the recently deleted any more, but in a backup."""
        need(self.c.has_backup, "no_backup")
        snaps = self.backup.snapshots()
        where, values = "", []
        for w in words:
            where += " and (casefold(m.subject) like ? escape '\\' or casefold(m.sender) like ? escape '\\' or casefold(m.folder) like ? escape '\\')"
            values += ["%" + re.sub(r"([\\%_])", r"\\\1", w.casefold()) + "%"] * 3
        out, seen = [], set()
        with self.store.open() as db:
            db.create_function("casefold", 1, lambda s: (s or "").casefold(), deterministic=True)
            # A mail that was only moved is still there: same size, moment of arrival, sender and subject.
            for r in db.execute("select m.* from mail m where m.user = ? and m.gone is not null and m.restored is null and not exists (select 1 from mail o indexed by mail_same "
                                f"where o.user = m.user and o.size = m.size and o.received = m.received and o.subject is m.subject and o.sender is m.sender and o.gone is null){where} order by m.last_seen desc, m.saved desc",
                                (box, *values)):
                m = dict(r)
                same = (m["size"], m["received"], m["sender"], m["subject"])
                if same in seen:
                    continue
                # Backups made while the mail was seen there; the newest first.
                m["snapshots"] = [i for i, t in reversed(snaps) if min(m["saved"], m["first_seen"]) <= t <= m["last_seen"]][:3]
                if not m["snapshots"]:
                    continue
                seen.add(same)
                m["id"] = short(box, m["key"])
                out.append(m)
                if limit and len(out) > limit:
                    break
        self._homes(box, out)
        return out

    def older(self, who, args):
        q = args.get("q", "")
        need(isinstance(q, str) and len(q) <= 200, "invalid")
        box = self._own_view(who, args)
        mails = self._older(box, q.split()[:8])
        return {"more": len(mails) > LIST_MAX, "mails": [{"id": m["id"], "subject": m["subject"], "sender": m["sender"], "folder": m["folder"] or "INBOX", "to": m["to"], "received": m["received"],
                                                          "deleted": m["saved"] if m["hidden"] else m["gone"], "size": m["size"]} for m in mails[:LIST_MAX]]}

    def _picked(self, box, args):
        ids, source = args.get("ids"), args.get("source")
        need(source in ("recent", "older") and isinstance(ids, list) and 0 < len(ids) <= PICK_MAX and all(isinstance(i, str) for i in ids), "invalid")
        # Ids are looked up in this mailbox's own list, so one from elsewhere finds nothing.
        have = {m["id"]: m for m in (self._recent(box) if source == "recent" else self._older(box, limit=None))}
        picked = [have[i] for i in dict.fromkeys(ids) if i in have]
        need(picked, "gone")
        return source, picked

    def preview(self, who, args):
        box = self._own_view(who, args)
        source, (mail,) = self._picked(box, {**args, "ids": [args.get("id")]})
        if source == "recent":
            return {"text": self.mc.snippet(box, mail)}
        # Backups are read one at a time for everybody, so nobody gets a second place in that line for a look.
        with self._only(self.looking, who, 1), self.backup.fetch(self.mc.home(box), [{**mail, "to": "INBOX"}]) as (folder, found):
            need(found, "gone")
            return {"text": self.mc.snippet_of_file(folder)}

    def restore(self, who, args):
        box = self._own_view(who, args)
        source, mails = self._picked(box, args)
        return self._start(who, box, lambda op: self._restore(who, box, source, mails, op))

    def _restore(self, who, box, source, mails, op):
        if source == "recent":
            try:
                op["folders"] = self.mc.restore(box, mails)
            finally:
                self._report(who, box, mails, op)
            done = len(mails)
        else:
            with self.backup.fetch(self.mc.home(box), mails) as (folder, found):
                need(found, "gone")
                try:
                    op["folders"] = self.mc.import_files(box, f"{folder}/box", found, slots(mails))
                finally:
                    self._report(who, box, found, op, "restored_backup", len(mails) - len(found))
                done = len(found)
                with self.store.open() as db:
                    db.executemany("update mail indexed by mail_same set restored = ? where user = ? and size = ? and received = ? and subject is ? and sender is ?",
                                   [(int(time.time()), box, m["size"], m["received"], m["subject"], m["sender"]) for m in found])
        op["missing"] = len(mails) - done
        return done

    # ------------------------------------------------------------ work that takes a while

    def _start(self, who, box, work):
        """Does the work in a thread; the page asks with `op` how it goes."""
        with self.lock:
            now = time.time()
            self.ops = {k: v for k, v in self.ops.items() if now - v["time"] < 3600 or v["state"] == "running"}
            need(not any(v["box"] == box and v["state"] == "running" for v in self.ops.values()), "busy")
            need(sum(v["state"] == "running" for v in self.ops.values()) < 8, "busy")
            name = secrets.token_hex(12)
            op = self.ops[name] = {"state": "running", "time": now, "owner": (who["role"], who["user"]), "box": box, "count": 0, "missing": 0, "error": "", "folders": {}, "told": None}

        def go():
            try:
                op["count"] = work(op)
                op["state"] = "done"
            except Refused as e:
                op.update(state="failed", error=e.code)
            except (MailError, BackupError, OSError, ValueError) as e:
                print(f"restore for {box}: {e}", flush=True)
                op.update(state="failed", error="failed")
            except BaseException as e:
                print(f"restore for {box}: {type(e).__name__}: {e}", flush=True)
                op.update(state="failed", error="failed")
            finally:
                try:
                    index.kept_stats(self.store, self.mc, box)
                except Exception as e:      # only the overview's numbers; the next index run repeats it
                    print(f"numbers for {box}: {e}", flush=True)
        threading.Thread(target=go, daemon=False).start()
        return {"op": name}

    def op(self, who, args):
        op = self.ops.get(args.get("op")) if isinstance(args.get("op"), str) else None
        need(op and op["owner"] == (who["role"], who["user"]), "gone")
        return {k: op[k] for k in ("state", "count", "missing", "error", "folders", "told")}

    # ------------------------------------------------------------ restoring for somebody else, by numbers

    def _matching(self, box, folder, since, until, headers=False):
        return [m for m in self.mc.deleted(box, headers) if since <= m["saved"] <= until and folder in ("all", group(m["folder"]))]

    def _choice(self, who, args):
        box, days, folder = self._managed(who, args), args.get("days"), args.get("folder")
        need(type(days) is int and days in (1, 7, 30) and folder in GROUPS, "invalid")
        now = int(time.time())
        return box, folder, now - days * DAY, now

    def count(self, who, args):
        need(self._policy(who) != "off", "policy")
        return {"count": len(self._matching(*self._choice(who, args)))}

    def _policy(self, who):
        return "choose" if who["role"] == "admin" else self.store.settings()["policy"]

    def ask(self, who, args):
        """Asks the user; or, where that is allowed, restores at once and tells the user."""
        how, policy = args.get("how"), self._policy(who)
        need(how in ("ask", "now"), "invalid")
        need(policy == "choose" or (policy == "ask" and how == "ask"), "policy")
        box, folder, since, until = self._choice(who, args)
        mails = self._matching(box, folder, since, until, how == "now")
        need(mails, "gone")
        if how == "now":
            return self._start(who, box, lambda op: sum(self._restore_for(who, box, mails, op).values()))
        waiting = self.store.rows("select actor from requests where mailbox = ? and state = 'waiting'", box)
        need(all(r["actor"] != who["user"] for r in waiting) and len(waiting) < 5, "asked")
        self._tell(box, "ask", who, n=len(mails))
        self.store.run("insert into requests(mailbox, actor, role, folder, since, until, count, state, created) values(?, ?, ?, ?, ?, ?, ?, 'waiting', ?)",
                       box, who["user"], who["role"], folder, since, until, len(mails), int(time.time()))
        self.store.log(who["user"], who["role"], "asked", box, len(mails))
        return {"asked": len(mails)}

    def _restore_for(self, who, box, mails, op):
        """For somebody else, by numbers. Returns {folder: how many}, which only the user may see."""
        self._homes(box, mails)
        folders = collections.Counter()
        try:
            for i in range(0, len(mails), PICK_MAX):
                folders.update(self.mc.restore(box, mails[i:i + PICK_MAX]))
        finally:
            self._report(who, box, mails, op)
        return folders

    def decide(self, who, args):
        need(type(args.get("id")) is int and type(args.get("yes")) is bool, "invalid")
        with self.store.open() as db:
            # One step, so a second click cannot answer it again.
            r = db.execute("update requests set state = ?, decided = ? where id = ? and mailbox = ? and state = 'waiting' returning *",
                           ("approved" if args["yes"] else "declined", int(time.time()), args["id"], who["user"])).fetchone()
        need(r, "gone")
        if not args["yes"]:
            self.store.log(who["user"], "user", "declined", who["user"], r["count"], r["actor"])
            return {"op": None}

        def work(op):
            self.store.log(who["user"], "user", "approved", who["user"], r["count"], r["actor"])
            mails = self._matching(who["user"], r["folder"], r["since"], r["until"], True)
            need(mails, "gone")
            op["folders"] = dict(self._restore_for({"user": r["actor"], "role": r["role"]}, who["user"], mails, op))
            return len(mails)
        try:
            return self._start(who, who["user"], work)
        except Refused:
            # Another restore is running: the question stays open.
            self.store.run("update requests set state = 'waiting', decided = null where id = ?", r["id"])
            raise

    # ------------------------------------------------------------ overview

    def overview(self, who, args):
        """Numbers per mailbox."""
        stats = {r["user"]: r for r in self.store.rows("select * from stats")}
        rows = [b for b in self.mc.mailboxes().values() if who["role"] == "admin" or b["domain"] in who["domains"]]
        waiting = {}
        for r in self.store.rows("select mailbox, state, count, created, decided from requests where actor = ? and (state = 'waiting' or created > ?) order by id",
                                 who["user"], int(time.time()) - 14 * DAY):
            waiting[r["mailbox"]] = {k: r[k] for k in ("state", "count", "created", "decided")}
        return {"updated": min((s["updated"] for s in stats.values()), default=None), "rows": [
            {**{k: b[k] for k in ("user", "name", "domain", "quota", "bytes", "messages")},
             **{k: stats.get(b["user"], {}).get(k) for k in ("kept", "soon")}, "kept_bytes": stats.get(b["user"], {}).get("bytes"),
             "request": waiting.get(b["user"])} for b in sorted(rows, key=lambda b: (b["domain"], b["user"]))]}

    # ------------------------------------------------------------ administrators

    def open(self, who, args):
        box, reason = self._managed(who, args), args.get("reason")
        need(isinstance(reason, str), "invalid")
        reason = " ".join("".join(c if c.isprintable() else " " for c in reason).split())
        need(5 <= len(reason) <= 300, "reason_needed")
        # Told and logged first: if that fails, the list stays closed.
        self._tell(box, "opened", who, reason=reason)
        self.store.log(who["user"], who["role"], "opened", box, 0, reason)
        until = int(time.time()) + GRANT
        self.store.run("insert or replace into grants values(?, ?, ?, ?)", who["user"], box, reason, until)
        return {"mailbox": box, "until": until}

    def status(self, who, args):
        now, disk = int(time.time()), shutil.disk_usage(self.c.volume("vmail-vol-1"))
        boxes = self.mc.mailboxes().values()
        snaps = [t for _, t in self.backup.snapshots()]
        hours = [0] * 48
        for t in snaps:
            if 0 <= now - t < 48 * 3600:
                hours[47 - (now - t) // 3600] = 1
        kept = self.store.rows("select coalesce(sum(kept), 0) kept, coalesce(sum(bytes), 0) bytes from stats")[0]
        return {"now": now, "server": {"messages": sum(b["messages"] for b in boxes), "bytes": sum(b["bytes"] for b in boxes), "free": disk.free, "total": disk.total},
                "kept": kept, "backup": {"on": self.c.has_backup, "name": self.c.backup_name, "count": len(snaps), "last": max(snaps, default=None), "first": min(snaps, default=None), "hours": hours,
                                          "bytes": (self.store.get("size") or {}).get("bytes")},
                "jobs": [jobs.state(j, now) for j in self.c.jobs], "settings": self.store.settings(), "sender": {**(self.store.get("sender") or {"address": "", "name": ""}), "default": notices.sender(self.c, {})[1], "domains": self.mc.domains()}, "alerts": self.alert_box(), "clean": self.store.get("clean"), "index": self.store.get("index")}

    def start(self, who, args):
        job = next((j for j in self.c.jobs if j["id"] == args.get("job") and j.get("unit")), None)
        need(job, "invalid")
        self.store.log(who["user"], who["role"], "started", note=job["name"])
        jobs.start(job)
        return {}

    def settings(self, who, args):
        new, old = rules.valid(args), self.store.settings()
        need(new, "invalid")
        self.store.save_settings(new)
        changed = [f"{k}: {old[k]} → {new[k]}" for k in new if new[k] != old[k]]
        if changed:
            self.store.log(who["user"], who["role"], "settings", note=", ".join(changed))
        return {"settings": new}

    def sender(self, who, args):
        """Who the notices come from. Only an address in one of the server's own domains, so nobody else can be imitated."""
        address, name = args.get("address"), args.get("name")
        need(isinstance(address, str) and isinstance(name, str), "invalid")
        address, name = address.strip().lower(), re.sub(r"[\x00-\x1f\x7f\"<>]", "", name).strip()[:60]
        need(not address or SENDER.fullmatch(address) and address.rsplit("@", 1)[1] in self.mc.domains(), "bad_sender")
        old, new = self.store.get("sender") or {}, {"address": address, "name": name}
        self.store.set("sender", new)
        if new != {"address": old.get("address", ""), "name": old.get("name", "")}:
            self.store.log(who["user"], who["role"], "settings", note="sender: %s <%s>" % notices.sender(self.c, new))
        return {"sender": new}


ANYONE, USERS, MANAGERS, ADMIN = ("user", "domainadmin", "admin"), ("user", "admin"), ("domainadmin", "admin"), ("admin",)
ORDERS = {
    "me": (ANYONE, Orders.me), "activity": (ANYONE, Orders.activity), "op": (ANYONE, Orders.op), "language": (ANYONE, Orders.language),
    "recent": (USERS, Orders.recent), "older": (USERS, Orders.older), "preview": (USERS, Orders.preview), "restore": (USERS, Orders.restore),
    "decide": (("user",), Orders.decide),
    "overview": (MANAGERS, Orders.overview), "notify": (MANAGERS, Orders.notify), "count": (MANAGERS, Orders.count), "ask": (MANAGERS, Orders.ask),
    "open": (ADMIN, Orders.open), "status": (ADMIN, Orders.status), "start": (ADMIN, Orders.start), "sender": (ADMIN, Orders.sender), "alerts": (ADMIN, Orders.alerts), "settings": (ADMIN, Orders.settings),
}
