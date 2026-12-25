<img src="docs/logo.svg" alt="" width="96">

# mailcow-recover

**Backup and restore for [mailcow](https://mailcow.email): from one deleted email to the whole server.**

Users find and restore their own deleted emails on a page next to webmail. Every hour, an encrypted backup saves everything that is needed to
rebuild the server somewhere else.

![A user picks deleted emails to restore](docs/images/user-recent.webp)

## What it is for

**Somebody deleted the wrong email.** They emptied the Trash, and now they need the booking that was in it. Instead of asking the administrator, they
open Recover, search, tick and restore. It takes a minute, and nobody else has to look at their mail.

**The server is gone.** A disk died, an update went wrong, or somebody broke in. You rebuild it from the backup by following a
[step-by-step guide](docs/backup.md#rebuild-the-server), with mail, mailboxes, passwords and settings as they were at most about an hour before.

## What is in it

| | |
|---|---|
| **Recover**, the web app | Users restore their own mail. Domain admins help without seeing it. Administrators see how the backups are doing |
| **Backup scripts**, in [`backup/`](backup) | Hourly encrypted backups with [restic](https://restic.net), weekly checks, and a second copy on another computer if you want one |

They are made for each other, but installed separately, and each works without the other. If you already back up with restic, Recover can
[use that backup](docs/install.md#connect-a-backup).

## How it works

```mermaid
flowchart LR
  D[Email deleted for good] --> K["Kept, hidden, on the server<br>up to 30 days"]
  K -- "right away" --> M[Back in its folder]
  S[(Mail server)] -- "every hour" --> B[(Encrypted backup<br>somewhere else)]
  B -- "a minute or more" --> M
  B -- "after a disaster" --> N[A new server]
```

1. **Deleted mail stays on the server for a while**, out of sight. From there it is restored right away.
2. **Older mail comes from the backup.** Recover has an index of senders, subjects and dates, so searching is fast, and only the chosen emails are fetched.
3. **Each backup stores only what changed**, so it takes little time and room. It includes the database, the DKIM keys and the key mailcow encrypts mail with.
4. **Every week the backup is checked**, and random emails from it are compared with the server.

## Who gets what

### Users

[![Mail from the backups](docs/images/user-older.webp)](docs/using.md#mailbox-users)

- Find deleted mail by sender, subject or folder, and read the beginning to be sure.
- Restore one email or a whole group. It goes back to the folder it came from, and nothing in the mailbox is overwritten.
- Get an email afterwards that says what came back, and where it is.

### Domain admins

[![A domain admin sees numbers only](docs/images/domain-admin.webp)](docs/using.md#domain-admins)

- See emails, storage and deleted mail for each mailbox, as numbers.
- Restore for a user by period and kind of folder, without seeing senders, subjects or contents. Unless the administrator decides otherwise, the user
  approves first.

### Administrators

[![The backups, from the server to the second copy](docs/images/admin-backups.webp)](docs/using.md#administrators)

- See every backup job, its last result and its next run, and how much mail would be lost if the server died now.
- Get an email when a backup fails or stays away.
- Decide how long deleted mail is kept, and how much of it.
- See in the log who restored what.

Recover works on phones, in light and dark, and in English, Danish and German. **[See every page in depth](docs/using.md)**.

The pictures show mailcow's default theme and invented people.

## Quick start

You need mailcow on a Linux host with systemd, Python 3.11 or newer, and root access. The backup scripts also need restic 0.17 or newer, and a place for the
backups, such as S3-compatible storage.

```sh
git clone https://github.com/b4zz/mailcow-recover.git /opt/mailcow-recover
```

**1. Set up the backup**

```sh
cd /opt/mailcow-recover/backup
./install.sh                    # creates the settings
vi /etc/mailcow-backup/env      # where the backups go
./install.sh                    # starts it
```

Keep the password in `/etc/mailcow-backup/password` somewhere outside the server too. Without it, nobody can open the backups.

**2. Install Recover**

```sh
cd /opt/mailcow-recover
./install.sh
```

**3. [Connect the two](docs/backup.md#5-connect-it-to-recover)**, so that Recover can restore from the backups.

Then open `https://<your mailcow hostname>/recover/`, or choose **Recover** in mailcow's Apps menu or in webmail. It shows mail that is deleted from now on.

To look around first, run `python3 tests/demo.py` on your own computer. It needs no mail server.

## Privacy and safety

- **Users see only their own mail.** An administrator can open somebody's list, but has to give a reason, which is logged and emailed to that user.
- **Restoring only adds mail.** It never removes or overwrites any, and Recover cannot change the backups.
- **Backups are encrypted before they leave the server.** The storage provider cannot read them.
- **mailcow's own files are not changed.** Recover uses mailcow's extension points, and `./uninstall.sh` takes it out again.

[SECURITY.md](SECURITY.md) has the details, and what you have to trust.

## Documentation

| | |
|---|---|
| [Using Recover](docs/using.md) | Every page and email in depth, with pictures |
| [Backup and rebuilding](docs/backup.md) | Setting up the backup, a second copy, restoring, rebuilding the server, rehearsing it |
| [Installing and maintaining](docs/install.md) | Requirements, settings, updates, what changes in mailcow, troubleshooting |
| [How it works](docs/how-it-works.md) | The parts, the search index, the clean-up, development |

## Licence

[MIT](LICENSE). The font Figtree is under the [SIL Open Font License](web/static/figtree-LICENSE.txt).
Not affiliated with mailcow or restic.
