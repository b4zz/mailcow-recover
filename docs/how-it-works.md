# How it works

[Overview](../README.md) · [Backup](backup.md) · [Using Recover](using.md) · [Installing and maintaining](install.md) · **How it works**

- [The parts](#the-parts)
- [Signing in](#signing-in)
- [Where deleted mail goes](#where-deleted-mail-goes)
- [The clean-up](#the-clean-up)
- [The search index](#the-search-index)
- [Restoring](#restoring)
- [Files](#files)
- [Development](#development)

## The parts

```mermaid
flowchart LR
  B[Browser] --> N["mailcow's nginx"]
  N -- "who is this?" --> P["auth.php in<br>mailcow's PHP"]
  N -- "signed ticket" --> W["Web container<br>no network, no keys, no mail"]
  W -- "order + ticket,<br>unix socket" --> R["Restore service<br>on the host"]
  R -- doveadm --> D["Dovecot:<br>deleted mail still kept"]
  R -- "restic, reading only" --> S[(Backups)]
  R --- I[("Index, log, settings")]
```

| | Runs | Job |
|---|---|---|
| `mailcow-recover-web` | container | The pages. Passes orders on, decides nothing |
| `recover.service` | always, on the host | Checks who may do what, and does it |
| `recover-index.timer` | every 10 minutes | Notes new, moved and deleted mail, and which backups exist |
| `recover-clean.timer` | every hour | Removes deleted mail that is past its limits |
| `recover-watch.timer` | every 10 minutes | Emails the administrator when a backup job fails, or stays away |

The service is on the host because it needs Docker, the mail volume and restic. It runs in a systemd sandbox and opens no port. The rules it enforces are in
[SECURITY.md](../SECURITY.md).

## Signing in

There is no login of its own. For every request, nginx asks `auth.php` in mailcow's php-fpm who is signed in. The answer is a ticket: name, role and domains, signed,
good for one minute and for that one order. The restore service checks the signature and the role again before it does anything.

## Where deleted mail goes

Dovecot's `lazy_expunge` moves mail to a hidden folder, `.EXPUNGED/<its old folder>`, at the moment it would be erased. It works for everything that deletes mail:
webmail, phones, mail programs and POP3. Mail that is only moved, to the Trash for example, is not copied. The hidden folders are not listed, and do not
count towards quotas.

mailcow loads this plugin in most places but not for IMAP, where people actually delete mail. Recover adds that.

## The clean-up

Every hour, for each mailbox:

1. Nothing younger than **always at least** (2 days) is touched.
2. Is the disk almost full? Then all the rest goes.
3. With a backup connected: if the last one is too old, nothing goes. Otherwise only mail that was deleted before the last backup can go.
4. Of that, mail past its time goes: 30 days, or 7 for large emails.
5. Is the user still over the limit? Then the mail that was deleted first goes, until they are not.

The pages use the same rules, so "kept for 12 more days" is what will happen, unless more mail is deleted or the settings change.

## The search index

Searching months of backups directly would mean opening each of them. Instead, `data/recover.db` remembers sender, subject, dates, size and folder of every email on
the server, and between which moments it was there. When an email disappears, the index knows which backups must have it.

Only new mail is opened, and only its headers; all other mail is recognised by its file name. An entry is forgotten when no backup is old enough to have the
email, and all entries of a mailbox go when the mailbox is deleted.

## Restoring

**Recently deleted mail** is moved out of the hidden place by Dovecot. If it is deleted again, its time starts over.

**Mail from a backup** is fetched with restic, only the chosen files, from the newest backup that has them, and with two older ones as a fallback. The files are still
encrypted with mailcow's key; Dovecot takes them in and keeps the dates. One restic runs at a time, as it can use a lot of memory.

**The folder** is the one the email was in. For mail that was deleted from the Trash, the index is asked where the same email was before.

**Afterwards** come the log and the emails. If an email cannot be delivered, the restore still counts, and the page says that nobody was told.

## Files

| | |
|---|---|
| `.env`, `jobs.json` | Your settings |
| `secrets/ticket_key` | Signs the tickets. Made by `install.sh` |
| `data/recover.db` | Index, log, limits, requests and languages. Readable by root only |
| `data/restic-cache`, `data/work` | Can be rebuilt; no need to back them up |
| `run/` | The sockets |
| `web/`, `service/`, `mailcow/`, `systemd/` | The program |
| `backup/` | The [backup](backup.md), a part of its own: nothing in it uses the app, and the app only reads what it makes |

## Development

```sh
python3 tests/demo.py                     # the real pages and rules with invented people, at http://127.0.0.1:8026/as/user
python3 -m unittest discover -s tests     # rules, access, parsing; needs nothing but Python
```

The demo also has `/as/domainadmin`, `/as/admin`, and `/as/archive` and `/as/mixed` for long lists. The pictures in these guides come from it.

GitHub runs the tests for every change on `main` and every pull request, together with Gitleaks (secrets), Semgrep (PHP, Python, JavaScript) and
Bandit (Python). CodeQL starts when the repository is public. All of it is in `.github/`.

`tests/live/check.py` goes through everything on a real mailcow: signing in, deleting over IMAP, restoring from the server and from restic. It deletes mail, so
only run it on a throwaway installation.

Neither the pages nor the service use any library: plain JavaScript, and Python's standard library.
