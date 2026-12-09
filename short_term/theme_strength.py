"""Archive Kaipanla interval leaders for the local close preview."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
import json
import math
from pathlib import Path
import sqlite3
import threading

from .clock import TZ
from .sources.kaipanla import _HIS, _HQ, code_value, number, source_date
from .ten_day_source import PreviewSource

FILE = "theme-strength.sqlite3"


def select_top(raw, closes):
    if len(closes) != 10 or not 100 <= len(raw) < 6000:
        raise ValueError("交易日或区间榜不全")
    ranked = []
    for r in raw:
        ranked.append(dict(code=code_value(r[0]), name=r[1],
                           strength=number(r[11]), interval=number(r[2])))
    if len({r["code"] for r in ranked}) != len(ranked):
        raise ValueError("区间榜代码重复")
    ranked.sort(key=lambda r:(-r["strength"],r["code"]))
    if ranked[2]["strength"] == ranked[3]["strength"]:
        raise ValueError("区间榜第三名并列")
    # The response may omit its dates. Check the interval against dated
    # daily changes, allowing for rounding of the two data feeds.
    matched = 0
    for row in ranked[:10]:
        code = row["code"]
        if all(code in c for c in closes):
            compounded = 100*(math.prod(1+c[code]/100 for c in closes)-1)
            if abs(compounded - row["interval"]) <= .03:
                matched += 1
    if matched < 8:
        raise ValueError(f"区间日期核对不足 {matched}/10")
    for r in ranked[:3]:
        r["change"] = closes[-1][r["code"]]
    return ranked[:3], matched


def archive(root):
    path = root / FILE
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        return {day:json.loads(body) for day,body in db.execute("SELECT day,body FROM daily")}


def backfill(root, start, end):
    existing = archive(root)
    with closing(sqlite3.connect((root/"review.sqlite3").resolve().as_uri()+"?mode=ro",uri=True)) as db:
        dates = [d for d, in db.execute("SELECT day FROM sessions WHERE day<=? ORDER BY day",(end,))]
        windows = [dates[i-9:i+1] for i,day in enumerate(dates)
                   if i>=9 and day>=start and day not in existing]
        daily = {}
        source = PreviewSource()
        for d in sorted({d for window in windows for d in window}):
            row = db.execute("SELECT body FROM facts WHERE day=?",(d,)).fetchone()
            boards = (json.loads(row[0]).get("strength") if row else None) or []
            if len(boards)<100 or any(b.get("change") is None for b in boards):
                boards = source.fetch_strength_board(d)
            daily[d] = {code_value(b["code"]):number(b["change"]) for b in boards}

    local = threading.local()
    def fetch(window):
        day = window[-1]
        try:
            if not hasattr(local,"source"):
                local.source = PreviewSource()
            now = datetime.now(TZ)
            current = day == now.date().isoformat()
            if current and now.strftime('%H:%M') < '15:10':
                raise ValueError('等待今日收盘')
            result = local.source._post(_HQ if current else _HIS,dict(c="StockLineData",a="GetInterviewsByDateZS",
                DStart=window[0],DEnd=day,st=6000,Index=0,Order=1,ZSType=7,Type=1,
                apiv="w47",VerSion="6.2.20.2"))
            for k,d in (("DStart",window[0]),("DEnd",day)):
                if k in result:
                    source_date(result[k],d)
            top,matched = select_top(result["List"],[daily[d] for d in window])
            return day,json.dumps(dict(start=window[0],top=top,matched=matched,
                source="开盘啦 GetInterviewsByDateZS × RealRankingInfo"),allow_nan=False)
        except Exception as exc:
            print(day,str(exc)[:120],flush=True)
            return day,None

    with closing(sqlite3.connect(root/FILE)) as db, ThreadPoolExecutor(3) as pool:
        db.execute("CREATE TABLE IF NOT EXISTS daily(day TEXT PRIMARY KEY, body TEXT NOT NULL)")
        for day,body in pool.map(fetch,windows):
            if body:
                with db:
                    db.execute("INSERT OR IGNORE INTO daily VALUES (?,?)",(day,body))
    print("archived",len(archive(root)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    parser.add_argument("start")
    parser.add_argument("end")
    args = parser.parse_args()
    backfill(args.root,args.start,args.end)
