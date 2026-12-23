# Security

Recover can read everybody's deleted mail, so the part that can do that is small and closed off.

## The parts

| | Runs as | Can reach |
|---|---|---|
| **Web container** | uid 101, read-only, no capabilities | Two sockets. No network, no keys, no mail, no database. |
| **Sign-in helper** (`auth.php`) | mailcow's php-fpm | mailcow's session and database, and the key that signs tickets. Outside the web root. |
| **Restore service** (`recover.service`) | root on the host, in a systemd sandbox | Docker, the mail volume, the restic repository. Writes only to `data/` and `run/`. |

The restore service has to be root because it runs `doveadm` through Docker and reads the mail volume. It opens no port: it
listens on a socket that only root and the web container's group can open.

## The rules it enforces

- Every order needs a ticket signed with HMAC-SHA256. A ticket says who and which role, holds for one minute, and only for the
  one address it was made for. A ticket sent by the browser is thrown away by nginx.
- mailcow is asked again for every request, so a disabled account or a removed domain is out at once.
- Users reach their own mailbox only. Email ids are looked up in that mailbox's own list; an id from elsewhere finds nothing.
- Domain admins get numbers. No answer to them holds a sender, a subject, text, the name of a user's own folder or an
  administrator's reason.
- The email about a finished restore lists senders, subjects and folders only in the mailbox they belong to. The admin's own has
  numbers. A domain admin can only have it sent to a mailbox of their domains, which is checked again each time.
- An administrator's look at a mailbox needs a reason, is logged, lasts 30 minutes, and does not open if the user could not be
  told.
- mailcow's "log in as" is refused.
- Requests from other sites are refused (own header, `Sec-Fetch-Site`, JSON only). At most 120 requests a minute
  per person, four at the same time, and one look into the backups.
- Text from mail is only ever put on the page as text. The content security policy forbids inline and foreign code.
- Recover only uses restic to read, with `--no-lock`; it cannot change or delete a backup. Making and thinning them out is the job of the
  scripts in `backup/`, which the app can start but not change.

## What you have to trust

- **Root on the server** can read all mail, with or without Recover, and can change the log.
- **mailcow's php-fpm** can read the key that signs tickets. Someone who takes over mailcow's web application can act as anyone
  in Recover too.
- **The search index** (`data/recover.db`) holds sender, subject and date of the mail on the server, not encrypted and readable
  by root only. Protect copies of it like the mail itself. A mailbox's part is removed when the mailbox is deleted.
- **The restic password** is on the server, as your backup job already needs it there. Whoever has it and the storage key can
  read every backup. Use a storage key that cannot delete for good.

## Report a problem

Please report security problems privately, with "Report a vulnerability" on the repository's Security tab, not in a public issue.
