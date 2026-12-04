from datetime import datetime
from threading import Event, Lock
from types import SimpleNamespace

import pytest

from short_term import sector_compare as chart

DAY = "2026-12-04"
A, B, C = "801001", "801002", "801003"


@pytest.fixture
def desk(monkeypatch):
    clock = [datetime.fromisoformat(DAY + "T10:30:00")]
    monkeypatch.setattr(chart, "now", lambda: clock[0])
    engine = SimpleNamespace(verified_day=DAY, lock=Lock(), job={"state":"done"},
                             latest={"date":DAY, "boards":[{"code":code} for code in (A,B,C)]})
    calls, gate = [], Event()
    gate.set()

    def fetch(code, day):
        calls.append((code, day))
        assert gate.wait(2)
        if code == C or clock[0].minute == 31:
            raise ValueError("source unavailable")
        return {"raw":{"preclose_px":10, "trend":[["10:30",11,42], ["10:29", "nan"], ["10:32",12]]}}

    service = chart.SectorCompare(engine, SimpleNamespace(fetch_sector_trend=fetch, close=lambda:None,
                                  transport=SimpleNamespace(set_deadline=lambda _:None)))
    try:
        yield service, clock, gate, calls
    finally:
        gate.set()
        service.close()


def test_overlapping_views_and_primary_priority(desk):
    svc, _, gate, calls = desk
    svc.engine.job["state"] = "running"
    assert svc.read(DAY,[A])["items"][A]["status"] == "loading"
    assert svc.used == 0
    gate.clear()
    svc.engine.job["state"] = "done"
    svc.read(DAY,[A,B])
    svc.read(DAY,[B,A])
    assert svc.used == 2
    gate.set()
    svc.worker.submit(lambda:None).result(3)
    result = svc.read(DAY,[A,B])["items"]
    assert calls == [(A,DAY),(B,DAY)]
    assert result[A] == {"status":"ready", "raw":{"preclose_px":10, "trend":[("10:30",11)]}}


def test_partial_failure_retains_only_today(desk):
    svc, clock, _, _ = desk
    svc.read(DAY,[A,C])
    svc.worker.submit(lambda:None).result(3)
    items = svc.read(DAY,[A,C])["items"]
    assert items[A]["status"] == "ready" and items[C]["status"] == "missing"
    clock[0] = clock[0].replace(minute=31)
    svc.read(DAY,[A])
    svc.worker.submit(lambda:None).result(3)
    assert svc.read(DAY,[A])["items"][A] == dict(items[A],status="delayed")
    clock[0] = clock[0].replace(day=7)
    assert svc.read(DAY,[A])["items"][A]["status"] == "archived"
    day = svc.engine.latest["date"] = "2026-12-07"
    assert svc.read(day,[A])["items"][A] == {"status":"missing","raw":None}
    with pytest.raises(ValueError):
        svc.read(DAY,[A])


def test_primary_reuse_limits_and_validation(desk):
    svc, _, _, calls = desk
    svc.LIMIT = 1
    svc.engine.latest.update(trends={A:{"preclose_px":10,"trend":[["10:30",11]]}},
                             sectionStatus={"trend_"+A:{"ok":True,"received_at":DAY+"T10:30:01"}})
    result = svc.read(DAY,[A,B,C])["items"]
    assert result[A]["status"] == "ready"
    assert result[C]["status"] == "limited"
    assert svc.read(DAY,["999999"])["items"]["999999"]["status"] == "absent"
    for bad in ([], [A,A], [A,B,C,"999999"], ["xx"]):
        with pytest.raises(ValueError):
            svc.read(DAY,bad)
    svc.worker.submit(lambda:None).result(3)
    assert calls == [(B,DAY)]


def test_trading_minutes():
    assert [chart.bucket(datetime.fromisoformat(DAY+"T"+t)) for t in
            ("11:30","12:55","13:00","18:00")] == ["11:30","11:30","13:00","15:00"]
