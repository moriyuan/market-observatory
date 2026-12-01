"""One server-side writer. The browser only reads its dated archives."""

import hashlib
import json
import logging
import os
import sqlite3
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from .auction import TZ, read_runs, stock_rows
from .auction_source import AuctionSource, PartialRanking, tencent_final
from .sources.base import SourceError


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, ValueError):
        return {}


def publish(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", dir=path.parent, encoding="utf-8", delete=False
    ) as temp:
        name = temp.name
        try:
            json.dump(
                value, temp, ensure_ascii=False, separators=(",", ":"), allow_nan=False
            )
        except BaseException:
            temp.close()
            Path(name).unlink(missing_ok=True)
            raise
    try:
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


@contextmanager
def writer_lock(path):
    # An OS lock survives browser disconnects, and is released even after a crash.
    with path.open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, OSError):
            yield False
            return
        yield True


def frame_slot(at):
    seconds = (at.hour * 60 + at.minute) * 60 + at.second - (9 * 60 + 15) * 60
    return seconds // 3 + 1 if 0 <= seconds < 600 else None


def merge_matches(existing, packet, history_source):
    """Union both source pools regardless of arrival order; enrich Tencent quotes with dated labels."""
    data = {**existing, **packet, "writer": "market-observatory"}
    incoming = packet["source"]
    rows = {r["code"]: dict(r) for r in existing.get("rows", [])}
    for r in rows.values():
        r.setdefault("source", existing.get("source"))
    if (
        rows
        and existing.get("source") == history_source
        and not data.get("history_verified")
    ):
        data.update(history_verified=True, history_count=len(rows))
    for row in packet["rows"]:
        code = row["code"]
        old = rows.get(code, {})
        if old.get("source") == "腾讯财经" and incoming == history_source:
            if row.get("boards"):
                old.update(boards=row["boards"], board_source=history_source)
        else:
            rows[code] = {**old, **row, "source": incoming}
            if incoming == "腾讯财经" and old.get("boards") and not row.get("boards"):
                rows[code].update(
                    boards=old["boards"],
                    board_source=old.get("board_source") or old.get("source"),
                )
    data["rows"] = list(rows.values())
    quote_count = sum(r.get("source") == "腾讯财经" for r in rows.values())
    if incoming == history_source:
        data.update(history_verified=True, history_count=len(packet["rows"]))
    if quote_count and data.get("history_verified"):
        data.update(
            source=f"腾讯财经、{history_source}",
            scope=f"腾讯撮合报价 {quote_count} 只、历史委买榜内成交 {data.get('history_count', '未知')} 只，去重 {len(rows)} 只",
        )
    elif incoming == "腾讯财经":
        data["scope"] = (
            f"腾讯撮合后报价，{data['roster_day']} {data.get('roster_source', '候选名册')} {data['expected']} 只中核验 {quote_count} 只"
        )
    return data


@lru_cache(maxsize=2)
def _calendar_dates(path, mtime, size):
    dates = read_json(path)
    if (
        not isinstance(dates, list)
        or not dates
        or not all(isinstance(d, str) for d in dates)
    ):
        return None
    return min(dates), max(dates), frozenset(dates)


def session_state(day):
    if datetime.fromisoformat(day).weekday() >= 5:
        return "休市"
    configured = os.environ.get("SHORT_TERM_REVIEW_CALENDAR")
    if configured:
        path = Path(configured)
        try:
            stat = path.stat()
            calendar = _calendar_dates(path, stat.st_mtime_ns, stat.st_size)
        except OSError:
            calendar = None
        if calendar and calendar[0] <= day <= calendar[1]:
            return "交易日" if day in calendar[2] else "休市"
    return "日历未覆盖"


class AuctionRecorder:
    def __init__(
        self, root, source=None, clock=lambda: datetime.now(TZ), fallback=tencent_final
    ):
        self.root, self.clock = Path(root), clock
        self.source, self.fallback = source or AuctionSource(), fallback
        self.stop = threading.Event()
        if transport := getattr(self.source, "transport", None):
            transport.stop = self.stop
        from .auction_paths import AuctionPaths

        self.paths = AuctionPaths(self.root, self.stop, self.clock)
        self.previous_check = None
        self.thread = threading.Thread(
            target=self.run, name="auction-recorder", daemon=True
        )

    def run(self):
        base = self.root / "auction"
        base.mkdir(parents=True, exist_ok=True)
        while not self.stop.is_set():
            with writer_lock(base / "writer.lock") as mine:
                if mine:
                    self.paths.start()
                    try:
                        while not self.stop.is_set():
                            try:
                                pause = self.tick(self.clock())
                            except (OSError, ValueError, sqlite3.Error):
                                logging.getLogger(__name__).exception(
                                    "竞价归档失败，将重试"
                                )
                                pause = 3
                            self.stop.wait(pause)
                    finally:
                        self.paths.close()
            if not self.stop.is_set():
                self.stop.wait(10)

    def close(self):
        self.stop.set()
        self.thread.join(timeout=6)
        self.source.close()

    def tick(self, at):
        phase, day = at.strftime("%H:%M:%S"), at.date().isoformat()
        if "08:00:00" <= phase < "09:10:00" or "15:10:00" <= phase < "23:00:00":
            self.retry_previous(at)
        if phase < "09:14:50" or phase >= "18:00:00":
            return 5
        if session_state(day) == "休市":
            return 60
        external = bool(os.environ.get("SECTOR_AUCTION_RUNS"))
        if external and phase < "09:25:00":
            return 1
        folder = self.root / "auction" / ("worker" if external else "runs") / day
        report_path = folder / "report.json"
        report = read_json(report_path) or {
            "start_date": day,
            "writer": "market-observatory",
            "source": self.source.provider,
            "accepted": 0,
            "failed": 0,
            "source_time": None,
        }
        slot = frame_slot(at)
        if slot is not None:
            if slot > report.get("last_cycle", 0):
                self.process(folder, report, at, slot)
            return max(0.1, 3 - self.clock().timestamp() % 3)
        if phase >= "09:25:00":
            self.final(folder, report, at)
            return 5 if phase < "09:30:00" else 60
        return 0.5

    def retry_previous(self, at):
        if self.previous_check and (at - self.previous_check).total_seconds() < 900:
            return
        self.previous_check = at
        from .auction_page import final_snapshot

        base = self.root / "auction"
        external = os.environ.get("SECTOR_AUCTION_RUNS")
        runs = Path(external) if external else base / "runs"
        days = set()
        for kind in ("final", "collected-final", "paths"):
            days.update(p.stem for p in (base / kind).glob("*.json"))
        if runs.is_dir():
            for folder in runs.iterdir():
                if (folder / "cycles.ndjson").is_file():
                    info = read_json(folder / "report.json")
                    days.add(info.get("start_date") or folder.name)
        for day in sorted(
            (d for d in days if isinstance(d, str) and d < at.date().isoformat()),
            reverse=True,
        ):
            try:
                if (
                    datetime.fromisoformat(day).date().isoformat() != day
                    or session_state(day) == "休市"
                ):
                    continue
            except ValueError:
                continue
            try:
                has_match = final_snapshot(self.root, day) is not None
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                has_match = False
            if not has_match:
                paths = read_json(base / "paths" / f"{day}.json")
                has_live_path = (
                    paths.get("date") == day
                    and paths.get("observation_mode") == "竞价时段采集"
                    and bool(paths.get("quoted_count"))
                    and bool(paths.get("rows"))
                )
                if not has_live_path and not read_runs(runs, day)[0]:
                    continue
            folder = base / ("worker" if external else "runs") / day
            report = read_json(folder / "report.json") or {"start_date": day}
            self.final(folder, report, at)
            break

    def process(self, folder, report, at, slot):
        day = report["start_date"]
        cycles = folder / "cycles.ndjson"
        folder.mkdir(parents=True, exist_ok=True)
        if cycles.exists() and getattr(self, "started_day", None) != day:
            # Recovery after a crash between appending the cycle and publishing its summary.
            with cycles.open(encoding="utf-8") as stream:
                written = []
                for line in stream:
                    try:
                        written.append(json.loads(line))
                    except ValueError:
                        continue
            if written:
                report["last_cycle"] = max(r["cycle"] for r in written)
                valid = [
                    r for r in written if r.get("state") == "current_date_response"
                ]
                report.update(accepted=len(valid), failed=len(written) - len(valid))
                if valid:
                    report["last_success"] = valid[-1]["received_at"]
            self.started_day = day
            if slot <= report.get("last_cycle", 0):
                publish(folder / "report.json", report)
                return
        self.started_day = day
        cycle = {
            "cycle": slot,
            "requested_at": at.isoformat(),
            "source": self.source.provider,
        }
        try:
            records, pages = self.source.ranking(day)
            received = self.clock()
            if received < at or (received - at).total_seconds() > 5:
                raise SourceError("本轮请求超时，无法确认该帧时点")
            if received.strftime("%H:%M:%S") >= "09:25:00":
                raise SourceError("回应跨过09:25撮合，缺少撮合前行情时刻")
            snapshot = {
                "trade_date": day,
                "complete_for_response": True,
                "row_count": len(records),
                "records": records,
                "amount_unit": "CNY yuan",
                "source_time": None,
            }
            stock_rows(snapshot, day)
            publish(
                folder / "snapshots" / f"{slot:06d}.json",
                {"snapshot": snapshot, "raw_pages": pages},
            )
            cycle.update(
                state="current_date_response",
                source_date=day,
                source_date_matches=True,
                changed=True,
            )
            report.update(
                last_success=received.isoformat(),
                accepted=report["accepted"] + 1,
                last_error=None,
                last_count=len(records),
            )
        except (SourceError, TypeError, ValueError, KeyError, IndexError) as exc:
            received = self.clock()
            cycle.update(state="source_unavailable")
            report.update(
                failed=report["failed"] + 1,
                last_error=str(exc)
                if isinstance(exc, SourceError)
                else "竞价源字段异常",
            )
            if isinstance(exc, PartialRanking):
                cycle["state"] = "partial_response"
                publish(
                    folder / "partial" / f"{slot:06d}.json",
                    dict(
                        trade_date=day,
                        source=self.source.provider,
                        requested_at=at.isoformat(),
                        received_at=received.isoformat(),
                        complete_for_response=False,
                        reason=str(exc),
                        amount_unit="CNY yuan",
                        records=exc.records,
                        raw_pages=exc.pages,
                    ),
                )
                report.update(
                    partial_count=report.get("partial_count", 0) + 1,
                    last_partial_at=received.isoformat(),
                    last_partial_rows=len(exc.records),
                )
        cycle["received_at"] = received.isoformat()
        with cycles.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(cycle, ensure_ascii=False) + "\n")
        report.update(last_cycle=slot, last_attempt=at.isoformat())
        publish(folder / "report.json", report)

    def final(self, folder, report, at):
        day = report["start_date"]
        path = self.root / "auction" / "final" / f"{day}.json"
        if os.environ.get("SECTOR_AUCTION_RUNS"):
            from .auction_page import final_file

            try:
                final_file(path, day)
                return
            except (
                FileNotFoundError,
                ValueError,
                OSError,
                KeyError,
                TypeError,
                AttributeError,
            ):
                # An external process may publish its own canonical file at any moment.
                # Keep ours separate so its valid writes always take precedence.
                path = self.root / "auction" / "collected-final" / f"{day}.json"
        early = (
            day == at.date().isoformat() and "09:25" <= at.strftime("%H:%M") < "09:30"
        )
        last = report.get("final_attempt")
        if last and (at - datetime.fromisoformat(last)).total_seconds() < (
            18 if early else 900
        ):
            return
        existing = read_json(path)
        prior_source = existing.get("source")
        known_sources = {
            "腾讯财经",
            self.source.provider,
            "腾讯财经、开盘啦竞价榜",
            f"腾讯财经、{self.source.provider}",
        }
        if (
            existing
            and existing.get("writer") != "market-observatory"
            and prior_source not in known_sources
        ):
            return
        history_done = existing.get("history_verified") or (
            prior_source in known_sources and prior_source != "腾讯财经"
        )
        if history_done and not early:
            return
        quoted = {
            r["code"]
            for r in existing.get("rows", [])
            if r.get("source", prior_source) == "腾讯财经"
        }
        report["final_attempt"] = at.isoformat()
        error = None
        raw = None
        if early:
            try:
                raw = self.fallback(self.root, at, self.clock, self.stop, quoted)
            except (ValueError, SourceError, sqlite3.Error) as exc:
                error = (
                    str(exc)
                    if isinstance(exc, SourceError)
                    else "撮合时段股票名册不可用"
                )
        if not raw and not history_done:
            try:
                records, pages = self.source.ranking(day, final=True)
                if not records:
                    raise SourceError("历史竞价榜无可核验成交样本")
                raw = {
                    "date": day,
                    "kind": "opening_match",
                    "unit": "CNY yuan",
                    "source": self.source.provider,
                    "scope": f"开盘啦历史涨停委买榜内有成交和开幅 {len(records)} 只",
                    "rows": records,
                    "raw_pages": pages,
                }
            except (SourceError, KeyError, TypeError, ValueError, IndexError) as exc:
                reason = str(exc) if isinstance(exc, SourceError) else "竞价源字段异常"
                error = "；".join(x for x in (error, reason) if x)
        if raw:
            raw = merge_matches(existing, raw, self.source.provider)
            raw["received_at"] = self.clock().isoformat()
            from .auction_page import classify_final

            try:
                classify_final(raw, day)
            except (ValueError, TypeError, KeyError, AttributeError):
                report["final_error"] = "成交截面字段校验失败，保留上次有效记录"
                publish(folder / "report.json", report)
                return
            publish(path, raw)
            report.update(
                final_success=raw["received_at"],
                final_error=None,
                final_source=raw["source"],
            )
        else:
            report["final_error"] = error
        publish(folder / "report.json", report)


def archive_status(root, day, at):
    root = Path(root)
    external = os.environ.get("SECTOR_AUCTION_RUNS")
    runs = Path(external) if external else root / "auction" / "runs"
    versions = []
    report = {}
    if runs.is_dir():
        for folder in runs.iterdir():
            if not folder.is_dir() or (
                folder.name[:4].isdigit()
                and folder.name[4:5] == "-"
                and len(folder.name) == 10
                and folder.name != day
            ):
                continue
            info = read_json(folder / "report.json")
            if info.get("start_date", day) != day:
                continue
            if folder.name == day or info:
                report.update(info)
            path = folder / "cycles.ndjson"
            if path.exists():
                stat = path.stat()
                versions.append(
                    (folder.name, stat.st_size, stat.st_mtime_ns, stat.st_ino)
                )
                if external or info.get("writer") != "market-observatory":
                    # Legacy recorders may correct a snapshot without appending a cycle.
                    snapshots = folder / "snapshots"
                    if snapshots.is_dir():
                        with os.scandir(snapshots) as files:
                            for entry in files:
                                if entry.name.endswith(".json"):
                                    try:
                                        stat = entry.stat()
                                    except FileNotFoundError:
                                        continue
                                    versions.append(
                                        (
                                            folder.name + "/" + entry.name,
                                            stat.st_size,
                                            stat.st_mtime_ns,
                                            stat.st_ino,
                                        )
                                    )
    if external:
        own = read_json(root / "auction" / "worker" / day / "report.json")
        report.update((k, v) for k, v in own.items() if k.startswith("final_"))
    finals = []
    valid_final = False
    for kind in ("final", "collected-final"):
        path = root / "auction" / kind / f"{day}.json"
        try:
            stat = path.stat()
        except FileNotFoundError:
            continue
        finals.append(f"{kind}:{stat.st_mtime_ns}:{stat.st_size}")
        if not valid_final:
            from .auction_page import final_file

            try:
                actual = final_file(path, day)
            except (ValueError, OSError, KeyError, TypeError, AttributeError):
                pass
            else:
                valid_final = True
                report.update(
                    final_source=actual.get("source") or "归档截面",
                    final_success=actual.get("received_at"),
                    final_error=None,
                )
    final_version = "|".join(finals)
    final_state = "ready" if valid_final else "invalid" if finals else "pending"
    if final_state == "invalid":
        report["final_error"] = "最终截面文件校验失败"
    today = at.date().isoformat()
    target = frame_slot(at) if day == today else None
    if target is None:
        target = (
            0
            if day > today or (day == today and at.strftime("%H:%M") < "09:15")
            else 200
        )
    session = session_state(day)
    if session == "休市":
        target = 0
    from .auction_paths import path_revision

    return dict(
        day=day,
        server_now=at.isoformat(),
        path_version=path_revision(root, day),
        mode="外部录制" if external else "服务端采集",
        frames_version=hashlib.sha256(repr(sorted(versions)).encode()).hexdigest()[:20],
        final_version=final_version,
        final_state=final_state,
        session=session,
        expected_slots=target,
        **{
            k: report.get(k)
            for k in (
                "accepted",
                "failed",
                "partial_count",
                "last_partial_at",
                "last_partial_rows",
                "source",
                "last_count",
                "last_attempt",
                "last_success",
                "source_time",
                "last_error",
                "final_attempt",
                "final_success",
                "final_source",
                "final_error",
            )
        },
    )
