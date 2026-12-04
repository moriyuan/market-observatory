"""Optional minute quotes. The primary snapshot never waits for this worker."""
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .full_pool_quotes import PriorityTransport
from .sources.kaipanla import KaipanlaSource
from .terminal import now


def bucket(clock):
    hhmm = clock.strftime("%H:%M")
    return "11:30" if "11:30" < hhmm < "13:00" else min(hhmm, "15:00")


class SectorCompare:
    LIMIT = 12

    def __init__(self, engine, source=None):
        self.engine = engine
        self.source = source or KaipanlaSource(transport=PriorityTransport(
            engine.source.transport, lambda: engine.job["state"] == "running"))
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sector-chart")
        self.lock = threading.Lock()
        self.cache = {}
        self.day = self.minute = None
        self.used = 0

    def close(self):
        self.worker.shutdown(wait=True, cancel_futures=True)
        self.source.close()

    def _fetch(self, code, day, slot):
        clock = now()
        if clock.date().isoformat() != day or bucket(clock) != slot:
            raise ValueError("报价时段已切换")
        self.source.transport.set_deadline(time.monotonic()+5)
        raw = self.source.fetch_sector_trend(code, day)["raw"]
        close = float(raw["preclose_px"])
        if not math.isfinite(close) or close <= 0:
            raise ValueError("缺少昨收")
        points = {}
        for row in raw["trend"]:
            if not isinstance(row, list) or len(row) < 2:
                continue
            stamp = str(row[0])
            if not re.fullmatch(r"[0-9]{2}:[0-5][0-9]", stamp) or stamp > slot:
                continue
            if not ("09:30" <= stamp <= "11:30" or "13:00" <= stamp <= "15:00"):
                continue
            try:
                price = float(row[1])
            except (ValueError, TypeError):
                continue
            if price > 0 and math.isfinite(price):
                points[stamp] = price
        if not points:
            raise ValueError("无有效分时")
        filtered = {"preclose_px": close, "trend": sorted(points.items())}
        if raw.get("time"):
            filtered["time"] = raw["time"]
        return filtered

    def read(self, day, codes):
        if (not 1 <= len(codes) <= 3 or len(codes) != len(set(codes))
                or any(not re.fullmatch("[0-9]{6}", code) for code in codes)):
            raise ValueError("请选择 1 至 3 个不同的板块")
        with self.lock:
            with self.engine.lock:
                view = self.engine.latest
                busy = self.engine.job["state"] == "running"
                verified = self.engine.verified_day == day
            if day != view["date"]:
                raise ValueError("行情日期已切换")
            known = {b["code"] for b in view["boards"]}
            clock = now()
            minute, slot = clock.isoformat()[:16], bucket(clock)
            if day != self.day:
                self.day = day
                self.cache.clear()
            if self.minute != minute:
                self.minute, self.used = minute, 0
            live = verified and clock.date().isoformat() == day and slot >= "09:30"
            result = {}
            for code in codes:
                if code not in known:
                    result[code] = {"status": "absent"}
                    continue
                entry = self.cache.setdefault(code, {})
                future = entry.get("job")
                if future and future.done():
                    del entry["job"]
                    if future.exception() is None and entry["slot"] >= entry.get("success", ""):
                        entry.update(raw=future.result(), success=entry["slot"])
                primary = view.get("trends", {}).get(code)
                status = view.get("sectionStatus", {}).get("trend_"+code, {})
                received_at = status.get("received_at") or ""
                received = received_at[11:16]
                if primary and status.get("ok") and received_at[:10] == day and received >= entry.get("success", ""):
                    entry.update(raw=primary, success=received)
                raw = entry.get("raw") or primary
                if not live:
                    state = "archived" if raw else "missing"
                elif entry.get("success","") >= slot:
                    state = "ready"
                elif "job" in entry:
                    state = "loading"
                elif entry.get("attempt") == minute:
                    state = "delayed" if raw else "missing"
                elif busy:
                    state = "loading"
                elif self.used >= self.LIMIT:
                    state = "limited"
                else:
                    self.used += 1
                    entry.update(slot=slot, attempt=minute, job=self.worker.submit(self._fetch, code, day, slot))
                    state = "loading"
                result[code] = {"status": state, "raw": raw}
            return {"day":day, "expected":slot if live else None, "items":result}
