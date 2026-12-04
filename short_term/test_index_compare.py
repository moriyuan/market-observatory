from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Event, Lock
from types import SimpleNamespace

import pytest

from short_term import index_compare as module

DAY = "2026-12-04"
SH, GEM = module.INDICES
CLOCK = datetime.fromisoformat(DAY+"T13:02:08+08:00")


def packet():
    quote = ["1", "上证指数", "000001", "3100", "3000"] + [""] * 25 + ["20261204130206"]
    rows = ["1130 3040", "1131 3041", "1300 3040", "1301 nan", "1302 3060", "1303 3100"]
    return {"code":0,"data":{SH:{"data":{"date":"20261204","data":rows},"qt":{SH:quote}}}}


def test_timestamp_caps_and_missing_minute():
    value = packet()
    read = lambda:module.parse_index(value,SH,DAY,"13:02",CLOCK)
    assert read()["trend"] == [("11:30",3040),("13:00",3040),("13:02",3060)]
    value["data"][SH]["qt"][SH][30]="20261204130159"
    assert read()["trend"][-1][0]=="13:00"


@pytest.mark.parametrize("field,value",[(1,"平安银行"),(2,"399006"),(4,"0"),(4,"nan"),
                                        (30,"20261203130100"),(30,"20261204130500")])
def test_reject_mixed_symbol_date_close_or_future(field,value):
    data=packet()
    data["data"][SH]["qt"][SH][field]=value
    with pytest.raises(ValueError):
        module.parse_index(data,SH,DAY,"13:02",CLOCK)


def test_independent_quotes_once_per_minute_without_carry_over(monkeypatch):
    clock=[CLOCK]
    monkeypatch.setattr(module,"now",lambda:clock[0])
    gate=Event()
    calls=[]
    def fetch(symbol,day,slot):
        calls.append(symbol)
        assert gate.wait(3)
        if symbol==GEM or slot=="13:03":
            raise ValueError("unavailable")
        return {"trend":[(slot,3010)],"preclose_px":3000}
    engine=SimpleNamespace(lock=Lock(),verified_day=DAY,latest={"date":DAY})
    service=module.IndexCompare(engine,fetch)
    try:
        for invalid in (["sz000001"],["000001"],[SH,SH],[]):
            with pytest.raises(ValueError):
                service.read(DAY,invalid)
        with ThreadPoolExecutor(max_workers=4) as clients:
            list(clients.map(lambda _:service.read(DAY,[SH,GEM]),range(8)))
        gate.set()
        for entry in service.cache.values():
            entry["job"].exception(2)
        result=service.read(DAY,[SH,GEM])["items"]
        assert sorted(calls)==[SH,GEM]
        assert result[SH]["status"]=="ready" and result[GEM]["status"]=="missing"
        clock[0]=CLOCK.replace(minute=3)
        service.read(DAY,[SH])
        service.cache[SH]["job"].exception(2)
        assert service.read(DAY,[SH])["items"][SH]==dict(result[SH],status="delayed")
        engine.latest["date"]="2026-12-07"
        with pytest.raises(ValueError):
            service.read(DAY,[SH])
        assert service.read("2026-12-07",[SH])["items"][SH]["raw"] is None
    finally:
        gate.set()
        service.close()
