"""Schedule daily materialization in a separate process after the collection session."""

import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from pathlib import Path

from .terminal import now


class ReviewJobs:
    def __init__(self, root):
        self.root = Path(root)
        self.stop = threading.Event()
        self.thread = threading.Thread(
            target=self.loop, name="review-after-close", daemon=True
        )

    def loop(self):
        last = None
        while not self.stop.is_set():
            clock = now()
            archive = self.root / "refresh-history.sqlite3"
            if archive.is_file() and not "09:00" <= clock.strftime("%H:%M") < "15:10":
                try:
                    with closing(
                        sqlite3.connect(
                            archive.resolve().as_uri() + "?mode=ro", uri=True, timeout=2
                        )
                    ) as db:
                        frame = db.execute(
                            "SELECT id,day FROM frames ORDER BY id DESC LIMIT 1"
                        ).fetchone()
                    if frame and frame != last:
                        args = [
                            sys.executable,
                            "-m",
                            "short_term.review_sync",
                            "--root",
                            str(self.root),
                        ]
                        if frame[1] == clock.date().isoformat() and clock.hour >= 15:
                            args += ["--day", frame[1], "--market"]
                        for option, name in [
                            ("--legacy-db", "SHORT_TERM_REVIEW_LEGACY_DB"),
                            ("--calendar", "SHORT_TERM_REVIEW_CALENDAR"),
                        ]:
                            if os.environ.get(name):
                                args.extend([option, os.environ[name]])
                        with subprocess.Popen(args) as child:
                            while child.poll() is None and not self.stop.wait(1):
                                pass
                            if self.stop.is_set() and child.poll() is None:
                                child.terminate()
                            if child.wait() == 0:
                                last = frame
                except (sqlite3.Error, OSError) as exc:
                    print("复盘盘后任务待重试", type(exc).__name__, file=sys.stderr)
            self.stop.wait(300)

    def close(self):
        self.stop.set()
        self.thread.join(timeout=8)
