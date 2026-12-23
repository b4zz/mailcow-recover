"""Override file, web app, index and small helpers."""
import email
import email.policy
import http.client
import importlib.util
import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest

import fakes
from recover import index, jobs, mailcow, notices
from recover.backup import Backup
from recover.config import load_jobs, read_env
from recover.mailcow import folder_name, hidden_name, trash_names
from recover.store import Store

ROOT = pathlib.Path(__file__).parent.parent


class Override(unittest.TestCase):
    CASES = {
        "none": None, "empty": "services:\n",
        "others": "services:\n  rspamd-mailcow:\n    environment:\n      - A=1\n",
        "same containers": "services:\n  # BEGIN other\n  php-fpm-mailcow:\n    volumes:\n      - /a:/b:ro\n\n  nginx-mailcow:\n    environment:\n      X: y\n  # END other\n\nnetworks:\n  default: {}\n",
        "four spaces": "services:\n    nginx-mailcow:\n        volumes:\n            - /a:/b\n        labels:\n            - x\n    z:\n        image: q\nvolumes:\n    v:\n",
        "flat list": "services:\n  nginx-mailcow:\n    volumes:\n    - /a:/b\n",
        "no services": "networks:\n  default: {}\n",
    }

    def run_it(self, what, path):
        return subprocess.run([sys.executable, ROOT / "mailcow/override.py", what, path, *(["/opt/c"] if what == "add" else [])], capture_output=True, text=True)

    def test_add_again_remove(self):
        for name, old in self.CASES.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as d:
                p = pathlib.Path(d, "o.yml")
                if old is not None:
                    p.write_text(old)
                self.assertEqual(self.run_it("add", p).returncode, 3)
                new = p.read_text()
                self.assertEqual(new.count("/opt/c/"), 3)
                self.assertEqual(new.count("nginx-mailcow:"), 1)
                self.assertEqual(self.run_it("add", p).returncode, 0)
                self.assertEqual(self.run_it("remove", p).returncode, 3)
                self.assertEqual(p.read_text() if p.exists() else "", "" if name == "empty" else old or "")      # Docker refuses an empty services:

    def test_gives_up_when_unsure(self):
        for old in ("services: {nginx-mailcow: {image: x}}\n", "services:\n  nginx-mailcow: {image: x}\n", "services:\n  php-fpm-mailcow:\n    volumes: [/a:/b]\n", "services:\n\tx:\n"):
            with tempfile.TemporaryDirectory() as d:
                p = pathlib.Path(d, "o.yml")
                p.write_text(old)
                self.assertEqual(self.run_it("add", p).returncode, 1)
                self.assertEqual(p.read_text(), old)


class Web(unittest.TestCase):
    """The web app on a socket, with a pretend service that repeats what it is told."""
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(dir="/tmp", ignore_cleanup_errors=True)
        os.environ.update(RECOVER_SOCKET=f"{cls.dir.name}/w", RECOVER_SERVICE=f"{cls.dir.name}/s")
        spec = importlib.util.spec_from_file_location("web", ROOT / "web/server.py")
        web = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(web)
        cls.server = web.Server(web.SOCKET, web.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.service = socket.socket(socket.AF_UNIX)
        cls.service.bind(web.SERVICE)
        cls.service.listen()

        def echo():
            while True:
                try:
                    c, _ = cls.service.accept()
                except OSError:
                    return
                with c, c.makefile("rb") as f:
                    c.sendall(json.dumps({"ok": json.loads(f.readline())}).encode() + b"\n")
        threading.Thread(target=echo, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.service.close()
        cls.dir.cleanup()

    def ask(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("x")
        c.sock = socket.socket(socket.AF_UNIX)
        c.sock.connect(f"{self.dir.name}/w")
        try:
            c.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        except BrokenPipeError:
            pass        # refused before the body was sent; the answer is there all the same
        with c.getresponse() as r:
            out = r.status, r.read(), r.headers
        c.sock and c.sock.close()
        return out

    def test_passes_on(self):
        s, b, _ = self.ask("POST", "/recover/api/recent", '{"a": 1}', X_Recover="1", X_Recover_Ticket="t.t")
        self.assertEqual((s, json.loads(b)["ok"]), (200, {"order": "recent", "ticket": "t.t", "args": {"a": 1}}))

    def test_other_sites_cannot(self):
        self.assertEqual(self.ask("POST", "/recover/api/recent", "{}")[0], 403)
        for site in ("cross-site", "same-site", "none"):
            self.assertEqual(self.ask("POST", "/recover/api/recent", "{}", X_Recover="1", Sec_Fetch_Site=site)[0], 403)
        self.assertEqual(self.ask("GET", "/recover/api/recent", X_Recover="1")[0], 404)

    def test_no_files_from_elsewhere(self):
        for p in ("/recover/static/../server.py", "/recover/static/%2e%2e/server.py", "/recover/static//etc/passwd", "/etc/passwd", "/recover/static/server.py", "/recover/static/.js", "/recover/api/../x", "/recover/static/nothere.js"):
            self.assertEqual(self.ask("GET", p)[0], 404, p)

    def test_odd_requests(self):
        h = {"X_Recover": "1"}
        self.assertEqual(self.ask("POST", "/recover/api/recent", "x", Content_Length="70000", **h)[0], 413)
        self.assertEqual(self.ask("POST", "/recover/api/recent", "{", **h)[0], 400)
        self.assertEqual(self.ask("POST", "/recover/api/recent", "[" * 60000, **h)[0], 400)
        self.assertEqual(self.ask("POST", "/recover/api/Recent", "{}", **h)[0], 404)

    def test_headers(self):
        s, b, h = self.ask("GET", "/recover/")
        self.assertEqual(s, 200)
        self.assertIn(b"app.js?v=", b)
        self.assertIn("default-src 'none'", h["Content-Security-Policy"])
        self.assertNotIn("unsafe", h["Content-Security-Policy"])
        self.assertEqual((h["X-Frame-Options"], h["Cache-Control"]), ("DENY", "no-store"))
        self.assertEqual(self.ask("GET", "/recover/signin")[0], 401)

    def test_pages_never_build_html(self):
        code = "".join(p.read_text() for p in (ROOT / "web/static").glob("*.js")).replace("http://www.w3.org/2000/svg", "")
        for word in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "http://", "https://"):
            self.assertNotIn(word, code)


class Index(unittest.TestCase):
    def test_follows_a_mailbox(self):
        with tempfile.TemporaryDirectory() as d:
            store, box = Store(f"{d}/db"), pathlib.Path(d, "home/Maildir")
            (box / "cur").mkdir(parents=True)
            (box / "new").mkdir()
            (box / "dovecot-uidlist").write_text("3 V1 N3 G" + "a" * 32 + "\n1 :1.M1.h,S=5\n2 :2.M2.h,S=6:2,S\n")
            (box / "cur/1.M1.h,S=5:2,S").touch()
            (box / "new/2.M2.h,S=6").touch()
            (box / "new/3.unlisted").touch()
            asked = []

            class Mc:
                def in_trash(self, folder):
                    return folder.startswith("Trash")

                def messages(self, user, guid, uids, hidden):
                    asked.append(uids)
                    return [{"uid": u, "mailbox": "INBOX", "sender": "s", "subject": f"n{u}", "received": 1, "saved": 1, "size": u} for u in uids]
            self.assertEqual(index.scan_user(store, Mc(), "a@b", f"{d}/home", 100), (2, 0))
            self.assertEqual(index.scan_user(store, Mc(), "a@b", f"{d}/home", 200), (0, 0))
            self.assertEqual(asked, [[1, 2]])
            (box / "cur/1.M1.h,S=5:2,S").rename(box / "cur/1.M1.h,S=5:2,RS")
            (box / "new/2.M2.h,S=6").unlink()
            self.assertEqual(index.scan_user(store, Mc(), "a@b", f"{d}/home", 300), (0, 1))
            self.assertEqual([(r["subject"], r["last_seen"], r["gone"]) for r in store.rows("select * from mail order by uid")], [("n1", 300, None), ("n2", 200, 300)])
            # A folder with another name takes its mail along; one that was thrown away keeps the name it had.
            for name, want in ((".Work.S&APg-ren", "Work/Søren"), (".Trash.S&APg-ren", "Work/Søren")):
                (box / name / "cur").mkdir(parents=True)
                next(box.glob("**/1.M1*")).rename(box / name / "cur/1.M1.h,S=5:2,S")
                index.scan_user(store, Mc(), "a@b", f"{d}/home", 400)
                self.assertEqual(store.rows("select dir, folder from mail where uid = 1 or key like '1.M1%'")[0], {"dir": "Maildir/" + name, "folder": want})

    def test_links_are_not_followed(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(f"{d}/home/Maildir/cur")
            os.symlink("/etc", f"{d}/home/Maildir/.Etc")
            os.symlink("/etc", f"{d}/home/Expunged")
            self.assertEqual(list(index.folders(f"{d}/home")), [("Maildir", 0)])


class Copies(unittest.TestCase):
    def state(self, data, **more):
        with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))
            f.flush()
            return jobs.state({"id": "j", "name": "n", "description": "", "place": "Second copy", "file": f.name, "max_age_hours": 48, **more})

    def test_result_of_a_copy(self):
        now = time.time()
        s = self.state({"last_success": now - 7200, "seconds": 95, "next": now + 60, "checked": now - 9, "sample": "24/25", "size_bytes": 5, "free_bytes": 6, "secret": "x"})
        self.assertEqual((s["state"], s["seconds"], s["next"]), ("ok", 95, int(now + 60)))
        self.assertAlmostEqual(s["last"], now - 7200, delta=2)
        self.assertEqual({k: v for k, v in s["facts"].items() if k != "checked"}, {"same": 24, "compared": 25, "size_bytes": 5, "free_bytes": 6})
        self.assertNotIn("secret", json.dumps(s))

    def test_silence_becomes_overdue(self):
        self.assertEqual(self.state({"last_success": time.time() - 49 * 3600})["state"], "late")

    def test_problems_and_nonsense(self):
        s = self.state({"last_success": time.time(), "problem": "disk\nfull " + "x" * 999})
        self.assertEqual((s["state"], len(s["problem"])), ("failed", 200))
        self.assertTrue(s["problem"].startswith("disk full"))
        for bad in ("", "[]", "7", "{", '{"last_success": "x"}', '{"last_success": NaN}', '{"last_success": true}', '{"last_success": -1}', '{"sample": "1/x", "size_bytes": [1]}'):
            s = self.state(bad)
            self.assertEqual((s["state"], s["last"], s["facts"]), ("unknown", None, {}), bad)
        self.assertEqual(jobs.state({"id": "j", "name": "n", "description": "", "place": "", "file": "/no/where", "max_age_hours": 1})["problem"], "no answer")


class Size(unittest.TestCase):
    def test_measured_now_and_then(self):
        with tempfile.TemporaryDirectory() as d:
            b, asked = Backup(None, Store(f"{d}/db")), []
            b.restic = lambda *a, **k: asked.append(a) or b'{"total_size": 123}'
            b.measure()
            b.measure()
            self.assertEqual((len(asked), b.store.get("size")["bytes"]), (1, 123))
            b.store.set("size", {"time": 1, "bytes": 5})
            b.restic = lambda *a, **k: b"{}"
            with self.assertRaises(KeyError):
                b.measure()
            self.assertEqual(b.store.get("size")["bytes"], 5)


class Small(unittest.TestCase):
    def test_folder_names_on_disk(self):
        for name, there in (("Projects/Harbour", ".Projects.Harbour"), ("Løn & gebyr/2026", ".L&APg-n &- gebyr.2026"), ("废件箱", ".&Xp9O9nux-"), ("Smile 😀", ".Smile &2D3eAA-"), ("v1.2/a", ".v1\\2e2.a")):
            self.assertEqual(folder_name(there), name)
        self.assertIsNone(folder_name(".&!!!-"))
        for there, name in (("L&APg-n", "Løn"), ("v1\\2e2/a", "v1.2/a"), ("Fun &- games", "Fun & games"), ("&!!!-", "&!!!-"), ("INBOX", "INBOX"), ("", "INBOX")):
            self.assertEqual(hidden_name(".EXPUNGED/" + there), name)
        self.assertEqual(folder_name(".L&-APg-n.a", hidden=True), "Løn/a")

    def test_names_of_trash(self):
        with tempfile.NamedTemporaryFile("w", suffix=".conf") as f:
            f.write('namespace inbox {\n  mailbox "Papierkorb" {\n    auto = no\n    special_use = \\Trash\n  }\n  mailbox "Sent" {\n    special_use = \\Sent\n  }\n  mailbox Koš {\n    special_use = \\Trash\n  }\n}\n')
            f.flush()
            self.assertEqual(trash_names(f.name), {"Trash", "Papierkorb", "Koš"})
        self.assertEqual(trash_names("/nowhere"), {"Trash"})

    def test_notices(self):
        config = types.SimpleNamespace(language="da", timezone="Europe/Copenhagen", hostname="mail.example.org")
        for lang, texts in notices.TEXTS.items():
            config.language = lang
            for kind in ("restored", "ask", "opened", "restored_admin", "own", "done"):
                m = email.message_from_bytes(notices.message(config, "a@one.example", kind, "bo<b>{x}", n=3, reason='<img src=x> "why"', box="a@one.example",
                                                               mails=[{"subject": "<img src=x>{n} \udcff", "sender": "<b>x", "received": 1797969600, "saved": 1797969600, "placed": "<b>Løn"}] * 501), policy=email.policy.default)
                page, plain = m.get_body(("html",)).get_content(), m.get_body(("plain",)).get_content()
                self.assertNotIn("<img src=x>", page)
                self.assertNotIn("<b>", page)
                self.assertEqual("bo<b>{x}" in plain, kind != "own")
                self.assertEqual((plain.count("<b>Løn"), page.count("&lt;b&gt;Løn")), (500, 500))
                self.assertIn(texts["more"].format(n=1), plain)
                self.assertEqual(page.count("<img"), 1)
                self.assertIn("https://mail.example.org/recover/", plain)
                self.assertEqual([p.get_content_type() for p in m.walk()], ["multipart/alternative", "text/plain", "multipart/related", "text/html", "image/png"])
                self.assertIn(list(m.walk())[4]["Content-ID"][1:-1], page)
            self.assertEqual(texts.keys(), notices.TEXTS["en"].keys())
        for chosen, there in ((None, "Recover <noreply@mail.example.org>"), ({"address": "post@one.example", "name": ""}, "Recover <post@one.example>"), ({"address": "", "name": "Løn"}, "Løn <noreply@mail.example.org>")):
            raw = notices.message(config, "a@one.example", "own", "bo", n=1, chosen=chosen)
            self.assertEqual(str(email.message_from_bytes(raw, policy=email.policy.default)["From"]), there)
        self.assertEqual(notices.when("da", "Europe/Copenhagen", 1797969600), "22. december 2026 kl. 21.00 CET")
        self.assertEqual(notices.when("en", "no/where", 1797969600), "22 December 2026, 20:00 UTC")

    def test_sogo_button_fits_in_nginx(self):
        """nginx ends the text at a quote, replaces $names, treats backslashes itself and allows at most 4096 bytes."""
        conf = (ROOT / "mailcow/site.recover.custom").read_text()
        script = conf.split("location = /_recover_sogo_link", 1)[1].split("return 200 '", 1)[1].rsplit("';\n}", 1)[0]
        self.assertFalse(set("'$\\") & set(script))
        self.assertLess(len(script.encode()), 4000)
        self.assertTrue(script.isascii())

    def test_headers_as_text(self):
        self.assertEqual(mailcow.text("=?utf-8?B?w4bDmMOF?=\r\n x\x00\x1b[31m"), "ÆØÅ x [31m")
        self.assertEqual(mailcow.text("=?broken?Q?x?="), "=?broken?Q?x?=")
        self.assertEqual(mailcow.sender('"Ann, B." <a@b.example>'), "Ann, B. <a@b.example>")
        self.assertEqual(mailcow.sender("<a@b.example>"), "a@b.example")

    def test_times_from_systemd(self):
        for v, t in (("@1700000000", 1700000000), ("Tue 2023-11-14 22:13:20 UTC", 1700000000), ("@0", None), ("", None), ("n/a", None), (None, None)):
            self.assertEqual(jobs.stamp(v), t)

    def test_mailbox_names(self):
        for bad in ("-u@x.example", "a b@x.example", "*", "a@b/../c", "../a@b", "a@b@c", "a\n@b"):
            ok = mailcow.USER.fullmatch(bad)
            self.assertIsNone(ok, bad)

    def test_env_is_not_executed(self):
        with tempfile.NamedTemporaryFile("w") as f:
            f.write("A=$(touch /tmp/x)\nexport B='two words'\n#C=1\nD=\"q\"\n")
            f.flush()
            self.assertEqual(read_env(f.name), {"A": "$(touch /tmp/x)", "B": "two words", "D": "q"})

    def test_jobs_file(self):
        self.assertEqual([j["id"] for j in load_jobs(ROOT / "jobs.example.json")], ["job0", "job1", "job2", "index", "clean"])
        for bad in ({"name": "x", "unit": "--now"}, {"name": "x", "unit": "a b.service"}, {"name": "x", "url": "file:///etc/passwd"}):
            with tempfile.NamedTemporaryFile("w") as f:
                json.dump([bad], f)
                f.flush()
                with self.assertRaises(ValueError):
                    load_jobs(f.name)


if __name__ == "__main__":
    unittest.main()
