"""Offline preparation of dated Shanghai, Shenzhen and Beijing A-share closes."""

import argparse
import csv
import json
import math
import os
import re
import sqlite3
import struct
import tempfile
import time
import zipfile
from collections import defaultdict
from contextlib import closing
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from .review_store import packed, valid_day

BAR = struct.Struct("<5If2I")
MARKETS = {"SZ": 0, "SH": 1, "BJ": 2}
SOURCE = "通达信沪深京日线（截至观察日前复权）"


def catalogue(path, supplement=None):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = {
            r["symbol"]: r for r in csv.DictReader(stream) if r["exchange"] in MARKETS
        }
    if supplement:
        with supplement.open(encoding="utf-8-sig", newline="") as stream:
            for r in csv.DictReader(stream):
                if r["exchange"] in MARKETS:
                    rows[r["symbol"]] = r
    if {r["exchange"] for r in rows.values()} != set(MARKETS):
        raise ValueError("证券名册缺少交易所")
    return rows


def collect_actions(catalog, archive_day, output, server):
    from xmtdx import Market, TdxClient
    from xmtdx.exceptions import TdxError

    host, port = server.rsplit(":", 1)
    with closing(sqlite3.connect(output)) as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS actions(symbol TEXT,asof TEXT,body TEXT,PRIMARY KEY(symbol,asof))"
        )
        done = {
            r[0]
            for r in db.execute(
                "SELECT symbol FROM actions WHERE asof=?", (archive_day,)
            )
        }
        client = TdxClient(
            host, int(port), timeout=6, auto_reconnect=False, max_attempts=1
        )
        try:
            client.connect()
            for symbol in sorted(catalog.keys() - done):
                code, market = symbol.split(".")
                try:
                    records = client.get_xdxr_info(Market(MARKETS[market]), code)
                except (OSError, TdxError):
                    client.close()
                    client.connect()
                    continue
                events = []
                for r in records:
                    if r.code != code or int(r.market) != MARKETS[market]:
                        raise ValueError("公司行为证券代码或市场不符")
                    if r.category in (1, 11, 12, 13, 14):
                        events.append(
                            [
                                date(r.year, r.month, r.day).isoformat(),
                                r.category,
                                r.fenhong,
                                r.peigujia,
                                r.songzhuangu,
                                r.peigu,
                            ]
                        )
                with db:
                    db.execute(
                        "INSERT OR REPLACE INTO actions VALUES(?,?,?)",
                        (symbol, archive_day, packed(events)),
                    )
                time.sleep(0.035)
        finally:
            client.close()


def reference_cents(previous, events):
    """Round the ex-rights reference to the A-share price tick before computing a return."""
    if len(events) == 0:
        return previous
    if len(events) != 1 or events[0][1] != 1:
        return None
    _, _, cash, rights_price, bonus, rights = events[0]
    vals = (cash, rights_price, bonus, rights)
    if any(v is None or not math.isfinite(v) or v < 0 for v in vals):
        return None
    cash, rights_price, bonus, rights = [Decimal(str(round(v, 7))) for v in vals]
    value = (Decimal(previous) - cash * 100 + rights_price * rights * 100) / (
        1 + bonus + rights
    )
    return (
        int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP)) if value > 0 else None
    )


def build(zip_path, catalog, action_db, calendar, start, end, output, reference=None):
    dates = [valid_day(d) for d in calendar if d <= end]
    if (
        dates != sorted(set(dates))
        or end not in dates
        or start not in dates
        or dates.index(start) < 20
    ):
        raise ValueError("需要覆盖首日前至少20个交易日的完整交易日历")
    dates = dates[dates.index(start) - 20 :]
    numbers = {int(d.replace("-", "")): i for i, d in enumerate(dates)}
    max_num = max(numbers)
    all_actions = {}
    with closing(
        sqlite3.connect(action_db.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        for symbol, body in db.execute(
            "SELECT symbol,body FROM actions WHERE asof=?", (end,)
        ):
            all_actions[symbol] = json.loads(body)
    checks = {}
    if reference:
        for day in dates:
            path = reference / (day + ".csv")
            if path.exists():
                with path.open(encoding="utf-8-sig", newline="") as fp:
                    prices = {}
                    for r in csv.DictReader(fp):
                        if (
                            r["trade_date"] != day.replace("-", "")
                            or r["symbol"] in prices
                        ):
                            raise ValueError(
                                f"{day} 交叉核验文件的交易日或证券重复异常"
                            )
                        pair = (float(r["close"]), float(r["pre_close"]))
                        if not all(math.isfinite(v) and v > 0 for v in pair):
                            raise ValueError(f"{day} 交叉核验价格异常")
                        prices[r["symbol"]] = pair
                    if not prices:
                        raise ValueError(f"{day} 交叉核验文件为空")
                    checks[day] = prices
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=output.parent, suffix=".sqlite3")
    os.close(fd)
    gaps = defaultdict(set)
    compared = defaultdict(int)
    seen = defaultdict(set)
    try:
        with closing(sqlite3.connect(tmp)) as db, db, zipfile.ZipFile(zip_path) as z:
            db.execute(
                "CREATE TABLE bars(day TEXT,code TEXT,name TEXT,price REAL,high REAL,change REAL,amount REAL,r10 REAL,r20 REAL,PRIMARY KEY(day,code)) WITHOUT ROWID"
            )
            db.execute("CREATE TABLE coverage(day TEXT PRIMARY KEY,body TEXT)")
            earliest = min(numbers)
            available = set(z.namelist())
            # Reconcile the security master against the archive itself. Current
            # stock lists frequently omit securities that delisted during replay.
            for name in sorted(available):
                match = re.fullmatch(r"(sh|sz|bj)/lday/\1(\d{6})\.day", name)
                if not match:
                    continue
                ex, c = match.groups()
                prefixes = {"sh": ("60", "68"), "sz": ("00", "30"), "bj": ("920",)}
                if c + "." + ex.upper() in catalog or not c.startswith(prefixes[ex]):
                    continue
                raw = z.read(name)
                if len(raw) >= BAR.size:
                    first = BAR.unpack_from(raw)[0]
                    last = BAR.unpack_from(raw, len(raw) - BAR.size)[0]
                    for i in range(20, len(dates)):
                        if first <= int(dates[i].replace("-", "")) and last >= int(
                            dates[i - 20].replace("-", "")
                        ):
                            gaps[dates[i]].add(c)
            for symbol, security in catalog.items():
                code, ex = symbol.split(".")
                market = ex.lower()
                listed = security["list_date"]
                removed = security.get("delist_date") or "99999999"
                if removed < dates[0].replace("-", "") or listed > end.replace("-", ""):
                    continue
                path = f"{market}/lday/{market}{code}.day"
                if path not in available:
                    for day in dates:
                        if listed <= day.replace("-", "") <= removed:
                            gaps[day].add(code)
                    continue
                records = z.read(path)
                if len(records) % BAR.size:
                    raise ValueError(f"{symbol} 日线长度异常")
                events = defaultdict(list)
                for e in all_actions.get(symbol, []):
                    events[e[0]].append(e)
                day_rows = {}
                previous = 0
                last_num = 0
                stock = []
                # Only decode the tail needed for this window plus a previous close.
                pos = len(records)
                while (
                    pos >= BAR.size
                    and struct.unpack_from("<I", records, pos - BAR.size)[0] >= earliest
                ):
                    pos -= BAR.size
                if pos:
                    previous = BAR.unpack_from(records, pos - BAR.size)[4]
                    last_num = BAR.unpack_from(records, pos - BAR.size)[0]
                prev_day = (
                    date.fromisoformat(str(last_num)).isoformat()
                    if last_num
                    else "0001-01-01"
                )
                first_base = (prev_day, previous)
                for num, op, hi, lo, cl, amount, vol, _ in BAR.iter_unpack(
                    memoryview(records)[pos:]
                ):
                    if num <= last_num:
                        raise ValueError(f"{symbol} 日线顺序异常")
                    last_num = num
                    if num > max_num:
                        break
                    if num not in numbers:
                        raise ValueError(f"{symbol} 行情日期未在交易日历内 {num}")
                    i = numbers[num]
                    day = dates[i]
                    if not 0 < lo <= min(op, cl) <= max(
                        op, cl
                    ) <= hi or not math.isfinite(amount):
                        raise ValueError(f"{symbol} {day} 价格异常")
                    if not vol:
                        continue
                    seen[day].add(symbol)
                    affected = [
                        event
                        for dt, items in events.items()
                        if prev_day < dt <= day
                        for event in items
                    ]
                    ref = (
                        reference_cents(previous, affected)
                        if previous and symbol in all_actions
                        else None
                    )
                    verified = checks.get(day, {}).get(symbol)
                    if verified:
                        if abs(verified[0] - cl / 100) > 0.005:
                            raise ValueError(f"{day} {symbol} 两个来源的收盘价不符")
                        else:
                            checked = round(verified[1] * 100)
                            if checked > 0:
                                ref = checked
                                compared[day] += 1
                    day_rows[i] = (
                        cl,
                        hi,
                        round(100 * (cl / ref - 1), 2) if ref and ref > 0 else None,
                        amount,
                    )
                    previous = cl
                    prev_day = day
                # A suspension on the end date preserves an interval return. Never
                # turn the last trade into a fabricated end-day close or daily change.
                closes = []
                latest = first_base
                window_events = sorted(
                    (dt, items)
                    for dt, items in events.items()
                    if first_base[0] < dt <= end
                )
                for i, day in enumerate(dates):
                    bar = day_rows.get(i)
                    if bar:
                        latest = (day, bar[0])
                    closes.append(latest)
                    if day < start or day.replace("-", "") >= removed:
                        continue
                    returns = []
                    for n in (10, 20):
                        base_day, base_price = closes[i - n]
                        if (
                            listed > dates[i - n].replace("-", "")
                            or latest[0] <= dates[i - n]
                        ):
                            returns.append(None)
                            continue
                        adjusted = base_price if symbol in all_actions else None
                        for dt, items in window_events:
                            if adjusted and base_day < dt <= latest[0]:
                                adjusted = reference_cents(adjusted, items)
                        if not adjusted:
                            gaps[day].add(code)
                        returns.append(
                            round(100 * (latest[1] / adjusted - 1), 8)
                            if adjusted
                            else None
                        )
                    if bar or any(x is not None for x in returns):
                        price, high, change, amount = bar or (None, None, None, None)
                        stock.append(
                            (
                                day,
                                code,
                                security["name"],
                                price / 100 if price else None,
                                high / 100 if high else None,
                                change,
                                amount,
                                *returns,
                            )
                        )
                db.executemany("INSERT INTO bars VALUES(?,?,?,?,?,?,?,?,?)", stock)
            for day in dates[dates.index(start) :]:
                if day in checks:
                    gaps[day].update(
                        s.split(".")[0] for s in checks[day].keys() - seen[day]
                    )
                markets = {
                    ex: sum(s.endswith("." + ex) for s in seen[day]) for ex in MARKETS
                }
                db.execute(
                    "INSERT INTO coverage VALUES(?,?)",
                    (
                        day,
                        packed(
                            dict(
                                markets=markets,
                                compared=compared[day],
                                gaps=sorted(gaps[day]),
                                source=SOURCE,
                            )
                        ),
                    ),
                )
            if not all(seen[d] for d in dates if d >= start):
                raise ValueError("日线包未覆盖完整请求区间")
        os.replace(tmp, output)
    finally:
        Path(tmp).unlink(missing_ok=True)


def apply_day(store, archive, day):
    """Fill missing public inputs; keep each available original vendor ranking."""
    if not archive.is_file():
        return False
    with closing(
        sqlite3.connect(archive.resolve().as_uri() + "?mode=ro", uri=True)
    ) as src:
        src.row_factory = sqlite3.Row
        record = src.execute("SELECT body FROM coverage WHERE day=?", (day,)).fetchone()
        if not record:
            return False
        meta = json.loads(record[0])
        rows = src.execute(
            "SELECT * FROM bars WHERE day=? ORDER BY code", (day,)
        ).fetchall()
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        universe = store.get(db, "universe", day, {})
        dest = universe.setdefault("rows", {})
        heights = store.get(db, "heights", day, {})
        universe["tdx_coverage"] = meta
        universe.setdefault("scope", "通达信沪深京 A 股日线；题材归属按当日已归档资料")
        existing_codes = {r["code"] for r in rows}
        for c in dest.keys() - existing_codes:
            item = dest[c]
            for field in item.pop("tdx_fields", []):
                item.pop(field, None)
            item.pop("tdx_checked", None)
        for row in rows:
            item = dest.setdefault(
                row["code"], dict(code=row["code"], name=row["name"])
            )
            item["tdx_checked"] = not meta["gaps"]
            for target, field in (
                ("change", "change"),
                ("price", "price"),
                ("return_10d", "r10"),
                ("return_20d", "r20"),
            ):
                sources = item.get("tdx_fields", [])
                if item.get(target) is None or target in sources:
                    item[target] = row[field]
                    if row[field] is not None and target not in sources:
                        item.setdefault("tdx_fields", []).append(target)
        for days, key in ((10, "ten"), (20, "twenty")):
            existing = heights.get(key) or {}
            if existing and existing.get("source") != SOURCE:
                continue
            heights.pop(key, None)
            eligible = [r for r in rows if r[f"r{days}"] is not None]
            if eligible and not meta["gaps"] and all(meta["markets"].values()):
                best = max(r[f"r{days}"] for r in eligible)
                tied = [r for r in eligible if r[f"r{days}"] == best]
                heights[key] = dict(
                    code=tied[0]["code"],
                    name="、".join(r["name"] for r in tied),
                    **{f"return_{days}d": round(best, 2)},
                    source=SOURCE,
                    count=len(eligible),
                )
        store.put(db, "universe", day, universe)
        store.put(db, "heights", day, heights)
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="准备通达信沪深京 A 股盘后复盘数据")
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument(
        "--delisted",
        type=Path,
        help="交易所补充名册 CSV：symbol,exchange,name,list_date,delist_date",
    )
    parser.add_argument("--actions", type=Path, required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument(
        "--server", help="通达信行情服务器 host:port，更新当期证券公司行为缓存"
    )
    parser.add_argument("--zip", type=Path)
    parser.add_argument("--calendar", type=Path)
    parser.add_argument("--start")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--reference", type=Path)
    args = parser.parse_args()
    catalog = catalogue(args.catalog, args.delisted)
    if args.server:
        collect_actions(catalog, valid_day(args.end), args.actions, args.server)
    if args.zip:
        if not (args.calendar and args.start and args.output):
            parser.error("生成日线库需要 --calendar --start --output")
        build(
            args.zip,
            catalog,
            args.actions,
            json.loads(args.calendar.read_text(encoding="utf-8-sig")),
            valid_day(args.start),
            valid_day(args.end),
            args.output,
            args.reference,
        )
