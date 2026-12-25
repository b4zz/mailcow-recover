# Installing and maintaining

[Overview](../README.md) · [Backup](backup.md) · [Using Recover](using.md) · **Installing and maintaining** · [How it works](how-it-works.md)

This page is about the app. The backup has [its own guide](backup.md).

- [Requirements](#requirements)
- [Install](#install)
- [Tell your users](#tell-your-users)
- [Settings](#settings)
- [Connect a backup](#connect-a-backup)
- [Show your own jobs](#show-your-own-jobs)
- [Update and uninstall](#update-and-uninstall)
- [What it changes in mailcow](#what-it-changes-in-mailcow)
- [When something is wrong](#when-something-is-wrong)

## Requirements

- mailcow-dockerized on a Linux host with systemd, and Docker with the compose plugin
- Python 3.11 or newer on the host, and root access
- For restoring from backups: restic 0.17 or newer on the host, and a repository that contains mailcow's mail volume

Tested with a current mailcow on Debian 13 (Python 3.13, restic 0.18).

## Install

```sh
git clone https://github.com/b4zz/mailcow-recover.git /opt/mailcow-recover
cd /opt/mailcow-recover
./install.sh
```

The first time, mailcow's web pages and webmail are away for some seconds. Mail is not. The search index is then built in the background; with large
mailboxes that takes a while. Only mail that is deleted from now on is kept.

`install.sh` creates `.env` if there is none, and can be run again at any time. New settings are checked before they are used, and put back if Dovecot,
nginx or Docker Compose does not accept them.

## Tell your users

"Deleted" no longer means gone at once: deleted mail stays on the server for up to 30 days, and in the backups for as long as you keep those. Tell your
users, and that they can now get it back themselves. Depending on where you are, your privacy notice has to say so too.

## Settings

Most are on the [Settings page](using.md#settings). These are in `.env`; run `./install.sh` after a change:

| | |
|---|---|
| `MAILCOW_DIR` | Where mailcow is. Default `/opt/mailcow-dockerized` |
| `LANGUAGE` | `en`, `da` or `de`, for people without a choice of their own |
| `TIMEZONE` | For the times in emails, such as `Europe/Berlin`. Empty: mailcow's |
| `RESTIC_ENV_FILE`, `RESTIC_PASSWORD_FILE` | The backup, see below |
| `RESTIC_HOST`, `RESTIC_TAG` | Only use backups with this host name or tag |
| `BACKUP_MAIL_ROOT` | Only if the mail volume has another path in the backups than on the server |
| `BACKUP_NAME` | What the pages call the backup |

## Connect a backup

The backup from this project is connected as in [its guide](backup.md#5-connect-it-to-recover). Any other restic repository with mailcow's mail volume works too:

1. `RESTIC_ENV_FILE`: a file with `RESTIC_REPOSITORY=…` and the storage keys, one per line. It is read, not run, so it cannot contain commands.
2. `RESTIC_PASSWORD_FILE`: a file with the repository's password.
3. Run `./install.sh`.

An email can be found in the backups if Recover's index saw it before it was deleted. If mailcow encrypts your mail, which it does by default, back up the
volume **`crypt-vol-1`** too.

From then on, the clean-up of deleted mail waits when the last backup is older than 6 hours. If you back up less often than that, raise **Pause the
clean-up when the backup is older than**, and set **Always at least** to more than the time between two backups.

## Show your own jobs

Copy `jobs.example.json` to `jobs.json`. A job is one of two kinds:

| | |
|---|---|
| `unit`, and `timer` | A systemd service on this server. It is shown, and can be started from the page |
| `file` or `url` | A small JSON file or page that tells how a job somewhere else went. Together with `unit`, it only says why a run failed |

`place` puts a job in the drawing: the one whose `place` is the same as `BACKUP_NAME` fills the backup, every other `place` is a further copy after it. After
`max_age_hours` without a success, the job is overdue.

Recover can email you when one of these fails or is overdue: choose a mailbox under **Settings → Emails when a backup fails**.

A report from elsewhere looks like this. Times are in seconds since 1970, and all but the first may be left out:

```json
{"last_success": 1767225600, "seconds": 95, "next": 1767312000, "checked": 1767225700, "sample": "25/25",
 "size_bytes": 22000000000, "free_bytes": 410000000000, "problem": ""}
```

## Update and uninstall

`./update.sh --check` says whether there is something new, `./update.sh` installs it. `.env`, `jobs.json`, `secrets/` and `data/` are never touched. After an
update of mailcow nothing has to be done.

`./uninstall.sh` takes Recover out of mailcow and leaves its folder. Deleted mail that was still kept stays in the folder `Expunged` of each mailbox, and nothing
cleans it up any more.

**Back up** `data/recover.db` (settings, log and index). The [backup](backup.md) does; with a backup of your own, use `sqlite3 .backup`, as the file is in use. It holds
senders and subjects, so protect it like mail.

## What it changes in mailcow

Only mailcow's own extension points:

| | |
|---|---|
| `data/conf/dovecot/extra.conf` | Keeps deleted mail (`lazy_expunge`). Left alone if you already use it with `.EXPUNGED/` |
| `data/conf/nginx/site.recover.custom` | The address `/recover/`, and the button in SOGo: mailcow's `theme.js` is served unchanged, with a short script after it |
| `data/web/inc/vars.local.inc.php` | The entry in the Apps menu |
| `docker-compose.override.yml` | Mounts for the sign-in helper and the socket, merged with what is there |

Outside mailcow: this folder, the systemd units `recover*` and the container `mailcow-recover-web`.

## When something is wrong

| | |
|---|---|
| **The button is missing in webmail** | Reload the page. If it stays away, restart SOGo: it remembers the old address of its script until then |
| **An email is not in the list** | Was it deleted before Recover was installed? Is it still in the Trash? In the backups, it may take ten minutes to appear |
| **"The backups need attention"** | See the job's line on the page, then `journalctl -u <the unit>` |
| **Deleted mail is not cleaned up** | The last backup is too old. `journalctl -u recover-clean` says so |
| **"Older, from backup" is missing** | `RESTIC_ENV_FILE` is empty, or `install.sh` was not run after the change |
| **Restoring from a backup fails** | `journalctl -u recover`. Often the storage key, or a download limit at the provider |
| **An admin gets no emails** | They have not chosen a mailbox at the bottom of the Mailboxes page |

`service/recover-service clean --dry-run`, run as root, tells what the next clean-up would remove.
