"""Who may see and do what."""
import json
import time
import unittest

from fakes import DAY, finish, ticket, world
from recover.orders import ORDERS, short
from recover.ticket import Refused

USER = {}
BO = {"user": "bo@one.example"}
MANAGER = {"user": "manager", "role": "domainadmin", "domains": ("one.example",)}
ADMIN = {"user": "root", "role": "admin", "domains": ()}


class Case(unittest.TestCase):
    def setUp(self):
        self.o = world()
        self.addCleanup(self.o.folder.cleanup)

    def do(self, order, who=USER, **args):
        return self.o.handle(order, ticket(order, **who), args)

    def refused(self, code, order, who=USER, raw=None, **args):
        with self.assertRaises(Refused) as e:
            self.o.handle(order, ticket(order, **who) if raw is None else raw, args)
        self.assertEqual(e.exception.code, code)


class Tickets(Case):
    def test_good(self):
        self.assertEqual(self.do("me")["user"], "anna@one.example")

    def test_bad(self):
        good = ticket("recent")
        body, mac = good.split(".")
        other = ticket("recent", user="bo@one.example").split(".")[0]
        for raw in (None, "", ".", "a.b", 7, [], good + "x", body + ".", body + "." + mac[:-2], other + "." + mac, body.upper() + "." + mac, good + "." + mac, "é" + good, "a" * 70000,
                    ticket("recent", key=b"x" * 64), ticket("recent", key=b"")):
            with self.subTest(str(raw)[:20]):
                self.refused("signin", "recent", raw=raw if raw is not None else "")

    def test_old_future_or_for_something_else(self):
        for more in ({"exp": time.time() - 6}, {"exp": time.time() + 3600}, {"method": "GET"}, {"path": "/recover/"}, {"path": "/recover/api/me"}, {"path": "/recover/api/recent/"}, {"role": "root"}, {"user": ""}):
            with self.subTest(more):
                self.refused("signin", "recent", raw=ticket("recent", **more))

    def test_log_in_as_is_refused(self):
        for via in ("admin", "domainadmin", "unknown"):
            self.refused("login_as", "recent", {"via": via})
            self.refused("login_as", "me", {"via": via})

    def test_weak_key_never_works(self):
        self.o.key = b"short"
        with self.assertRaises(RuntimeError):
            self.o.handle("me", ticket("me", key=b"short"), {})

    def test_unknown_order(self):
        for name in ("", "sql", "__init__", "_restore", "handle"):
            self.refused("unknown", name)

    def test_too_many(self):
        for _ in range(120):
            self.do("me")
        self.refused("slow", "me")
        self.do("me", BO)


class Users(Case):
    def test_own_mail_only(self):
        self.assertEqual(self.do("recent")["total"], 3)
        self.assertIn("secret-subject-anna", json.dumps(self.do("recent")))
        for box in ("bo@one.example", "cy@two.example", "*", "anna@one.example ", ["anna@one.example"], {"a": 1}, 1):
            for order in ("recent", "older", "preview", "restore"):
                self.refused("refused", order, mailbox=box, ids=["x"], id="x", source="recent")

    def test_ids_of_somebody_else_find_nothing(self):
        theirs = [m["id"] for m in self.do("recent", BO)["mails"]]
        self.refused("gone", "restore", source="recent", ids=theirs)
        self.refused("gone", "preview", source="recent", id=theirs[0])
        self.assertEqual(self.o.mc.restored, [])

    def test_restore(self):
        first = self.do("recent")["mails"][0]
        self.assertEqual(finish(self.o, USER, self.do("restore", source="recent", ids=[first["id"], first["id"]]))["count"], 1)
        self.assertEqual(self.o.mc.restored, [("anna@one.example", [1])])
        (to, text), = self.o.mc.delivered       # one email, with the details
        self.assertEqual(to, "anna@one.example")
        for part in ("secret-subject-anna@one.example-1", "secret-sender-1", "Received ", "Deleted ", "Placed in Inbox"):
            self.assertIn(part, text)
        self.assertNotIn("secret-subject-anna@one.example-3", text)
        self.assertEqual(self.do("activity")["rows"][0]["action"], "restored")
        self.assertEqual(self.do("activity", BO)["rows"], [])

    def seen_before(self, folder, m, last=1, **other):
        m = {**m, **other}
        self.o.store.run("insert into mail values('anna@one.example', ?, 'Maildir', ?, 1, ?, ?, ?, 1, ?, 0, 1, ?, 2, null)", f"{folder}{last}", folder, m["sender"], m["subject"], m["received"], m["size"], last)

    def test_goes_back_to_its_folder(self):
        self.assertEqual({m["folder"]: m["to"] for m in self.do("recent")["mails"]}, {"INBOX": "INBOX", "Trash": "INBOX", "Private folder": "Private folder"})
        trash = next(m for m in self.o.mc.mail["anna@one.example"] if m["folder"] == "Trash")
        self.seen_before("Someone else's", trash, 9, subject="another")
        self.seen_before("Work/Old", trash, 1)
        self.seen_before("Work/New", trash, 2)
        self.seen_before("Trash", trash, 3)
        self.assertEqual({m["folder"]: m["to"] for m in self.do("recent")["mails"]}["Trash"], "Work/New")
        o = finish(self.o, USER, self.do("restore", source="recent", ids=[m["id"] for m in self.do("recent")["mails"]]))
        self.assertEqual(o["folders"], {"INBOX": 1, "Work/New": 1, "Private folder": 1})

    def test_strange_input(self):
        for args in ({}, {"source": "recent"}, {"source": "recent", "ids": []}, {"source": "recent", "ids": "abc"}, {"source": "x", "ids": ["a"]}, {"source": "recent", "ids": [1]},
                     {"source": "recent", "ids": ["a"] * 2001}, {"source": "recent", "ids": [None]}):
            self.refused("invalid", "restore", **args)
        self.refused("invalid", "older", q=["a"])
        self.refused("invalid", "older", q="a" * 201)
        with self.assertRaises(Refused):
            self.o.handle("me", ticket("me"), ["not", "a", "dict"])

    def test_no_view_of_others(self):
        for order in ("overview", "count", "ask", "open", "status", "start", "settings", "sender"):
            self.refused("refused", order, mailbox="anna@one.example", days=7, folder="all", how="now", reason="because I can")

    def test_work_of_others_is_hidden(self):
        op = self.do("restore", source="recent", ids=[self.do("recent")["mails"][0]["id"]])
        self.refused("gone", "op", BO, op=op["op"])
        self.refused("gone", "op", {"user": "anna@one.example", "role": "domainadmin"}, op=op["op"])
        self.refused("gone", "op", op={"$ne": 1})
        finish(self.o, USER, op)


class Older(Case):
    def setUp(self):
        super().setUp()
        self.now = int(time.time())
        with self.o.store.open() as db:
            db.executemany("insert into snapshots values(?, ?)", [("old", self.now - 50 * DAY), ("mid", self.now - 20 * DAY), ("new", self.now - DAY)])
        self.add("k1", "Invoice 100%", saved=-30, last=-10, gone=-10)

    def add(self, key, subject, user="anna@one.example", saved=-30, last=-10, gone=-10, size=5, received=-30, hidden=0):
        t = lambda d: None if d is None else self.now + d * DAY
        self.o.store.run("insert into mail values(?, ?, 'Maildir', 'INBOX', 1, 'x@y', ?, ?, ?, ?, ?, ?, ?, ?, null)", user, key, subject, t(received), t(saved), size, hidden, t(saved), t(last), t(gone))

    def titles(self, who=USER, **args):
        return [m["subject"] for m in self.do("older", who, **args)["mails"]]

    def test_found_only_when_a_backup_has_it(self):
        self.add("k2", "between two backups", saved=-15, last=-14, gone=-14, size=6)
        self.add("k3", "still there", gone=None, size=7)
        self.assertEqual(self.titles(), ["Invoice 100%"])

    def test_moved_mail_is_not_deleted_mail(self):
        self.add("k9", "Invoice 100%", gone=None)
        self.assertEqual(self.titles(), [])

    def test_lookalike_does_not_hide_a_mail(self):
        self.add("k9", "Another subject", gone=None)
        self.assertEqual(self.titles(), ["Invoice 100%"])

    def test_search_takes_signs_literally(self):
        self.add("k4", "Invoice 200 ÆØÅ", size=8)
        self.assertEqual(self.titles(q="100%"), ["Invoice 100%"])
        self.assertEqual(self.titles(q="æøå invoice"), ["Invoice 200 ÆØÅ"])
        self.assertEqual(self.titles(q="_"), [])
        self.assertEqual(self.titles(q="' or 1=1 --"), [])

    def test_others_cannot(self):
        self.assertEqual(self.titles(BO), [])
        self.refused("gone", "restore", BO, source="older", ids=[short("anna@one.example", "k1")])
        self.refused("gone", "restore", BO, source="older", ids=[short("bo@one.example", "k1")])

    def test_restore_once(self):
        i = self.do("older")["mails"][0]["id"]
        self.assertEqual(finish(self.o, USER, self.do("restore", source="older", ids=[i]))["count"], 1)
        self.assertEqual(self.o.backup.asked, [("one.example/anna", ["k1"])])
        self.refused("gone", "restore", source="older", ids=[i])


class Managers(Case):
    def test_numbers_only(self):
        said = [self.do("overview", MANAGER), self.do("count", MANAGER, mailbox="anna@one.example", days=30, folder="all"), self.do("me", MANAGER)]
        self.do("ask", MANAGER, mailbox="anna@one.example", days=30, folder="own", how="ask")
        said += [self.do("activity", MANAGER), self.do("overview", MANAGER)]
        self.assertNotIn("secret", json.dumps(said))
        self.assertNotIn("Private folder", json.dumps(said))
        self.assertNotIn("two.example", json.dumps(said))
        self.assertEqual(said[1], {"count": 3})

    def test_never_contents(self):
        for order in ("recent", "older", "preview", "restore", "open", "status", "start", "settings", "decide"):
            self.refused("refused", order, MANAGER, mailbox="anna@one.example", id="x", ids=["x"], source="recent", reason="a good reason")

    def test_own_domains_only(self):
        for box in ("cy@two.example", "nobody@one.example"):
            self.refused("refused", "count", MANAGER, mailbox=box, days=7, folder="all")
            self.refused("refused", "ask", MANAGER, mailbox=box, days=7, folder="all", how="ask")
        self.refused("refused", "count", {**MANAGER, "domains": ()}, mailbox="anna@one.example", days=7, folder="all")
        self.assertEqual(self.do("overview", {**MANAGER, "domains": ()})["rows"], [])
        self.assertEqual(self.do("activity", {**MANAGER, "domains": ()})["rows"], [])

    def test_user_has_to_approve(self):
        self.refused("policy", "ask", MANAGER, mailbox="anna@one.example", days=30, folder="all", how="now")
        self.do("ask", MANAGER, mailbox="anna@one.example", days=30, folder="trash", how="ask")
        self.refused("asked", "ask", MANAGER, mailbox="anna@one.example", days=30, folder="all", how="ask")
        self.assertEqual(self.o.mc.restored, [])
        self.assertIn("anna@one.example", self.o.mc.delivered[0][0])
        r = self.do("me")["requests"][0]
        self.assertEqual((r["count"], r["actor"]), (1, "manager"))
        self.assertEqual(self.do("me", BO)["requests"], [])
        self.refused("gone", "decide", BO, id=r["id"], yes=True)
        self.refused("invalid", "decide", id=str(r["id"]), yes=True)
        self.refused("invalid", "decide", id=r["id"], yes="true")
        finish(self.o, USER, self.do("decide", id=r["id"], yes=True))
        self.assertEqual(self.o.mc.restored, [("anna@one.example", [3])])
        self.refused("gone", "decide", id=r["id"], yes=True)

    def test_question_stays_open_while_another_restore_runs(self):
        self.do("ask", MANAGER, mailbox="anna@one.example", days=30, folder="all", how="ask")
        i = self.do("me")["requests"][0]["id"]
        self.o.ops["x"] = {"state": "running", "box": "anna@one.example", "time": time.time(), "owner": None}
        self.refused("busy", "decide", id=i, yes=True)
        self.assertEqual([r["id"] for r in self.do("me")["requests"]], [i])
        self.o.ops.clear()
        self.assertEqual(finish(self.o, USER, self.do("decide", id=i, yes=True))["count"], 3)

    def test_new_owner_of_an_address_sees_no_old_log(self):
        self.o.store.log("root", "admin", "opened", "anna@one.example", 0, "about the old owner")
        self.assertEqual(len(self.do("activity")["rows"]), 1)
        self.o.mc.boxes["anna@one.example"]["created"] = int(time.time()) + 5
        self.assertEqual(self.do("activity")["rows"], [])

    def test_declined(self):
        self.do("ask", MANAGER, mailbox="anna@one.example", days=30, folder="all", how="ask")
        self.do("decide", id=self.do("me")["requests"][0]["id"], yes=False)
        self.assertEqual(self.o.mc.restored, [])

    def test_at_once_when_allowed_and_user_is_told(self):
        self.do("settings", ADMIN, **{**self.o.store.settings(), "policy": "choose"})
        self.assertEqual(finish(self.o, MANAGER, self.do("ask", MANAGER, mailbox="anna@one.example", days=1, folder="all", how="now"))["folders"], {})
        self.assertEqual(self.o.mc.restored, [("anna@one.example", [1])])
        self.assertIn("manager restored deleted emails", self.o.mc.delivered[0][1])
        self.assertIn("Emails: 1", self.o.mc.delivered[0][1])
        self.do("settings", ADMIN, **{**self.o.store.settings(), "policy": "off"})
        for order in ("count", "ask"):
            self.refused("policy", order, MANAGER, mailbox="anna@one.example", days=7, folder="all", how="ask")


class Notices(Case):
    def now(self, who=MANAGER, **more):
        self.do("settings", ADMIN, **{**self.o.store.settings(), "policy": "choose"})
        return finish(self.o, who, self.do("ask", who, mailbox="anna@one.example", days=30, folder="all", how="now", **more))

    def test_admin_chooses_a_mailbox_of_theirs(self):
        self.assertEqual(self.do("me", MANAGER)["notify"], "")
        self.refused("refused", "notify", MANAGER, mailbox="cy@two.example")
        self.refused("refused", "notify", MANAGER, mailbox="no@one.example")
        for bad in (None, 7, ["bo@one.example"], "bo", "bo@one.example\nx"):
            self.refused("invalid", "notify", MANAGER, mailbox=bad)
        self.refused("refused", "notify", BO, mailbox="bo@one.example")
        self.assertEqual(self.do("notify", MANAGER, mailbox="Bo@one.example")["notify"], "bo@one.example")
        self.assertEqual(self.do("me", MANAGER)["notify"], "bo@one.example")
        self.assertEqual(self.do("me", ADMIN)["notify"], "")
        self.assertEqual(self.do("notify", MANAGER, mailbox="")["notify"], "")
        self.assertEqual(self.do("me", MANAGER)["notify"], "")

    def test_both_are_told_and_only_the_user_gets_the_list(self):
        for who, name in ((MANAGER, "manager"), (ADMIN, "root (administrator)")):
            self.setUp()
            self.do("notify", who, mailbox="bo@one.example")
            self.assertTrue(self.now(who)["told"])
            (a, details), (b, numbers) = self.o.mc.delivered
            self.assertEqual((a, b), ("anna@one.example", "bo@one.example"))
            self.assertEqual(details.count("secret-subject"), 3)
            self.assertIn("Placed in Private folder", details)
            self.assertIn(f"{name} started for anna@one.example", numbers)
            self.assertIn("Emails: 3", numbers)
            for secret in ("secret", "Private folder", "Placed"):
                self.assertNotIn(secret, numbers)

    def test_after_approval(self):
        self.do("notify", MANAGER, mailbox="bo@one.example")
        self.do("ask", MANAGER, mailbox="anna@one.example", days=30, folder="all", how="ask")
        i = self.do("me")["requests"][0]["id"]
        self.assertEqual(finish(self.o, USER, self.do("decide", id=i, yes=True))["count"], 3)
        self.assertEqual([to for to, _ in self.o.mc.delivered], ["anna@one.example", "anna@one.example", "bo@one.example"])
        self.assertIn("manager started for anna@one.example", self.o.mc.delivered[2][1])

    def test_no_longer_theirs(self):
        self.do("notify", MANAGER, mailbox="bo@one.example")
        for change in ({("domainadmin", "manager"): {"two.example"}}, {}):
            self.setUp()
            self.do("notify", MANAGER, mailbox="bo@one.example")
            self.o.mc.admins = change
            self.now()
            self.assertEqual([to for to, _ in self.o.mc.delivered], ["anna@one.example"])

    def test_failed_email_does_not_undo_the_answer(self):
        self.o.mc.fail_delivery = True
        o = self.now()
        self.assertEqual((o["state"], o["count"], o["told"]), ("done", 3, False))

    def test_stopped_halfway_still_tells(self):
        from recover.mailcow import MailError
        real = self.o.mc.restore

        def half(user, mails):
            real(user, mails[:1])
            raise MailError("stopped")
        self.o.mc.restore = half
        self.assertEqual(self.now()["state"], "failed")
        self.assertEqual(self.o.mc.delivered[0][1].count("secret-subject"), 1)
        self.assertEqual(self.do("activity")["rows"][0]["count"], 1)

    def test_from_a_backup(self):
        self.o.store.run("insert into snapshots values('s', ?)", int(time.time()) - 20 * DAY)
        t = int(time.time())
        self.o.store.run("insert into mail values('anna@one.example', 'k1', 'Maildir', 'Work', 1, 'x@y', 'Old one', ?, ?, 5, 0, ?, ?, ?, null)", t - 40 * DAY, t - 40 * DAY, t - 40 * DAY, t - 10 * DAY, t - 10 * DAY)
        finish(self.o, USER, self.do("restore", source="older", ids=[self.do("older")["mails"][0]["id"]]))
        (_, text), = self.o.mc.delivered
        for part in ("Old one", "Placed in Work", "Received ", "Deleted "):
            self.assertIn(part, text)


class Administrators(Case):
    def test_reason_comes_first(self):
        box = {"mailbox": "anna@one.example"}
        self.refused("reason_needed", "recent", ADMIN, **box)
        for reason in ("", "    ", "abc", "\n\n\n\n\n\n", "x" * 301):
            self.refused("reason_needed", "open", ADMIN, reason=reason, **box)
        self.do("open", ADMIN, reason="lost invoice\r\nBcc: x@evil.example", **box)
        to, text = self.o.mc.delivered[0]
        self.assertEqual(to, "anna@one.example")
        self.assertIn("lost invoice Bcc: x@evil.example", text)
        self.assertNotIn("\nBcc:", text)
        self.assertEqual(self.do("recent", ADMIN, **box)["total"], 3)
        self.refused("reason_needed", "recent", ADMIN, mailbox="bo@one.example")
        self.refused("reason_needed", "recent", {**ADMIN, "user": "other"}, **box)
        self.assertIn("lost invoice", self.do("activity")["rows"][0]["note"])
        self.assertEqual(self.do("activity", MANAGER)["rows"][0]["note"], "")
        self.o.store.run("update grants set until = 1")
        self.refused("reason_needed", "recent", ADMIN, **box)

    def test_closed_when_the_user_cannot_be_told(self):
        self.o.mc.fail_delivery = True
        self.refused("not_told", "open", ADMIN, mailbox="anna@one.example", reason="a good reason")
        self.refused("reason_needed", "recent", ADMIN, mailbox="anna@one.example")

    def test_restore_tells_the_user(self):
        self.do("open", ADMIN, mailbox="anna@one.example", reason="a good reason")
        i = self.do("recent", ADMIN, mailbox="anna@one.example")["mails"][0]["id"]
        finish(self.o, ADMIN, self.do("restore", ADMIN, mailbox="anna@one.example", source="recent", ids=[i]))
        self.assertEqual(len(self.o.mc.delivered), 2)

    def test_jobs_only_from_the_list(self):
        for job in ("x.service", "job1", "../x", None, ["job0"], "ssh.service"):
            self.refused("invalid", "start", ADMIN, job=job)

    def test_language(self):
        me = lambda **who: self.o.handle("me", ticket("me", **who), {})["lang"]
        self.o.c.language, self.o.mc.webmail = "da", {"bo@one.example": "de"}
        self.assertEqual((me(lang="de"), me(lang="fr"), me(lang="")), ("de", "da", "da"))       # the sign-in's, else the server's
        for bad in ("fr", "", None, ["en"], {"a": 1}):
            self.refused("invalid", "language", lang=bad)
        self.do("language", lang="en")
        self.assertEqual((me(lang="de"), me(user="bo@one.example", lang="de")), ("en", "de"))      # only their own
        self.assertEqual(me(role="domainadmin", lang="de"), "de")
        # Emails: own choice, webmail, server.
        for box, kind, who, want in (("anna@one.example", "own", USER, "en"), ("bo@one.example", "restored", MANAGER, "de"), ("cy@two.example", "restored", MANAGER, None)):
            self.assertEqual(self.o._mail_language(box, kind, {"user": "x", "role": "user", **who}), want)
        self.do("language", MANAGER, lang="de")
        who = {"role": "domainadmin", "user": MANAGER["user"]}
        self.assertEqual((self.o._mail_language("anna@one.example", "done", who), self.o._mail_language("anna@one.example", "restored", who)), ("de", "en"))
        self.o.mc.delivered.clear()
        self.o._tell("anna@one.example", "own", {"role": "user", "user": "anna@one.example"}, n=1)
        self.assertIn("Open Recover", self.o.mc.delivered[0][1])

    def test_many_at_once(self):
        self.o.mc.mail["anna@one.example"] = [{**self.o.mc.mail["anna@one.example"][0], "uid": i, "size": 10} for i in range(1, 12001)]
        a = self.do("recent")
        self.assertEqual((a["total"], len(a["mails"]), a["more"]), (12000, 10000, True))
        self.assertEqual(finish(self.o, USER, self.do("restore", source="recent", ids=[m["id"] for m in a["mails"][:2000]]))["count"], 2000)

    def test_sender(self):
        def set_(address, name="", **who):
            return self.o.handle("sender", ticket("sender", **{"user": "root", "role": "admin", "domains": (), **who}), {"address": address, "name": name})
        for bad in ("x@evil.example", "x@one.example\nBcc: y@one.example", "x@one.example, y@two.example", "<x@one.example>", "one.example", "@one.example", "x@y@one.example", "x@sub.one.example", 5, None):
            with self.assertRaises(Refused):
                set_(bad)
        with self.assertRaises(Refused):
            set_("x@one.example", 5)
        for role in ("user", "domainadmin"):
            with self.assertRaises(Refused):
                set_("x@one.example", role=role, domains=("one.example",))
        self.assertIsNone(self.o.store.get("sender"))
        self.assertEqual(set_(" Mail@One.example ", 'Løn "x"\r\n<Bcc>')["sender"], {"address": "mail@one.example", "name": "Løn xBcc"})
        self.assertEqual(self.o._sender()["address"], "mail@one.example")
        del self.o.mc.boxes["anna@one.example"], self.o.mc.boxes["bo@one.example"]      # the domain is gone
        self.assertEqual(self.o._sender(), {"address": "", "name": "Løn xBcc"})
        self.assertEqual(set_("")["sender"], {"address": "", "name": ""})

    def test_settings(self):
        good = self.o.store.settings()
        for bad in ({}, {**good, "normal_days": 0}, {**good, "normal_days": "30"}, {**good, "normal_days": True}, {**good, "policy": "x"}, {**good, "least_days": 8}, {**good, "large_mb": 1.5}):
            self.refused("invalid", "settings", ADMIN, **bad)
        self.assertEqual(self.do("settings", ADMIN, **{**good, "per_user_mb": 50, "extra": 1})["settings"], {**good, "per_user_mb": 50})

    def test_every_order_has_roles(self):
        self.assertEqual({k for k, (roles, _) in ORDERS.items() if "domainadmin" in roles}, {"me", "activity", "op", "language", "overview", "count", "ask", "notify"})


if __name__ == "__main__":
    unittest.main()
