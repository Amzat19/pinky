"""What Pinky remembers between naps. One SQLite file on the Sprite's durable disk."""
import json
import sqlite3
from datetime import datetime

from .brain import plain

SCHEMA = """
create table if not exists threads(id text primary key, fingerprint text, subject text);
create table if not exists promises(
  id integer primary key, thread_id text, message_id text, quote text, what text, strength text,
  made text, due text, to_json text, file text, status text, proof text, first_seen text,
  draft_id text, draft_body text, draft_file text, drafted_at text, closed_by_owner integer default 0);
create table if not exists runs(
  id integer primary key, at text, woke_by text, threads integer, read integer, drafted integer,
  dropped integer, note text);
create table if not exists facts(name text primary key, value text);
"""


def same_words(a, b):
    a, b = plain(a), plain(b)
    if a in b or b in a:
        return True
    x, y = set(a.split()), set(b.split())
    return len(x & y) / max(1, len(x | y)) > 0.5


class Ledger:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=20)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def unchanged(self, thread_id, fingerprint):
        row = self.db.execute("select fingerprint from threads where id=?", (thread_id,)).fetchone()
        return bool(row and row["fingerprint"] == fingerprint)

    def remember(self, thread, fingerprint, promises, now):
        """Merge a fresh reading. The model may quote a promise slightly differently the second time,
        so the same message with overlapping words is the same promise and never gets a second draft."""
        with self.db:
            for p in promises:
                old = next((r for r in self.db.execute(
                    "select id, quote from promises where thread_id=? and message_id=?",
                    (thread["id"], p["message_id"])) if same_words(r["quote"], p["quote"])), None)
                values = (p["what"], p["strength"], p["due"].isoformat() if p["due"] else None,
                          p["file"], p["status"], p["proof"])
                if old:
                    self.db.execute("update promises set what=?, strength=?, due=?, file=?, status=?, proof=? "
                                    "where id=?", (*values, old["id"]))
                else:
                    self.db.execute(
                        "insert into promises(what,strength,due,file,status,proof,thread_id,message_id,quote,made,"
                        "to_json,first_seen) values(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (*values, thread["id"], p["message_id"], p["quote"], p["made"].isoformat(),
                         json.dumps(p["to"]), now.isoformat()))
            self.db.execute("insert or replace into threads values(?,?,?)",
                            (thread["id"], fingerprint, thread["subject"]))

    def promises(self):
        rows = self.db.execute("select p.*, t.subject from promises p left join threads t on t.id=p.thread_id "
                               "order by coalesce(p.due, p.made)")
        out = []
        for row in rows:
            p = dict(row)
            p["made"] = datetime.fromisoformat(p["made"])
            p["due"] = datetime.fromisoformat(p["due"]) if p["due"] else None
            p["to"] = json.loads(p.pop("to_json"))
            if p["closed_by_owner"]:
                p["status"] = "kept"
            out.append(p)
        return out

    def drafted(self, promise_id, draft_id, body, filename, now):
        with self.db:
            self.db.execute("update promises set draft_id=?, draft_body=?, draft_file=?, drafted_at=? where id=?",
                            (draft_id, body, filename, now.isoformat(), promise_id))

    def close(self, promise_id):
        with self.db:
            self.db.execute("update promises set closed_by_owner=1 where id=?", (promise_id,))

    def log_run(self, now, woke_by, counts, note=""):
        with self.db:
            self.db.execute("insert into runs(at,woke_by,threads,read,drafted,dropped,note) values(?,?,?,?,?,?,?)",
                            (now.isoformat(), woke_by, counts["threads"], counts["read"], counts["drafted"],
                             counts["dropped"], note))

    def runs(self, limit=12):
        return [dict(r) for r in self.db.execute("select * from runs order by id desc limit ?", (limit,))]

    def set_fact(self, name, value):
        with self.db:
            self.db.execute("insert or replace into facts values(?,?)", (name, json.dumps(value)))

    def fact(self, name, default=None):
        row = self.db.execute("select value from facts where name=?", (name,)).fetchone()
        return json.loads(row["value"]) if row else default
