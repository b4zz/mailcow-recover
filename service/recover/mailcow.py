"""Everything Recover asks of mailcow: doveadm in the Dovecot container, and a few fixed questions to the database.
Commands are argument lists, never shell text, and mailboxes and messages are named by ids that Dovecot gave us."""
import base64
import email.header
import json
import os
import re
import subprocess

WAITING = "recover-"       # folders in there, for the moment that mail from a backup is on its way to its folder
NS = ".EXPUNGED/"           # the hidden place from mailcow/dovecot-extra.conf
USER = re.compile(r"(?!-)[^\s@/\\\x00-\x1f]{1,200}@[a-z0-9.-]{1,250}")
STANDARD = {"INBOX": "inbox", "Sent": "sent", "Trash": "trash", "Junk": "junk", "Drafts": "drafts", "Archive": "archive"}


class MailError(Exception):
    pass


def readable(name):
    """A folder name from Dovecot's own spelling: other letters in IMAP's UTF-7, and some signs as \\2e. None when it is
    not valid."""
    def plain(m):
        return base64.b64decode(m[1].replace(",", "/") + "=" * (-len(m[1]) % 4)).decode("utf-16-be") if m[1] else "&"
    try:
        return re.sub(r"\\([0-9a-fA-F]{2})", lambda m: chr(int(m[1], 16)), re.sub(r"&([^-]*)-", plain, name)) or None
    except ValueError:
        return None


def hidden_name(mailbox):
    """The folder that mail in the hidden place was deleted from. Dovecot names the hidden folder by its own spelling of
    the real one: Løn becomes .EXPUNGED/L&APg-n."""
    name = mailbox[len(NS):]
    return readable(name) or name or "INBOX"


def folder_name(path, hidden=False):
    """The same from the folder's directory, .Projects.Harbour."""
    name = readable(path.removeprefix(".").replace(".", "/"))
    return hidden_name(NS + name) if name and hidden else name


def slots(mails):
    """A plain folder name for each folder that these mails go to."""
    return {to: f"r{i}" for i, to in enumerate(sorted({m["to"] for m in mails}))}


def trash_names(path):
    """Every folder that mailcow counts as Trash, in all languages."""
    try:
        with open(path, encoding="utf-8") as f:
            return {"Trash"} | set(re.findall(r'mailbox "?([^"{\n]+?)"?\s*\{[^}]*special_use\s*=\s*\\Trash', f.read()))
    except OSError:
        return {"Trash"}


def text(raw):
    """A header as people read it: decoded, on one line, without control characters."""
    try:
        s = str(email.header.make_header(email.header.decode_header(raw or "")))
    except Exception:
        s = str(raw or "")
    return " ".join("".join(c if c.isprintable() else " " for c in s).split())[:300]


def sender(raw):
    s = text(raw)
    m = re.fullmatch(r'"?(.*?)"?\s*<([^<>]+)>', s)
    return f"{m[1]} <{m[2]}>" if m and m[1] else (m[2] if m else s)


class Mailcow:
    def __init__(self, config):
        self.c = config
        self.trash = trash_names(f"{config.mailcow_dir}/data/conf/dovecot/dovecot.folders.conf")

    def in_trash(self, folder):
        return folder.split("/")[0] in self.trash

    def _run(self, args, ok=(0,), data=None, timeout=300, env=None):
        kw = {"input": data} if data is not None else {"stdin": subprocess.DEVNULL}
        try:
            r = subprocess.run(args, capture_output=True, timeout=timeout, env={**os.environ, **(env or {})}, **kw)
        except subprocess.TimeoutExpired:
            raise MailError(f"{args[0]} took too long")
        if r.returncode not in ok:
            raise MailError(f"{' '.join(args[:6])}: {r.stderr.decode(errors='replace').strip()[-300:]}")
        return r.stdout

    def doveadm(self, user, command, *args, fmt=None, ok=(0,), data=None):
        if user is not None and not USER.fullmatch(user):
            raise MailError("not a mailbox name")
        return self._run(["docker", "exec", *(["-i"] if data is not None else []), self.c.container("dovecot-mailcow"), "doveadm",
                          *(["-f", fmt] if fmt else []), *command.split(), *(["-u", user] if user else []), *args], ok, data)

    def sql(self, query):
        """Fixed queries only: nothing from a request is ever put into one."""
        out = self._run(["docker", "exec", "-i", "-e", "MYSQL_PWD", self.c.container("mysql-mailcow"), "mariadb",
                         f"-u{self.c.db['DBUSER']}", self.c.db["DBNAME"], "-N", "-B"], data=query.encode(), timeout=60,
                        env={"MYSQL_PWD": self.c.db["DBPASS"]}).decode(errors="replace")
        return [line.split("\t") for line in out.split("\n") if line]

    def mailboxes(self):
        return {u.lower(): {"user": u.lower(), "name": text(n.replace("\\\\", "\\")), "domain": d.lower(), "quota": int(q), "bytes": int(b), "messages": int(m), "created": int(float(t))}
                for u, n, d, q, b, m, t in self.sql(
                    "select m.username, m.name, m.domain, m.quota, coalesce(q.bytes, 0), coalesce(q.messages, 0), coalesce(unix_timestamp(m.created), 0) from mailbox m "
                    "left join quota2 q on q.username = m.username where m.kind not in ('location', 'thing', 'group')")
                if USER.fullmatch(u.lower())}

    def domains(self):
        """The active mail domains; only these may stand as the sender of notices."""
        return sorted(d.lower() for d, in self.sql("select domain from domain where active = 1"))

    def webmail_languages(self):
        """{mailbox: "da"} for everyone who has a language in SOGo. Without SOGo nobody has."""
        codes = {"danish": "da", "german": "de", "english": "en"}
        try:
            rows = self.sql("select c_uid, json_unquote(json_extract(c_defaults, '$.SOGoLanguage')) from sogo_user_profile where json_valid(c_defaults)")
        except (MailError, OSError):
            return {}
        return {r[0].lower(): codes[r[1].lower()] for r in rows if len(r) == 2 and r[1].lower() in codes}

    def managers(self):
        """{(role, name): the domains they manage, or None for all}. They have no email address in mailcow."""
        out = {}
        for role, name, domain in self.sql(
                "select 'admin', username, '*' from admin where superadmin = 1 and active = 1 union all select 'domainadmin', a.username, d.domain from admin a "
                "join domain_admins d on d.username = a.username and d.active = 1 where a.active = 1"):
            if role == "admin":
                out[role, name.lower()] = None
            else:
                out.setdefault((role, name.lower()), set()).add(domain.lower())
        return out

    def home(self, user):
        """The user's folder on the host, or None. Follows mailcow's own answer, so moved mail folders work."""
        if not USER.fullmatch(user):
            raise MailError("not a mailbox name")
        path = self.doveadm(None, "user", "-f", "home", user).decode().strip()
        rel = os.path.relpath(path, "/var/vmail")
        if not path.startswith("/var/vmail/") or rel.startswith(".."):
            raise MailError("the mailbox is not under /var/vmail")
        return rel

    def fetch(self, user, fields, query, headers=False):
        fields = fields + (" hdr.from hdr.subject" if headers else "")
        # 68: nothing there yet, such as a mailbox that never deleted anything
        raw = self.doveadm(user, "fetch", fields, *query, fmt="json", ok=(0, 68))
        out = []
        for r in json.loads(raw) if raw.strip() else []:
            m = {"box": r["mailbox-guid"], "mailbox": r["mailbox"], "uid": int(r["uid"]), "size": int(r["size.physical"]),
                 "saved": int(r["date.saved.unixtime"]), "received": int(r["date.received.unixtime"])}
            if headers:
                m.update(sender=sender(r["hdr.from"]), subject=text(r["hdr.subject"]))
            out.append(m)
        return out

    FIELDS = "mailbox mailbox-guid uid size.physical date.saved.unixtime date.received.unixtime"

    def deleted(self, user, headers=True):
        out = self.fetch(user, self.FIELDS, ("mailbox", NS + "*"), headers)
        for m in out:
            m["folder"] = hidden_name(m["mailbox"])
        return [m for m in out if m["mailbox"].startswith(NS) and not m["folder"].startswith(WAITING)]

    def messages(self, user, box, uids, hidden):
        """Headers of some messages in one folder, for the index."""
        scope = ("mailbox", NS + "*") if hidden else ()
        return self.fetch(user, self.FIELDS, (*scope, "mailbox-guid", box, "uid", ",".join(map(str, uids))), True)

    def _by_box(self, mails):
        boxes = {}
        for m in mails:
            boxes.setdefault(m["box"], []).append(m["uid"])
        for box, uids in boxes.items():
            for i in range(0, len(uids), 500):
                yield ("mailbox", NS + "*", "mailbox-guid", box, "uid", ",".join(map(str, uids[i:i + 500])))

    def restore(self, user, mails):
        """Puts each mail in the folder its "to" names. Moved, not copied: when a mail is deleted again later, its time
        starts over. Returns {folder: how many}, and notes in each mail as "placed" where it went."""
        groups, done = {}, {}
        for m in mails:
            groups.setdefault(m["to"], []).append(m)
        for folder, group in groups.items():
            folder = self._put(user, folder, list(self._by_box(group)))
            for m in group:
                m["placed"] = folder
            done[folder] = done.get(folder, 0) + len(group)
        return done

    def _put(self, user, folder, queries):
        """Moves mail to a folder, which is made again when it is gone. Returns the folder it went to."""
        if folder != "INBOX":
            self.doveadm(user, "mailbox create", "-s", "--", folder, ok=range(256))     # fails when it exists, which is fine
        try:
            for query in queries:
                self.doveadm(user, "move", "--", folder, *query)
        except MailError:
            if folder == "INBOX":
                raise
            return self._put(user, "INBOX", queries)        # what was moved already is not there to be moved twice
        return folder

    def remove(self, user, mails):
        for query in self._by_box(mails):
            self.doveadm(user, "expunge", *query)

    def snippet(self, user, mail):
        raw = self.doveadm(user, "fetch", "body.snippet", "mailbox", NS + "*", "mailbox-guid", mail["box"], "uid", str(mail["uid"]), fmt="json", ok=(0, 68))
        rows = json.loads(raw) if raw.strip() else []
        return text_block(rows[0]["body.snippet"]) if rows else ""

    def deliver(self, user, message):
        self.doveadm(user, "save", "-m", "INBOX", data=message)

    # ------------------------------------------------------------ mail files from a backup

    def import_files(self, user, folder, mails, places):
        """Puts the mail of a Maildir made by backup.fetch() in the folders it belongs in, by way of the hidden place. The
        files are still encrypted with mailcow's own key; the received date is kept. places: slots() as it was
        for backup.fetch(). Returns the same as restore()."""
        name = WAITING + os.path.basename(os.path.dirname(folder))
        box, inside, done = self.c.container("dovecot-mailcow"), f"/tmp/{name}", {}
        try:
            self._run(["docker", "cp", "-a", folder, f"{box}:{inside}"])
            self.doveadm(user, "import", f"maildir:{inside}", NS + name, "mailbox", "r*")
            for to, slot in places.items():
                if group := [m for m in mails if m["to"] == to]:
                    to = self._put(user, to, [("mailbox", f"{NS}{name}/{slot}", "all")])
                    for m in group:
                        m["placed"] = to
                    done[to] = done.get(to, 0) + len(group)
            return done
        finally:
            for slot in places.values():        # empty by now, unless something failed: then it is still in the backup
                self.doveadm(user, "expunge", "mailbox", f"{NS}{name}/{slot}", "all", ok=range(256))
                self.doveadm(user, "mailbox delete", f"{NS}{name}/{slot}", ok=range(256))
            self._run(["docker", "exec", box, "rm", "-rf", inside], ok=range(256))

    def snippet_of_file(self, folder):
        """The first lines of a mail from a backup, read by mailcow's Dovecot in a throwaway container without network."""
        image = self._run(["docker", "inspect", "-f", "{{.Image}}", self.c.container("dovecot-mailcow")]).decode().strip()
        with open(f"{folder}/dovecot.conf", "w") as f:
            f.write(READER)
        os.chmod(f"{folder}/dovecot.conf", 0o644)
        raw = self._run(["docker", "run", "--rm", "--network", "none", "--memory", "256m", "--pids-limit", "64", "--security-opt", "no-new-privileges",
                         "--cap-drop", "ALL", *(x for c in ("CHOWN", "DAC_OVERRIDE", "FOWNER", "SETGID", "SETUID") for x in ("--cap-add", c)),
                         "--hostname", "reader", "--add-host", "reader:127.0.0.1", "-v", f"{folder}:/work", "-v", f"{self.c.volume('crypt-vol-1')}:/mail_crypt:ro",
                         "--tmpfs", "/keys:mode=0700", "--entrypoint", "/bin/sh", image, "-c",
                         "cp /mail_crypt/*.pem /keys/ && chown -R vmail /keys && exec su -s /bin/sh vmail -c "
                         "'HOME=/work USER=vmail doveadm -c /work/dovecot.conf -f json fetch body.snippet mailbox r0'"], timeout=60)
        rows = json.loads(raw)
        return text_block(rows[0]["body.snippet"]) if rows else ""


def text_block(raw):
    return "".join(c if c.isprintable() or c == "\n" else " " for c in str(raw or "")).strip()[:1000]


READER = """ssl = no
mail_location = maildir:/work/box
mail_plugins = zlib mail_crypt
default_internal_user = root
default_login_user = root
default_internal_group = root
log_path = /dev/stderr
plugin {
  mail_crypt_global_private_key = </keys/ecprivkey.pem
  mail_crypt_global_public_key = </keys/ecpubkey.pem
  mail_crypt_save_version = 2
}
"""
