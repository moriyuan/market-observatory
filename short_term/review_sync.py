"""Build review data after the close, outside the web request process."""

import argparse
import gzip
import json
import os
import sqlite3
import zlib
from contextlib import closing
from datetime import datetime
from pathlib import Path

from .clock import TZ
from .review_score import _ice_dims, _climax_dims, _sum
from .review_store import ReviewStore, valid_day
from .review_quotes import enrich_turnover
from .review_indices import archive_indices
from .sources.base import SourceError
from .ten_day_source import PreviewSource
from .review_tdx import SOURCE as TDX_SOURCE, apply_day
from .review_themes import enrich_themes


def save_scores(store, rows, *, fill_only=False):
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        for row in rows:
            day = valid_day(row["date"])
            if not isinstance(row.get("subs"), dict):
                raise ValueError("旧日分缺少分项")
            if fill_only and store.get(db, "scores", day, {}).get("published"):
                continue
            store.put(
                db,
                "scores",
                day,
                {**row, "version": "legacy-2026-11-10", "published": True},
            )
            old = store.get(db, "heights", day, {})
            for dim in row["subs"].get("climax", []):
                if dim["key"] == "max_boards" and old.get("boards") is None:
                    old["boards"] = dim["input"]
            store.put(db, "heights", day, old)


def import_board_history(store, rows, *, fill_only=False):
    """Pair each legacy chart value with its original tied leaders and source."""
    sources = {"pool": "原系统收盘涨停池", "kline": "原系统日 K 近似回补"}
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        for row in rows:
            day = valid_day(row["date"])
            tiers = row.get("tiers") or []
            if not tiers or row.get("source") not in sources:
                continue
            top = tiers[0]
            boards, names = top.get("boards"), top.get("names")
            if type(boards) is not int or boards < 1 or not isinstance(names, list):
                continue
            names = list(
                dict.fromkeys(
                    n.strip() for n in names if isinstance(n, str) and n.strip()
                )
            )
            if not names:
                continue
            fact = store.get(db, "facts", day, {})
            h = store.get(db, "heights", day, {})
            if fill_only and (h.get("leaders") or (h.get("board_source") and h.get("boards") != boards)):
                continue
            if fact.get("complete") and fact.get("highest") is not None:
                if h.get("leaders") or h.get("boards") != boards:
                    continue
            h.update(boards=boards, leaders=names, board_source=sources[row["source"]])
            store.put(db, "heights", day, h)


def close_facts(view):
    day = valid_day(view["date"])
    stamp = datetime.fromisoformat(view["capturedAt"]).astimezone(TZ)
    if stamp.date().isoformat() != day or stamp.hour < 15 or view.get("noData"):
        raise ValueError("尚无当日收盘快照")
    if view.get("ladderState") in ("retained", "pending"):
        raise ValueError("本轮未获得收盘涨停池")
    pool_at = view.get("ladderAsOf") or max(
        ((s.get("quote") or {}).get("observed_at") or "" for s in view.get("stocks", [])), default=""
    )
    if pool_at:
        sampled = datetime.fromisoformat(pool_at).astimezone(TZ)
        if sampled.date() != stamp.date() or sampled.hour < 15:
            raise ValueError("涨停池采样早于当日收盘")
    stocks = []
    for s in view.get("stocks", []):
        quote = s.get("quote") or {}
        stocks.append(
            dict(
                code=s["code"],
                name=s["name"],
                theme=s.get("theme") or "待归类",
                boards=s.get("boards"),
                time=s.get("limit_time"),
                change=quote.get("change"),
                amount=quote.get("amount"),
                reason=quote.get("reason"),
                price=quote.get("price"),
            )
        )
    market = view.get("market", {})
    stats = view.get("riseFall", {})
    return dict(
        date=day,
        at=view["capturedAt"],
        source=view.get("source", "开盘啦"),
        stocks=stocks,
        complete=view.get("ladderComplete") is True,
        strength=[
            {k: b.get(k) for k in ("name", "rank", "strength", "code")}
            for b in view.get("boards", [])[:5]
        ],
        up=market.get("SZJS"),
        down=market.get("XDJS"),
        limit_up=stats.get("limit_up"),
        limit_down=stats.get("limit_down"),
        broken=stats.get("failed_limit"),
        highest=view.get("emotion", {}).get("highest"),
        calendar=(view.get("tenDay") or {}).get("trading_days", []),
    )


def ingest(store, fact, ranking=None, *, fill_only=False, partial_frame=False):
    day = fact["date"]
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        if fill_only and store.get(db, "facts", day):
            return
        old = store.get(db, "facts", day, {})
        if partial_frame and old:
            if old.get("complete") or not fact.get("at") or fact["at"] < (old.get("at") or ""):
                return
            prior_codes = {s["code"] for s in old.get("stocks", [])}
            new_codes = {s["code"] for s in fact["stocks"]}
            if not prior_codes < new_codes:
                return
        fact = {**{k: v for k, v in old.items() if k.startswith(("legacy_", "kline_", "leaders_")) or k == "emotion_pool"}, **fact}
        store.put(db, "facts", day, fact)
        store.calendar(db, fact.get("calendar", []))
        h = store.get(db, "heights", day, {})
        if fact.get("highest") is not None:
            h["boards"] = fact["highest"]
            h["board_source"] = fact.get("source") or "收盘快照"
            if not fact.get("complete"):
                h["board_source"] += "（个股名单部分覆盖）"
            h["leaders"] = [
                s["name"] for s in fact["stocks"] if s.get("boards") == h["boards"]
            ]
        if ranking and ranking.get("end") == day and ranking.get("rows"):
            h["ten"] = ranking["rows"][0]
        store.put(db, "heights", day, h)


def import_close_history(store, path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8-sig") as stream:
        packet = json.load(stream)
    rows = packet["rows"]
    days = {valid_day(fact["date"]) for fact in rows}
    if len(days) != len(rows):
        raise ValueError("收盘历史出现重复日期")
    universes = packet.get("universes", {})
    if not universes.keys() <= days:
        raise ValueError("报价日期与收盘历史不符")
    for fact in rows:
        day = valid_day(fact["date"])
        stocks = fact["stocks"]
        codes = {s["code"] for s in stocks}
        expected = fact.get("limit_up")
        complete = fact.get("complete")
        if (
            type(expected) is not int
            or type(complete) is not bool
            or len(codes) != len(stocks)
            or len(codes) > expected
            or (len(codes) == expected) != complete
            or not fact.get("source")
            or any(not s.get("name") or not s.get("theme") for s in stocks)
        ):
            raise ValueError(f"{day} 收盘涨停池校验失败")
    for fact in rows:
        ingest(store, fact, fill_only=True)
    # Retain the dated stock quotes used by the original close-pool calculations.
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        for day, universe in universes.items():
            if not store.get(db, "universe", day):
                store.put(db, "universe", day, universe)


def ingest_archive(store, root):
    path = root / "refresh-history.sqlite3"
    if not path.is_file():
        return
    with (
        closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as src,
        store.connect() as db,
    ):
        cursor = db.execute("SELECT value FROM sync_state WHERE key='frame'").fetchone()
        after = int(cursor[0]) if cursor else 0
        days = src.execute(
            "SELECT day,MAX(id) FROM frames WHERE id>? GROUP BY day ORDER BY day",
            (after,),
        ).fetchall()
    for day, last in days:
        with closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as src:
            rows = src.execute(
                """SELECT b.body FROM frames f JOIN blobs b ON b.sha=f.view_hash
                WHERE f.day=? AND f.id>? AND f.id<=? ORDER BY f.id DESC""",
                (day, after, last),
            )
            for (blob,) in rows:
                view = json.loads(zlib.decompress(blob))
                try:
                    fact = close_facts(view)
                except ValueError:
                    continue
                if fact["complete"]:
                    ingest(store, fact, view.get("tenDay"))
                    break
                ingest(store, fact, view.get("tenDay"), partial_frame=True)
    if days:
        with store.connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO sync_state VALUES('frame',?)",
                (str(max(v for _, v in days)),),
            )


def fetch_market(store, source, day):
    # All three intervals use the same date, universe and definition from the provider.
    windows = {}
    with store.connect() as db:
        sessions = [day]
        while len(sessions) < 30:
            prior, _ = store.neighbors(db, sessions[-1])
            if not prior:
                break
            sessions.append(prior)
    if len(sessions) >= 20 and sessions[0] == day:
        source._ranking_calendar = (day, sessions)
    for window in (1, 10, 20):
        try:
            windows[window] = source.fetch_interval_leaders(day, window, directory=True)
        except SourceError:
            continue
    if not windows:
        raise SourceError("开盘啦该日三个区间均无可核验目录")
    merged = {}
    for window, result in windows.items():
        key = f"return_{window}d"
        for r in result["directory"]:
            item = merged.setdefault(
                r["code"], dict(code=r["code"], name=r["name"], theme=r["theme"])
            )
            item["change" if window == 1 else key] = r[key]
            if window == 1:
                item["price"] = r["price"]
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        u = store.get(db, "universe", day, {})
        existing = u.setdefault("rows", {})
        for c, r in merged.items():
            item = existing.setdefault(c, {})
            if "tdx_fields" in item:
                item["tdx_fields"] = [k for k in item["tdx_fields"] if k not in r]
            item.update(r)
        latest = windows[max(windows)]
        u.update(scope=latest["scope"],basis=latest["basis"])
        if 10 in windows and 20 in windows:
            u["complete"] = {r["code"] for r in windows[10]["directory"]} == {r["code"] for r in windows[20]["directory"]}
        store.put(db,"universe",day,u)
        h = store.get(db, "heights", day, {})
        for window, key in ((10,"ten"),(20,"twenty")):
            if window in windows:
                h[key] = dict(windows[window]["rows"][0],source="开盘啦区间榜",count=windows[window]["universe_count"])
        store.put(db, "heights", day, h)
        for result in windows.values():
            store.calendar(db, result["trading_days"])


def history_close(store, source, day):
    packet = source.fetch_resumption(day)
    grouped = {}
    for theme in packet["themes"]:
        for s in theme["stocks"]:
            item = grouped.setdefault(
                s["code"],
                dict(
                    code=s["code"],
                    name=s["name"],
                    theme=theme["name"],
                    time=s["first_time"],
                    boards=s["boards"],
                    change=None,
                    reason=s["reason_full"],
                ),
            )
            if theme["name"] not in item.setdefault("dated_themes",[]):
                item["dated_themes"].append(theme["name"])
    stats = packet["stats"]
    mood = source.fetch_emotion(day)
    rise = source.fetch_rise_fall(day)
    strengths = source.fetch_strength_board(day)
    fact = dict(
        date=day,
        source="开盘啦收盘复盘",
        at=day + "T15:00:00+08:00",
        complete=packet["complete"],
        stocks=list(grouped.values()),
        strength=strengths[:5],
        up=stats["up"],
        down=stats["down"],
        highest=mood["highest"],
        limit_up=stats["limit_up"],
        limit_down=stats["limit_down"],
        broken=rise["failed_limit"],
    )
    ingest(store, fact)


def compute_scores(store):
    with store.connect() as db:
        for (day,) in db.execute("""SELECT day FROM score_pending UNION
                SELECT day FROM facts WHERE day NOT IN (SELECT day FROM scores) ORDER BY day""").fetchall():
            db.execute("DELETE FROM score_pending WHERE day=?", (day,))
            existing = store.get(db, "scores", day, {})
            if (
                existing.get("published")
                or existing.get("version") == "legacy-snapshots-v1"
            ):
                continue
            f = store.get(db, "facts", day)
            prior = []
            cursor = day
            for _ in range(5):
                cursor, _following = store.neighbors(db, cursor)
                if not cursor:
                    break
                prior.append(cursor)
            past = [store.get(db, "facts", d) for d in prior]
            prev = past[0] if past else None
            up, down = f.get("up"), f.get("down")
            breadth = (up, down) if up is not None and down is not None else None
            boards = None
            if all(f.get(k) is not None for k in ("limit_up", "limit_down", "broken")):
                boards = {k: f[k] for k in ("limit_up", "limit_down", "broken")}
                boards.update(
                    drawdown=f.get("kline_drawdown"), lu_amount=f.get("kline_lu_amount")
                )
            u = store.get(db, "universe", day, {}).get("rows", {})
            yesterday = {}
            promote = None
            if prev and prev["complete"]:
                for group, min_tier in [("lu", 1), ("streak", 2)]:
                    names = [
                        s["code"]
                        for s in prev["stocks"]
                        if (s.get("boards") or 0) >= min_tier
                    ]
                    changes = [
                        u[c]["change"]
                        for c in names
                        if u.get(c, {}).get("change") is not None
                    ]
                    if changes:
                        yesterday[group] = (
                            round(sum(changes) / len(changes), 2),
                            len(changes),
                        )
                    if group == "streak" and len(names) >= 2 and f["complete"]:
                        active = {s["code"] for s in f["stocks"]}
                        promote = (
                            100 * len(active.intersection(names)) / len(names),
                            len(names),
                        )

            def series(key):
                return [p[key] for p in past if p and p.get(key) is not None]

            leaders, basis = f.get("leaders_close"), f.get("leaders_basis")
            ice = _ice_dims(breadth, boards, leaders, basis, series("limit_down"), yesterday)
            high = _climax_dims(
                breadth,
                boards,
                leaders,
                basis,
                f.get("highest"),
                promote,
                series("limit_up"),
                series("kline_lu_amount"),
                yesterday,
                None,
                sum((s.get("boards") or 0) >= 3 for s in f["stocks"])
                if f["complete"]
                else None,
            )
            store.put(
                db,
                "scores",
                day,
                dict(
                    date=day,
                    ice=_sum(ice),
                    climax=_sum(high),
                    subs=dict(ice=ice, climax=high),
                    source="开盘啦收盘池 + 原系统收盘行情" if f.get("legacy_close_revision") else "开盘啦收盘池 · 已取得分项",
                    missing_reasons={
                        "leaders": "当日核心池名单未留档" if "emotion_pool" not in f else "有效龙头不足三只或缺昨日梯队",
                        "drawdown": "缺完整沪深非 ST 的当日最高价、收盘价及涨跌幅",
                    },
                    version="close-pool-legacy-quotes-v1" if f.get("legacy_close_revision") else "close-pool-v1",
                    published=False,
                ),
            )


def import_legacy(store, path):
    from .review_legacy import Legacy, _lu_ld_of, _streaks, compute

    old = Legacy(path)
    with old.connect() as src:
        has_scores = src.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='emotion_scores'"
        ).fetchone()
        rows = (
            [
                dict(r)
                for r in src.execute("SELECT * FROM emotion_scores ORDER BY trade_date")
            ]
            if has_scores
            else []
        )
    save_scores(
        store,
        [
            dict(
                date=r["trade_date"],
                ice=r["ice"],
                climax=r["climax"],
                source=r["source"],
                subs=json.loads(r["subs"]),
            )
            for r in rows
        ],
    )
    days = [r["trade_date"] for r in old.dates()]
    published = {r["trade_date"]: r for r in rows}
    streaks = _streaks(old, days) if any(d not in published for d in days) else {}
    previous = []
    for i, day in enumerate(days):
        if day in published:
            previous.append(_lu_ld_of(published[day]))
            continue
        result = compute(
            old,
            day,
            streaks.get(days[i - 1]) if i else None,
            streaks.get(day),
            [v for v in previous[-5:] if v],
        )
        if result:
            subs = json.loads(result["subs"])
            with store.connect() as db:
                store.put(
                    db,
                    "scores",
                    day,
                    dict(
                        date=day,
                        ice=result["ice"],
                        climax=result["climax"],
                        source=result["source"],
                        subs=subs,
                        version="legacy-snapshots-v1",
                        published=False,
                    ),
                )
            previous.append(_lu_ld_of(result))
        else:
            previous.append(None)


def run(
    root,
    scores=None,
    days=(),
    market=False,
    calendar=None,
    height_days=0,
    legacy=None,
    board_history=None,
    index_days=0,
    close_history=None,
    market_archive=None,
):
    root.mkdir(parents=True, exist_ok=True)
    store = ReviewStore(root)
    if legacy:
        import_legacy(store, legacy)
    if scores:
        opener = gzip.open if str(scores).endswith(".gz") else open
        with opener(scores, "rt", encoding="utf-8-sig") as inp:
            save_scores(store, json.load(inp)["rows"], fill_only=bool(close_history))
    if calendar:
        with store.connect() as db:
            sessions = json.loads(calendar.read_text(encoding="utf-8-sig"))
            store.calendar(db, sessions)
    if close_history:
        import_close_history(store, close_history)
    else:
        ingest_archive(store, root)
    if board_history:
        with board_history.open(encoding="utf-8-sig") as stream:
            import_board_history(store, json.load(stream)["rows"], fill_only=bool(close_history))
    source = PreviewSource()
    if market and not days:
        with store.connect() as db:
            latest = db.execute("SELECT MAX(day) FROM facts").fetchone()[0]
            days = [latest] if latest else []
    errors = []
    legacy_api = os.environ.get("SHORT_TERM_REVIEW_LEGACY_QUOTES_URL")
    leaders_api = os.environ.get("SHORT_TERM_REVIEW_LEGACY_LEADERS_URL")
    score_api = os.environ.get("SHORT_TERM_REVIEW_LEGACY_SCORE_URL")
    if score_api and days:
        import requests
        try:
            resp = requests.get(score_api.rstrip("/")+"/api/emotion-score",params={"limit":600},timeout=12)
            resp.raise_for_status()
            selected = set(days)
            save_scores(store,[r for r in resp.json()["rows"] if r["date"] in selected])
        except (requests.RequestException, KeyError, ValueError) as exc:
            errors.append("旧双分接口: "+type(exc).__name__)
    archive = Path(market_archive or os.environ.get("SHORT_TERM_REVIEW_TDX_DB") or root / "review-market.sqlite3")
    if market_archive:
        if not archive.is_file():
            raise ValueError("指定的通达信行情库不存在")
        with store.connect() as db:
            archive_days = [r[0] for r in db.execute("SELECT day FROM facts ORDER BY day")]
        for archive_day in archive_days:
            apply_day(store,archive,archive_day)
    for day in days:
        valid_day(day)
        try:
            with store.connect() as db:
                exists = store.get(db, "facts", day)
            if not exists:
                history_close(store, source, day)
            if market:
                fallback = apply_day(store, archive, day)
                if legacy_api:
                    import requests
                    from .review_legacy_http import apply_close, current_pool, public_close
                    try:
                        with requests.Session() as session:
                            snapshot = public_close(session,legacy_api,day)
                            apply_close(store,snapshot)
                            if leaders_api:
                                pool = current_pool(session,leaders_api,day)
                                if pool is not None:
                                    apply_close(store,snapshot,pool)
                    except (requests.RequestException, ValueError, KeyError) as exc:
                        errors.append(f"{day} 原系统收盘快照: {type(exc).__name__}")
                try:
                    fetch_market(store, source, day)
                except SourceError:
                    if not fallback:
                        raise
                try:
                    enrich_themes(store,source,day)
                except SourceError as exc:
                    errors.append(f"{day} 历史板块: {type(exc).__name__}")
                if day == datetime.now(TZ).date().isoformat():
                    enrich_turnover(store, source, day)
        except Exception as exc:
            errors.append(f"{day}: {type(exc).__name__}: {exc}")
    if height_days:
        with store.connect() as db:
            last = db.execute("SELECT MAX(day) FROM facts").fetchone()[0]
            sessions = [
                r[0]
                for r in db.execute(
                    "SELECT day FROM sessions WHERE day<=? ORDER BY day", (last,)
                )
            ]
        for i, d in list(enumerate(sessions))[-height_days:]:
            source._ranking_calendar = (
                d,
                list(reversed(sessions[max(0, i - 29) : i + 1])),
            )
            with store.connect() as db:
                h = store.get(db, "heights", d, {})
            if archive.is_file() and (not h.get("ten") or not h.get("twenty")):
                apply_day(store, archive, d)
                with store.connect() as db:
                    h = store.get(db,"heights",d,{})
            if i < 19:
                continue
            for window, key in ((10, "ten"), (20, "twenty")):
                if h.get(key) and h[key].get("source") != TDX_SOURCE:
                    continue
                try:
                    packet = source.fetch_interval_leaders(d, window)
                except SourceError:
                    continue
                h[key] = packet["rows"][0]
                with store.connect() as db:
                    store.put(db, "heights", d, h)
    compute_scores(store)
    # Upgrade existing archives once. Subsequent fact and quote writes refresh their own summary.
    with store.connect() as db:
        pending = db.execute("""SELECT day FROM (SELECT day FROM facts UNION SELECT day FROM universe)
            EXCEPT SELECT day FROM cycle_summaries WHERE json_extract(body,'$.format')=1""").fetchall()
        for (d,) in pending:
            store.update_cycle(db, d)
        latest = db.execute("SELECT MAX(day) FROM facts").fetchone()[0]
    if index_days and (days or latest):
        archive_indices(store, max(days) if days else latest, index_days)
    elif market:
        end = max(days, default=None)
        for d in days:
            archive_indices(store, d, 1, fill_gaps=d == end)
    if errors:
        raise RuntimeError(" / ".join(errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="盘后整理复盘快照及原版历史评分")
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--scores", type=Path)
    parser.add_argument("--calendar", type=Path)
    parser.add_argument("--close-history", type=Path, help="补入缺失日期的已核验收盘涨停池，JSON 或 gzip")
    parser.add_argument("--day", action="append", default=[])
    parser.add_argument("--market", action="store_true")
    parser.add_argument("--market-archive", type=Path, help="按复盘库已归档交易日批量补入经过核验的沪深京日线与区间排名")
    parser.add_argument("--index-days", type=int, choices=range(1, 501), metavar="1..500", default=0,
                        help="补齐最近指定数量交易日的三大指数收盘涨跌幅")
    parser.add_argument("--height-days", type=int, default=0)
    parser.add_argument("--legacy-db", type=Path)
    parser.add_argument(
        "--board-history", type=Path, help="原系统 boards-history 的 JSON 导出"
    )
    args = parser.parse_args()
    run(
        args.root,
        args.scores,
        args.day,
        args.market,
        args.calendar,
        args.height_days,
        args.legacy_db,
        args.board_history,
        args.index_days,
        args.close_history,
        args.market_archive,
    )
