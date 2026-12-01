from datetime import datetime, timedelta

import pytest

from .auction import TZ, read_runs
from .auction_page import payload
from .auction_recorder import AuctionRecorder, archive_status, frame_slot
from .auction_source import AuctionSource, tencent_openings
from .sources.base import SourceError

DAY = "2026-12-01"


def instant(t):
    return datetime.fromisoformat(DAY + "T" + t).replace(tzinfo=TZ)


class Feed:
    provider = "test"

    def __init__(self):
        self.requests = 0
        self.fail = False

    def ranking(self, day, final=False):
        self.requests += 1
        if self.fail:
            raise SourceError("输入缺失")
        row = {"code": "000001", "name": "甲", "boards": ["板"]}
        row.update(
            {"amount": 1234, "change": 5.0}
            if final
            else {"limit_up_bid_amount_yuan": 98765}
        )
        return [row], []


def absent(*args):
    raise SourceError("名册不可用")


def test_timer_no_page_and_restarts_gaps_and_late_final(tmp_path, monkeypatch):
    monkeypatch.delenv("SECTOR_AUCTION_RUNS", raising=False)
    source = Feed()
    time = [instant("09:15:00")]

    def new():
        return AuctionRecorder(tmp_path, source, clock=lambda: time[0], fallback=absent)

    recorder = new()
    recorder.tick(time[0])
    recorder.tick(time[0])
    recorder = new()
    recorder.tick(time[0])
    assert source.requests == 1
    time[0] += timedelta(seconds=3)
    source.fail = True
    recorder.tick(time[0])
    time[0] += timedelta(seconds=3)
    source.fail = False
    recorder.tick(time[0])
    frames, rejected = read_runs(tmp_path / "auction" / "runs", DAY)
    assert [f[2] for f in frames] == [1, 3] and rejected == 1
    captured = payload(DAY, False, tmp_path)
    assert captured["gaps"] == 1 and captured["status"]["source_time"] is None
    assert captured["status"]["accepted"] == 2 and captured["status"]["failed"] == 1
    time[0] = instant("09:25:00")
    source.fail = True
    recorder.tick(time[0])
    assert frame_slot(time[0]) is None
    assert not archive_status(tmp_path, DAY, time[0])["final_version"]
    time[0] += timedelta(seconds=22)
    source.fail = False
    recorder.tick(time[0])
    data = payload(DAY, False, tmp_path)
    assert (
        data["final"]["rows"][0]["amount"] == 1234 and data["status"]["final_version"]
    )
    assert data["status"]["expected_slots"] == 200


def test_fetch_crossing_0925_does_not_enter_order_book(tmp_path):
    source = Feed()
    r = AuctionRecorder(
        tmp_path, source, clock=lambda: instant("09:25:01"), fallback=absent
    )
    r.tick(instant("09:24:59"))
    frames, rejected = read_runs(tmp_path / "auction" / "runs", DAY)
    assert not frames and rejected == 1


def quote(stamp="20261201092503", volume="77", amount="2.1534", last="11"):
    values = [""] * 60
    for i, v in {
        1: "甲",
        2: "000001",
        3: last,
        4: "10",
        5: "11",
        6: volume,
        30: stamp,
        47: "11",
        57: amount,
    }.items():
        values[i] = v
    return 'v_sz000001="' + "~".join(values) + '";'


def test_market_timestamp_volume_and_quantity_units():
    at = instant("09:25:06")

    def parse(text):
        return tencent_openings(text, {"sz000001"}, at)

    row = parse(quote())["000001"]
    assert (row["amount"], row["change"], row["limit_up_price"]) == (21534, 10, 11)
    for raw in (
        quote(volume="0"),
        quote(amount=""),
        quote(stamp="20261130092500"),
        quote(stamp="20261201092459"),
        quote(stamp="20261201150000"),
        quote(last="12"),
    ):
        assert not parse(raw)


def test_ranking_field_mapping_and_empty_stale_duplicate(monkeypatch):
    row = ["000158", "常山北明"] + [0] * 21
    row[4], row[6], row[11], row[18], row[19], row[22] = (
        10.02,
        -1,
        "华为昇腾、AI应用",
        5309327591,
        10.0196,
        36150273,
    )
    api = AuctionSource()
    requests = []

    def raw(url, params, headers):
        requests.append((url, params))
        return {"list": [] if params["Index"] else [row], "day": DAY, "time": 1234}

    monkeypatch.setattr(api.transport, "post", raw)
    records, pages = api.ranking(DAY)
    assert (
        records[0]["limit_up_bid_amount_yuan"] == 5309327591
        and pages[0]["time"] == 1234
    )
    assert requests[0][0] == "https://apphwshhq.kaipanla.com/w1/api/index.php"
    assert requests[0][1]["a"] == "DaBanList" and requests[1][1]["Index"] == 1
    matches, _ = api.ranking(DAY, final=True)
    params = requests[-1][1]
    assert (
        params["a"],
        params["Day"],
        params["PidType"],
        params["Type"],
        params["apiv"],
    ) == ("HisDaBanList", DAY, 8, 18, "w47")
    assert matches[0]["boards"] == ["华为昇腾", "AI应用"]
    assert (
        matches[0]["amount"],
        matches[0]["change"],
        matches[0]["auction_net_yuan"],
    ) == (36150273, 10.0196, None)
    for packet in [
        {"list": [], "day": DAY},
        {"list": [row], "day": "2026-11-30"},
        {"list": [row, row], "day": DAY},
        {"list": [["kaipanla.com"] + [""] * 36], "day": DAY},
    ]:
        monkeypatch.setattr(
            api.transport, "post", lambda *args, response=packet: response
        )
        with pytest.raises(SourceError):
            api.ranking(DAY)
    api.close()


def test_mid_pagination_timeout_archives_evidence_only(tmp_path, monkeypatch):
    from .auction_recorder import read_json

    source = AuctionSource()
    row = ["000158", "常山北明"] + [0] * 21
    row[11], row[18] = "华为", 5309327591

    def post(url, params, headers):
        if params["Index"]:
            raise SourceError("后续页超时")
        return {"list": [row], "day": DAY}

    monkeypatch.setattr(source.transport, "post", post)
    recorder = AuctionRecorder(
        tmp_path, source, clock=lambda: instant("09:15:02"), fallback=absent
    )
    recorder.tick(instant("09:15:00"))
    root = tmp_path / "auction" / "runs"
    assert read_runs(root, DAY) == ([], 1)
    partial = read_json(root / DAY / "partial" / "000001.json")
    assert partial["complete_for_response"] is False
    assert partial["records"][0]["limit_up_bid_amount_yuan"] == 5309327591
    status = archive_status(tmp_path, DAY, instant("09:15:04"))
    assert (
        status["accepted"],
        status["failed"],
        status["partial_count"],
        status["last_partial_rows"],
    ) == (0, 1, 1, 1)
    source.close()


def test_history_first_keeps_retrying_unquoted_tencent_roster(tmp_path, monkeypatch):
    from .auction_recorder import read_json

    monkeypatch.delenv("SECTOR_AUCTION_RUNS", raising=False)
    source = Feed()
    now = [instant("09:25:00")]
    calls = []

    def quotes(root, at, clock, stop, quoted):
        calls.append(set(quoted))
        if len(calls) != 2:
            raise SourceError("暂未取得新样本")
        return dict(
            date=DAY,
            kind="opening_match",
            unit="CNY yuan",
            source="腾讯财经",
            roster_day="2026-11-30",
            expected=3,
            rows=[
                dict(code="000001", name="甲", amount=456, change=4),
                dict(code="000002", name="乙", amount=789, change=8),
            ],
        )

    recorder = AuctionRecorder(tmp_path, source, clock=lambda: now[0], fallback=quotes)
    for _ in range(3):
        recorder.tick(now[0])
        now[0] += timedelta(seconds=22)
    assert calls == [set(), set(), {"000001", "000002"}] and source.requests == 1
    data = read_json(tmp_path / "auction" / "final" / f"{DAY}.json")
    assert data["source"] == "腾讯财经、test" and data["history_count"] == 1
    assert len(data["rows"]) == 2 and data["rows"][0]["amount"] == 456
    assert (
        data["rows"][0]["boards"] == ["板"]
        and data["rows"][0]["board_source"] == "test"
    )
    assert not any(r.get("auction_net_yuan") is not None for r in data["rows"])


def test_directory_fallback_requires_recent_dated_success(tmp_path):
    import sqlite3, json
    from contextlib import closing
    from .auction_source import prior_symbols

    with closing(sqlite3.connect(tmp_path / "wind-core.sqlite3")) as db, db:
        db.executescript(
            "CREATE TABLE settings(key TEXT,body TEXT); CREATE TABLE identities(code TEXT);"
        )
        db.executemany(
            "INSERT INTO identities VALUES(?)",
            [("000001",), ("920001",), ("600001",), ("invalid",)],
        )
        db.execute(
            "INSERT INTO settings VALUES(?,?)",
            ("directory:2026-10-01", json.dumps({"day": "2026-10-01", "count": 3})),
        )
    with pytest.raises(SourceError):
        prior_symbols(tmp_path, DAY)
    with closing(sqlite3.connect(tmp_path / "wind-core.sqlite3")) as db, db:
        db.execute(
            "INSERT INTO settings VALUES(?,?)",
            ("directory:2026-11-30", json.dumps({"day": "2026-11-30", "count": 3})),
        )
    assert prior_symbols(tmp_path, DAY) == (
        "2026-11-30",
        "风向标证券候选名册",
        ["sz000001", "sh600001", "bj920001"],
    )
    with closing(sqlite3.connect(tmp_path / "review.sqlite3")) as db, db:
        db.execute("CREATE TABLE universe(day TEXT,body TEXT)")
        db.execute(
            "INSERT INTO universe VALUES(?,?)",
            ("2026-11-30", json.dumps({"rows": {"000003": {}}})),
        )
    assert prior_symbols(tmp_path, DAY) == (
        "2026-11-30",
        "复盘日行情名册",
        ["sz000003"],
    )


def test_recent_observed_day_is_retried_outside_auction_and_preserves_primary(
    tmp_path, monkeypatch
):
    from .auction_recorder import publish, read_json

    monkeypatch.delenv("SECTOR_AUCTION_RUNS", raising=False)
    source = Feed()
    now = [instant("09:14:59")]
    recorder = AuctionRecorder(tmp_path, source, clock=lambda: now[0], fallback=absent)
    previous = "2026-11-30"
    path = tmp_path / "auction" / "final" / f"{previous}.json"
    publish(
        path,
        dict(
            date=previous,
            kind="opening_match",
            unit="CNY yuan",
            source="腾讯财经",
            rows=[
                dict(code="000001", name="甲", source="腾讯财经", amount=456, change=3),
                dict(code="000003", name="丙", source="腾讯财经", amount=789, change=2),
            ],
        ),
    )
    now[0] = instant("09:15:00")
    recorder.tick(now[0])
    assert source.requests == 1 and read_json(path)["source"] == "腾讯财经"
    now[0] = instant("16:05:00")
    recorder.tick(now[0])
    late = read_json(path)
    assert (
        len(late["rows"]) == 2
        and late["rows"][0]["amount"] == 456
        and late["rows"][0]["boards"] == ["板"]
    )
    assert "auction_net_yuan" not in late["rows"][0]
    assert not (tmp_path / "auction" / "runs" / previous / "cycles.ndjson").exists()
    recorder.tick(now[0])
    assert read_json(path) == late


def test_external_writer_never_starts_internal_acquisition(tmp_path, monkeypatch):
    external = tmp_path / "elsewhere"
    external.mkdir()
    monkeypatch.setenv("SECTOR_AUCTION_RUNS", str(external))
    source = Feed()
    recorder = AuctionRecorder(
        tmp_path, source, clock=lambda: instant("09:25:20"), fallback=absent
    )
    recorder.tick(instant("09:16:00"))
    assert source.requests == 0 and not (tmp_path / "auction").exists()
    assert archive_status(tmp_path, DAY, instant("09:15:00"))["mode"] == "外部录制"
    recorder.tick(instant("09:25:20"))
    assert source.requests == 1 and not list(external.iterdir())
    assert payload(DAY, False, tmp_path)["final"]["rows"][0]["amount"] == 1234
    from .auction_recorder import publish

    canonical = tmp_path / "auction" / "final" / f"{DAY}.json"
    publish(
        canonical,
        {
            "date": DAY,
            "kind": "opening_match",
            "unit": "CNY yuan",
            "rows": [{"code": "000001", "name": "外部", "amount": 4321, "change": 3}],
        },
    )
    recorder.tick(instant("09:27:20"))
    assert source.requests == 1
    assert payload(DAY, False, tmp_path)["final"]["rows"][0]["amount"] == 4321


def test_standard_views_share_scan_and_external_correction_invalidates(
    tmp_path, monkeypatch
):
    import json

    from . import auction_page
    from .auction import RULES
    from .auction_recorder import publish

    capture = AuctionRecorder(tmp_path, Feed(), clock=lambda: instant("09:16:00"))
    monkeypatch.delenv("SECTOR_AUCTION_RUNS", raising=False)
    capture.tick(instant("09:16:00"))
    runs = tmp_path / "auction" / "runs"
    monkeypatch.setenv("SECTOR_AUCTION_RUNS", str(runs))
    count = []
    original = auction_page.scan

    def counted(*args):
        count.append(1)
        return original(*args)

    monkeypatch.setattr(auction_page, "scan", counted)
    assert payload(DAY, False, tmp_path)["stocks"]["000001"]["amount"] == 98765
    auction_page.replay(DAY, False, tmp_path, RULES, None)
    assert len(count) == 1
    frame = next((runs / DAY / "snapshots").glob("*.json"))
    updated = json.loads(frame.read_text(encoding="utf8"))
    updated["snapshot"]["records"][0]["limit_up_bid_amount_yuan"] = 123456789
    publish(frame, updated)
    assert payload(DAY, False, tmp_path)["stocks"]["000001"]["amount"] == 123456789
    assert len(count) == 2


def test_holiday_and_invalid_final_use_same_state_for_scheduler_and_page(
    tmp_path, monkeypatch
):
    from .auction_recorder import publish

    calendar = tmp_path / "calendar.json"
    publish(calendar, ["2026-11-30", "2026-12-02"])
    monkeypatch.setenv("SHORT_TERM_REVIEW_CALENDAR", str(calendar))
    feed = Feed()
    AuctionRecorder(tmp_path, feed).tick(instant("09:15:15"))
    assert feed.requests == 0
    state = archive_status(tmp_path, DAY, instant("12:00:00"))
    assert (state["expected_slots"], state["session"], state["final_state"]) == (
        0,
        "休市",
        "pending",
    )
    publish(tmp_path / "auction" / "final" / f"{DAY}.json", {"kind": "not_an_opening"})
    state = archive_status(tmp_path, DAY, instant("12:00:00"))
    assert state["final_version"] and state["final_state"] == "invalid"
    assert payload(DAY, False, tmp_path)["final"] is None
