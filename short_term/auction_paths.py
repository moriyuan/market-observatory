"""Independent dated opening-auction price paths for a bounded prior limit-up pool."""

import argparse
import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import zlib
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

from .auction import TZ
from .sources.base import SourceError
from .sources.kaipanla import KaipanlaSource, code_value, number, source_date
from .sources.kpl_transport import KplTransport

LIMIT = 24
SOURCE = "开盘啦个股竞价分时 GetStockBid"
SCOPE = "前一交易日归档涨停股，按连板高度优先；展示供应商竞价参考价和相对昨收涨幅"


def _file(root, day, replay=False):
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError("归档日期无效")
    return (
        Path(root)
        / "auction"
        / "paths"
        / (day + (".replay.json" if replay else ".json"))
    )


def path_revision(root, day):
    versions = []
    for replay in (False, True):
        try:
            stat = _file(root, day, replay).stat()
            versions.append(f"{int(replay)}:{stat.st_mtime_ns}:{stat.st_size}")
        except (OSError, ValueError):
            pass
    return "/".join(versions)


def _empty(day):
    return {
        "date": day,
        "source": SOURCE,
        "scope": SCOPE,
        "observation_mode": "竞价时段采集",
        "status": "尚无该日观察记录",
        "roster_day": None,
        "roster_source": None,
        "roster_count": None,
        "roster_complete": None,
        "limit": LIMIT,
        "selected_count": 0,
        "quoted_count": 0,
        "missing_count": 0,
        "rows": [],
        "latest_minute": None,
        "last_received_at": None,
        "last_attempt_at": None,
    }


def _read(root, day, replay=False):
    try:
        data = json.loads(_file(root, day, replay).read_text(encoding="utf-8"))
        if (
            data.get("date") == day
            and data.get("source") == SOURCE
            and isinstance(data.get("rows"), list)
        ):
            return data
    except (OSError, ValueError, AttributeError):
        pass
    return _empty(day)


def read_path_observation(root, day):
    """The UI receives minute summaries; the dated archive retains each ordered quote."""
    packet = _read(root, day)
    if not packet.get("quoted_count"):
        replay = _read(root, day, True)
        if replay.get("quoted_count"):
            packet = replay
    for row in packet["rows"]:
        row.pop("points", None)
    return packet


def _known_previous(db, day):
    if db is not None:
        edge = db.execute(
            "SELECT day FROM session_edges WHERE following=?", (day,)
        ).fetchone()
        if edge:
            return edge[0]
    if calendar := os.environ.get("SHORT_TERM_REVIEW_CALENDAR"):
        days = json.loads(Path(calendar).read_text(encoding="utf-8-sig"))
        if (
            isinstance(days, list)
            and days
            and days == sorted(set(days))
            and days[0] <= day <= days[-1]
        ):
            if day not in days:
                raise SourceError("该日交易日历显示休市")
            if days.index(day) > 0:
                return days[days.index(day) - 1]
    return None


def _after_close(stamp, day):
    try:
        at = datetime.fromisoformat(stamp)
        if not at.tzinfo:
            return False
        local = at.astimezone(TZ)
        return local.date().isoformat() == day and local.hour >= 15
    except (TypeError, ValueError):
        return False


def _dashboard_close(root, day):
    archive = Path(root) / "refresh-history.sqlite3"
    if not archive.is_file():
        return None
    with closing(
        sqlite3.connect(archive.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
    ) as db:
        snapshots = db.execute(
            """SELECT b.sha,b.body FROM frames f JOIN blobs b ON b.sha=f.view_hash
            WHERE f.day=? AND b.codec='zlib-json-v1' AND json_extract(f.summary,'$.ladderComplete')=1
            AND julianday(f.finished_at)>=julianday(?) ORDER BY f.id DESC""",
            (day, day + "T15:00:00+08:00"),
        )
        for digest, body in snapshots:
            try:
                raw = zlib.decompress(body)
                if hashlib.sha256(raw).hexdigest() != digest:
                    continue
                view = json.loads(raw)
                rows = view.get("stocks")
                count = (view.get("riseFall") or {}).get("limit_up")
                if (
                    view.get("date") != day
                    or not _after_close(view.get("capturedAt"), day)
                    or view.get("noData")
                    or view.get("ladderComplete") is not True
                    or not isinstance(rows, list)
                    or type(count) is not int
                    or len(rows) != count
                ):
                    continue
                codes = {
                    s["code"]
                    for s in rows
                    if isinstance(s, dict)
                    and re.fullmatch(r"[0-9]{6}", str(s.get("code", "")))
                    and _after_close((s.get("quote") or {}).get("observed_at"), day)
                }
                if len(codes) == count:
                    return {
                        "date": day,
                        "complete": True,
                        "limit_up": count,
                        "stocks": rows,
                    }
            except (ValueError, TypeError, KeyError, AttributeError, zlib.error):
                continue
    return None


def _prior_pool(root, day):
    path = Path(root) / "review.sqlite3"
    db = (
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
        if path.is_file()
        else None
    )
    try:
        verified = _known_previous(db, day)
        previous = verified or (date.fromisoformat(day) - timedelta(days=1)).isoformat()
        record = (
            db.execute("SELECT body FROM facts WHERE day=?", (previous,)).fetchone()
            if db
            else None
        )
    finally:
        if db:
            db.close()
    fact = json.loads(record[0]) if record else {}
    if fact.get("date", previous) != previous:
        fact = {}
    source = "复盘收盘归档"
    if not fact.get("complete") or not fact.get("stocks"):
        dashboard = _dashboard_close(root, previous)
        if dashboard:
            fact = dashboard
            source = "盘中全景已核验收盘涨停名单"
    # Yesterday's verified session must be the immediately preceding one; never
    # walk backward over a holiday or weekend without an explicit calendar edge.
    if not verified and not (
        date.fromisoformat(previous).weekday() < 5
        and fact.get("complete") is True
        and (fact.get("stocks") or fact.get("limit_up") == 0)
    ):
        raise SourceError("前一交易日缺少已核验收盘记录或交易日历")
    if not fact:
        raise SourceError(f"{previous} 涨停名单尚未归档")
    stocks = {}
    for s in fact.get("stocks") or []:
        if not isinstance(s, dict) or not re.fullmatch(
            r"[0-9]{6}", str(s.get("code", ""))
        ):
            continue
        code = str(s["code"])
        level = s.get("boards")
        stocks[code] = {
            "code": code,
            "name": str(s.get("name") or code),
            "theme": str(s.get("theme") or ""),
            "boards": level if type(level) is int and level > 0 else None,
        }
    ordered = sorted(stocks.values(), key=lambda s: (-(s["boards"] or 0), s["code"]))
    return previous, len(ordered), fact.get("complete") is True, ordered[:LIMIT], source


def parse_bid(packet, code, day, received, replay=False):
    source_date(str(packet.get("day", "")), day)
    observed_day = received.date().isoformat()
    if (
        observed_day < day
        or not replay
        and observed_day != day
        or packet.get("code") != code
        or str(packet.get("errcode", 0)) != "0"
    ):
        raise SourceError("竞价分时的代码、交易日或状态不符")
    previous = number(packet["preclose_px"])
    bid = packet.get("bid")
    if previous <= 0 or not isinstance(bid, list) or not 0 < len(bid) <= 2000:
        raise SourceError("缺有效昨收或竞价分时")
    points, minutes = [], []
    last_minute = None
    for entry in bid:
        if (
            not isinstance(entry, list)
            or len(entry) < 2
            or not isinstance(entry[0], str)
        ):
            raise SourceError("竞价分时行结构异常")
        minute = entry[0]
        if (
            not re.fullmatch(r"09:(?:1[5-9]|2[0-5])", minute)
            or (observed_day == day and minute > received.strftime("%H:%M"))
            or (last_minute and minute < last_minute)
        ):
            raise SourceError("竞价分钟越界或倒序")
        price = number(entry[1])
        if price <= 0:
            raise SourceError("竞价参考价无效")
        change = round((price / previous - 1) * 100, 4)
        points.append([minute, price])
        if minute != last_minute:
            minutes.append({"minute": minute, "count": 0})
        last = minutes[-1]
        last.update(price=price, change_pct=change, count=last["count"] + 1)
        last_minute = minute
    return {
        "points": points,
        "minutes": minutes,
        "point_count": len(points),
        "preclose_px": previous,
        "latest_minute": last_minute,
        "latest_price": price,
        "change_pct": change,
        "received_at": received.isoformat(),
    }


class AuctionPaths:
    def __init__(self, root, stop, clock, source=None):
        self.root, self.stop, self.clock = Path(root), stop, clock
        self.source = source or KaipanlaSource(
            transport=KplTransport(timeout=3, interval=1, retries=0)
        )
        if transport := getattr(self.source, "transport", None):
            transport.stop = stop
        self.thread = None
        self.closed = threading.Event()
        self.packet = {}

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.thread = threading.Thread(
            target=self.run, name="auction-price-paths", daemon=True
        )
        self.thread.start()

    def close(self):
        self.closed.set()
        if self.thread:
            self.thread.join(timeout=6)
        self.source.close()

    def run(self):
        while not self.stop.is_set() and not self.closed.is_set():
            try:
                pause = self.tick(self.clock())
            except (OSError, ValueError, sqlite3.Error):
                logging.getLogger(__name__).exception("个股竞价分时归档失败，稍后重试")
                pause = 10
            self.closed.wait(pause)

    def tick(self, at):
        from .auction_recorder import publish

        at = at.astimezone(TZ)
        day, phase = at.date().isoformat(), at.strftime("%H:%M")
        if at.weekday() >= 5 or not "09:15" <= phase < "09:31":
            return 5
        if self.packet.get("date") != day:
            self.packet = _read(self.root, day)
        packet = self.packet
        if packet["roster_day"] is None or not packet["rows"]:
            try:
                prior, count, complete, symbols, origin = _prior_pool(self.root, day)
                packet.update(
                    roster_day=prior,
                    roster_source=origin,
                    roster_count=count,
                    roster_complete=complete,
                    selected_count=len(symbols),
                    rows=symbols,
                )
            except (SourceError, sqlite3.Error, OSError, ValueError) as exc:
                packet["status"] = (
                    str(exc)
                    if isinstance(exc, SourceError)
                    else "无法读取前一交易日涨停归档"
                )
            if not packet["rows"]:
                if packet["roster_day"]:
                    packet["status"] = "前一交易日归档名单为空"
                packet["last_attempt_at"] = at.isoformat()
                publish(_file(self.root, day), packet)
                return 30
        # Rotate even on empty responses. Once continuous trading starts, a complete
        # late path per stock suffices; it remains a pre-open indicative price history.
        eligible = [
            r
            for r in packet["rows"]
            if not (
                phase >= "09:25"
                and (r.get("received_at") or "")[11:16] >= "09:25"
                and (r.get("latest_minute") or "") >= "09:24"
            )
        ]
        if not eligible:
            return 10
        row = min(eligible, key=lambda r: r.get("attempt_at", ""))
        stamp = row.get("attempt_at")
        if stamp and (at - datetime.fromisoformat(stamp)).total_seconds() < 20:
            return 2
        self.observe(packet, row, at)
        publish(_file(self.root, day), packet)
        return 1

    def observe(self, packet, row, at, replay=False):
        day = packet["date"]
        row["attempt_at"] = at.isoformat()
        try:
            raw = self.source._app(
                "StockL2Data", "GetStockBid", StockID=code_value(row["code"])
            )
            received = self.clock().astimezone(TZ)
            if received < at or not replay and received.strftime("%H:%M") >= "09:31":
                raise SourceError("回应超出本轮采集时段")
            path = parse_bid(raw, row["code"], day, received, replay=replay)
            if (path["latest_minute"], path["point_count"]) < (
                (row.get("latest_minute") or ""),
                row.get("point_count", 0),
            ):
                raise SourceError("返回分时比已归档路径更短，保留原记录")
            row.update(path, error=None)
        except (SourceError, TypeError, KeyError, ValueError, AttributeError) as exc:
            row["error"] = (
                str(exc) if isinstance(exc, SourceError) else "竞价分时字段异常"
            )
        quoted = [r for r in packet["rows"] if r.get("received_at")]
        packet.update(
            quoted_count=len(quoted),
            missing_count=len(packet["rows"]) - len(quoted),
            status="已取得观察池分时"
            if len(quoted) == len(packet["rows"])
            else "观察池分时待到齐",
            latest_minute=max((r["latest_minute"] for r in quoted), default=None),
            last_received_at=max((r["received_at"] for r in quoted), default=None),
            last_attempt_at=at.isoformat(),
        )


def replay_paths(root, pool_root, day, clock=lambda: datetime.now(TZ), source=None):
    """Read the provider's dated response after close. Never write the live archive."""
    from .auction_recorder import publish

    if date.fromisoformat(day).isoformat() != day:
        raise ValueError("无效交易日")
    now = clock().astimezone(TZ)
    if day > now.date().isoformat() or (
        day == now.date().isoformat() and now.hour < 15
    ):
        raise ValueError("盘后回看须在对应交易日收盘后运行")
    prior, count, complete, symbols, origin = _prior_pool(pool_root, day)
    packet = _empty(day)
    packet.update(
        roster_day=prior,
        roster_source=origin,
        roster_count=count,
        roster_complete=complete,
        selected_count=len(symbols),
        rows=symbols,
        observation_mode="盘后回看",
    )
    worker = AuctionPaths(root, threading.Event(), clock, source)
    try:
        for row in packet["rows"]:
            worker.observe(packet, row, clock().astimezone(TZ), replay=True)
        if packet["quoted_count"] == 0:
            raise SourceError("未取得请求日期的盘前轨迹，保留既有归档")
        packet["status"] = "盘后回看 · " + packet["status"]
        file = _file(root, day, True)
        publish(file, packet)
        return file, packet
    finally:
        worker.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="按当日供应商返回数据核验昨日涨停观察池的盘前轨迹"
    )
    parser.add_argument("--day", required=True)
    parser.add_argument(
        "--root", type=Path, required=True, help="写入独立验收归档的目录"
    )
    parser.add_argument(
        "--pool-root",
        type=Path,
        required=True,
        help="包含 review.sqlite3 的只读行情目录",
    )
    args = parser.parse_args()
    output, result = replay_paths(args.root, args.pool_root, args.day)
    print(
        json.dumps(
            {
                "file": str(output),
                "day": args.day,
                "source": SOURCE,
                "mode": result["observation_mode"],
                "quoted": result["quoted_count"],
                "selected": result["selected_count"],
                "last_received_at": result["last_received_at"],
            },
            ensure_ascii=False,
        )
    )
