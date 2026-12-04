"""Tencent benchmark minutes. Separate quota and workers from the sector quotes."""
import math
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import requests

from .sector_compare import bucket
from .terminal import now

INDICES = {"sh000001": "上证指数", "sz399006": "创业板指"}
URL = "https://web.ifzq.gtimg.cn/appstock/app/minute/query"


def parse_index(packet, symbol, day, slot, clock):
    if packet.get("code") != 0:
        raise ValueError("指数接口异常")
    data = packet["data"][symbol]
    series, quote = data["data"], data["qt"][symbol]
    if (quote[1] != INDICES[symbol] or quote[2] != symbol[2:]
            or str(series["date"]) != day.replace("-", "")):
        raise ValueError("指数标识或交易日错误")
    close = float(quote[4])
    asof = datetime.strptime(quote[30], "%Y%m%d%H%M%S").replace(tzinfo=clock.tzinfo)
    if (not math.isfinite(close) or close <= 0 or asof.date().isoformat() != day
            or clock.date() != asof.date() or (asof-clock).total_seconds() > 10):
        raise ValueError("指数昨收或时点无效")
    # Both sources can label a still changing point with the next minute.
    cutoff = min(slot, bucket(clock), bucket(asof))
    points = {}
    for row in series["data"]:
        fields = row.split() if isinstance(row, str) else []
        if len(fields) < 2 or not re.fullmatch(r"[0-9]{2}[0-5][0-9]", fields[0]):
            continue
        stamp = fields[0][:2] + ":" + fields[0][2:]
        if stamp > cutoff or not ("09:30" <= stamp <= "11:30" or "13:00" <= stamp <= "15:00"):
            continue
        try:
            value = float(fields[1])
        except ValueError:
            continue
        if math.isfinite(value) and value > 0:
            points[stamp] = value
    if not points:
        raise ValueError("无有效指数分钟")
    return {"preclose_px": close, "trend": sorted(points.items()), "source_time": asof.isoformat()}


def fetch_index(symbol, day, slot):
    response = requests.get(URL, params={"code": symbol}, timeout=(2, 4))
    response.raise_for_status()
    return parse_index(response.json(), symbol, day, slot, now())


class IndexCompare:
    def __init__(self, engine, fetch=fetch_index):
        self.engine, self.fetch = engine, fetch
        self.worker = ThreadPoolExecutor(max_workers=2, thread_name_prefix="benchmark")
        self.lock = threading.Lock()
        self.day = None
        self.cache = {}

    def close(self):
        self.worker.shutdown(wait=True, cancel_futures=True)

    def read(self, day, symbols):
        if not symbols or len(set(symbols)) != len(symbols) or not set(symbols) <= INDICES.keys():
            raise ValueError("指数选项无效")
        with self.lock:
            with self.engine.lock:
                if day != self.engine.latest["date"]:
                    raise ValueError("行情日期已切换")
                verified = self.engine.verified_day == day
            if day != self.day:
                self.day = day
                self.cache.clear()
            clock = now()
            slot, minute = bucket(clock), clock.strftime("%H:%M")
            live = verified and day == clock.date().isoformat() and slot >= "09:30"
            items = {}
            for symbol in symbols:
                entry = self.cache.setdefault(symbol, {})
                job = entry.get("job")
                if job and job.done():
                    del entry["job"]
                    if job.exception() is None:
                        candidate = job.result()
                        if candidate["trend"][-1][0] >= entry.get("last", ""):
                            entry.update(raw=candidate, last=candidate["trend"][-1][0])
                raw = entry.get("raw")
                if not live:
                    state = "archived" if raw else "missing"
                elif entry.get("last") == slot:
                    state = "ready"
                elif "job" in entry:
                    state = "loading"
                elif entry.get("attempt") == minute:
                    state = "delayed" if raw else "missing"
                elif minute == slot and clock.second < 5:
                    state = "loading"
                else:
                    entry.update(attempt=minute, job=self.worker.submit(self.fetch, symbol, day, slot))
                    state = "loading"
                items[symbol] = {"status": state, "raw": raw}
            return {"day": day, "expected": slot if live else None, "items": items}
