"""Schedule daily materialization in a separate process after the collection session."""

import json
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from pathlib import Path

from .terminal import now
from .limit_turnover import catch_up


class ReviewJobs:
    def __init__(self, root):
        self.root = Path(root)
        self.stop = threading.Event()
        self.thread = threading.Thread(
            target=self.loop, name="review-after-close", daemon=True
        )

    def sync(self, days=()):
        args = [sys.executable, "-m", "short_term.review_sync", "--root", str(self.root)]
        for day in days:
            args += ["--day", day]
        if days:
            args.append("--market")
        for option, name in [("--legacy-db","SHORT_TERM_REVIEW_LEGACY_DB"),
                             ("--calendar","SHORT_TERM_REVIEW_CALENDAR")]:
            if os.environ.get(name):
                args += [option, os.environ[name]]
        with subprocess.Popen(args) as child:
            while child.poll() is None and not self.stop.wait(1):
                pass
            if self.stop.is_set() and child.poll() is None:
                child.terminate()
            return child.wait() == 0

    def due(self, clock):
        from .emotion_v2 import VERSION, KEYS
        from .micro_close import verified_micro
        from .emotion_inputs import ELASTIC_METHOD, RANK_METHOD
        path = self.root / "review.sqlite3"
        if not path.is_file():
            return []
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
            # Include older missed closes in chronological order on the next restart.
            rows = db.execute("""SELECT t.day,s.body,v.day,json_extract(g.body,'$.rank_method'),e.body,json_extract(c.body,'$.today_yuan')
                FROM sessions t LEFT JOIN scores s USING(day) LEFT JOIN capacity_closes c USING(day)
                LEFT JOIN turnover_closes v USING(day)
                LEFT JOIN top_gainers_closes g USING(day) LEFT JOIN elastic_20cm_closes e USING(day)
                WHERE t.day BETWEEN date(?, '-10 days') AND ? ORDER BY t.day""",
                (clock.date().isoformat(), clock.date().isoformat())).fetchall()
        dates = []
        for day, body, turnover_day, rank_method, elastic_body, capacity_amount in rows:
            if day == clock.date().isoformat() and clock.hour < 16:
                continue
            score = json.loads(body or "{}")
            elastic = json.loads(elastic_body or '{}')
            if score.get("limit_gap") is None or rank_method != RANK_METHOD or elastic.get('elastic_method') != ELASTIC_METHOD or not elastic.get('strength_v2') or (not verified_micro(elastic.get('micro')) or elastic['micro'].get('code') != '803010') or capacity_amount is None or elastic.get('one_word') is None or not turnover_day or score.get("version") != VERSION or any(
                    len(score.get("subs", {}).get(k, [])) < len(KEYS) for k in ("ice","climax")):
                dates.append(day)
        return dates

    def loop(self):
        last = slot_done = None
        while not self.stop.is_set():
            clock = now()
            try:
                if not "09:00" <= clock.strftime("%H:%M") < "15:10":
                    slot = (clock.date(), clock.hour // 4)
                    if slot != slot_done and (clock.hour >= 16 or clock.hour < 9):
                        slot_done = slot
                        catch_up(self.root, clock, self.stop)
                        dates = self.due(clock)
                        if dates and not self.stop.is_set():
                            self.sync(dates)
                    archive = self.root / "refresh-history.sqlite3"
                    if archive.is_file() and not self.stop.is_set():
                        with closing(sqlite3.connect(archive.resolve().as_uri()+"?mode=ro",uri=True)) as db:
                            frame = db.execute("SELECT id,day FROM frames ORDER BY id DESC LIMIT 1").fetchone()
                        if frame and frame != last:
                            days = [frame[1]] if frame[1]==clock.date().isoformat() and clock.hour>=15 else []
                            if self.sync(days):
                                last=frame
            except Exception as exc:
                print("盘后归档待重试",str(exc)[:180],file=sys.stderr)
            self.stop.wait(300)

    def close(self):
        self.stop.set()
        self.thread.join(timeout=8)
