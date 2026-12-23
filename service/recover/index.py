"""The search index: who wrote which mail and when, so that mail that is gone can be found in the backups without opening
them. Only new mail is opened; the rest is recognised by its file name."""
import os
import re
import sys
import time

from . import rules
from .mailcow import MailError, folder_name, hidden_name

DAY = 86400
BATCH = 1000


def folders(home):
    """(path below home, hidden) of every folder with mail."""
    for top, hidden in (("Maildir", 0), ("Expunged", 1)):
        base = f"{home}/{top}"
        if not os.path.isdir(base) or os.path.islink(base):
            continue
        yield top, hidden
        for e in os.scandir(base):
            if e.name.startswith(".") and e.is_dir(follow_symlinks=False) and os.path.exists(f"{e.path}/cur"):
                yield f"{top}/{e.name}", hidden


def uidlist(path):
    """(folder id, {file name without flags: uid}) from dovecot-uidlist."""
    uids, guid = {}, None
    try:
        with open(f"{path}/dovecot-uidlist", encoding="utf-8", errors="surrogateescape") as f:
            head = f.readline()
            m = re.search(r" G([0-9a-f]{32})\b", head)
            guid = m and m[1]
            for line in f:
                left, _, name = line.rstrip("\n").partition(" :")
                if name:
                    uids[name.split(":")[0]] = int(left.split(" ")[0])
    except (FileNotFoundError, ValueError):
        pass
    return guid, uids


def present(path):
    out = set()
    for sub in ("cur", "new"):
        try:
            out.update(e.name.split(":")[0] for e in os.scandir(f"{path}/{sub}") if not e.name.startswith("."))
        except FileNotFoundError:
            pass
    return out


def scan_user(store, mc, user, home, now):
    known = {r["key"]: r for r in store.rows("select key, dir, uid, gone from mail where user = ?", user)}
    seen, new, moved = set(), {}, []
    for rel, hidden in folders(home):
        guid, uids = uidlist(f"{home}/{rel}")
        for key in present(f"{home}/{rel}"):
            seen.add(key)
            if key in known:
                if known[key]["dir"] != rel:
                    name = "INBOX" if "/" not in rel else folder_name(rel.split("/", 1)[1], hidden)
                    # A folder that was thrown away whole: its old name is where the mail belongs.
                    moved.append((rel, hidden, uids.get(key), None if name and mc.in_trash(name) else name, user, key))
            elif guid and key in uids and _utf8(key):       # not in the list yet: the next run gets it
                new.setdefault((rel, hidden, guid), {})[uids[key]] = key
    added = 0
    for (rel, hidden, guid), todo in new.items():
        order = sorted(todo)
        for i in range(0, len(order), BATCH):
            rows = mc.messages(user, guid, order[i:i + BATCH], hidden)
            with store.open() as db:
                db.executemany("insert or replace into mail values(?,?,?,?,?,?,?,?,?,?,?,?,?,null,null)", [
                    (user, todo[m["uid"]], rel, hidden_name(m["mailbox"]) if hidden else m["mailbox"], m["uid"], m["sender"], m["subject"],
                     m["received"], m["saved"], m["size"], hidden, now, now) for m in rows if m["uid"] in todo])
            added += len(rows)
    gone = [(now, user, k) for k, r in known.items() if k not in seen and r["gone"] is None]
    back = [(user, k) for k, r in known.items() if k in seen and r["gone"] is not None]
    with store.open() as db:
        db.executemany("update mail set dir = ?, hidden = ?, uid = ?, folder = coalesce(?, folder) where user = ? and key = ?", moved)
        db.executemany("update mail set gone = ? where user = ? and key = ?", gone)
        db.executemany("update mail set gone = null, restored = null where user = ? and key = ?", back)
        db.execute("update mail set last_seen = ? where user = ? and gone is null", (now, user))
    return added, len(gone)


def _utf8(s):
    try:
        s.encode()
        return True
    except UnicodeEncodeError:
        return False


def kept_stats(store, mc, user, now=None):
    """What the overview shows about deleted mail: numbers only."""
    now = time.time() if now is None else now
    mails = mc.deleted(user, headers=False)
    due = rules.leaves(mails, store.settings())
    store.run("insert or replace into stats values(?, ?, ?, ?, ?)", user, len(mails), sum(m["size"] for m in mails),
              sum(t <= now + 7 * DAY for t in due), int(now))


def purge(store):
    """Forgets mail that no backup has any more, and mail of mailboxes that are gone from the index's own time."""
    snaps = store.rows("select min(time) t from snapshots")[0]["t"]
    with store.open() as db:
        # Without backups there is nothing to find once it is gone. While the same mail is still kept somewhere, the entry
        # stays: it knows the folder from before the Trash.
        db.execute("delete from mail as m where gone is not null and last_seen < ? and not exists (select 1 from mail o indexed by mail_same where o.user = m.user "
                   "and o.size = m.size and o.received = m.received and o.subject is m.subject and o.sender is m.sender and o.gone is null)",
                   (snaps if snaps is not None else 1 << 62,))
        db.execute("delete from activity where time < ?", (time.time() - 400 * DAY,))
        db.execute("delete from grants where until < ?", (time.time(),))
        db.execute("update requests set state = 'expired' where state = 'waiting' and created < ?", (time.time() - 14 * DAY,))


def run(config, store, mc, backup):
    problems, added, gone, boxes = [], 0, 0, mc.mailboxes()
    if config.has_backup:
        try:
            backup.refresh()
        except Exception as e:
            problems.append(f"backups: {e}")
    if not boxes:
        if store.rows("select 1 from mail limit 1"):
            raise MailError("mailcow lists no mailboxes; nothing is changed")
        print("no mailboxes yet")
    root = config.volume("vmail-vol-1")
    for user in sorted(boxes):
        try:
            a, g = scan_user(store, mc, user, f"{root}/{mc.home(user)}", int(time.time()))
            added, gone = added + a, gone + g
            kept_stats(store, mc, user)
        except (MailError, OSError, ValueError) as e:
            problems.append(f"{user}: {e}")
    with store.open() as db:
        marks = ",".join("?" * len(boxes))
        db.execute(f"delete from stats where user not in ({marks})", sorted(boxes))
        # A deleted mailbox's senders and subjects go as well; a new mailbox with the same name must not see them.
        db.execute(f"delete from mail where user not in ({marks})", sorted(boxes))
        # The same when both happened since the last run.
        db.executemany("delete from mail where user = ? and last_seen < ?", [(u, b["created"]) for u, b in boxes.items()])
        db.execute(f"delete from languages where role = 'user' and name not in ({marks})", sorted(boxes))
        db.execute(f"delete from requests where mailbox not in ({marks})", sorted(boxes))
    if not config.has_backup or not any(p.startswith("backups:") for p in problems):
        purge(store)
    if config.has_backup:
        try:
            backup.measure()
        except Exception as e:      # only a number on a page; the next run tries again
            print(f"size of the backup: {e}", file=sys.stderr)
    store.set("index", {"time": int(time.time()), "added": added, "gone": gone})
    print(f"index: {added} new, {gone} gone, {len(boxes)} mailboxes")
    for p in problems:
        print(p, file=sys.stderr)
    return 1 if problems else 0
