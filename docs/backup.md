# Backup and rebuilding

[Overview](../README.md) · **Backup** · [Using Recover](using.md) · [Installing and maintaining](install.md) · [How it works](how-it-works.md)

The scripts in [`backup/`](../backup) save everything that is needed to rebuild the server, and Recover restores older mail from the same backup. They
are installed separately and work without Recover, so the backups keep running even if the app has a problem.

- [In short](#in-short)
- [What it protects against](#what-it-protects-against)
- [What is in it](#what-is-in-it)
- [1. Set it up](#1-set-it-up)
- [2. Keep the keys somewhere else](#2-keep-the-keys-somewhere-else)
- [3. Get told when it stops](#3-get-told-when-it-stops)
- [4. A second copy](#4-a-second-copy)
- [5. Connect it to Recover](#5-connect-it-to-recover)
- [Day to day](#day-to-day)
- [Restore one email without Recover](#restore-one-email-without-recover)
- [Restore a file or folder](#restore-a-file-or-folder)
- [Rebuild the server](#rebuild-the-server)
- [If somebody broke in](#if-somebody-broke-in)
- [Rehearse it](#rehearse-it)
- [Do you have your own backup already?](#do-you-have-your-own-backup-already)

## In short

```mermaid
flowchart LR
  subgraph S[Mail server]
    M[(Mail and its key)] --> K[mailcow-backup]
    D[(Database, DKIM keys,<br>settings)] --> K
  end
  K -- "every hour, encrypted,<br>only the changes" --> B[(Storage<br>somewhere else)]
  B -- "every day" --> C[(Second copy<br>in another place)]
  B --> R[Recover:<br>single emails]
  B --> N[A new server]
```

| Script in `backup/` | |
|---|---|
| `mailcow-backup` | Makes the backups every hour, and looks after them every week |
| `mail-restore` | Gets single emails out of a backup on the command line |
| `second-copy` | Runs on another computer and fetches a second copy |
| `copy-status-receive` | Lets that computer show its result in Recover |
| `install.sh` | Sets up the first two, with their timers |

They build on [restic](https://restic.net): everything is encrypted before it leaves the server, and each run stores only what changed. An hourly run with little
new mail takes seconds, and months of history are often not much larger than the mail itself.

## What it protects against

| What can happen | What helps |
|---|---|
| Somebody deletes an email | The hidden place on the server, then the backup |
| The disk or the server dies | A backup **somewhere else**, at most an hour old |
| A mistake or a bug ruins data unnoticed | **History**: 48 hourly, 30 daily, 12 weekly and 6 monthly versions |
| Somebody breaks in and wants the backups gone too | A storage key that **cannot delete for good** |
| The storage provider fails, or closes your account | A **second copy** in another place |
| It all exists, but does not work | Weekly **checks**, and a **rehearsal** |

## What is in it

| | Why |
|---|---|
| All mail | |
| **The key mailcow encrypts mail with** (`crypt-vol-1`) | **Without it, nobody can read the mail in the backup** |
| The database | Domains, mailboxes, passwords, aliases, calendars and contacts |
| Redis | The DKIM keys, and what is set on mailcow's admin pages |
| What the spam filter learned, the queue, SOGo's own backups | |
| `/opt`, `/etc`, `/root`, cron | mailcow's settings and certificates, Recover and other add-ons, the server's own settings |
| A description of the server | Packages, network, firewall, containers and versions |

Files of a database in use can be copied half-written. That is why the database, Redis and SQLite databases are first saved properly to
`/var/lib/mailcow-backup/staging`.

If one of these cannot be saved, the mail still is. The run then counts as failed, so that you hear about it.

## 1. Set it up

You need restic 0.17 or newer on the mail server (`apt install restic` on Debian 13), and a place for the backups: S3-compatible storage, another server over
SSH, or anything else [restic supports](https://restic.readthedocs.io/en/stable/030_preparing_a_new_repo.html). Choose another provider or another
building than the mail server's.

```sh
cd /opt/mailcow-recover/backup      # after git clone, see the overview
./install.sh                        # makes /etc/mailcow-backup and stops
vi /etc/mailcow-backup/env          # where the backups go, and the login for it
vi /etc/mailcow-backup/include      # what else your server has
./install.sh                        # creates the repository, and starts
```

> [!IMPORTANT]
> Use a storage key that cannot delete for good: versioning on the bucket, a key without the right to delete old versions, and a rule that removes hidden
> versions after 30 days. Old backups can still be thinned out, but whoever takes over the server cannot destroy them before you notice.

The first backup starts at once and uploads everything. When it is done, prove that it is good:

```sh
mailcow-backup verify
```

This fetches the database, Redis, the mail key and 25 random emails from the backup, and compares the key and the emails with the server.

## 2. Keep the keys somewhere else

When the server is gone, you need three things that must not be only on it:

1. **The password** in `/etc/mailcow-backup/password`. Without it the backup is worthless. Keep it in a password manager *and* on paper.
2. **The login of the storage provider**, with an email address that is not on this mail server.
3. **This guide**, with your own changes.

## 3. Get told when it stops

Two things can go wrong, and they need two ways to tell you:

| | Who tells you |
|---|---|
| A backup fails, or stays away | **Recover**, by email. Choose the mailbox under **Settings → Emails when a backup fails** |
| The whole mail server is gone, and its email with it | **A service outside**, which expects a sign of life and warns when it stays away |

For the second, make a check at a service of that kind, with an email address that is *not* on this mail server, and set its address as `PING_URL`. The best place
is in the `settings` of the [second copy](#4-a-second-copy): then the check also goes off when that computer stops. Without a second copy, set it in
`/etc/mailcow-backup/env`.

Storage providers can refuse uploads or downloads at a spending cap. Make sure that yours leaves room for a full restore in one day.

## 4. A second copy

It protects against losing the storage account. The other computer fetches the backups itself, so the mail server has no access to it. It can run Linux or macOS,
and needs Python 3.9, restic 0.17 and the script `second-copy`.

```sh
mkdir -m 700 ~/mailcow-copy && cd ~/mailcow-copy
vi env               # as on the mail server, but with a storage key that can only read
vi password          # the same password
vi settings          # from second-copy.example: where the copy goes
chmod 600 *
python3 /path/to/second-copy ~/mailcow-copy
```

Run the last line once a day with cron, systemd or launchd, and the same with `--watch` every half hour. `--watch` copies nothing: it looks whether the mail server
still makes backups, and pings `PING_URL`. What Recover can email itself, such as a full disk at the second copy, does not set off that alarm as well.

Each daily run copies the newest backup and thins out old ones. Once a week it also checks the copy, and compares 25
random emails with the first place. It stops when the disk is missing or nearly full, and ends with an error and a reason when something is wrong.

### Show its result in Recover

The other computer can hand in a small report over SSH, with a key that can do nothing else. On that computer, make a key:

```sh
ssh-keygen -t ed25519 -N '' -f ~/mailcow-copy/report_key
```

On the mail server, make a user that can only run the receiver:

```sh
install -m 755 /opt/mailcow-recover/backup/copy-status-receive /usr/local/bin/
useradd --system --no-create-home --home-dir /etc/copy-status --shell /bin/sh copystatus
install -d -o copystatus /var/lib/copy-status
install -d /etc/copy-status/.ssh
echo 'restrict,command="/usr/local/bin/copy-status-receive" <the line in report_key.pub>' > /etc/copy-status/.ssh/authorized_keys
```

Connect once by hand to accept the server's key (`ssh -i ~/mailcow-copy/report_key copystatus@<server>`, then Ctrl+C), and set `REPORT_TO` in `settings`. `useradd --system` can pick
a user number that a container uses as well; check with `id copystatus`, and give another one with `--uid` if it is 999 or 101, for example.

## 5. Connect it to Recover

In `/opt/mailcow-recover/.env`:

```sh
RESTIC_ENV_FILE=/etc/mailcow-backup/env
RESTIC_PASSWORD_FILE=/etc/mailcow-backup/password
RESTIC_TAG=mailcow
```

Show the jobs on the Backups page with `cp jobs.example.json jobs.json`; take the second copy out if you have none. Then run `./install.sh` in `/opt/mailcow-recover`. Users
now have **Older, from backup**, deleted mail is not cleaned up before a backup has it, and you see all of it at a glance:

![The Backups page](images/admin-backups.webp)

## Day to day

| | |
|---|---|
| `mailcow-backup status` | How the last runs went, and the newest backups |
| `mailcow-backup run` | A backup now, for example before an update |
| `mailcow-backup verify` | Is the newest backup good? |
| `mailcow-backup maintain` | Thin out old backups, and read part of the stored data back |
| `mailcow-backup restic …` | Any restic command, such as `snapshots` or `stats` |
| `journalctl -u mailcow-backup` | What happened |

The backup runs every hour, the weekly care on Sunday night. Change the times with `systemctl edit mailcow-backup.timer`, and how much is kept with `KEEP_…` in `env`.
`backup/install.sh --remove` stops it all, and leaves the settings and the backups.

## Restore one email without Recover

For mail that was deleted before Recover was installed, or when you do not use it:

```sh
mail-restore nora@example.org --subject invoice                  # deleted in the last 14 days
mail-restore nora@example.org --at 2026-12-01 --from bank        # as the mailbox was on that day
mail-restore nora@example.org --at 2026-12-01 --export /root/out # as files
```

It lists what it finds, asks which ones you want, and puts them in the folder "Restored". It opens every email that may be meant, so with much mail, narrow it down with
`--folder`, `--since` and `--until`.

## Restore a file or folder

```sh
mailcow-backup restic --no-lock restore latest --target /root/restored --include /opt/mailcow-dockerized/mailcow.conf
```

## Rebuild the server

Stay calm: mail that is sent to you while the server is away is normally tried again for some days.

**1. A new server** with the same Linux version, the same hostname and at least as much disk. Install Docker with the compose plugin, `restic`, `rsync`,
`git`, `curl`, `jq`, `openssl` and `python3`, with `apt-get install --no-install-recommends`. Port 25 has to be free (`ss -ltnp 'sport = :25'`): on
Debian, a recommended package can bring the mail server exim4 along, which then blocks mailcow's.

**2. Fetch everything.** Type in where the backups are and the password from paper:

```sh
export RESTIC_REPOSITORY=... AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=...
export RESTIC_CACHE_DIR=/var/cache/restic
restic --no-lock snapshots --tag mailcow --latest 3
restic --no-lock -o s3.connections=16 restore latest --tag mailcow --target /restore
```

Set the cache as shown: without one, many small emails take so long that it looks stuck. The `-o` part is for S3 storage. The mail is on the disk twice
until you delete `/restore`.

**3. Files.** The disks and network of the new server differ, so from `/etc` only take what you need.

```sh
rsync -aHAX --numeric-ids /restore/opt/ /opt/
rsync -a /restore/etc/mailcow-backup/ /etc/mailcow-backup/
```

**4. Volumes.** The first line makes them, empty, and downloads mailcow's images:

```sh
cd /opt/mailcow-dockerized && docker compose create
V=/var/lib/docker/volumes; P=$(sed -n 's/^COMPOSE_PROJECT_NAME=//p' mailcow.conf); S=/restore/var/lib/mailcow-backup/staging
for v in vmail crypt rspamd postfix postfix-tlspol sogo-userdata-backup; do
  [ ! -d "/restore$V/${P}_$v-vol-1" ] || rsync -aHAX --numeric-ids "/restore$V/${P}_$v-vol-1/_data/" "$V/${P}_$v-vol-1/_data/"
done
cp $S/redis-dump.rdb "$V/${P}_redis-vol-1/_data/dump.rdb"
```

**5. The database.** Start it alone, and wait until `docker compose logs mysql-mailcow` says that it is ready for connections on port 3306. Then:

```sh
docker compose up -d mysql-mailcow
. ./mailcow.conf
docker compose exec -T -e MYSQL_PWD="$DBROOT" mysql-mailcow mariadb -uroot "$DBNAME" < $S/mailcow.sql
```

**6. Start mailcow.** Mail that was in the queue is sent as soon as it runs. Is the old server only half dead? Then turn it off first.

```sh
docker compose up -d
docker compose exec dovecot-mailcow doveadm force-resync -A '*'
```

**7. Recover**, if you use it. Its settings and keys came along with `/opt`; its data comes from the staging folder.

```sh
install -d -m 700 /opt/mailcow-recover/data
install -m 600 $S/recover.db /opt/mailcow-recover/data/recover.db
/opt/mailcow-recover/install.sh
```

Databases you listed with `sqlite:` in `include` are in `$S/sqlite/`, with their old path below it. Put them back before you start what uses them, and check who
owns the files: `cp -r $S/sqlite/. /`. The next backup counts as failed while one is missing.

**8. Before you point DNS at it**, sign in to webmail, read an old email (that proves the mail key), send one to yourself and one to an outside
address, and look at its DKIM signature. If the IP address is new, change the A and AAAA records, SPF, the reverse DNS, and `SNAT_TO_SOURCE` in
`mailcow.conf` if you use it.

**9. Turn the backup on again** with `/opt/mailcow-recover/backup/install.sh`, once the old server is really gone. Two servers must not write backups under the same name.

## If somebody broke in

Do not repair the server, build a new one. Choose a backup from before the break-in: `restic snapshots` lists them, and `restore` takes the id
instead of `latest`. If backups seem to be missing, look at older versions in the storage, where they are kept until the 30 days are over. Then change
everything that was on the server: the storage key, mailcow's API keys and admin passwords, DKIM keys, and the users' passwords.

## Rehearse it

A backup that was never restored is a hope. Rehearse once when you set it up, and then about once a year:

- Use a temporary machine **that is closed off**. A restored server believes that it is the real one: it would send what is in the queue, fetch mail
  from other accounts, and write to your backups. Block all outgoing traffic except to your storage *before* you start mailcow, also for containers,
  whose traffic goes past simple firewall rules on the host.
- Use only what you would have left: the password from paper, the storage login, and this guide.
- Compare numbers of mailboxes, aliases and emails with the backup, open emails from several mailboxes, and sign in to webmail.
- Write down how long it took, and correct the guide.
- Delete the machine. It holds everybody's mail in readable form.

**What to expect:** in one full rehearsal of this way back, a server with about 295,000 emails (22 GB) was up again in 50 minutes, 42 of them the download. Every
email file was there, and all DKIM keys and settings matched. It ran on an ARM machine, without a new IP address or real mail in and out, and with the scripts these ones are
made from.

These scripts and these steps were then run on a small throwaway mailcow with made-up mail, which was wiped and rebuilt: mailboxes, passwords, DKIM key, mail key and every
email were the same afterwards. It ran without the webmail, spam filter and outgoing mail containers. Your own rehearsal is the one that counts.

## Do you have your own backup already?

Then keep it. Recover reads any restic repository that contains mailcow's mail volume, and does not need the scripts here: see
[Connect a backup](install.md#connect-a-backup). Just check it against [What is in it](#what-is-in-it), the mail key above all.

mailcow's own `helper-scripts/backup_and_restore.sh` makes good full backups too. They are complete archives each time, without encryption, and Recover cannot read them.
