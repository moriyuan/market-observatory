"""Fetch only dated quotes for members of a confirmed node-day limit pool."""

import json
import os
import math
import sqlite3
from collections import OrderedDict
from concurrent.futures import Future
from contextlib import closing
from pathlib import Path
from threading import Lock

from .review_data import cached_node_returns, node_lookup, pool_members, quotes
from .review_store import Conflict
from .sources.base import SourceError
from .ten_day_source import PreviewSource


def refill_intervals(members, day, sessions, updates, errors):
    for window in (10, 20):
        field = f"return_{window}d"
        needed = {row["code"] for row in members if row[field] is None}
        if not needed:
            continue
        if len(sessions) < window or sessions[0] != day:
            errors.append(f"{window}日区间交易日不足")
            continue
        try:
            with closing(PreviewSource()) as source:
                source._ranking_calendar = (day, sessions)
                packet = source.fetch_interval_leaders(day, window, directory=True)
            if packet["end"] != day or packet["start"] != sessions[window-1]:
                raise SourceError("区间日期不符")
            for r in packet["directory"]:
                code, value = r["code"], r.get(field)
                if code in needed and value is not None and math.isfinite(value) and value > -100:
                    updates.setdefault(code, dict(code=code,name=r["name"]))[field] = value
        except (SourceError, ValueError, TypeError, KeyError, IndexError, OSError):
            errors.append(f"开盘啦{window}日区间未能核验")


class NodeQuotes:
    CUSTOM_LIMIT = 64

    def __init__(self, store):
        self.store = store
        self.lock = Lock()
        self.active = {}
        self.custom = OrderedDict()

    def refill(self, owner, day, start, scope="quotes", interval=None):
        begin, end = interval or (start, day)
        with self.store.connect() as db:
            nodes = node_lookup(self.store.notes(db, owner, day), day)
            if (
                not nodes
                or nodes[0][0] != start
                or not self.store.get(db, "facts", day)
            ):
                raise ValueError("请先选择已归档的复盘日与已确认的周期起点")
            if scope != "quotes":
                verified = {r[0] for r in db.execute(
                    "SELECT day FROM sessions WHERE day IN (?,?)", (start, day)
                )}
                if verified != {start, day}:
                    raise ValueError("节点日或观察日未经交易日历核验")
                if interval:
                    if not begin <= end <= day:
                        raise ValueError("开始日不能晚于结束日，结束日不能晚于观察日")
                    archived = {r[0] for r in db.execute(
                        "SELECT day FROM sessions JOIN facts USING(day) WHERE day IN (?,?)",
                        (begin, end)
                    )}
                    if archived != {begin, end}:
                        raise ValueError("区间两端都必须是已归档交易日")
        key = (day, start, scope, begin, end)
        with self.lock:
            pending = self.active.get(key)
            if pending is None:
                if self.active:
                    raise Conflict("另一批行情正在补取，请稍后重试")
                self.active[key] = Future()
        if pending is not None:
            return pending.result()
        try:
            warnings = []
            if scope != "quotes":
                values = self._range(start, begin, end, warnings, refresh=scope == "all",
                                     custom=(begin, end) != (start, day))
            if scope == "range":
                result = dict(day=day, start=start, values=values, warnings=warnings)
            else:
                result = self._fetch(day, start)
                result["warnings"].extend(warnings)
            if scope != "quotes":
                result.update(begin=begin, end=end, values=values)
            self.active[key].set_result(result)
            return result
        except Exception as exc:
            self.active[key].set_exception(exc)
            raise
        finally:
            with self.lock:
                self.active.pop(key)

    def _range(self, start, begin, end, warnings, *, refresh, custom):
        key = (start, begin, end)
        with self.store.connect() as db:
            codes = {s["code"] for s in self.store.get(db, "facts", start, {}).get("stocks", [])}
            cached = self.custom.get(key, {}) if custom else cached_node_returns(db, start, end)
        if custom and key in self.custom:
            self.custom.move_to_end(key)
        cached = {c: v for c, v in cached.items() if c in codes}
        if not codes or (not refresh and codes <= cached.keys()):
            return cached
        try:
            with closing(PreviewSource()) as source:
                values = source.node_returns(begin, end, codes)
        except (SourceError, OSError, ValueError, TypeError, KeyError, IndexError):
            label = "自选区间" if custom else "节点区间"
            warnings.append(f"开盘啦{label}暂不可用，保留同区间已有值，可稍后补取")
            return cached
        # Null distinguishes an absent code from an interval never requested.
        result = {code: values.get(code) for code in codes}
        if custom:
            self.custom[key] = result
            if len(self.custom) > self.CUSTOM_LIMIT:
                self.custom.popitem(last=False)
            return result
        with self.store.connect() as db:
            db.execute(
                "INSERT INTO kpl_node_returns VALUES(?,?,?) "
                "ON CONFLICT(start,day) DO UPDATE SET body=excluded.body",
                (start, end, json.dumps(result, allow_nan=False)),
            )
        return result

    def _fetch(self, day, start):
        store = self.store
        with store.connect() as db:
            original = store.get(db, "facts", start, {})
            sessions = [r[0] for r in db.execute(
                "SELECT day FROM sessions WHERE day<=? ORDER BY day DESC LIMIT 20", (day,)
            )]
            base = quotes(
                store.get(db, "facts", day, {}), store.get(db, "universe", day, {})
            )
        members = pool_members(original, base)
        missing = {s["code"] for s in members if s["change"] is None}
        initial = len(members) - len(missing)
        updates = {}
        errors = []
        archive = Path(
            os.environ.get("SHORT_TERM_REVIEW_TDX_DB")
            or store.path.with_name("review-market.sqlite3")
        )
        if missing and archive.is_file():
            with closing(
                sqlite3.connect(archive.resolve().as_uri() + "?mode=ro", uri=True)
            ) as src:
                for code, name, price, change in src.execute(
                    "SELECT code,name,price,change FROM bars WHERE day=? AND change IS NOT NULL",
                    (day,),
                ):
                    if code in missing:
                        updates[code] = dict(
                            code=code,
                            name=name,
                            price=price,
                            change=change,
                            quote_source="通达信日线",
                        )
        if missing.difference(updates):
            source = PreviewSource()
            source._ranking_calendar = (day, [day])
            try:
                packet = source.fetch_interval_leaders(day, 1, directory=True)
                if packet["end"] != day or packet["start"] != day:
                    raise SourceError("报价日期不符")
                for r in packet["directory"]:
                    if r["code"] in missing and r.get("return_1d") is not None:
                        updates[r["code"]] = dict(
                            code=r["code"],
                            name=r["name"],
                            change=r["return_1d"],
                            price=r["price"],
                            quote_source="开盘啦当日目录",
                        )
            except (SourceError, ValueError, TypeError, KeyError, IndexError, OSError):
                errors.append("开盘啦该日没有可核验的完整报价目录")
            finally:
                source.close()
        legacy_url = os.environ.get("SHORT_TERM_REVIEW_LEGACY_QUOTES_URL")
        remaining = missing.difference(updates)
        if legacy_url and any(
            c.startswith(("00", "30", "60", "68")) for c in remaining
        ):
            import requests
            from .review_legacy_http import public_close

            try:
                with requests.Session() as session:
                    packet = public_close(session, legacy_url, day)
                for r in packet["rows"]:
                    if r["code"] in remaining and r.get("change") is not None:
                        updates[r["code"]] = dict(
                            code=r["code"],
                            name=r["name"],
                            price=r["price"],
                            change=r["change"],
                            quote_source="原系统收盘行情",
                        )
            except (requests.RequestException, ValueError, KeyError):
                errors.append("原系统当日收盘快照未能核验")
        refill_intervals(members, day, sessions, updates, errors)
        with store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            universe = store.get(db, "universe", day, {})
            if updates:
                rows = universe.setdefault("rows", {})
                for c, fields in updates.items():
                    item = rows.setdefault(c, {})
                    for k, value in fields.items():
                        if value is not None and item.get(k) is None:
                            item[k] = value
                            if k.startswith("return_") and k in item.get("tdx_fields", []):
                                item["tdx_fields"].remove(k)
                store.put(db, "universe", day, universe)
            members = pool_members(
                store.get(db, "facts", start, {}),
                quotes(store.get(db, "facts", day, {}), universe),
                cached_node_returns(db, start, day),
            )
        known = sum(s["change"] is not None for s in members)
        return dict(
            day=day,
            start=start,
            members=members,
            total=len(members),
            known=known,
            missing=len(members) - known,
            added=max(0, known - initial),
            warnings=errors,
        )
