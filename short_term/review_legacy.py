"""Read-only compatibility with historical sector-dashboard close snapshots."""

import json
import sqlite3
from contextlib import closing

from .review_score import _ice_dims, _climax_dims, _sum


def hs_stock(row):
    return str(row["code"]).startswith(("00", "30", "60", "68"))


class Legacy:
    def __init__(self, path):
        self.path = path

    def connect(self):
        db = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        return closing(db)

    def dates(self):
        with self.connect() as db:
            return db.execute(
                "SELECT DISTINCT trade_date,mode FROM snapshots WHERE mode='close' ORDER BY trade_date"
            ).fetchall()

    def snapshot(self, kind, day, mode):
        with self.connect() as db:
            row = db.execute(
                "SELECT id,payload FROM snapshots WHERE kind=? AND trade_date=? AND mode=? ORDER BY id DESC LIMIT 1",
                (kind, day, mode),
            ).fetchone()
            return (
                dict(id=row["id"], payload=json.loads(row["payload"])) if row else None
            )


def _leaders_change(store, date, prev_streak):
    # The live leader_stocks table is mutable. For historical replay use a dated membership
    # snapshot when available. An explicitly empty pool activates the legacy fallback.
    pool = store.snapshot("emotion_leaders", date, "close")
    if pool is None:
        return None, "历史情绪核心池名单缺失"
    candidates = [r["code"] for r in pool["payload"].get("rows", [])]
    note = "emotion_pool" if candidates else "kline_streak"
    codes = candidates or [c for c, n in (prev_streak or {}).items() if n >= 2]
    snap = store.snapshot("stocks", date, "close")
    today = _valid_hs(snap["payload"]["rows"]) if snap else {}
    return [
        (today[c]["change"], _limit_down(today[c])) for c in codes if c in today
    ], note


def _threshold(row):
    """涨停幅度近似阈值（百分数）。"""
    code = str(row.get("code") or "")
    name = str(row.get("name") or "").upper()
    if "ST" in name:
        return 4.8
    if code.startswith(("300", "301", "688", "689")):
        return 19.8
    if code.startswith(("8", "4", "920")):
        return 29.8
    return 9.8


def _is_st(row):
    return "ST" in str(row.get("name") or "").upper()


def _no_limit(row):
    """当日无涨跌幅限制（新股上市初期、复牌首日等）：涨跌幅超出制度阈值 1.5 倍。

    这类异动不是真涨停/跌停，计入会污染涨跌停统计、连板重建与龙头均值。
    """
    change = row.get("change")
    if change is None:
        return False
    return abs(change) > _threshold(row) * 1.5


def _valid_hs(rows):
    """沪深、非 ST、行情有效、当日有涨跌幅限制的股票行。"""
    seen = {}
    for r in rows:
        if (
            hs_stock(r)
            and not _is_st(r)
            and not _no_limit(r)
            and r.get("change") is not None
            and r.get("price")
        ):
            seen[r["code"]] = r
    return seen


def _sealed(row):
    return row["change"] >= _threshold(row)


def _limit_down(row):
    return row["change"] <= -_threshold(row)


def _broken(row):
    """炸板近似：盘中最高触及涨停价但收盘未封。prev_close 由收盘涨跌幅反推。"""
    thr = _threshold(row)
    high, close, change = row.get("high"), row.get("price"), row.get("change")
    if not high or not close or change is None or change >= thr:
        return False
    prev = close / (1 + change / 100) if change > -100 else None
    if not prev:
        return False
    return high >= prev * (1 + thr / 100) * 0.999


def _drawdown(row):
    high, close = row.get("high"), row.get("price")
    if not high or not close or high <= 0:
        return None
    return (high - close) / high * 100


def _kline_stats(rows):
    """日 K 近似统计：涨停/跌停/炸板/大面 + 涨停股成交额。"""
    ups = _valid_hs(rows)
    sealed = [r for r in ups.values() if _sealed(r)]
    limit_dn = [r for r in ups.values() if _limit_down(r)]
    broken = [r for r in ups.values() if _broken(r)]
    drawdowns = [r for r in ups.values() if (_drawdown(r) or 0) >= 10]
    lu_amount = (
        sum(r["amount"] for r in sealed)
        if all(r.get("amount") is not None for r in sealed)
        else None
    )
    highs_present = bool(ups) and all(_drawdown(r) is not None for r in ups.values())
    return {
        "limit_up": len(sealed),
        "limit_down": len(limit_dn),
        "broken": len(broken) if highs_present else None,
        "drawdown": len(drawdowns) if highs_present else None,
        "sealed_codes": {r["code"] for r in sealed},
        "lu_amount": lu_amount,
    }


def _streaks(store, dates):
    """逐日扫描 stocks 快照，重建每只股票到当天为止的连板数。

    返回 {date: {code: streak}}（仅含当日涨停的票）。
    """
    result, cur = {}, {}
    for d in sorted(dates):
        snap = store.snapshot("stocks", d, "close")
        rows = (snap["payload"].get("rows") if snap else None) or []
        sealed = {c for c, r in _valid_hs(rows).items() if _sealed(r)}
        cur = {c: cur.get(c, 0) + 1 for c in sealed}
        result[d] = dict(cur)
    return result


def _streak_span(store, start, end=None):
    """连板统计用的交易日序列（升序）：start 之前 30 个 stocks 收盘交易日起，
    至 end（默认 start）止。只含真实交易日——连板跨周末/假期延续。
    （30 个交易日 ≈ 42 个自然日，覆盖 STREAK_DAYS 的回看语义。）"""
    with store.connect() as db:
        tdays = [
            r[0]
            for r in db.execute(
                "SELECT trade_date FROM snapshots WHERE kind='stocks' AND mode='close'"
                " AND trade_date<=? GROUP BY trade_date ORDER BY trade_date",
                (end or start,),
            ).fetchall()
        ]
    lead = [d for d in tdays if d < start][-30:]
    return lead + [d for d in tdays if d >= start]


def _breadth(store, date):
    snap = store.snapshot("market", date, "close")
    if not snap:
        return None
    payload = snap["payload"]
    stats = payload.get("stats") or {}
    return stats.get("up"), stats.get("down")


def _pool_stats(store, date):
    """pools 快照的精确统计（近两周）。无快照返回 None。"""
    snap = store.snapshot("pools", date, "close")
    if not snap:
        return None
    stats = snap["payload"].get("stats") or {}
    if any(stats.get(k) is None for k in ("limit_up", "limit_down", "broken")):
        return None
    return {k: stats.get(k) for k in ("limit_up", "limit_down", "broken", "max_boards")}


def _yday_perf(store, date, rows, prev_streak):
    """昨日涨停/连板股的今日均涨幅（赚钱效应/亏钱效应）。

    昨日涨停名单按昨日 stocks 快照的日 K 近似口径（已过滤无涨跌幅限制异动），
    昨日连板名单取 prev_streak 中 streak≥2 的股票；今日涨跌幅取今日有效报价。
    返回 {'lu': (avg, n), 'streak': (avg, n)}，缺数据或样本为空对应项为 None。
    """
    if not rows:
        return None
    with store.connect() as db:
        r = db.execute(
            "SELECT MAX(trade_date) d FROM snapshots "
            "WHERE kind='stocks' AND mode='close' AND trade_date<?",
            (date,),
        ).fetchone()
    if not r or not r["d"]:
        return None
    prev_snap = store.snapshot("stocks", r["d"], "close")
    prev_rows = (prev_snap["payload"].get("rows") if prev_snap else None) or []
    if not prev_rows:
        return None
    today = _valid_hs(rows)
    out = {}
    sealed = _kline_stats(prev_rows)["sealed_codes"]
    lu_changes = [today[c]["change"] for c in sealed if c in today]
    out["lu"] = (
        (round(sum(lu_changes) / len(lu_changes), 2), len(lu_changes))
        if lu_changes
        else None
    )
    st_codes = [c for c, s in (prev_streak or {}).items() if s >= 2]
    st_changes = [today[c]["change"] for c in st_codes if c in today]
    out["streak"] = (
        (round(sum(st_changes) / len(st_changes), 2), len(st_changes))
        if st_changes
        else None
    )
    return out


def _abnormal_height(store, date, rows):
    """绕异动高度股家数：当日存在 10 日涨幅 ≥100% 或 30 日涨幅 ≥200% 的个股。

    监管严、连板高度难拓开时，资金常用「断板走趋势」绕开异动监管线打高度，
    这类票是高度的替代信号。基准日为前第 10 / 第 30 个收盘日（stocks 快照）。
    数据不足（前序快照 <10 天）返回 0。
    """
    if not rows:
        return 0
    with store.connect() as db:
        prev_days = [
            r["trade_date"]
            for r in db.execute(
                "SELECT DISTINCT trade_date FROM snapshots "
                "WHERE kind='stocks' AND mode='close' AND trade_date<? "
                "ORDER BY trade_date DESC LIMIT 30",
                (date,),
            ).fetchall()
        ]
    if len(prev_days) < 10:
        return 0
    # 今日侧排除无涨跌幅限制的异动行（新股/复牌首日暴涨不是绕异动高度）
    today_px = {
        r["code"]: r["price"] for r in rows if r.get("price") and not _no_limit(r)
    }

    def _px_map(day):
        snap = store.snapshot("stocks", day, "close")
        prows = (snap["payload"].get("rows") if snap else None) or []
        return {r["code"]: r["price"] for r in prows if r.get("price")}

    d10 = _px_map(prev_days[9])
    hit = {c for c, p in today_px.items() if d10.get(c) and p / d10[c] - 1 >= 1.0}
    if len(prev_days) >= 30:
        d30 = _px_map(prev_days[29])
        hit |= {c for c, p in today_px.items() if d30.get(c) and p / d30[c] - 1 >= 2.0}
    return len(hit)


def compute(store, date, prev_streak=None, today_streak=None, prev5=None):
    """计算某一天的冰点分/高潮分，返回落库行 dict；数据不足返回 None。

    prev5: 近 5 个收盘日的 [(limit_up, limit_down, lu_amount|None), ...]，
    用于涨停/跌停放大维度与涨停成交额加成。
    """
    breadth = _breadth(store, date)
    snap = store.snapshot("stocks", date, "close")
    if not breadth and not snap:
        return None
    rows = (snap["payload"].get("rows") if snap else None) or []
    kstats = _kline_stats(rows) if _valid_hs(rows) else None
    pstats = _pool_stats(store, date)
    source = "pool" if pstats else "kline"

    boards = None
    max_boards = None
    if pstats:
        boards = {
            "limit_up": pstats["limit_up"],
            "limit_down": pstats["limit_down"],
            "broken": pstats["broken"],
            "drawdown": kstats["drawdown"] if kstats else None,
            "lu_amount": kstats["lu_amount"] if kstats else None,
        }
        max_boards = pstats["max_boards"]
    elif kstats:
        boards = kstats
        if today_streak is not None:
            max_boards = max(today_streak.values(), default=0)
    if boards and boards.get("drawdown") is None:
        boards = dict(boards, drawdown=kstats["drawdown"] if kstats else None)

    leaders, leaders_note = _leaders_change(store, date, prev_streak)

    promote = None
    if kstats is not None and prev_streak:
        # 连板晋级率：昨日连板股（streak>=2，样本 >=2 只）今日仍在涨停的比例
        cands = [c for c, s in prev_streak.items() if s >= 2]
        if len(cands) >= 2:
            hit = sum(1 for c in cands if c in kstats["sealed_codes"])
            promote = (hit / len(cands) * 100, len(cands))

    prev5_lu = [t[0] for t in (prev5 or [])]
    prev5_ld = [t[1] for t in (prev5 or [])]
    prev5_amt = [t[2] for t in (prev5 or []) if t[2] is not None]
    yday = _yday_perf(store, date, rows, prev_streak)
    abnormal = _abnormal_height(store, date, rows)
    hi3 = None
    if kstats is not None and today_streak is not None:
        hi3 = sum(1 for s in today_streak.values() if s >= 3)
    ice_dims = _ice_dims(
        breadth, boards, leaders, leaders_note, prev5_ld=prev5_ld, yday=yday
    )
    climax_dims = _climax_dims(
        breadth,
        boards,
        leaders,
        leaders_note,
        max_boards,
        promote=promote,
        prev5_lu=prev5_lu,
        prev5_lu_amount=prev5_amt,
        yday=yday,
        abnormal=abnormal,
        hi3=hi3,
    )
    revision = 0
    msnap = store.snapshot("market", date, "close")
    if msnap:
        revision = msnap["id"]
    return {
        "trade_date": date,
        "ice": _sum(ice_dims),
        "climax": _sum(climax_dims),
        "subs": json.dumps(
            {"ice": ice_dims, "climax": climax_dims}, ensure_ascii=False
        ),
        "source": source,
        "revision": revision,
    }


def _lu_ld_of(row):
    """从缓存行的 subs JSON 提取 (涨停数, 跌停数, 涨停成交额元|None)；解析失败返回 None。"""
    try:
        subs = json.loads(row["subs"])
    except (TypeError, ValueError):
        return None
    lu = ld = amt = None
    for d in subs.get("climax") or []:
        if d.get("key") == "limit_up":
            lu = d.get("input")
            if d.get("lu_amount") is not None:
                amt = d["lu_amount"] * 1e8  # subs 里存亿元，还原为元
    for d in subs.get("ice") or []:
        if d.get("key") == "limit_down":
            ld = d.get("input")
    if lu is None or ld is None:
        return None
    return lu, ld, amt
