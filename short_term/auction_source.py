"""Dated auction inputs. Final match amounts and limit-up bid amounts stay separate."""

import json
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta

import requests

from .auction import TZ
from .sources.base import SourceError
from .sources.kaipanla import KaipanlaSource, code_value, number, source_date
from .sources.kpl_transport import KplTransport


class AuctionTransport(KplTransport):
    hosts = {"apphis.kaipanla.com", "apphwshhq.kaipanla.com"}


class PartialRanking(SourceError):
    """Keep dated pages for inspection without feeding an incomplete book to event rules."""

    def __init__(self, records, pages, reason):
        super().__init__(f"已核验 {len(records)} 只，后续分页未完成：{reason}")
        self.records, self.pages = records, pages


def bid_number(value):
    if isinstance(value, bool):
        raise SourceError("竞价榜金额或涨幅字段异常")
    try:
        return number(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise SourceError("竞价榜金额或涨幅字段异常") from exc


class AuctionSource:
    # st=50 and st=30 returned the same 272 stocks on 2026-11-30.
    # st=100 and larger returned a different date and an empty list.
    page_size = 50
    provider = "开盘啦竞价委买榜"

    def __init__(self, transport=None):
        self.transport = transport or AuctionTransport(
            timeout=3, interval=0.25, retries=0
        )

    def close(self):
        self.transport.close()

    def ranking(self, day, final=False):
        self.transport.set_deadline(time.monotonic() + (45 if final else 4.5))
        host = "apphis" if final else "apphwshhq"
        url = f"https://{host}.kaipanla.com/w1/api/index.php"
        params = dict(
            Order=1,
            a="HisDaBanList" if final else "DaBanList",
            st=self.page_size,
            c="HisHomeDingPan" if final else "HomeDingPan",
            PidType=8,
            Type=18,
            VerSion="6.2.20.5",
            apiv="w47",
            Red=0,
            Is_st=0,
            Filter=0,
            FilterMotherboard=0,
            FilterTIB=0,
            FilterGem=0,
        )
        if final:
            params["Day"] = day
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "User-Agent": KaipanlaSource.ua,
        }
        records, seen, pages = [], set(), []
        offset = 0
        while offset < 6000:
            try:
                raw = self.transport.post(url, dict(params, Index=offset), headers)
                source_date(raw.get("day"), day)
            except SourceError as exc:
                if records and not final:
                    raise PartialRanking(records, pages, str(exc)) from exc
                raise
            batch = raw.get("list")
            if not isinstance(batch, list) or len(batch) > self.page_size:
                raise SourceError("竞价榜分页结构异常")
            pages.append(
                {"day": day, "index": offset, "list": batch, "time": raw.get("time")}
            )
            # Even a short final data page must be followed by the terminal empty page.
            if not batch:
                if not records:
                    raise SourceError(
                        "竞价榜无可核验成交样本"
                        if final
                        else "竞价榜无可核验正委买样本"
                    )
                return records, pages
            for item in batch:
                if not isinstance(item, list) or len(item) <= 22:
                    raise SourceError("竞价榜字段不足")
                if item[0] == "kaipanla.com":
                    raise SourceError("开盘啦竞价榜仅提供占位记录，尚无可用委买行情")
                code = code_value(
                    str(item[0]).zfill(6) if type(item[0]) is int else item[0]
                )
                if code in seen:
                    raise SourceError("竞价榜分页重复")
                seen.add(code)
                if item[11] is not None and not isinstance(item[11], str):
                    raise SourceError("竞价榜题材字段异常")
                tags = (
                    [s.strip() for s in re.split("[、,，;；]", item[11]) if s.strip()]
                    if isinstance(item[11], str)
                    else []
                )
                if not isinstance(item[1], str) or not item[1].strip():
                    raise SourceError("竞价榜缺少股票名称")
                row = {"code": code, "name": item[1].strip(), "boards": tags}
                bid = bid_number(item[18])
                if bid < 0:
                    raise SourceError("涨停委买金额异常")
                if bid == 0:
                    continue
                if final:
                    if any(v in (None, "", "--", "-") for v in (item[19], item[22])):
                        continue
                    row["source"] = self.provider
                    row.update(
                        change=bid_number(item[19]),
                        amount=bid_number(item[22]),
                        auction_net_yuan=None,
                        board_source=self.provider,
                    )
                    if row["amount"] < 0:
                        raise SourceError("竞价成交额异常")
                    if row["amount"] == 0:
                        continue
                else:
                    row["limit_up_bid_amount_yuan"] = bid
                records.append(row)
            offset += len(batch)
        raise SourceError("竞价榜未取得末页")


def prior_symbols(root, day):
    """Use dated local rosters only to discover candidates; every opening stays source-validated."""
    earliest = (datetime.fromisoformat(day) - timedelta(days=16)).date().isoformat()
    for filename, source in (
        ("review.sqlite3", "复盘日行情名册"),
        ("wind-core.sqlite3", "风向标证券候选名册"),
    ):
        path = root / filename
        if not path.is_file():
            continue
        try:
            with closing(
                sqlite3.connect(
                    path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2
                )
            ) as db:
                if filename == "review.sqlite3":
                    match = db.execute(
                        "SELECT day,body FROM universe WHERE day>=? AND day<? ORDER BY day DESC LIMIT 1",
                        (earliest, day),
                    ).fetchone()
                    if not match:
                        continue
                    roster_day = match[0]
                    codes = json.loads(match[1]).get("rows")
                    if not isinstance(codes, dict):
                        continue
                else:
                    marker = db.execute(
                        "SELECT key,body FROM settings WHERE key>=? AND key<? ORDER BY key DESC LIMIT 1",
                        ("directory:" + earliest, "directory:" + day),
                    ).fetchone()
                    if not marker:
                        continue
                    roster_day = marker[0].removeprefix("directory:")
                    meta = json.loads(marker[1])
                    if (
                        meta.get("day") != roster_day
                        or not isinstance(meta.get("count"), int)
                        or meta["count"] <= 0
                    ):
                        continue
                    codes = [r[0] for r in db.execute("SELECT code FROM identities")]
                symbols = exchange_symbols(codes)
                if symbols:
                    return roster_day, source, symbols
        except (ValueError, TypeError, AttributeError, sqlite3.Error):
            continue
    raise SourceError("近期复盘名册与带日期的风向标候选名册均不可用")


def exchange_symbols(codes):
    symbols = []
    for code in sorted(c for c in codes if isinstance(c, str)):
        if not re.fullmatch(r"[0-9]{6}", code):
            continue
        if code.startswith(("60", "68")):
            symbols.append("sh" + code)
        elif code.startswith(("00", "30")):
            symbols.append("sz" + code)
        elif code.startswith(("4", "8", "920")):
            symbols.append("bj" + code)
    return symbols


def tencent_openings(text, expected, at):
    rows = {}
    if not "09:25" <= at.strftime("%H:%M") < "09:30":
        return rows
    for symbol, raw in re.findall(r'v_((?:sh|sz|bj)\d{6})="([^"]*)"', text):
        parts = raw.split("~")
        if len(parts) <= 57 or symbol not in expected or parts[2] != symbol[2:]:
            continue
        try:
            stamp = datetime.strptime(parts[30], "%Y%m%d%H%M%S").replace(tzinfo=TZ)
            # Both clocks must be before continuous trading. Intraday or closing totals
            # can never become an opening auction amount on a later retry.
            if (
                stamp.date() != at.date()
                or not "09:25:00" <= stamp.strftime("%H:%M:%S") < "09:30:00"
                or stamp > at + timedelta(seconds=1)
            ):
                continue
            price, previous, last, volume, amount = (
                number(parts[i]) for i in (5, 4, 3, 6, 57)
            )
            if min(price, previous, last, volume, amount) <= 0 or price != last:
                continue
            limit = number(parts[47]) if parts[47] else None
            code = parts[2]
            rows[code] = {
                "code": code,
                "name": parts[1],
                "amount": round(amount * 10_000, 2),
                "source": "腾讯财经",
                "change": round((price / previous - 1) * 100, 4),
                "open_price": price,
                "limit_up_price": limit,
                "source_time": stamp.isoformat(),
            }
        except (ValueError, SourceError):
            continue
    return rows


def tencent_final(root, at, clock, stop, already_seen=()):
    day = at.date().isoformat()
    roster_day, roster_source, symbols = prior_symbols(root, day)
    pending = [s for s in symbols if s[2:] not in already_seen]
    rows, batches = {}, 0
    with requests.Session() as http:
        for offset in range(0, len(pending), 80):
            current = clock()
            if (
                current.date() != at.date()
                or current.strftime("%H:%M") >= "09:30"
                or stop.is_set()
            ):
                break
            batch = pending[offset : offset + 80]
            try:
                response = http.get(
                    "https://qt.gtimg.cn/q=" + ",".join(batch), timeout=(2, 3)
                )
                response.raise_for_status()
                received = clock()
                if (
                    received.date() != at.date()
                    or received.strftime("%H:%M") >= "09:30"
                ):
                    break
                rows.update(
                    tencent_openings(
                        response.content.decode("gb18030"), set(batch), received
                    )
                )
                batches += 1
            except (requests.RequestException, UnicodeError):
                pass
            if stop.wait(0.15):
                break
    if not rows:
        raise SourceError("腾讯撮合后、连续交易前的同日有效成交样本为空")
    return {
        "date": day,
        "kind": "opening_match",
        "unit": "CNY yuan",
        "source": "腾讯财经",
        "scope": f"腾讯撮合后报价，{roster_day} {roster_source} {len(symbols)} 只中核验 {len(rows)} 只",
        "roster_day": roster_day,
        "roster_source": roster_source,
        "expected": len(symbols),
        "batches": batches,
        "rows": list(rows.values()),
    }
