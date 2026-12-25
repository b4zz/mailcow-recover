# Using Recover

[Overview](../README.md) · [Backup](backup.md) · **Using Recover** · [Installing and maintaining](install.md) · [How it works](how-it-works.md)

- [Opening it](#opening-it)
- [Mailbox users](#mailbox-users)
- [Domain admins](#domain-admins)
- [Administrators](#administrators)
- [Emails from Recover](#emails-from-recover)
- [Language and appearance](#language-and-appearance)
- [Good to know](#good-to-know)

## Opening it

Everybody signs in with their normal mailcow login, and what they see follows from it. Recover is at `https://<your mailcow hostname>/recover/`, in
mailcow's **Apps** menu, and in SOGo's top bar (on a phone: in its side menu).

## Mailbox users

### Find an email

The page has two places to look, next to the search field:

| | Holds | Restoring |
|---|---|---|
| **Last 30 days** | Mail that was deleted for good recently: Trash emptied, Shift+Delete, a deleted folder | Right away |
| **Older, from backup** | Mail that has left the server, but is in a backup. Only there when a backup is connected | A minute or more |

Mail that is still in the Trash is in neither: it is not gone yet, and can be moved back in webmail.

The search covers sender, subject and folder. Each email shows when it was received and deleted, the folder it was in, and how much longer it is kept.
Click one to read its beginning.

![The beginning of an email](images/user-preview.webp)

### Restore it

Tick one or more emails and choose **Restore** at the bottom. They go back to the folder they came from, with their
original dates. Emails from a backup come back as unread.

- **It was deleted from the Trash?** Then it goes back to the folder it was in *before* that, if Recover saw it there, and else to the inbox. The
  list says so: "was in Trash, goes back to Inbox".
- **The folder no longer exists?** It is made again.
- **Changed your mind?** Delete the email again. Restoring never removes or overwrites anything.

### Long lists

From 30 emails on, the list is grouped, so that a Trash with ten years of mail becomes a dozen lines.

![889 emails, grouped by sender](images/user-long-list.webp)

- **Group by** sender, when they were received, when they were deleted, or folder. Recover starts with senders when ten of them account for at least
  half of the mail, and else with when it was received. Your own choice is remembered in the browser.
- **Different people at one company** are gathered under its domain. Shared services such as Gmail are not.
- **Tick a group** to select all of it, or open it and pick.
- **Narrow it down** by period, folder, or to large emails only.

![480 emails from many senders, grouped by time](images/user-by-time.webp)

A list shows up to 10,000 emails, and up to 2,000 can be restored at a time. A line above the list warns when much of it is about to leave.

### When an admin wants to restore something for you

A domain admin can ask to restore mail for you. The request is at the top of the page and in an email. They cannot see what the emails are.
Nothing happens until you approve, and a request without an answer lapses after 14 days.

![A request to approve or decline](images/user-request.webp)

At the bottom of the page is everything that was done with your deleted emails, by you and by others.

### On a phone

<img src="images/phone-user.webp" alt="On a phone" width="280"> <img src="images/phone-user-dark.webp" alt="On a phone, dark" width="280">

## Domain admins

![A domain admin restores for a user](images/domain-admin.webp)

**Mailboxes** shows the mailboxes of your domains: emails, storage used, deleted emails still kept, and how many of those leave within 7 days. Kept
mail does not count towards anybody's quota.

**To restore for a user**, choose **Restore…** next to the mailbox, then when the mail was deleted (the last 24 hours, 7 or 30 days) and from which kind of
folder. You see how many emails that is, and nothing more: no senders, subjects, contents or names of the user's own folders. What happens next
depends on the administrator's setting:

| Setting | |
|---|---|
| **Only after the user has approved** (default) | The user gets a request, and the mail comes back when they approve |
| **They may also restore at once** | You can choose between asking and restoring right away; the user is told |
| **Not at all** | You see the numbers only |

This works for mail that is still on the server. Older mail from the backups can be restored by the user, or by the administrator.

**Activity** shows what was restored in your domains. Under **Emails about your restores**, choose a mailbox for the confirmations: mailcow has no
email address for admins, so without a choice you get none.

## Administrators

### Backups

![The backups page](images/admin-backups.webp)

The first line answers the question that matters: **if the mail server were lost now, how much mail would be missing?** Below it:

- **The way of the mail**, from the server to the backup and on to further copies, with how the last trip went, sizes and free space. A second copy can
  also tell when it was last checked, and how many emails were compared with the backup.
- **The last 48 hours**, one block each. A gap is an hour without a backup.
- **The jobs**: how the last run went, how long it took, when the next one is, and **Run now** for those on this server. Besides your own jobs, these are
  Recover's search index and clean-up.
- **The limits** for deleted mail, and the latest entries of the log.

The heading changes when a job failed or is overdue, or when the last backup is too old. In that last case the clean-up of deleted mail waits, so that
nothing leaves the server without being in a backup. The page does not send alerts; let your backup job or monitoring do that.

### Open a user's deleted mail

Sometimes you have to look for somebody. Under **Open a user's deleted mail**, give the mailbox and a reason. The list opens for 30 minutes and works as it
does for the user. The reason is logged and emailed to the user *before* it opens, and it stays closed if that email cannot be delivered.

### Mailboxes and Activity

**Mailboxes** is the page of the domain admins, for the whole server. You can always choose between asking the user and restoring at once.

**Activity** is the log: who restored, asked, approved, declined or opened what, with the reasons. Entries are kept for 400 days.

![The log](images/admin-activity.webp)

### Settings

![Settings](images/admin-settings.webp)

| | Default | |
|---|---|---|
| **Normal emails** | 30 days | How long mail that was deleted for good stays on the server |
| **Large emails**, over 5 MB | 7 days | A few large emails often take up most of the space |
| **Most per user** | 100 MB | Above this, the emails that were deleted first go first |
| **Always at least** | 2 days | Nothing goes sooner, so that a backup has it. A user can be over the limit that long |
| **Keep less when the disk has under** | 10 GB | Then everything over the minimum goes, with or without a recent backup: receiving mail comes first |
| **Pause the clean-up when the backup is older than** | 6 hours | Only with a backup connected |

A change counts from the next clean-up, which runs every hour. Below is what domain admins may do.

**Emails when a backup fails** go to the mailbox you choose here. The first one is sent when you save, so you see that they arrive. After that, you get one when a job on
the Backups page has failed or is overdue for half an hour, one a day until it is solved, and one when it works again. When the whole mail server is down, it cannot
send them: see [Get told when it stops](backup.md#3-get-told-when-it-stops).

The **sender** of Recover's emails has to be an address in one of the server's own domains, and should have a mailbox or an alias, because replies go to it. The default is
`noreply@<your mailcow hostname>`.

## Emails from Recover

| When | The user gets | The admin who started it gets |
|---|---|---|
| Mail was restored | A list: subject, sender, dates, and the folder each email is in | Numbers only, if they chose a mailbox for it |
| A domain admin asks to restore | The request | |
| An administrator opens their list | Who it was, and the reason | |

Emails about failing backups go to one mailbox that the administrator chooses, see [Settings](#settings).

<img src="images/email-restored.webp" alt="The email to the user, with a list" width="420"> <img src="images/email-admin.webp" alt="The email to the admin, with numbers" width="420">

The list has up to 500 emails. These emails are put straight into the inbox, and load nothing from anywhere.

## Language and appearance

- **Language:** English, Danish or German. A choice in Recover counts on all devices and for the emails. Without one, the pages follow the mailcow sign-in,
  the emails follow SOGo, and both end with the server's `LANGUAGE`.
- **Light or dark:** automatic, or by choice. The choice is shared with mailcow in the same browser.
- **Colours:** with mailcow's default theme, Recover has its own green. With mailcow-themer installed, it takes the colours of mailcow's theme.

## Good to know

- Mail that was deleted before Recover was installed is not in either list. It can only be restored with restic itself.
- An email that arrived and was deleted within ten minutes or so is in the recent list, but may not be found in the backups later.
- Hidden is not locked: a user who types the exact folder name in a mail app can open their own deleted mail.
- mailcow's "log in as" does not open Recover, because it would go around the log.
- Shared folders have not been tested.
