"""Emails about failing backups: when they are sent, when not, and what the second copy leaves to Recover."""
import json
import os
import pathlib
import runpy
import tempfile
import time
import unittest
from unittest import mock

from fakes import ticket, world
from recover import jobs, notices, watch
from recover.ticket import Refused

NOW = int(time.time())
MIN, HOUR = 60, 3600


class Watch(unittest.TestCase):
    def setUp(self):
        self.o = world()
        self.o.store.set("alert_to", "anna@one.example")
        self.o.store.run("insert into snapshots values('a', ?)", NOW)
        self.job = {"state": "ok", "problem": ""}
        p = mock.patch.object(jobs, "state", lambda j, now: {"id": j["id"], "name": "Hourly", "last": NOW - HOUR, **self.job})
        p.start()
        self.addCleanup(p.stop)

    def at(self, minutes, state=None, problem=""):
        if state:
            self.job = {"state": state, "problem": problem}
        self.o.store.run("update snapshots set time = ?", NOW + minutes * MIN)
        before = len(self.o.mc.delivered)
        code = watch.run(self.o.c, self.o.store, self.o.mc, self.o.backup, NOW + minutes * MIN)
        return code, [text for _, text in self.o.mc.delivered[before:]]

    def test_life_of_a_failure(self):
        self.assertEqual(self.at(0, "ok"), (0, []))
        self.assertEqual(self.at(10, "failed", "metrics snapshot failed"), (0, []))
        code, mails = self.at(40)
        self.assertEqual((code, len(mails)), (0, 1))
        self.assertIn("Hourly: Failed: metrics snapshot failed", mails[0])
        self.assertEqual(self.at(50)[1], [])
        self.assertEqual(self.at(60, "running")[1], [])           # not over, only trying again
        self.assertEqual(self.at(70, "failed")[1], [])
        self.assertEqual(len(self.at(40 + 24 * 60)[1]), 1)
        good = self.at(50 + 24 * 60, "ok")[1]
        self.assertEqual(len(good), 1)
        self.assertIn("Hourly: Works again", good[0])
        self.assertEqual(self.at(60 + 24 * 60)[1], [])

    def test_a_hiccup_is_no_news(self):
        self.at(0, "failed")
        self.assertEqual(self.at(20, "ok")[1], [])
        self.assertEqual(self.at(60, "failed")[1], [])            # and the clock starts again

    def test_silence_counts_too(self):
        for state, problem, told in (("late", "", 1), ("unknown", "no answer", 1), ("unknown", "", 0)):
            self.o.store.set("alerts", {})
            self.at(0, state, problem)
            self.assertEqual(len(self.at(40)[1]), told, (state, problem))

    def test_no_new_backups_at_all(self):
        self.o.c.jobs = []
        for minutes in (0, 40):
            self.o.store.run("update snapshots set time = ?", NOW - 90 * HOUR)
            watch.run(self.o.c, self.o.store, self.o.mc, self.o.backup, NOW + minutes * MIN)
        self.assertEqual(len(self.o.mc.delivered), 1)
        self.assertIn("Backup: Overdue", self.o.mc.delivered[0][1])

    def test_undelivered_is_tried_again(self):
        self.at(0, "failed")
        self.o.mc.fail_delivery = True
        self.assertEqual(self.at(40), (1, []))
        self.o.mc.fail_delivery = False
        self.assertEqual(len(self.at(50)[1]), 1)
        self.o.mc.fail_delivery = True
        self.assertEqual(self.at(60, "ok"), (1, []))
        self.o.mc.fail_delivery = False
        self.assertEqual(len(self.at(70)[1]), 1)

    def test_nobody_chosen_then_somebody(self):
        self.o.store.set("alert_to", "")
        self.at(0, "failed")
        self.assertEqual(self.at(60), (0, []))
        self.o.store.set("alert_to", "gone@one.example")
        self.assertEqual(self.at(70), (0, []))
        self.o.store.set("alert_to", "bo@one.example")
        self.assertEqual(len(self.at(80)[1]), 1)
        self.assertEqual(self.o.mc.delivered[-1][0], "bo@one.example")

    def test_choosing_the_mailbox(self):
        def choose(box, user="root", role="admin"):
            return self.o.handle("alerts", ticket("alerts", user=user, role=role, domains=()), {"mailbox": box})
        for who in (("anna@one.example", "user"), ("manager", "domainadmin")):
            with self.assertRaises(Refused):
                choose("bo@one.example", *who)
        for bad in ("x@evil.example", None, 5):
            with self.assertRaises(Refused):
                choose(bad)
        self.assertEqual(choose("bo@one.example"), {"alerts": "bo@one.example"})
        self.assertEqual(self.o.mc.delivered[-1][0], "bo@one.example")
        self.o.mc.fail_delivery = True
        with self.assertRaises(Refused):
            choose("cy@two.example")
        self.assertEqual(self.o.alert_box(), "bo@one.example")
        self.assertEqual(choose(""), {"alerts": ""})

    def test_every_language(self):
        bad = {"name": "<b>Job", "state": "failed", "problem": "x", "last": NOW}
        for lang in notices.TEXTS:
            for kind in ("backup_bad", "backup_good", "backup_on"):
                raw = notices.message(self.o.c, "anna@one.example", kind, "", lang=lang, jobs=[bad])
                self.assertNotIn(b"<b>Job</td>", raw)
                self.assertNotIn(b"{host}", raw)


class UnitWithFile(unittest.TestCase):
    def test_file_says_why(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
            json.dump({"message": "database dump failed", "last_success": NOW - 9 * HOUR}, f)
            f.flush()
            job = {"id": "a", "name": "A", "description": "", "place": "", "unit": "a.service", "file": f.name, "problem": "message", "max_age_hours": 3}
            unit = {"LoadState": "loaded", "ActiveState": "failed", "Result": "exit-code", "ExecMainExitTimestamp": f"@{NOW}"}
            with mock.patch.object(jobs, "show", lambda u: unit):
                s = jobs.state(job, NOW)
                self.assertEqual((s["state"], s["problem"], s["last"]), ("failed", "database dump failed", NOW))
                unit.update(ActiveState="inactive", Result="success")
                s = jobs.state(job, NOW)
                self.assertEqual((s["state"], s["problem"]), ("ok", ""))
                job["file"] = "/no/such/file"
                self.assertEqual(jobs.state(job, NOW)["state"], "ok")


class SecondCopy(unittest.TestCase):
    """Which alarms go to the service outside."""

    def run_copy(self, age_hours=1, copy_fails=False, report="ok", watch_only=False):
        d = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        (d / "env").write_text("RESTIC_REPOSITORY=s3:first\n")
        (d / "settings").write_text(f"COPY_TO={d}/copy\nPING_URL=https://ping.example/x\n" + ("REPORT_TO=copystatus@mail.example.org\n" if report else ""))
        module = runpy.run_path(os.path.join(os.path.dirname(__file__), "..", "backup", "second-copy"))
        c, asked, did = module["Copy"](d), [], []

        def copy():
            did.append("copy")
            if copy_fails:
                raise RuntimeError("the disk is full")

        def hand_in(problem):
            if report == "down":
                raise RuntimeError("no way through")
        c.newest, c.ready, c.copy, c.check, c.report = lambda env: [{"at": time.time() - age_hours * HOUR}], lambda: None, copy, lambda: None, hand_in
        with mock.patch("urllib.request.urlopen", lambda url, timeout: asked.append(url) or mock.Mock()):
            problems = c.run(watch_only)
        return asked[0].endswith("/fail"), bool(problems), did

    def test_who_raises_the_alarm(self):
        self.assertEqual(self.run_copy(), (False, False, ["copy"]))
        self.assertEqual(self.run_copy(age_hours=9), (True, True, ["copy"]))
        self.assertEqual(self.run_copy(report="down"), (True, True, ["copy"]))
        self.assertEqual(self.run_copy(copy_fails=True), (False, True, ["copy"]))         # Recover emails this one
        self.assertEqual(self.run_copy(copy_fails=True, report=""), (True, True, ["copy"]))
        self.assertEqual(self.run_copy(watch_only=True), (False, False, []))
        self.assertEqual(self.run_copy(age_hours=9, watch_only=True), (True, True, []))


if __name__ == "__main__":
    unittest.main()
