"""Recover's own database: the search index, requests, settings and the activity log. Readable by root only."""
import json
import os
import sqlite3
import time

from . import rules

SCHEMA = """
create table if not exists mail(
  user text, key text, dir text, folder text, uid integer, sender text, subject text, received integer, saved integer,
  size integer, hidden integer, first_seen integer, last_seen integer, gone integer, restored integer, primary key(user, key)) without rowid;
create index if not exists mail_gone on mail(user, gone);
create index if not exists mail_same on mail(user, size, received);
create table if not exists stats(user text primary key, kept integer, bytes integer, soon integer, updated integer);
create table if not exists snapshots(id text primary key, time integer);
create table if not exists settings(name text primary key, value text);
create table if not exists requests(id integer primary key autoincrement, mailbox text, actor text, role text, folder text, since integer,
  until integer, count integer, state text, created integer, decided integer);
create table if not exists grants(actor text, mailbox text, reason text, until integer, primary key(actor, mailbox));
create table if not exists languages(role text, name text, lang text, primary key(role, name));
create table if not exists contacts(role text, name text, mailbox text, primary key(role, name));
create table if not exists activity(id integer primary key autoincrement, time integer, actor text, role text, action text,
  mailbox text, count integer, note text);
create index if not exists activity_box on activity(mailbox, id);
create table if not exists state(name text primary key, value text);
"""


class Store:
    def __init__(self, path):
        self.path = path
        fresh = not os.path.exists(path)
        if fresh:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with self.open() as db:
            db.execute("pragma journal_mode=wal")
            db.executescript(SCHEMA)

    def open(self):
        """A connection of its own per use, so threads and the timers never share one."""
        db = sqlite3.connect(self.path, timeout=30, factory=Connection)
        db.row_factory = sqlite3.Row
        return db

    def rows(self, sql, *args):
        with self.open() as db:
            return [dict(r) for r in db.execute(sql, args)]

    def run(self, sql, *args):
        with self.open() as db:
            return db.execute(sql, args).lastrowid

    def settings(self):
        out = rules.defaults()
        for r in self.rows("select name, value from settings"):
            if r["name"] in out:
                out[r["name"]] = json.loads(r["value"])
        return rules.valid(out) or rules.defaults()

    def save_settings(self, new):
        with self.open() as db:
            db.executemany("insert or replace into settings values(?, ?)", [(k, json.dumps(v)) for k, v in new.items()])

    def get(self, name, default=None):
        r = self.rows("select value from state where name = ?", name)
        return json.loads(r[0]["value"]) if r else default

    def set(self, name, value):
        self.run("insert or replace into state values(?, ?)", name, json.dumps(value))

    def log(self, actor, role, action, mailbox="", count=0, note=""):
        self.run("insert into activity(time, actor, role, action, mailbox, count, note) values(?, ?, ?, ?, ?, ?, ?)",
                 int(time.time()), actor, role, action, mailbox, count, note)
        # Also in the system journal, where it survives a change to this database.
        print("activity", json.dumps({"actor": actor, "role": role, "action": action, "mailbox": mailbox, "count": count, "note": note}), flush=True)


class Connection(sqlite3.Connection):
    def __exit__(self, *a):
        try:
            return super().__exit__(*a)
        finally:
            self.close()
