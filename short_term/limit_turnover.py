"""Separate close-only, auditable turnover archive. Amounts in yuan."""
from contextlib import closing
from datetime import datetime, timedelta
import json
import sqlite3
from statistics import mean

from .sources.kaipanla import _HIS, TZ, code_value, number, source_date

FILE = "limit-turnover.sqlite3"


def collect(source, day, fact):
    source_date(fact["date"], day)
    expected = fact["limit_up"]
    codes = {code_value(x["code"]) for x in fact["stocks"]}
    if not codes or len(codes) != len(fact["stocks"]) or len(codes) > expected:
        raise ValueError("涨停名单无效")
    origin = "复盘"
    if len(codes) < expected:
        origin += "+梯队"
        for group in range(1, 6):
            codes.update(code_value(x["code"]) for x in source.fetch_limit_group(day, group))
    if len(codes) != expected:
        raise ValueError(f"涨停名单 {len(codes)}/{expected}")

    raw = source._post(_HIS, dict(c="StockLineData", a="GetInterviewsByDateStock",
        DStart=day, DEnd=day, Index=0, st=6000, Type=2, Order=1, apiv="w41", VerSion="5.20.0.8"))
    for key in ("Day", "Date", "DStart", "DEnd"):
        if key in raw:
            source_date(raw[key], day)
    quotes = {code_value(r[0]): (number(r[8]), number(r[3])) for r in raw["List"]}
    if not 4000 < len(quotes) == len(raw["List"]) < 6000:
        raise ValueError("单日行情数量异常")
    # Some responses omit the date. Cross-check against dated close observations.
    references = fact.get("leaders_wind") or fact.get("leaders_popular_core") or {}
    pairs = [(quotes[c][1], v) for c, v in references.items() if c in quotes]
    if pairs and any(abs(a-b) > .101 for a,b in pairs):
        raise ValueError("当日龙头涨幅核对失败")
    amounts = {}
    timed = {r["code"] for r in fact["stocks"] if r.get("time")}
    anomalies = []
    for c in sorted(codes):
        if c not in quotes:
            raise ValueError(f"缺报价 {c}")
        amt, change = quotes[c]
        if amt <= 0 or int(amt) != amt:
            raise ValueError(f"涨停报价异常 {c}")
        if change <= 0:
            # Resumptions can lack a comparable prior close. Use the dated
            # pool to classify the stock, and keep the discrepancy auditable.
            if c not in timed or len(pairs) < 3:
                raise ValueError(f"涨停记录待核对 {c}")
            anomalies.append(c)
        amounts[c] = int(amt)
    if len(pairs) < 3 and (len(codes) < 10 or mean(quotes[c][1] for c in codes) < 4):
        raise ValueError("日期核对样本不足")
    note = " · 区间涨幅异常，按收盘名单 " + ",".join(anomalies) if anomalies else ""
    return amounts, "开盘啦 " + origin + " × 单日成交额" + note


def save(root, day, amounts, source):
    if not amounts or any(type(v) is not int or v <= 0 for v in amounts.values()):
        raise ValueError("缺少有效成交额")
    with closing(sqlite3.connect(root / FILE, timeout=20)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS daily(
            day TEXT PRIMARY KEY, total_yuan INTEGER NOT NULL, members TEXT NOT NULL,
            source TEXT NOT NULL, saved_at TEXT NOT NULL)""")
        db.execute("INSERT OR REPLACE INTO daily VALUES(?,?,?,?,?)",
                   (day, sum(amounts.values()), json.dumps(amounts), source, datetime.now(TZ).isoformat()))


def totals(root):
    path = root / FILE
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        return dict(db.execute("SELECT day,total_yuan FROM daily"))


def member_lists(root, start, end):
    path = root / FILE
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        return {d:set(json.loads(m)) for d,m in db.execute(
            "SELECT day,members FROM daily WHERE day BETWEEN ? AND ?",(start,end))}


def catch_up(root, clock, stop):
    """Check recent weekday closes even if no intraday frames were recorded."""
    from .sources.base import SourceError
    from .ten_day_source import PreviewSource
    from .wind_source import WindSource

    saved = totals(root)
    source = PreviewSource()
    for offset in range(10):
        stamp = clock.date() - timedelta(days=offset)
        day = stamp.isoformat()
        if stop.is_set():
            break
        if day in saved or stamp.weekday() >= 5 or (not offset and clock.hour < 16):
            continue
        try:
            packet = source.fetch_resumption(day, allow_partial=True)
            rows = {x["code"]: dict(code=x["code"], time=x["first_time"])
                    for theme in packet["themes"] for x in theme["stocks"]}
            wind = WindSource().wind(day, historical=bool(offset))
            source_date(wind["day"],day)
            if not wind.get("verified") or not wind.get("complete"):
                raise ValueError("缺少当日校验行情")
            fact = dict(date=packet["date"], limit_up=packet["stats"]["limit_up"],
                        stocks=list(rows.values()), leaders_wind={x["code"]:x["change"] for x in wind["rows"]})
            save(root,day,*collect(source,day,fact))
        except (SourceError, ValueError, KeyError, IndexError, TypeError, OSError) as exc:
            print(day, "涨停成交额未归档", str(exc)[:120], flush=True)
