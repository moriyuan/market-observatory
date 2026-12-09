"""Dated Kaipanla non-ST limit counts for the close preview."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from pathlib import Path
import sqlite3
import threading

from .sources.base import SourceError
from .clock import TZ
from .sources.kaipanla import _HIS, _HQ, source_date
from .ten_day_source import PreviewSource

FILE = "non-st-limits.sqlite3"


def parse(packet, day):
    source_date(packet.get("date"), day)
    counts = []
    for key in ("ZT", "DT"):
        raw = [str(packet["info"][prefix + key]) for prefix in ("", "ST", "SJ")]
        if not all(x.isdecimal() for x in raw):
            raise ValueError("涨跌停家数无效")
        total, st, normal = map(int, raw)
        if total != st + normal:
            raise ValueError("ST 与非 ST 合计不符")
        counts.extend((total, st, normal))
    return counts


def archive(root):
    path = root / FILE
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return {r["day"]: dict(r) for r in db.execute("SELECT * FROM daily")}


def backfill(root, start, end):
    existing = archive(root)
    with closing(sqlite3.connect((root/"review.sqlite3").resolve().as_uri()+"?mode=ro", uri=True)) as db:
        days = [day for day, in db.execute(
            "SELECT day FROM sessions WHERE day BETWEEN ? AND ? ORDER BY day", (start, end))
            if day not in existing]
    local = threading.local()

    def fetch(day):
        if not hasattr(local, "source"):
            local.source = PreviewSource()
        try:
            current = day == datetime.now(TZ).date().isoformat()
            packet = local.source._post(_HQ if current else _HIS, dict(
                c="HomeDingPan" if current else "HisHomeDingPan", a="ZhangFuDetail" if current else "HisZhangFuDetail",
                Date=day, Day=day, apiv="w47", VerSion="6.2.20.2"))
            if current:
                stamp = datetime.fromtimestamp(int(packet["time"]), TZ)
                if stamp.date().isoformat()!=day or stamp.hour<15:
                    raise ValueError("未取得同日收盘时间戳")
            return [day, *parse(packet, day)]
        except (SourceError, KeyError, TypeError, ValueError, OSError) as exc:
            print(day, str(exc)[:120], flush=True)
            return None

    with closing(sqlite3.connect(root/FILE)) as db, ThreadPoolExecutor(3) as pool:
        db.execute("""CREATE TABLE IF NOT EXISTS daily(
            day TEXT PRIMARY KEY, total_up INTEGER, st_up INTEGER, lu INTEGER,
            total_down INTEGER, st_down INTEGER, ld INTEGER)""")
        for row in pool.map(fetch, days):
            if row:
                with db:
                    db.execute("INSERT OR IGNORE INTO daily VALUES(?,?,?,?,?,?,?)", row)
    print("archived", len(archive(root)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("start")
    parser.add_argument("end")
    args = parser.parse_args()
    backfill(args.root, args.start, args.end)
