"""Emails about restores: the user gets a list of the mail, an admin who started it only numbers. Put straight into the inbox, so they need no
mail route. They look like the app; the logo is inside, so nothing is loaded from anywhere."""
import datetime as dt
import email.message
import email.policy
import email.utils
import html
import os
import zoneinfo

MONTHS = {
    "en": "January February March April May June July August September October November December".split(),
    "da": "januar februar marts april maj juni juli august september oktober november december".split(),
    "de": "Januar Februar März April Mai Juni Juli August September Oktober November Dezember".split(),
}
WHEN = {"en": "{d} {month} {y}, {t} {zone}", "da": "{d}. {month} {y} kl. {t} {zone}", "de": "{d}. {month} {y}, {t} Uhr {zone}"}

# kind: subject and heading, what happened, what is good to know, the button
TEXTS = {
    "en": {
        "backup_bad": ("The mail server's backup needs attention", "Something is wrong with the backups of {host}. Until it is solved, new mail may be missing from them.", "You get this email once a day until it is solved, and one when it works again.", "See the backups"),
        "backup_good": ("The mail server's backup works again", "What was wrong with the backups of {host} is over.", "", "See the backups"),
        "backup_on": ("Emails about the backups come here", "From now on, you get an email in this mailbox when a backup of {host} fails or stays away.",
                      "If the whole mail server is down, it cannot send this email. Let something outside it watch as well.", "See the backups"),
        "job": {"failed": "Failed", "late": "Overdue", "unknown": "No result", "good": "Works again"}, "last": "last seen {t}",
        "foot_backup": "Recover watches the backups of {host}. The administrator chose this mailbox for these emails, in Recover's settings.",
        "own": ("Your deleted emails were restored", "You restored deleted emails in your mailbox. They are listed below.",
                "If this was not you, change your password and tell your administrator.", "Open Recover"),
        "done": ("Restored: deleted emails for {box}", "The restore that {who} started for {box} is done.",
                 "Senders, subjects and folders are private, so they are only in the email to the user.", "Open Recover"),
        "restored": ("Deleted emails were restored in your mailbox", "{who} restored deleted emails for you. They are back where they came from.",
                     "{who} chose them by date and kind of folder, and did not see senders, subjects or contents.", "See what was done"),
        "ask": ("May {who} restore deleted emails for you?", "{who} would like to put deleted emails back in your mailbox, where they came from.",
                "{who} cannot see senders, subjects or contents. Without an answer, nothing happens.", "Answer in Recover"),
        "opened": ("An administrator opened your list of deleted emails", "{who} opened the list of your deleted emails. It shows senders and subjects.", "", "See what was done"),
        "restored_admin": ("Deleted emails were restored in your mailbox", "{who} restored deleted emails for you. They are back where they came from.", "", "See what was done"),
        "box": "Mailbox", "missing": "Not found in the backups", "list": "Restored emails", "received": "Received {t}", "deleted": "Deleted {t}", "placed": "Placed in {folder}",
        "more": "and {n} more", "nobody": "unknown sender", "untitled": "(no subject)",
        "folders": {"INBOX": "Inbox"},
        "n": "Emails", "day": "When", "reason": "Reason given", "foot": "Recover finds and restores deleted emails on {host}. You get this email because it is about your mailbox.",
        "foot_done": "You get this email because you started the restore. You can choose another mailbox for these emails, or none, in Recover.",
    },
    "da": {
        "backup_bad": ("Mailserverens backup kræver opmærksomhed", "Der er noget galt med backuppen af {host}. Indtil det er løst, kan nye mails mangle i den.", "Du får denne mail én gang om dagen, til det er løst, og én, når det virker igen.", "Se backuppen"),
        "backup_good": ("Mailserverens backup virker igen", "Det, der var galt med backuppen af {host}, er overstået.", "", "Se backuppen"),
        "backup_on": ("Mails om backuppen kommer hertil", "Fra nu af får du en mail i denne postkasse, når en backup af {host} fejler eller udebliver.",
                      "Hvis hele mailserveren er nede, kan den ikke sende denne mail. Lad også noget uden for den holde øje.", "Se backuppen"),
        "job": {"failed": "Fejlet", "late": "Forsinket", "unknown": "Intet resultat", "good": "Virker igen"}, "last": "senest {t}",
        "foot_backup": "Recover holder øje med backuppen af {host}. Administratoren har valgt denne postkasse til disse mails i Recovers indstillinger.",
        "own": ("Dine slettede mails er gendannet", "Du har gendannet slettede mails i din postkasse. De står herunder.",
                "Hvis det ikke var dig, så skift din adgangskode, og sig det til din administrator.", "Åbn Recover"),
        "done": ("Gendannet: slettede mails for {box}", "Gendannelsen, som {who} startede for {box}, er færdig.",
                 "Afsendere, emner og mapper er private, så de står kun i mailen til brugeren.", "Åbn Recover"),
        "restored": ("Slettede mails er gendannet i din postkasse", "{who} har gendannet slettede mails for dig. De ligger igen, hvor de kom fra.",
                     "{who} valgte dem ud fra dato og mappetype og så hverken afsendere, emner eller indhold.", "Se, hvad der er gjort"),
        "ask": ("Må {who} gendanne slettede mails for dig?", "{who} vil gerne lægge slettede mails tilbage i din postkasse, hvor de kom fra.",
                "{who} kan ikke se afsendere, emner eller indhold. Hvis du ikke svarer, sker der ingenting.", "Svar i Recover"),
        "opened": ("En administrator har åbnet listen over dine slettede mails", "{who} har åbnet listen over dine slettede mails. Den viser afsendere og emner.", "", "Se, hvad der er gjort"),
        "restored_admin": ("Slettede mails er gendannet i din postkasse", "{who} har gendannet slettede mails for dig. De ligger igen, hvor de kom fra.", "", "Se, hvad der er gjort"),
        "box": "Postkasse", "missing": "Ikke fundet i backup", "list": "Gendannede mails", "received": "Modtaget {t}", "deleted": "Slettet {t}", "placed": "Lagt i {folder}",
        "more": "og {n} mere", "nobody": "ukendt afsender", "untitled": "(intet emne)",
        "folders": {"INBOX": "Indbakke", "Sent": "Sendt", "Junk": "Uønsket", "Drafts": "Kladder", "Archive": "Arkiv", "Trash": "Papirkurv"},
        "n": "Mails", "day": "Hvornår", "reason": "Begrundelse", "foot": "Recover finder og gendanner slettede mails på {host}. Du får denne mail, fordi den handler om din postkasse.",
        "foot_done": "Du får denne mail, fordi du startede gendannelsen. I Recover kan du vælge en anden postkasse til disse mails, eller slå dem fra.",
    },
    "de": {
        "backup_bad": ("Das Backup des Mailservers braucht Aufmerksamkeit", "Mit den Backups von {host} stimmt etwas nicht. Bis es behoben ist, können neue E-Mails darin fehlen.", "Sie erhalten diese E-Mail einmal am Tag, bis es behoben ist, und eine, wenn es wieder funktioniert.", "Backups ansehen"),
        "backup_good": ("Das Backup des Mailservers funktioniert wieder", "Was mit den Backups von {host} nicht stimmte, ist vorbei.", "", "Backups ansehen"),
        "backup_on": ("E-Mails zu den Backups kommen hierher", "Ab jetzt erhalten Sie in diesem Postfach eine E-Mail, wenn ein Backup von {host} fehlschlägt oder ausbleibt.",
                      "Wenn der ganze Mailserver ausfällt, kann er diese E-Mail nicht senden. Lassen Sie auch etwas außerhalb davon aufpassen.", "Backups ansehen"),
        "job": {"failed": "Fehlgeschlagen", "late": "Überfällig", "unknown": "Kein Ergebnis", "good": "Funktioniert wieder"}, "last": "zuletzt {t}",
        "foot_backup": "Recover überwacht die Backups von {host}. Der Administrator hat dieses Postfach in den Einstellungen von Recover für diese E-Mails gewählt.",
        "own": ("Ihre gelöschten E-Mails wurden wiederhergestellt", "Sie haben gelöschte E-Mails in Ihrem Postfach wiederhergestellt. Sie stehen unten.",
                "Falls Sie das nicht waren, ändern Sie Ihr Passwort und informieren Sie Ihren Administrator.", "Recover öffnen"),
        "done": ("Wiederhergestellt: gelöschte E-Mails für {box}", "Die Wiederherstellung, die {who} für {box} gestartet hat, ist fertig.",
                 "Absender, Betreff und Ordner sind privat und stehen deshalb nur in der E-Mail an den Benutzer.", "Recover öffnen"),
        "restored": ("Gelöschte E-Mails wurden in Ihrem Postfach wiederhergestellt", "{who} hat gelöschte E-Mails für Sie wiederhergestellt. Sie liegen wieder dort, wo sie waren.",
                     "{who} hat sie nach Datum und Art des Ordners ausgewählt und weder Absender noch Betreff oder Inhalt gesehen.", "Ansehen, was gemacht wurde"),
        "ask": ("Darf {who} gelöschte E-Mails für Sie wiederherstellen?", "{who} möchte gelöschte E-Mails in Ihr Postfach zurücklegen, dorthin, wo sie waren.",
                "{who} kann weder Absender noch Betreff oder Inhalt sehen. Ohne Antwort passiert nichts.", "In Recover antworten"),
        "opened": ("Ein Administrator hat die Liste Ihrer gelöschten E-Mails geöffnet", "{who} hat die Liste Ihrer gelöschten E-Mails geöffnet. Sie zeigt Absender und Betreff.", "", "Ansehen, was gemacht wurde"),
        "restored_admin": ("Gelöschte E-Mails wurden in Ihrem Postfach wiederhergestellt", "{who} hat gelöschte E-Mails für Sie wiederhergestellt. Sie liegen wieder dort, wo sie waren.", "", "Ansehen, was gemacht wurde"),
        "box": "Postfach", "missing": "Nicht in den Backups gefunden", "list": "Wiederhergestellte E-Mails", "received": "Empfangen {t}", "deleted": "Gelöscht {t}", "placed": "Abgelegt in {folder}",
        "more": "und {n} weitere", "nobody": "unbekannter Absender", "untitled": "(kein Betreff)",
        "folders": {"INBOX": "Posteingang", "Sent": "Gesendet", "Junk": "Spam", "Drafts": "Entwürfe", "Archive": "Archiv", "Trash": "Papierkorb"},
        "n": "E-Mails", "day": "Wann", "reason": "Begründung", "foot": "Recover findet gelöschte E-Mails auf {host} und stellt sie wieder her. Sie erhalten diese E-Mail, weil es um Ihr Postfach geht.",
        "foot_done": "Sie erhalten diese E-Mail, weil Sie die Wiederherstellung gestartet haben. In Recover können Sie ein anderes Postfach für diese E-Mails wählen oder sie abschalten.",
    },
}

# Tables and styles on the elements, because many mail apps know nothing else; the style block only adds dark colours.
PAGE = """<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta name="color-scheme" content="light dark"><meta name="supported-color-schemes" content="light dark"><title>{title}</title>
<style>
:root {{ color-scheme: light dark; }}
@media (prefers-color-scheme: dark) {{
  .page {{ background: #111614 !important; }} .card {{ background: #1a211e !important; border-color: #2f3a35 !important; }}
  .text {{ color: #e8eeeb !important; }} .muted {{ color: #a5b3ac !important; }} .facts {{ background: #232c28 !important; }}
  .line {{ border-color: #2f3a35 !important; }} .mark {{ color: #5fc7ac !important; }}
  .button {{ background: #5fc7ac !important; }} .button a {{ color: #06231b !important; }}
}}
</style></head>
<body class="page" style="margin:0;padding:0;background:#f3f5f3">
<table role="presentation" class="page" width="100%" cellpadding="0" cellspacing="0" style="background:#f3f5f3;font-family:Figtree,-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"><tr><td align="center" style="padding:28px 14px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;text-align:left">
<tr><td style="padding:0 4px 16px"><table role="presentation" cellpadding="0" cellspacing="0"><tr><td><img src="cid:{logo}" width="36" height="36" alt="" style="display:block;border:0"></td><td class="text" style="padding-left:10px;font-size:20px;font-weight:700;color:#17211d">Recover</td></tr></table></td></tr>
<tr><td class="card" style="background:#ffffff;border:1px solid #dfe5e1;border-radius:14px;padding:28px">
<h1 class="text" style="margin:0 0 12px;font-size:23px;line-height:1.25;font-weight:700;color:#17211d">{title}</h1>
<p class="text" style="margin:0 0 20px;font-size:16px;line-height:1.5;color:#17211d">{lead}</p>
<table role="presentation" class="facts" width="100%" cellpadding="0" cellspacing="0" style="background:#f3f5f3;border-radius:10px"><tr><td style="padding:10px 16px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0">{facts}</table></td></tr></table>
{mails}{note}<table role="presentation" cellpadding="0" cellspacing="0" style="margin-top:22px"><tr><td class="button" style="background:#0b6b57;border-radius:10px"><a href="{link}" style="display:inline-block;padding:13px 22px;font-size:16px;font-weight:600;color:#ffffff;text-decoration:none">{button}</a></td></tr></table>
</td></tr>
<tr><td class="muted" style="padding:16px 4px 0;font-size:13px;line-height:1.5;color:#4d5b55">{foot}</td></tr>
</table></td></tr></table></body></html>
"""
FACT = ('<tr><td class="muted" width="110" valign="top" style="padding:6px 12px 6px 0;font-size:15px;line-height:1.4;color:#4d5b55">{}</td>'
        '<td class="text" valign="top" style="padding:6px 0;font-size:15px;line-height:1.4;font-weight:600;color:#17211d;word-break:break-word">{}</td></tr>')
LIST = '<h2 class="text" style="margin:24px 0 2px;font-size:17px;line-height:1.3;font-weight:700;color:#17211d">{}</h2>\n<table role="presentation" width="100%" cellpadding="0" cellspacing="0">{}</table>\n'
MAIL = ('<tr><td class="line" style="padding:12px 0;border-bottom:1px solid #dfe5e1;font-size:15px;line-height:1.45;color:#4d5b55;word-break:break-word"><span class="text" style="font-weight:600;color:#17211d">{subject}</span><br>'
        '<span class="muted">{sender}<br>{times}</span><br><span class="mark" style="font-weight:600;color:#0b6b57">{placed}</span></td></tr>')
MAILS_MAX = 500             # listed in one email
NOTE = '<p class="muted" style="margin:18px 0 0;font-size:15px;line-height:1.5;color:#4d5b55">{}</p>\n'


def when(lang, zone, now=None, name=True):
    try:
        tz = zoneinfo.ZoneInfo(zone)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError):
        tz = dt.timezone.utc
    d = dt.datetime.fromtimestamp(now, tz) if now else dt.datetime.now(tz)
    return WHEN[lang].format(d=d.day, month=MONTHS[lang][d.month - 1], y=d.year, t=d.strftime("%H.%M" if lang == "da" else "%H:%M"), zone=d.tzname() if name else "").strip()


def listed(t, lang, zone, mails):
    """What a user reads about each mail."""
    out = []
    for m in mails[:MAILS_MAX]:
        gone = m["saved"] if m.get("hidden", 1) else m.get("gone")      # from a backup: when the index missed it
        row = {"subject": m.get("subject") or t["untitled"], "sender": m.get("sender") or t["nobody"],
               "times": ". ".join(t[k].format(t=when(lang, zone, v, False)) for k, v in (("received", m["received"]), ("deleted", gone)) if v),
               "placed": t["placed"].format(folder=t["folders"].get(m["placed"], m["placed"]))}
        out.append({k: v.encode(errors="replace").decode() for k, v in row.items()})     # broken headers can hold half letters
    return out


def state_of(t, lang, zone, job, kind):
    """What the administrator reads about one backup job."""
    if kind == "backup_good":
        return t["job"]["good"]
    last = t["last"].format(t=when(lang, zone, job["last"], False)) if job.get("last") else ""
    return t["job"][job["state"]] + (": " + job["problem"] if job.get("problem") else "") + (f" ({last})" if last else "")


def sender(config, chosen):
    """(name, address) that notices come from. chosen: what the administrator saved, each part may be empty."""
    return chosen.get("name") or "Recover", chosen.get("address") or f"noreply@{config.hostname}"


def message(config, user, kind, who, n=0, reason="", missing=0, mails=(), box="", chosen=None, lang=None, jobs=()):
    lang = next((x for x in (lang, config.language) if x in TEXTS), "en")
    t, link = TEXTS[lang], f"https://{config.hostname}/recover/"
    title, lead, note, button = (s.format(who=who, box=box, host=config.hostname) for s in t[kind])
    foot = t["foot_backup" if kind.startswith("backup_") else "foot_done" if kind == "done" else "foot"].format(host=config.hostname)
    facts = [(t[k], str(v)) for k, v in (("box", box), ("n", n), ("missing", missing), ("day", when(lang, config.timezone)), ("reason", reason)) if v]
    facts = [(j["name"], state_of(t, lang, config.timezone, j, kind)) for j in jobs] + facts
    rows = listed(t, lang, config.timezone, mails)
    more = t["more"].format(n=len(mails) - len(rows)) if len(mails) > len(rows) else ""
    m = email.message.EmailMessage(policy=email.policy.SMTP)
    m["From"] = email.utils.formataddr(sender(config, chosen or {}))
    m["To"] = user
    m["Subject"] = title
    m["Date"] = email.utils.formatdate(localtime=True)
    m["Message-ID"] = email.utils.make_msgid(domain=config.hostname)
    m["Auto-Submitted"] = "auto-generated"
    m.set_content("\n\n".join(filter(None, (title, lead, "\n".join(f"{k}: {v}" for k, v in facts),
                                         rows and t["list"] + ":", *("\n".join("  " + v for v in r.values()) for r in rows), more, note, f"{button}: {link}", "-- \n" + foot))) + "\n")
    e, logo = html.escape, email.utils.make_msgid("logo", config.hostname)
    m.add_alternative(PAGE.format(lang=lang, title=e(title), lead=e(lead), facts="".join(FACT.format(e(k), e(v)) for k, v in facts),
                                  mails=LIST.format(e(t["list"]), "".join(MAIL.format(**{k: e(v) for k, v in r.items()}) for r in rows)) + (NOTE.format(e(more)) if more else "") if rows else "", note=NOTE.format(e(note)) if note else "",
                                  button=e(button), link=e(link), foot=e(foot), logo=logo[1:-1]), subtype="html")
    with open(os.path.join(os.path.dirname(__file__), "logo.png"), "rb") as f:
        m.get_payload()[1].add_related(f.read(), "image", "png", cid=logo, filename="recover.png", disposition="inline")
    return m.as_bytes()
