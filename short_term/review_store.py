"""Versioned personal reviews and dated, independently materialized public inputs."""

import hashlib
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import date

from .review_cycle import summarize
from .terminal import now


def packed(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def load_note(body):
    """Older working copies and confirmed snapshots predate the holdings list."""
    note = json.loads(body)
    for key in ("plan", "published_plan"):
        if isinstance(note.get(key), dict):
            note[key].setdefault("holdings", [])
    return note


def plan_snapshot(plan):
    # The closing comparison is a separate retrospective note and stays editable.
    snapshot = {k: v for k, v in plan.items() if k != "comparison"} | {"confirmed": True}
    for field in ("market", "themes", "modes", "actions", "node_expectation", "market_outlook"):
        snapshot.setdefault(field, "")
    snapshot["mainlines"] = [row for row in snapshot.get("mainlines", [])
                             if row.get("name", "").strip() or row.get("outlook", "").strip()]
    snapshot.setdefault("selected_modes", [])
    snapshot.setdefault("holdings", [])
    snapshot["trade_ideas"] = [{"position": "", **row} for row in snapshot.get("trade_ideas", [])]
    return snapshot


def plan_versions(db, owner, day, *, before_stamp="9999", before_rev=2**63 - 1):
    """Number distinct submissions in order, including the old editor's confirmations."""
    rows = db.execute(
        """SELECT rev,stamp,body FROM notes WHERE owner=? AND day=? AND rev<? AND stamp<?
        AND (json_extract(body,'$.published_plan_revision')=rev OR
             (json_type(body,'$.published_plan') IS NULL AND json_extract(body,'$.plan.confirmed')=1))
        ORDER BY rev""",
        (owner, day, before_rev, before_stamp),
    )
    versions = []
    for row in rows:
        record = load_note(row["body"])
        plan = plan_snapshot(record.get("published_plan") or record["plan"])
        if not plan.get("target") or (versions and plan == versions[-1]["plan"]):
            continue
        versions.append(dict(version=len(versions) + 1, revision=row["rev"], stamp=row["stamp"], plan=plan))
    return versions


def plan_publication(db, owner, day, *, before_stamp="9999", before_rev=2**63 - 1):
    versions = plan_versions(db, owner, day, before_stamp=before_stamp, before_rev=before_rev)
    return versions[-1] if versions else None


def restore_plan_publication(db, owner, day, record):
    if record and "published_plan" not in record:
        latest = plan_publication(db, owner, day)
        record["published_plan"] = latest["plan"] if latest else None
        record["published_plan_revision"] = latest["revision"] if latest else None


def valid_day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("交易日格式无效")
    return value


class Conflict(Exception):
    pass


class ReviewStore:
    def __init__(self, root):
        self.path = root / "review.sqlite3"
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS sessions(day TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS session_edges(day TEXT PRIMARY KEY,following TEXT UNIQUE NOT NULL);
                CREATE TABLE IF NOT EXISTS facts(day TEXT PRIMARY KEY,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS kpl_strength_boards(day TEXT PRIMARY KEY,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS pool_versions(day TEXT,revision INTEGER,stamp TEXT NOT NULL,
                    body TEXT NOT NULL,PRIMARY KEY(day,revision));
                CREATE TABLE IF NOT EXISTS universe(day TEXT PRIMARY KEY,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS kpl_node_returns(
                    start TEXT,day TEXT,body TEXT NOT NULL,PRIMARY KEY(start,day));
                CREATE TABLE IF NOT EXISTS scores(day TEXT PRIMARY KEY,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS score_basis_closes(day TEXT PRIMARY KEY,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS scores_21_archive(day TEXT PRIMARY KEY,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS scores_v1(day TEXT PRIMARY KEY,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS legacy_scores(day TEXT PRIMARY KEY,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS turnover_closes(day TEXT PRIMARY KEY, market_yuan INTEGER NOT NULL,
                    top10_yuan INTEGER NOT NULL, stock_count INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS capacity_closes(day TEXT PRIMARY KEY,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS top_gainers_closes(day TEXT PRIMARY KEY,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS elastic_20cm_closes(day TEXT PRIMARY KEY,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS heights(day TEXT PRIMARY KEY,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS cycle_summaries(day TEXT PRIMARY KEY,body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS review_indices(day TEXT, symbol TEXT, close REAL NOT NULL,
                    previous_close REAL NOT NULL, change REAL NOT NULL, PRIMARY KEY(day,symbol));
                CREATE TABLE IF NOT EXISTS sync_state(key TEXT PRIMARY KEY,value TEXT);
                CREATE TABLE IF NOT EXISTS public_versions(day TEXT PRIMARY KEY,rev INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS score_pending(day TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS modes(owner TEXT, name TEXT, version TEXT,
                    entry_rule TEXT NOT NULL, exit_rule TEXT NOT NULL, PRIMARY KEY(owner,name,version));
                CREATE TABLE IF NOT EXISTS plan_mode_library(owner TEXT NOT NULL, name TEXT NOT NULL,
                    PRIMARY KEY(owner,name));
                CREATE TABLE IF NOT EXISTS judgment_choices(owner TEXT NOT NULL,kind TEXT NOT NULL,
                    name TEXT NOT NULL,PRIMARY KEY(owner,kind,name));
                CREATE TABLE IF NOT EXISTS emotion_choices(owner TEXT NOT NULL,name TEXT NOT NULL,
                    color TEXT NOT NULL,PRIMARY KEY(owner,name));
                CREATE TABLE IF NOT EXISTS notes(owner TEXT NOT NULL,day TEXT NOT NULL,
                    rev INTEGER NOT NULL,stamp TEXT NOT NULL,body TEXT NOT NULL,
                    PRIMARY KEY(owner,day,rev));
                CREATE INDEX IF NOT EXISTS notes_days ON notes(owner,day,rev DESC);
                CREATE TABLE IF NOT EXISTS cycle_archives(owner TEXT, start TEXT, active INTEGER NOT NULL,
                    PRIMARY KEY(owner,start));
                CREATE TABLE IF NOT EXISTS cycle_descriptions(owner TEXT, start TEXT, rev INTEGER,
                    stamp TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(owner,start,rev));
                CREATE TABLE IF NOT EXISTS cycle_overviews(owner TEXT, start TEXT, rev INTEGER,
                    fields TEXT NOT NULL, PRIMARY KEY(owner,start,rev));
                CREATE TABLE IF NOT EXISTS cycle_focus_changes(
                    owner TEXT NOT NULL, start TEXT NOT NULL, mainline TEXT NOT NULL, day TEXT NOT NULL,
                    rev INTEGER NOT NULL, alias TEXT, roster TEXT, PRIMARY KEY(owner,start,mainline,day));
            """)
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT OR IGNORE INTO sync_state VALUES('public_epoch',lower(hex(randomblob(16))))"
            )
            if 'hs_yuan' not in {r[1] for r in db.execute('PRAGMA table_info(turnover_closes)')}:
                db.execute('ALTER TABLE turnover_closes ADD COLUMN hs_yuan INTEGER')
                db.execute('''UPDATE turnover_closes SET hs_yuan=(
                    SELECT json_extract(e.body,'$.hs_yuan') FROM elastic_20cm_closes e
                    WHERE e.day=turnover_closes.day)''')
            old_trigger = db.execute("SELECT sql FROM sqlite_master WHERE name='pending_hs_turnover_update'").fetchone()
            if old_trigger and 'INSERT OR IGNORE' in old_trigger[0]:
                db.execute('DROP TRIGGER pending_hs_turnover_update')
            db.execute('''CREATE TRIGGER IF NOT EXISTS pending_hs_turnover_update
                AFTER UPDATE OF hs_yuan ON turnover_closes WHEN NEW.hs_yuan IS NOT OLD.hs_yuan BEGIN
                INSERT INTO score_pending(day) SELECT NEW.day
                WHERE NOT EXISTS (SELECT 1 FROM score_pending WHERE day=NEW.day); END''')
            # API workers and the separate post-close collector observe the same
            # revision. Rollbacks also roll back the corresponding revision.
            for table, field in (("score_basis_closes","body"), ("capacity_closes","body"), ("top_gainers_closes","body"),
                                 ("elastic_20cm_closes","body"), ("turnover_closes","market_yuan")):
                for event, day, condition in (("INSERT","NEW.day",""),("DELETE","OLD.day",""),
                                              ("UPDATE","NEW.day",f"WHEN NEW.{field} IS NOT OLD.{field}")):
                    db.execute(f"""CREATE TRIGGER IF NOT EXISTS pending_{table}_{event}
                        AFTER {event} ON {table} {condition} BEGIN
                        INSERT INTO score_pending(day) SELECT {day}
                        WHERE NOT EXISTS (SELECT 1 FROM score_pending WHERE day={day}); END""")
            for table, fields in {
                "facts": ("body",),
                "universe": ("body",),
                "scores": ("body",),
                "turnover_closes": ("market_yuan","top10_yuan","stock_count"),
                "heights": ("body",),
                "review_indices": ("close", "previous_close", "change"),
                "sessions": (),
                "session_edges": ("following",),
            }.items():
                for event in ("INSERT", "UPDATE", "DELETE"):
                    condition = ""
                    if event == "UPDATE" and not fields:
                        continue
                    if event == "UPDATE":
                        condition = " WHEN " + " OR ".join(f"NEW.{f} IS NOT OLD.{f}" for f in fields)
                    alias = "OLD" if event == "DELETE" else "NEW"
                    db.execute(f"""CREATE TRIGGER IF NOT EXISTS public_{table}_{event}
                        AFTER {event} ON {table}{condition} BEGIN
                        INSERT INTO public_versions(day,rev) VALUES({alias}.day,1)
                        ON CONFLICT(day) DO UPDATE SET rev=rev+1; END""")
            if not db.execute(
                "SELECT 1 FROM sync_state WHERE key='cycle_archives_v1'"
            ).fetchone():
                # Preserve former confirmed starts when upgrading existing private workspaces.
                db.execute("""INSERT OR IGNORE INTO cycle_archives
                    SELECT DISTINCT owner,day,0 FROM notes
                    WHERE json_extract(body,'$.node.confirmed')=1 AND json_extract(body,'$.node.start')=1""")
                db.execute("""UPDATE cycle_archives AS a SET active=COALESCE((
                    SELECT COALESCE(json_extract(n.body,'$.published_node.start'),
                        json_extract(n.body,'$.node.confirmed') AND json_extract(n.body,'$.node.start'))
                    FROM notes n WHERE n.owner=a.owner AND n.day=a.start ORDER BY rev DESC LIMIT 1),0)""")
                db.execute("INSERT INTO sync_state VALUES('cycle_archives_v1','1')")

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    @staticmethod
    def publication(db, requested=None):
        latest = db.execute("""SELECT max(value) FROM (
            SELECT max(day) AS value FROM facts UNION ALL SELECT max(day) FROM scores)""").fetchone()[0]
        day = requested or latest
        epoch = db.execute("SELECT value FROM sync_state WHERE key='public_epoch'").fetchone()[0]
        number = db.execute(
            "SELECT coalesce(sum(rev),0) FROM public_versions WHERE day<=?", (day,)
        ).fetchone()[0]
        return dict(day=day, latest=latest, version=f"{epoch}:{number}")

    @staticmethod
    def get(db, table, day, default=None):
        if table not in ("facts", "universe", "scores", "scores_v1", "heights", "legacy_scores"):
            raise ValueError(table)
        row = db.execute(f"SELECT body FROM {table} WHERE day=?", (day,)).fetchone()
        return json.loads(row[0]) if row else default

    @staticmethod
    def put(db, table, day, obj):
        if table not in ("facts", "universe", "scores", "scores_v1", "heights", "legacy_scores"):
            raise ValueError(table)
        valid_day(day)
        if table == "legacy_scores":
            if db.execute("""SELECT 1 FROM legacy_scores l JOIN scores_v1 s USING(day)
                    WHERE l.day=?""",(day,)).fetchone():
                return  # Keep the historical comparison stable after migration.
        if table == "facts":
            snapshot = packed({k: obj.get(k) for k in ("complete", "source", "stocks")})
            last = db.execute(
                "SELECT revision,body FROM pool_versions WHERE day=? ORDER BY revision DESC LIMIT 1",
                (day,),
            ).fetchone()
            if not last or last["body"] != snapshot:
                db.execute(
                    "INSERT INTO pool_versions VALUES(?,?,?,?)",
                    (
                        day,
                        last["revision"] + 1 if last else 1,
                        now().isoformat(),
                        snapshot,
                    ),
                )
        updated = db.execute(
            f"INSERT INTO {table} VALUES(?,?) ON CONFLICT(day) DO UPDATE SET body=excluded.body WHERE body!=excluded.body",
            (day, packed(obj)),
        )
        if updated.rowcount and table in ("facts", "universe"):
            ReviewStore.update_cycle(db, day)
            db.execute(
                "INSERT OR IGNORE INTO score_pending SELECT day FROM facts WHERE day>=? ORDER BY day LIMIT 6",
                (day,),
            )
        db.execute("INSERT OR IGNORE INTO sessions VALUES(?)", (day,))

    @staticmethod
    def update_cycle(db, day):
        summary = summarize(
            ReviewStore.get(db, "facts", day, {}),
            ReviewStore.get(db, "universe", day, {}),
        )
        db.execute(
            "INSERT OR REPLACE INTO cycle_summaries(day,body) VALUES(?,?)",
            (day, packed(summary)),
        )

    @staticmethod
    def dates(db):
        return [
            r[0]
            for r in db.execute(
                "SELECT day FROM facts UNION SELECT day FROM scores ORDER BY day"
            )
        ]

    @staticmethod
    def calendar(db, days):
        days = [valid_day(d) for d in days]
        if days != sorted(set(days)):
            raise ValueError("交易日历乱序或重复")
        db.executemany("INSERT OR IGNORE INTO sessions VALUES(?)", [(d,) for d in days])
        for d, following in zip(days, days[1:]):
            changed = db.execute(
                """INSERT INTO session_edges VALUES(?,?) ON CONFLICT(day) DO UPDATE SET
                following=excluded.following WHERE following!=excluded.following""",
                (d, following),
            )
            if changed.rowcount:
                db.execute(
                    "INSERT OR IGNORE INTO score_pending SELECT day FROM facts WHERE day>=? ORDER BY day LIMIT 6",
                    (following,),
                )

    @staticmethod
    def neighbors(db, day):
        previous = db.execute(
            "SELECT day FROM session_edges WHERE following=?", (day,)
        ).fetchone()
        following = db.execute(
            "SELECT following FROM session_edges WHERE day=?", (day,)
        ).fetchone()
        return (previous[0] if previous else None, following[0] if following else None)

    @staticmethod
    def notes(db, owner, until="9999-12-31", since="0001-01-01"):
        rows = db.execute(
            """SELECT day, rev, stamp, body FROM notes n WHERE owner=? AND day BETWEEN ? AND ?
            AND rev=(SELECT MAX(rev) FROM notes WHERE owner=n.owner AND day=n.day) ORDER BY day""",
            (owner, since, until),
        )
        return {
            r["day"]: dict(rev=r["rev"], stamp=r["stamp"], **load_note(r["body"]))
            for r in rows
        }

    @staticmethod
    def write(db, owner, day, revision, note):
        current = db.execute(
            "SELECT rev,body FROM notes WHERE owner=? AND day=? ORDER BY rev DESC LIMIT 1",
            (owner, day),
        ).fetchone()
        body = packed(note)
        rev = current[0] if current else 0
        if current and current[1] == body:
            return rev
        if revision != rev:
            raise Conflict("另一处已修改，请重新载入后合并草稿")
        db.execute(
            "INSERT INTO notes VALUES(?,?,?,?,?)",
            (owner, day, rev + 1, now().isoformat(), body),
        )
        node = note.get("published_node") or note.get("node", {})
        if node.get("confirmed"):
            if node.get("start"):
                db.execute(
                    "INSERT INTO cycle_archives VALUES(?,?,1) ON CONFLICT(owner,start) DO UPDATE SET active=1",
                    (owner, day),
                )
            else:
                db.execute(
                    "UPDATE cycle_archives SET active=0 WHERE owner=? AND start=?",
                    (owner, day),
                )
        return rev + 1


def owner_id(key):
    import re

    if not key or not re.fullmatch(r"[0-9a-f]{64}", key):
        raise ValueError("需要私人复盘空间")
    return hashlib.sha256(key.encode("ascii")).hexdigest()
