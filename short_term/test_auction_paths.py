import hashlib
import json
import sqlite3
import threading
import zlib
from datetime import datetime

import pytest

from .auction import TZ
from .auction_paths import (
    AuctionPaths,
    _prior_pool,
    parse_bid,
    path_revision,
    read_path_observation,
    replay_paths,
)
from .sources.base import SourceError

DAY = "2026-12-01"
PREV = "2026-11-30"


def instant(time, day=DAY):
    return datetime.fromisoformat(day + "T" + time).replace(tzinfo=TZ)


def seed(root, count=2):
    with sqlite3.connect(root / "review.sqlite3") as db:
        db.execute("CREATE TABLE session_edges(day TEXT,following TEXT)")
        db.execute("CREATE TABLE facts(day TEXT PRIMARY KEY,body TEXT)")
        db.execute("INSERT INTO session_edges VALUES(?,?)", (PREV, DAY))
        stocks = [
            {"code": f"{i + 1:06d}", "name": "样本", "boards": i + 1, "theme": "题材"}
            for i in range(count)
        ]
        db.execute(
            "INSERT INTO facts VALUES(?,?)",
            (PREV, json.dumps({"complete": True, "stocks": stocks})),
        )


class Feed:
    def __init__(self):
        self.day = DAY
        self.calls = []
        self.points = [
            ["09:15", 9.05, 0, 7034],
            ["09:15", 9.10, 1, 3210],
            ["09:24", 9.60, 1, 38249],
        ]

    def _app(self, controller, action, StockID):
        assert (controller, action) == ("StockL2Data", "GetStockBid")
        self.calls.append(StockID)
        return {
            "code": StockID,
            "day": int(self.day.replace("-", "")),
            "preclose_px": 10.05,
            "openpx": 10.05,
            "bid": self.points,
            "errcode": 0,
            "time": 123,
        }

    def close(self):
        pass


def test_public_path_fields_and_coverage(tmp_path):
    seed(tmp_path, 27)
    prior, count, complete, stocks, source = _prior_pool(tmp_path, DAY)
    assert source == "复盘收盘归档"
    assert (prior, count, complete, len(stocks)) == (PREV, 27, True, 24)
    assert stocks[0]["boards"] == 27
    feed = Feed()
    raw = feed._app("StockL2Data", "GetStockBid", StockID="600814")
    path = parse_bid(raw, "600814", DAY, instant("09:25:03"))
    assert path["points"][-1] == ["09:24", 9.60]
    assert path["minutes"][0]["count"] == 2 and path["minutes"][0]["price"] == 9.10
    assert path["change_pct"] == round(100 * (9.60 / 10.05 - 1), 4)
    assert path["received_at"].endswith("09:25:03+08:00")
    assert (
        not {"amount", "auction_net_yuan", "limit_up_bid_amount_yuan", "open_price"}
        & path.keys()
    )
    for invalid in (
        {"day": 20261130},
        {"code": "123456"},
        {"preclose_px": 0},
        {"bid": []},
        {"bid": [["09:24", 9.5], ["09:17", 9.4]]},
        {"bid": [["09:26", 9.1]]},
        {"bid": [["09:24", 0]]},
    ):
        with pytest.raises((SourceError, ValueError)):
            parse_bid({**raw, **invalid}, "600814", DAY, instant("09:25:03"))
    with pytest.raises(SourceError):
        parse_bid(raw, "600814", DAY, instant("09:16:20"))


def test_rotation_restarts_and_failed_response_preserves_prior_path(tmp_path):
    seed(tmp_path)
    feed = Feed()
    clock = [instant("09:24:00")]
    stop = threading.Event()
    job = AuctionPaths(tmp_path, stop, lambda: clock[0], feed)
    assert job.tick(instant("09:14:50")) == 5 and not feed.calls
    job.tick(clock[0])
    version = path_revision(tmp_path, DAY)
    clock[0] = instant("09:24:04")
    worker = AuctionPaths(tmp_path, stop, lambda: clock[0], feed)
    worker.tick(clock[0])
    assert feed.calls == ["000002", "000001"]
    data = read_path_observation(tmp_path, DAY)
    assert data["quoted_count"] == 2 and data["roster_day"] == PREV
    assert data["latest_minute"] == "09:24" and "points" not in data["rows"][0]
    assert version != path_revision(tmp_path, DAY)
    clock[0] = instant("09:25:01")
    feed.day = PREV
    worker.tick(clock[0])
    bad = read_path_observation(tmp_path, DAY)
    assert bad["quoted_count"] == 2 and bad["rows"][0]["error"]
    assert bad["rows"][0]["received_at"] == data["rows"][0]["received_at"]
    assert read_path_observation(tmp_path, "2026-12-02")["quoted_count"] == 0
    assert (
        not (tmp_path / "auction" / "runs").exists()
        and not (tmp_path / "auction" / "final").exists()
    )


def test_postclose_replay_separate_from_live_and_validates_source_date(tmp_path):
    seed(tmp_path)
    feed = Feed()
    clock = lambda: instant("19:10:10")
    path, data = replay_paths(tmp_path, tmp_path, DAY, clock, feed)
    assert path.name == DAY + ".replay.json" and data["quoted_count"] == 2
    assert read_path_observation(tmp_path, DAY)["observation_mode"] == "盘后回看"
    assert not path.with_name(DAY + ".json").exists()
    feed.day = PREV
    with pytest.raises(SourceError):
        replay_paths(tmp_path, tmp_path, DAY, clock, feed)
    assert json.loads(path.read_text(encoding="utf-8"))["quoted_count"] == 2
    with pytest.raises(ValueError):
        replay_paths(tmp_path, tmp_path, DAY, lambda: instant("09:26:01"), feed)
    feed.day = DAY
    cold = AuctionPaths(tmp_path, threading.Event(), lambda: instant("09:24:58"), feed)
    cold.tick(instant("09:24:58"))
    assert read_path_observation(tmp_path, DAY)["observation_mode"] == "竞价时段采集"


def test_missing_previous_trade_is_not_substituted(tmp_path, monkeypatch):
    monkeypatch.delenv("SHORT_TERM_REVIEW_CALENDAR", raising=False)
    seed(tmp_path)
    feed = Feed()
    clock = lambda: instant("09:22:01", "2026-12-02")
    job = AuctionPaths(tmp_path, threading.Event(), clock, feed)
    assert job.tick(clock()) == 30 and not feed.calls
    data = read_path_observation(tmp_path, "2026-12-02")
    assert data["roster_day"] is None and "日历" in data["status"]


def test_immediately_preceding_natural_day_with_verified_review_roster(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("SHORT_TERM_REVIEW_CALENDAR", raising=False)
    seed(tmp_path)
    with sqlite3.connect(tmp_path / "review.sqlite3") as db:
        db.execute("DELETE FROM session_edges")
    assert _prior_pool(tmp_path, DAY)[:3] == (PREV, 2, True)
    with pytest.raises(SourceError):
        _prior_pool(tmp_path, "2026-12-02")
    with sqlite3.connect(tmp_path / "review.sqlite3") as db:
        db.execute("UPDATE facts SET day='2026-11-27' WHERE day=?", (PREV,))
    with pytest.raises(SourceError):
        _prior_pool(tmp_path, PREV)
    with sqlite3.connect(tmp_path / "review.sqlite3") as db:
        db.execute("INSERT INTO session_edges VALUES('2026-11-27',?)", (PREV,))
    assert _prior_pool(tmp_path, PREV)[0] == "2026-11-27"


def test_dashboard_fallback_requires_complete_dated_close_and_fresh_pool(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("SHORT_TERM_REVIEW_CALENDAR", raising=False)
    with sqlite3.connect(tmp_path / "refresh-history.sqlite3") as db:
        db.execute(
            "CREATE TABLE frames(id INTEGER PRIMARY KEY,day,view_hash,summary,finished_at)"
        )
        db.execute("CREATE TABLE blobs(sha,body,codec)")

        def archive(capture, quote_at, count=1, complete=True):
            view = {
                "date": PREV,
                "ladderComplete": complete,
                "capturedAt": PREV + "T" + capture + "+08:00",
                "riseFall": {"limit_up": count},
                "stocks": [
                    {
                        "code": "600814",
                        "name": "杭州解百",
                        "boards": 3,
                        "quote": {"observed_at": PREV + "T" + quote_at + "+08:00"},
                    }
                ],
            }
            raw = json.dumps(view).encode()
            digest = hashlib.sha256(raw).hexdigest()
            db.execute(
                "INSERT INTO blobs VALUES(?,?,'zlib-json-v1')",
                (digest, zlib.compress(raw)),
            )
            db.execute(
                "INSERT INTO frames(day,view_hash,summary,finished_at) VALUES(?,?,?,?)",
                (
                    PREV,
                    digest,
                    json.dumps({"ladderComplete": complete}),
                    view["capturedAt"],
                ),
            )
            db.commit()

        archive("14:59:59", "14:59:59")
        archive("15:00:06", "14:58:00")
        archive("15:00:06", "15:00:01", count=2)
        archive("15:00:06", "15:00:01", complete=False)
        with pytest.raises(SourceError):
            _prior_pool(tmp_path, DAY)
        archive("15:00:08", "15:00:02")
        prev, total, complete, stocks, origin = _prior_pool(tmp_path, DAY)
        assert (prev, total, complete, origin) == (
            PREV,
            1,
            True,
            "盘中全景已核验收盘涨停名单",
        )
        assert stocks[0]["code"] == "600814"
        with pytest.raises(
            SourceError
        ):  # An unspecified Friday must not move to Monday.
            _prior_pool(tmp_path, "2026-12-07")
